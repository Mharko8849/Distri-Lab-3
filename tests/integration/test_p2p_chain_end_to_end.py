import asyncio
import json
import shutil
import subprocess
import sys
from contextlib import AsyncExitStack
from copy import deepcopy
from pathlib import Path

from rioabierto.chain.consensus import ConsensusEngine
from rioabierto.chain.crypto import sign_reading
from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.chain.ledger import Ledger
from rioabierto.p2p.membership import Membership
from rioabierto.simulation.generator import generate_episode

SCENARIO_BASE = Path(__file__).resolve().parents[2] / "config" / "scenarios" / "base.json"
HOST = "127.0.0.1"
TIMING = {"gossip_interval": 0.03, "heartbeat_interval": 0.03, "chain_sync_timeout": 3.0}


def test_six_nodes_p2p_consensus_late_sync_and_independent_verification(tmp_path):
    async def run():
        scenario = json.loads(SCENARIO_BASE.read_text(encoding="utf-8"))
        keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
        episode = generate_episode(scenario, seed=42)

        node_ids = ["S0", "S2", "S5", "S8", "N1", "N2"]
        ledgers: dict[str, Ledger] = {}
        engines: dict[str, ConsensusEngine] = {}
        members: dict[str, Membership] = {}

        async with AsyncExitStack() as stack:
            seeds: list[tuple[str, int]] = []
            for nid in node_ids:
                ledger = Ledger(genesis)
                ledgers[nid] = ledger

                async def make_broadcast_cb(current_id: str):
                    async def _bc(msg_type: str, payload: dict) -> str:
                        return await members[current_id].broadcast(msg_type, payload, ttl=8)

                    return _bc

                async def make_sync_cb(current_id: str):
                    async def _sync() -> None:
                        await members[current_id].synchronize_chain()

                    return _sync

                bc_cb = await make_broadcast_cb(nid)
                sync_cb = await make_sync_cb(nid)
                engine = ConsensusEngine(
                    nid,
                    ledger,
                    private_key_hex=keypairs[nid][0],
                    send_broadcast=bc_cb,
                    request_sync=sync_cb,
                    round_timeout=0.5,
                    time_scale=3000.0,
                )
                engines[nid] = engine
                member = await stack.enter_async_context(
                    Membership(
                        nid,
                        HOST,
                        0,
                        seeds=seeds,
                        on_broadcast=engine.handle_broadcast,
                        chain_backend=ledger,
                        **TIMING,
                    )
                )
                members[nid] = member
                if not seeds:
                    seeds = [(HOST, member.local_peer.port)]

            # Esperar a que los seis nodos se conozcan
            async with asyncio.timeout(5):
                while any(len(m.peers) < 4 for m in members.values()):
                    await asyncio.sleep(0.02)

            # S0 emite sus primeras 3 lecturas firmadas por difusión P2P
            for raw_reading in episode.readings["S0"][:3]:
                signed = sign_reading(raw_reading, keypairs["S0"][0])
                await members["S0"].broadcast("READING", signed, ttl=8)

            # Esperar a que el propositor S5 reciba las 3 lecturas
            async with asyncio.timeout(5):
                while ledgers["S5"].pending_count < 3:
                    await asyncio.sleep(0.02)

            # S5 (propositor de h=1, r=0) propone el bloque 1; los validadores votan y confirman por TCP
            assert await engines["S5"].propose_current_round(0, 3600) is True

            async with asyncio.timeout(5):
                while any(ledgers[nid].height < 1 for nid in node_ids):
                    await asyncio.sleep(0.02)

            expected_tip = ledgers["S5"].tip_hash
            assert all(ledgers[nid].tip_hash == expected_tip for nid in node_ids)

            # Un 7.º nodo se incorpora tarde y sincroniza desde la red P2P
            late_ledger = Ledger(genesis)
            late_member = await stack.enter_async_context(
                Membership("OBS", HOST, 0, seeds=seeds, chain_backend=late_ledger, **TIMING)
            )
            async with asyncio.timeout(5):
                while len(late_member.peers) < 2:
                    await asyncio.sleep(0.02)
            await late_member.synchronize_chain()

            assert late_ledger.height == 1
            assert late_ledger.tip_hash == expected_tip

            proof_bundle = late_ledger.get_reading_proof("S0:0")
            assert proof_bundle is not None
            return genesis.header, proof_bundle

    genesis, proof = asyncio.run(run())

    # Solo copiamos el verificador y los datos públicos, sin el código de los nodos
    script = Path(__file__).resolve().parents[2] / "verifier" / "verify.py"
    shutil.copyfile(script, tmp_path / "verify.py")
    (tmp_path / "genesis.json").write_text(json.dumps(genesis), encoding="utf-8")
    command = [sys.executable, "-I", "verify.py", "proof.json", "--genesis", "genesis.json"]

    def check(bundle):
        (tmp_path / "proof.json").write_text(json.dumps(bundle), encoding="utf-8")
        return subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=10)

    result = check(proof)
    assert result.returncode == 0, result.stderr
    assert "S0:0" in result.stdout

    changed = deepcopy(proof)
    changed["reading"]["ph"] += 1e-9
    result = check(changed)
    assert result.returncode == 1
    assert "Firma de la estación inválida" in result.stderr
