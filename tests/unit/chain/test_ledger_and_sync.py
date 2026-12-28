import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path

import pytest

from rioabierto.chain.canonical import canonical_hash
from rioabierto.chain.crypto import derive_keypair, sign_block_hash, sign_reading
from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.chain.ledger import Ledger, is_better_chain
from rioabierto.chain.models import proposer_for
from rioabierto.chain.storage import ChainStorage
from rioabierto.p2p.chain_sync import ChainBlock, ChainCandidate
from rioabierto.p2p.membership import Membership
from rioabierto.simulation.generator import generate_episode

SCENARIO_BASE = Path(__file__).resolve().parents[3] / "config" / "scenarios" / "base.json"
HOST = "127.0.0.1"
TIMING = {"gossip_interval": 0.03, "heartbeat_interval": 0.03, "chain_sync_timeout": 2.0}


def _sign_block(block: ChainBlock, keypairs: dict[str, tuple[str, str]], signers: list[str]) -> ChainBlock:
    block_hash = block.block["block_hash"]
    signatures = [
        {"validator_id": vid, "signature": sign_block_hash(block_hash, keypairs[vid][0])}
        for vid in signers
    ]
    return ChainBlock(
        header=block.header,
        block={
            "block_hash": block_hash,
            "readings": block.block["readings"],
            "signatures": signatures,
        },
    )


def _build_committed_chain(heights: int, seed: int = 42):
    scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
    keypairs, genesis = build_seeded_network_keys(scenario, seed=seed)
    episode = generate_episode(scenario, seed=seed)
    ledger = Ledger(genesis)

    for reading in episode.readings["S0"][: heights * 12]:
        signed = sign_reading(reading, keypairs["S0"][0])
        assert ledger.add_reading(signed) is True

    signers = ["S2", "S5", "S8", "N1"]  # q = 4
    for h in range(1, heights + 1):
        proposer = proposer_for(ledger.validators, h, 0)
        cand = ledger.build_candidate_block(h, 0, proposer, (h - 1) * 3600, h * 3600)
        committed = _sign_block(cand, keypairs, signers)
        ok, reason = ledger.append_committed_block(committed)
        assert ok, reason

    return scenario, keypairs, genesis, ledger


def test_quorum_rejects_q_minus_1_and_duplicate_validator_signatures():
    scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
    keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
    ledger = Ledger(genesis)
    reading = {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.02, "cu": 0.005, "ph": 7.8}
    assert ledger.add_reading(sign_reading(reading, keypairs["S0"][0])) is True

    proposer = proposer_for(ledger.validators, 1, 0)
    cand = ledger.build_candidate_block(1, 0, proposer, 0, 3600)

    # q - 1 = 3 firmas -> rechazado
    block_3 = _sign_block(cand, keypairs, ["S2", "S5", "S8"])
    ok, _ = ledger.append_committed_block(block_3)
    assert ok is False
    assert ledger.height == 0

    # 4 firmas pero una repetida -> rechazado
    block_dup = _sign_block(cand, keypairs, ["S2", "S5", "S8", "S2"])
    ok_dup, _ = ledger.append_committed_block(block_dup)
    assert ok_dup is False

    # q = 4 firmas distintas -> aceptado
    block_4 = _sign_block(cand, keypairs, ["S2", "S5", "S8", "N1"])
    ok_4, reason = ledger.append_committed_block(block_4)
    assert ok_4 is True, reason
    assert ledger.height == 1


def test_sybil_unregistered_station_and_duplicate_reading_rejected():
    scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
    keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
    ledger = Ledger(genesis)

    # Clave no registrada (ataque Sybil A4)
    evil_priv, _ = derive_keypair(999, "SYBIL_1")
    fake_reading = {"station_id": "SYBIL_1", "seq": 0, "timestamp": 0, "mn": 0.1, "cu": 0.01, "ph": 7.5}
    assert ledger.add_reading(sign_reading(fake_reading, evil_priv)) is False

    # Suplantación de S0 con clave no autorizada
    spoof = {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.1, "cu": 0.01, "ph": 7.5}
    assert ledger.add_reading(sign_reading(spoof, evil_priv)) is False

    # Lectura válida aceptada una vez, duplicado rechazado
    valid = sign_reading(spoof, keypairs["S0"][0])
    assert ledger.add_reading(valid) is True
    assert ledger.add_reading(valid) is False


def test_closed_window_discards_late_readings_and_keeps_next_window():
    scenario, keys, genesis, ledger = _build_committed_chain(0)
    rows = generate_episode(scenario, seed=42).readings["S0"]
    late = sign_reading(rows[11], keys["S0"][0])
    on_time = sign_reading(rows[12], keys["S0"][0])

    # El propositor cerró la primera hora sin recibir la muestra de las 00:55
    first = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
    first = _sign_block(first, keys, ["S2", "S5", "S8", "N1"])
    assert ledger.add_reading(late)
    assert ledger.add_reading(on_time)
    assert ledger.append_committed_block(first)[0]
    assert ledger.pending_count == 1
    assert not ledger.add_reading(late)
    assert ledger.build_candidate_block(2, 0, "S8", 3600, 7200).block["readings"] == [on_time]

    # Si llegamos al mismo bloque por sincronización se aplica la misma limpieza
    peer = Ledger(genesis)
    assert peer.add_reading(late)
    assert peer.add_reading(on_time)
    asyncio.run(peer.verify_and_apply((ChainCandidate("S5", ledger.committed_snapshot()),)))
    assert peer.height == 1
    assert peer.pending_count == 1
    assert not peer.add_reading(late)


@pytest.mark.parametrize("start,end", [(0, 86400), (300, 3600), (0, 3300)])
def test_window_must_match_genesis_even_with_quorum(start, end):
    _, keys, _, ledger = _build_committed_chain(0)
    with pytest.raises(ValueError):
        ledger.build_candidate_block(1, 0, "S5", start, end)

    block = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
    block.header.update(window_start=start, window_end=end)
    block.block["block_hash"] = canonical_hash(block.header)
    signed = _sign_block(block, keys, ["S2", "S5", "S8", "N1"])
    assert not ledger.append_committed_block(signed)[0]
    assert ledger.height == 0


def test_valid_signature_does_not_move_a_reading_to_a_later_window():
    scenario, keys, _, ledger = _build_committed_chain(0)
    rows = generate_episode(scenario, seed=42).readings["S0"]
    first = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
    assert ledger.add_reading(sign_reading(rows[11], keys["S0"][0]))
    second = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
    assert ledger.append_committed_block(_sign_block(first, keys, ["S2", "S5", "S8", "N1"]))[0]

    # Reutilizamos la lectura y su raíz de Merkle en una cabecera de la segunda hora
    second.header.update(height=2, prev_hash=ledger.tip_hash, proposer="S8",
                         window_start=3600, window_end=7200)
    second.block["block_hash"] = canonical_hash(second.header)
    assert not ledger.verify_block(second, check_quorum=False)[0]


def test_storage_persistence_and_fork_choice_tie_breaker(tmp_path):
    _, keypairs, genesis, ledger_a = _build_committed_chain(heights=2, seed=42)
    storage = ChainStorage(tmp_path / "node_a")
    storage.save(ledger_a.blocks)

    reloaded = Ledger(genesis, storage=storage)
    assert reloaded.height == 2
    assert reloaded.tip_hash == ledger_a.tip_hash

    # Empate en altura: menor tip hash gana
    _, _, _, ledger_b = _build_committed_chain(heights=1, seed=42)
    cand_r0 = ledger_b.build_candidate_block(2, 0, proposer_for(ledger_b.validators, 2, 0), 3600, 7200)
    cand_r1 = ledger_b.build_candidate_block(2, 1, proposer_for(ledger_b.validators, 2, 1), 3600, 7200)
    blk_r0 = _sign_block(cand_r0, keypairs, ["S2", "S5", "S8", "N1"])
    blk_r1 = _sign_block(cand_r1, keypairs, ["S2", "S5", "S8", "N1"])

    chain_0 = ledger_b.blocks + (blk_r0,)
    chain_1 = ledger_b.blocks + (blk_r1,)
    if blk_r0.block["block_hash"] < blk_r1.block["block_hash"]:
        assert is_better_chain(chain_0, chain_1) is True
        assert is_better_chain(chain_1, chain_0) is False
    else:
        assert is_better_chain(chain_1, chain_0) is True
        assert is_better_chain(chain_0, chain_1) is False


def test_p2p_sync_rejects_lying_peer_and_adopts_valid_chain():
    async def run():
        _, _, genesis, honest_ledger = _build_committed_chain(heights=3, seed=42)
        _, _, _, lying_ledger = _build_committed_chain(heights=5, seed=42)

        # El nodo mentiroso altera un solo valor en el bloque 2 (ataque A2 / A5)
        lying_blocks = list(lying_ledger.blocks)
        tampered_block = dict(lying_blocks[2].block)
        tampered_readings = [dict(r) for r in tampered_block["readings"]]
        tampered_readings[0]["ph"] = 7.9999
        tampered_block["readings"] = tampered_readings
        lying_blocks[2] = ChainBlock(header=lying_blocks[2].header, block=tampered_block)

        class LyingBackend:
            def committed_snapshot(self):
                from rioabierto.p2p.chain_sync import ChainSnapshot

                return ChainSnapshot(tip=lying_blocks[-1].block["block_hash"], blocks=tuple(lying_blocks))

            async def verify_and_apply(self, candidates):
                return None

        local_ledger = Ledger(genesis)
        assert local_ledger.height == 0

        async with AsyncExitStack() as stack:
            new_node = await stack.enter_async_context(
                Membership("NEW", HOST, 0, chain_backend=local_ledger, **TIMING)
            )
            seeds = [(HOST, new_node.local_peer.port)]
            await stack.enter_async_context(
                Membership("HONEST", HOST, 0, seeds=seeds, chain_backend=honest_ledger, **TIMING)
            )
            await stack.enter_async_context(
                Membership("LIAR", HOST, 0, seeds=seeds, chain_backend=LyingBackend(), **TIMING)
            )
            async with asyncio.timeout(5):
                while {p.node_id for p in new_node.peers} != {"HONEST", "LIAR"}:
                    await asyncio.sleep(0.01)
            await new_node.synchronize_chain()

        assert local_ledger.height == 3
        assert local_ledger.tip_hash == honest_ledger.tip_hash
        assert len(local_ledger.rejected_candidates) == 1
        assert local_ledger.rejected_candidates[0][0] == "LIAR"

    asyncio.run(run())


def test_retroactive_flag_merges_rules_without_modifying_past_block():
    class RetroactiveTestValidator:
        def evaluate_block(self, genesis_header, prior_blocks, candidate_readings):
            flags = []
            for r in candidate_readings:
                if (r["station_id"], r["seq"]) == ("S0", 0):
                    flags.append({
                        "station_id": "S0", "seq": 0,
                        "status": "FLAGGED", "rules": ["R1"], "retroactive": False,
                    })
                else:
                    flags.append({
                        "station_id": r["station_id"], "seq": r["seq"],
                        "status": "ACCEPTED", "rules": [], "retroactive": False,
                    })
            if len(prior_blocks) == 2:  # Bloque de altura 2 agrega flag retroactivo R2 sobre ("S0", 0)
                flags.append({
                    "station_id": "S0", "seq": 0,
                    "status": "FLAGGED", "rules": ["R2"], "retroactive": True,
                })
            return flags

    scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
    keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
    ledger = Ledger(genesis, spatial_validator=RetroactiveTestValidator())

    r0 = sign_reading({"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.1, "cu": 0.01, "ph": 7.8}, keypairs["S0"][0])
    r1 = sign_reading({"station_id": "S1", "seq": 12, "timestamp": 3600, "mn": 3.0, "cu": 0.5, "ph": 5.5}, keypairs["S1"][0])
    assert ledger.add_reading(r0) is True
    assert ledger.add_reading(r1) is True

    signers = ["S2", "S5", "S8", "N1"]
    b1 = _sign_block(ledger.build_candidate_block(1, 0, proposer_for(ledger.validators, 1, 0), 0, 3600), keypairs, signers)
    assert ledger.append_committed_block(b1)[0] is True
    b2 = _sign_block(ledger.build_candidate_block(2, 0, proposer_for(ledger.validators, 2, 0), 3600, 7200), keypairs, signers)
    assert ledger.append_committed_block(b2)[0] is True

    # El bloque 1 original conserva intacto ["R1"], pero la consulta efectiva fusiona ["R1", "R2"]
    assert ledger.blocks[1].header["flags"][0]["rules"] == ["R1"]
    s0_records = ledger.query_readings(station_id="S0")
    assert len(s0_records) == 1
    assert s0_records[0]["status"] == "FLAGGED"
    assert s0_records[0]["rules"] == ["R1", "R2"]
    assert s0_records[0]["retroactive"] is True
    assert s0_records[0]["flag_block_height"] == 2
