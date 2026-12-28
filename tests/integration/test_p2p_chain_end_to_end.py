import asyncio
import hashlib
import json
from contextlib import AsyncExitStack
from copy import deepcopy
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from rioabierto.chain.consensus import ConsensusEngine
from rioabierto.chain.crypto import sign_reading
from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.chain.ledger import Ledger
from rioabierto.p2p.membership import Membership
from rioabierto.simulation.generator import generate_episode

SCENARIO_BASE = Path(__file__).resolve().parents[2] / "config" / "scenarios" / "base.json"
HOST = "127.0.0.1"
TIMING = {"gossip_interval": 0.03, "heartbeat_interval": 0.03, "chain_sync_timeout": 3.0}


def _independent_verify_proof(proof_bundle: dict, trusted_genesis_header: dict) -> bool:
    """Verificador autocontenido (sin usar código de los nodos) según la Sección 6."""
    def canonical(obj: dict) -> bytes:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")

    def verify_ed25519(data: bytes, sig_hex: str, pub_hex: str) -> bool:
        try:
            pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
            pub.verify(bytes.fromhex(sig_hex), data)
            return True
        except (InvalidSignature, ValueError):
            return False

    reading = proof_bundle["reading"]
    stations = {s["station_id"]: s["public_key"] for s in trusted_genesis_header["stations"]}
    station_pub = stations.get(reading["station_id"])
    if station_pub is None:
        return False

    # (a) Firma de la estación sobre la lectura sin el campo signature
    unsigned = {k: v for k, v in reading.items() if k != "signature"}
    if not verify_ed25519(canonical(unsigned), reading["signature"], station_pub):
        return False

    # (b) Prueba de inclusión de Merkle desde la hoja hasta la raíz
    current = hashlib.sha256(b"\x00" + canonical(reading)).digest()
    for step in proof_bundle["merkle_proof"]:
        sibling = bytes.fromhex(step["hash"])
        if step["position"] == "left":
            current = hashlib.sha256(b"\x01" + sibling + current).digest()
        elif step["position"] == "right":
            current = hashlib.sha256(b"\x01" + current + sibling).digest()
        else:
            return False
    header = proof_bundle["header"]
    if current.hex() != header["merkle_root"]:
        return False

    # (c) Hash de la cabecera
    block_hash = proof_bundle["block_hash"]
    if hashlib.sha256(canonical(header)).hexdigest() != block_hash:
        return False

    # (d) Quórum de validadores registrados en el bloque génesis
    validators = {v["validator_id"]: v["public_key"] for v in trusted_genesis_header["validators"]}
    quorum = (2 * len(validators)) // 3 + 1
    valid_signers = set()
    for entry in proof_bundle["signatures"]:
        vid = entry["validator_id"]
        if vid in valid_signers or vid not in validators:
            continue
        if verify_ed25519(block_hash.encode("utf-8"), entry["signature"], validators[vid]):
            valid_signers.add(vid)
    return len(valid_signers) >= quorum


def test_six_nodes_p2p_consensus_late_sync_and_independent_verification():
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

            # Esperar convergencia de vista parcial entre los 6 procesos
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
            assert _independent_verify_proof(proof_bundle, genesis.header) is True

            # Alterar 1 bit (un dígito) de la lectura debe rechazar la prueba
            tampered_bundle = deepcopy(proof_bundle)
            tampered_bundle["reading"]["ph"] += 1e-9
            assert _independent_verify_proof(tampered_bundle, genesis.header) is False

    asyncio.run(run())
