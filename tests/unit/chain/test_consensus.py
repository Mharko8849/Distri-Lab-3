import asyncio
import json
from pathlib import Path
from time import time
from uuid import uuid4

import pytest

from rioabierto.chain.canonical import canonical_hash
from rioabierto.chain.consensus import ConsensusEngine
from rioabierto.chain.crypto import sign_block_hash, sign_reading
from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.chain.ledger import Ledger
from rioabierto.chain.models import proposer_for
from rioabierto.p2p.broadcast import Broadcast
from rioabierto.p2p.chain_sync import ChainCandidate
from tests.unit.chain.test_ledger_and_sync import _sign_block

SCENARIO_BASE = Path(__file__).resolve().parents[3] / "config" / "scenarios" / "base.json"


class _InMemoryBus:
    """Bus asíncrono simple que simula difusión con particiones configurables."""

    def __init__(self) -> None:
        self.engines: dict[str, ConsensusEngine] = {}
        self.partitions: list[set[str]] | None = None
        self.sent: list[tuple[str, str, dict]] = []

    def _can_reach(self, src: str, dst: str) -> bool:
        if self.partitions is None:
            return True
        return any(src in group and dst in group for group in self.partitions)

    def make_sender(self, origin: str):
        async def send(msg_type: str, payload: dict) -> str:
            msg_id = uuid4().hex
            self.sent.append((origin, msg_type, payload))
            targets = [nid for nid in self.engines if self._can_reach(origin, nid)]
            for nid in targets:
                event = Broadcast(msg_id, origin, msg_type, payload, ttl=8)
                await self.engines[nid].handle_broadcast(event)
            return msg_id

        return send


def _setup_validators(validator=None, *, duration_hours=None):
    scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
    if duration_hours is not None:
        scenario["time"]["duration_hours"] = duration_hours
    keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
    bus = _InMemoryBus()
    val_ids = ["S2", "S5", "S8", "N1", "N2"]
    for vid in val_ids:
        ledger = Ledger(genesis, spatial_validator=validator)
        engine = ConsensusEngine(
            vid,
            ledger,
            private_key_hex=keypairs[vid][0],
            send_broadcast=bus.make_sender(vid),
            round_timeout=0.1,
            time_scale=3000.0,
        )
        bus.engines[vid] = engine
    return scenario, keypairs, genesis, bus


def test_quorum_requires_four_votes_and_commits_on_fourth():
    async def run():
        _, keypairs, genesis, bus = _setup_validators()
        reading = sign_reading(
            {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.1, "cu": 0.01, "ph": 7.5},
            keypairs["S0"][0],
        )
        # Difundir lectura solo a S5 (propositor de h=1, r=0) y a S2, S8
        await bus.engines["S5"].handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", reading, 8))
        for vid in ("S2", "S8", "N1", "N2"):
            await bus.engines[vid].handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", reading, 8))

        # Aislar temporalmente para entregar votos de a uno
        bus.partitions = [{"S5"}, {"S2"}, {"S8"}, {"N1"}, {"N2"}]
        assert await bus.engines["S5"].propose_current_round(0, 3600) is True
        propose_payload = bus.sent[0][2]
        block_hash = propose_payload["block_hash"]

        # S2 recibe PROPOSE y emite voto 2 (S5 ya votó 1)
        await bus.engines["S2"].handle_broadcast(Broadcast(uuid4().hex, "S5", "PROPOSE", propose_payload, 8))
        vote_s2 = next(p for o, t, p in bus.sent if o == "S2" and t == "VOTE")
        await bus.engines["S5"].handle_broadcast(Broadcast(uuid4().hex, "S2", "VOTE", vote_s2, 8))
        assert bus.engines["S5"].ledger.height == 0

        # S8 emite voto 3 (q - 1 = 3) -> todavía NO confirma
        await bus.engines["S8"].handle_broadcast(Broadcast(uuid4().hex, "S5", "PROPOSE", propose_payload, 8))
        vote_s8 = next(p for o, t, p in bus.sent if o == "S8" and t == "VOTE")
        await bus.engines["S5"].handle_broadcast(Broadcast(uuid4().hex, "S8", "VOTE", vote_s8, 8))
        assert bus.engines["S5"].ledger.height == 0

        # N1 emite voto 4 (q = 4) -> confirma y emite COMMIT
        await bus.engines["N1"].handle_broadcast(Broadcast(uuid4().hex, "S5", "PROPOSE", propose_payload, 8))
        vote_n1 = next(p for o, t, p in bus.sent if o == "N1" and t == "VOTE")
        await bus.engines["S5"].handle_broadcast(Broadcast(uuid4().hex, "N1", "VOTE", vote_n1, 8))
        assert bus.engines["S5"].ledger.height == 1
        assert bus.engines["S5"].ledger.tip_hash == block_hash

    asyncio.run(run())


def test_invalid_flags_proposal_receives_negative_votes_and_no_commit():
    class RejectLowMnValidator:
        def evaluate_block(self, genesis_header, prior_blocks, candidate_readings):
            flags = []
            for r in candidate_readings:
                if r["mn"] < 1.0:
                    flags.append({
                        "station_id": r["station_id"], "seq": r["seq"],
                        "status": "FLAGGED", "rules": ["R2"], "retroactive": False,
                    })
                else:
                    flags.append({
                        "station_id": r["station_id"], "seq": r["seq"],
                        "status": "ACCEPTED", "rules": [], "retroactive": False,
                    })
            return flags

    async def run():
        _, keypairs, genesis, bus = _setup_validators(validator=RejectLowMnValidator())
        reading = sign_reading(
            {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.2, "cu": 0.01, "ph": 7.5},
            keypairs["S0"][0],
        )
        for engine in bus.engines.values():
            await engine.handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", reading, 8))

        # S5 (propositor de h=1, r=0) fabrica una propuesta con flags ACCEPTED falsos
        bad_header = {
            "height": 1,
            "round": 0,
            "prev_hash": genesis.block["block_hash"],
            "window_start": 0,
            "window_end": 3600,
            "merkle_root": bus.engines["S5"].ledger.build_candidate_block(1, 0, "S5", 0, 3600).header["merkle_root"],
            "proposer": "S5",
            "flags": [{"station_id": "S0", "seq": 0, "status": "ACCEPTED", "rules": [], "retroactive": False}],
        }
        bad_hash = canonical_hash(bad_header)
        bad_propose = {
            "header": bad_header,
            "block_hash": bad_hash,
            "readings": [reading],
            "proposer_signature": sign_block_hash(bad_hash, keypairs["S5"][0]),
        }

        await bus.make_sender("S5")("PROPOSE", bad_propose)

        no_votes = [p for _, t, p in bus.sent if t == "VOTE" and p["approve"] is False]
        assert {"S2", "S8", "N1", "N2"}.issubset({v["validator_id"] for v in no_votes})
        assert all(engine.ledger.height == 0 for engine in bus.engines.values())
        assert len(bus.engines["S2"].get_no_votes(1, 0, bad_hash)) >= 4

    asyncio.run(run())


def test_round_rotation_when_proposer_offline_and_out_of_order_votes():
    async def run():
        _, keypairs, _, bus = _setup_validators()
        reading = sign_reading(
            {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.2, "cu": 0.01, "ph": 7.5},
            keypairs["S0"][0],
        )
        for vid in ("S2", "S8", "N1", "N2"):
            await bus.engines[vid].handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", reading, 8))

        # S5 (propositor r=0) está caído/aislado; los 4 restantes avanzan a r=1 (propositor S8)
        bus.partitions = [{"S2", "S8", "N1", "N2"}, {"S5"}]
        for vid in ("S2", "S8", "N1", "N2"):
            assert await bus.engines[vid].advance_round() == 1

        assert proposer_for(bus.engines["S8"].ledger.validators, 1, 1) == "S8"
        assert await bus.engines["S8"].propose_current_round(0, 3600) is True

        for vid in ("S2", "S8", "N1", "N2"):
            assert bus.engines[vid].ledger.height == 1
        assert bus.engines["S5"].ledger.height == 0

        # Prueba explícita de llegada fuera de orden (VOTE antes de PROPOSE) en altura 2
        bus.partitions = None
        # Simular que N2 recibe un VOTE de S2 para h=2, r=0 antes de recibir el PROPOSE
        r2 = sign_reading(
            {"station_id": "S0", "seq": 12, "timestamp": 3600, "mn": 0.3, "cu": 0.01, "ph": 7.5},
            keypairs["S0"][0],
        )
        for vid in ("S2", "S8", "N1", "N2"):
            await bus.engines[vid].handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", r2, 8))
        # En h=2, r=0 el propositor es S8: (2+0)%5 = 2 -> S8
        cand2 = bus.engines["S8"].ledger.build_candidate_block(2, 0, "S8", 3600, 7200)
        h2 = cand2.block["block_hash"]
        for vid in ("S2", "N1", "N2"):
            vote_payload = {
                "height": 2, "round": 0, "block_hash": h2,
                "approve": True, "reason": None, "validator_id": vid,
                "signature": sign_block_hash(h2, keypairs[vid][0]),
            }
            await bus.engines["S8"].handle_broadcast(Broadcast(uuid4().hex, vid, "VOTE", vote_payload, 8))
        # S8 todavía no ha propuesto ni visto el PROPOSE; al proponer, los 3 votos previos + el suyo confirman h=2
        assert bus.engines["S8"].ledger.height == 1
        assert await bus.engines["S8"].propose_current_round(3600, 7200) is True
        assert bus.engines["S8"].ledger.height == 2

    asyncio.run(run())


def test_partition_3_vs_2_preserves_safety_and_4_vs_1_preserves_liveness():
    async def run():
        _, keypairs, _, bus = _setup_validators()
        reading = sign_reading(
            {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.2, "cu": 0.01, "ph": 7.5},
            keypairs["S0"][0],
        )
        for engine in bus.engines.values():
            await engine.handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", reading, 8))

        # Partición 3 vs 2: ningún grupo alcanza q=4
        bus.partitions = [{"S2", "S5", "S8"}, {"N1", "N2"}]
        await bus.engines["S5"].propose_current_round(0, 3600)
        for engine in bus.engines.values():
            assert engine.ledger.height == 0

        # Partición 4 vs 1: avanzan a ronda 1 (propositor S8) y el grupo de 4 sí alcanza q=4
        bus.partitions = [{"S2", "S5", "S8", "N1"}, {"N2"}]
        for vid in ("S2", "S5", "S8", "N1"):
            await bus.engines[vid].advance_round()
        await bus.engines["S8"].propose_current_round(0, 3600)
        for vid in ("S2", "S5", "S8", "N1"):
            assert bus.engines[vid].ledger.height == 1
        assert bus.engines["N2"].ledger.height == 0

    asyncio.run(run())


def test_consensus_loop_commits_in_round_0_and_rotates_automatically_when_proposer_offline():
    async def run():
        scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
        keypairs, genesis = build_seeded_network_keys(scenario, seed=42)

        # Caso 1: todos los validadores activos -> confirma altura 1 en ronda 0 (sin salto prematuro)
        bus_ok = _InMemoryBus()
        val_ids = ["S2", "S5", "S8", "N1", "N2"]
        for vid in val_ids:
            ledger = Ledger(genesis)
            bus_ok.engines[vid] = ConsensusEngine(
                vid,
                ledger,
                private_key_hex=keypairs[vid][0],
                send_broadcast=bus_ok.make_sender(vid),
                round_timeout=0.12,
                time_scale=36000.0,  # 1 bloque = 0.1 s real
            )
        reading = sign_reading(
            {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.1, "cu": 0.01, "ph": 7.5},
            keypairs["S0"][0],
        )
        for engine in bus_ok.engines.values():
            assert engine.get_status()["state"] == "collecting"
            await engine.handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", reading, 8))

        start_ts = time()
        for engine in bus_ok.engines.values():
            await engine.start(start_at=start_ts)
        try:
            async with asyncio.timeout(2.0):
                while any(e.ledger.height < 1 for e in bus_ok.engines.values()):
                    await asyncio.sleep(0.01)
            assert bus_ok.engines["S2"].ledger.blocks[1].header["round"] == 0
            assert bus_ok.engines["S2"].ledger.blocks[1].header["proposer"] == "S5"
        finally:
            for engine in bus_ok.engines.values():
                await engine.stop()

        # Caso 2: S5 (propositor de r=0) caído -> los otros 4 rotan automáticamente a r=1 (S8)
        bus_fail = _InMemoryBus()
        online_ids = ["S2", "S8", "N1", "N2"]
        for vid in online_ids:
            ledger = Ledger(genesis)
            bus_fail.engines[vid] = ConsensusEngine(
                vid,
                ledger,
                private_key_hex=keypairs[vid][0],
                send_broadcast=bus_fail.make_sender(vid),
                round_timeout=0.08,
                time_scale=36000.0,
            )
            await bus_fail.engines[vid].handle_broadcast(Broadcast(uuid4().hex, "S0", "READING", reading, 8))

        start_ts2 = time()
        for engine in bus_fail.engines.values():
            await engine.start(start_at=start_ts2)
        try:
            async with asyncio.timeout(2.0):
                while any(e.ledger.height < 1 for e in bus_fail.engines.values()):
                    await asyncio.sleep(0.01)
            assert bus_fail.engines["S2"].ledger.blocks[1].header["round"] == 1
            assert bus_fail.engines["S2"].ledger.blocks[1].header["proposer"] == "S8"
        finally:
            for engine in bus_fail.engines.values():
                await engine.stop()

    asyncio.run(run())


def test_consensus_finishes_after_last_partial_window():
    async def run():
        _, keys, _, bus = _setup_validators(duration_hours=1.5)
        engines = list(bus.engines.values())
        ledger = engines[0].ledger
        last = {"station_id": "S0", "seq": 17, "timestamp": 5100, "mn": 0.1, "cu": 0.01, "ph": 7.5}
        await bus.make_sender("S0")("READING", sign_reading(last, keys["S0"][0]))

        # El reloj ya pasó el fin del episodio, pero hay que confirmar las dos ventanas
        start = time() - 5
        i = 0
        while i < len(engines):
            await engines[i].start(start_at=start)
            i += 1
        try:
            async with asyncio.timeout(2):
                while ledger.height < 2:
                    await asyncio.sleep(0.01)

            assert ledger.blocks[2].header["window_end"] == 5400
            assert ledger.query_readings()[0]["block_height"] == 2
            i = 0
            while i < len(engines):
                engine = engines[i]
                assert engine.ledger.height == 2
                assert engine.get_status()["state"] == "finished"
                assert engine.get_status()["current_proposer"] is None
                assert not await engine.propose_current_round()
                assert await engine.advance_round() == 0
                i += 1

            outside = dict(last, seq=18, timestamp=5400)
            assert not ledger.add_reading(sign_reading(outside, keys["S0"][0]))
            with pytest.raises(ValueError):
                ledger.build_candidate_block(3, 0, "N1", 7200, 10800)
        finally:
            i = 0
            while i < len(engines):
                await engines[i].stop()
                i += 1

    asyncio.run(run())


def test_equal_height_commit_triggers_sync_only_for_better_signed_tip():
    async def run():
        _, keys, genesis, _ = _setup_validators()
        local = Ledger(genesis)
        remote = Ledger(genesis)
        signers = ["S2", "S5", "S8", "N1"]
        a = _sign_block(local.build_candidate_block(1, 0, "S5", 0, 3600), keys, signers)
        b = _sign_block(local.build_candidate_block(1, 1, "S8", 0, 3600), keys, signers)
        if a.block["block_hash"] < b.block["block_hash"]:
            a, b = b, a
        assert local.append_committed_block(a)[0]
        assert remote.append_committed_block(b)[0]

        calls = 0

        async def sync():
            nonlocal calls
            calls += 1
            await local.verify_and_apply((ChainCandidate("S8", remote.committed_snapshot()),))

        engine = ConsensusEngine("OBS", local, request_sync=sync)

        async def receive(block, signatures):
            payload = dict(block.block, header=block.header, signatures=signatures)
            await engine.handle_broadcast(Broadcast(uuid4().hex, "S8", "COMMIT", payload, 8))
            await asyncio.sleep(0)

        await receive(b, b.block["signatures"][:3])
        assert calls == 0
        assert local.tip_hash == a.block["block_hash"]
        await receive(b, b.block["signatures"])
        assert calls == 1
        assert local.tip_hash == remote.tip_hash

        # Ni una copia repetida ni la anterior deben volver a sincronizar
        await receive(b, b.block["signatures"])
        await receive(a, a.block["signatures"])
        assert calls == 1

    asyncio.run(run())


def test_forged_future_propose_or_commit_does_not_trigger_sync():
    async def run():
        scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
        keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
        ledger = Ledger(genesis)
        sync_calls = 0

        async def request_sync() -> None:
            nonlocal sync_calls
            sync_calls += 1

        engine = ConsensusEngine(
            "S2",
            ledger,
            private_key_hex=keypairs["S2"][0],
            request_sync=request_sync,
        )

        # PROPOSE futuro con firma falsa no debe disparar sincronización
        fake_header = {
            "height": 5,
            "round": 0,
            "prev_hash": genesis.block["block_hash"],
            "window_start": 0,
            "window_end": 3600,
            "merkle_root": "0" * 64,
            "proposer": proposer_for(ledger.validators, 5, 0),
            "flags": [],
        }
        fake_hash = canonical_hash(fake_header)
        await engine.handle_broadcast(Broadcast(
            uuid4().hex,
            "ATTACKER",
            "PROPOSE",
            {
                "header": fake_header,
                "block_hash": fake_hash,
                "readings": [],
                "proposer_signature": "0" * 128,
            },
            ttl=8,
        ))

        # COMMIT futuro con firmas válidas de otro hash (header != block_hash) no debe disparar sync
        other_hash = "1" * 64
        stolen_sigs = [
            {"validator_id": vid, "signature": sign_block_hash(other_hash, keypairs[vid][0])}
            for vid in ("S2", "S5", "S8", "N1")
        ]
        await engine.handle_broadcast(Broadcast(
            uuid4().hex,
            "ATTACKER",
            "COMMIT",
            {
                "header": fake_header,
                "block_hash": other_hash,
                "readings": [],
                "signatures": stolen_sigs,
            },
            ttl=8,
        ))
        await asyncio.sleep(0)
        assert sync_calls == 0

    asyncio.run(run())
