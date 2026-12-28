"""Experimentos locales con nodos TCP en puertos efímeros de loopback."""
import asyncio
import json
import subprocess
import sys
from collections import Counter
from contextlib import AsyncExitStack
from copy import deepcopy
from pathlib import Path

from rioabierto.chain.consensus import ConsensusEngine
from rioabierto.chain.crypto import derive_keypair, sign_reading, verify_reading_signature
from rioabierto.chain.ledger import Ledger
from rioabierto.p2p.chain_sync import ChainCandidate, ChainSnapshot
from rioabierto.p2p.membership import Membership

from .detection import OUT, export


async def wait_until(condition):
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(.02)


async def connect(stack, ids, backends, engines=None):
    members = {}
    seeds = []
    for nid in ids:
        node = Membership(nid, "127.0.0.1", 0, seeds=list(seeds),
                          chain_backend=backends[nid], gossip_interval=.05,
                          heartbeat_interval=.05, broadcast_fanout=5,
                          on_broadcast=engines[nid].handle_broadcast if engines else None)
        members[nid] = await stack.enter_async_context(node)
        seeds.append(("127.0.0.1", node.local_peer.port))
    await wait_until(lambda: all(len(n.peers) == len(ids)-1 for n in members.values()))
    return members


async def partition(keys, genesis, sample):
    ids = [v["validator_id"] for v in genesis.header["validators"]]
    ledgers = {nid: Ledger(genesis) for nid in ids}
    members = {}
    votes = Counter()
    rows = []

    def sender(nid):
        async def send(kind, payload):
            if kind == "VOTE" and payload["approve"]:
                votes[nid] += 1
            return await members[nid].broadcast(kind, payload)
        return send

    engines = {nid: ConsensusEngine(nid, ledgers[nid], private_key_hex=keys[nid][0],
                                    send_broadcast=sender(nid)) for nid in ids}
    for phase, groups in [("inicio", [ids]), ("aislada", [ids[:3], ids[3:]]),
                          ("recuperada", [ids])]:
        votes.clear()
        async with AsyncExitStack() as stack:
            for group in groups:
                members.update(await connect(stack, group, ledgers, engines))
            if phase == "recuperada":
                for engine in engines.values():
                    await engine.advance_round()
            if phase != "inicio":
                proposer = engines["S2"].get_status()["current_proposer"]
                await engines[proposer].propose_current_round(0, 3600)
                if phase == "aislada":
                    await wait_until(lambda: sum(votes.values()) == 3)
                else:
                    await wait_until(lambda: all(l.height == 1 for l in ledgers.values()))
                    await members["S2"].synchronize_chain()
            else:
                await members["S2"].broadcast("READING", sample)
                await wait_until(lambda: all(l.pending_count == 1 for l in ledgers.values()))
            for i, group in enumerate(groups):
                for nid in group:
                    ledger = ledgers[nid]
                    rows.append(dict(phase=phase, group=i, node=nid, votes=votes[nid],
                                     round_proposed=int(phase == "recuperada"),
                                     height=ledger.height, tip=ledger.tip_hash))
                    assert ledger.height == int(phase == "recuperada")
            assert len({l.tip_hash for l in ledgers.values()}) == 1
    export("A3", rows)


class Source:
    """Fuente de solo lectura para servir copias controladas a través de ChainSync."""
    def __init__(self, blocks):
        self.snapshot = ChainSnapshot(blocks[-1].block["block_hash"], blocks)

    def committed_snapshot(self):
        return self.snapshot


def verify_copies(genesis, proof):
    # El génesis se guarda desde la configuración original de la red
    folder = OUT / "A2"
    folder.mkdir(parents=True, exist_ok=True)
    trusted = folder / "genesis.json"
    trusted.write_text(json.dumps(genesis.header, indent=2) + "\n", encoding="utf-8")
    script = Path(__file__).resolve().parents[2] / "verifier" / "verify.py"

    changed = deepcopy(proof)
    changed["reading"]["mn"] += 1
    cases = [("control", proof, 0), ("alterada", changed, 1)]
    log = []
    i = 0
    while i < len(cases):
        name, bundle, expected = cases[i]
        path = folder / f"{name}.json"
        path.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        command = [sys.executable, "-I", script, path, "--genesis", trusted]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        message = (result.stdout or result.stderr).strip()
        if result.returncode != expected or (expected == 1 and "Firma de la estación inválida" not in message):
            raise RuntimeError(f"Resultado inesperado en A2 ({name}): {message}")

        log.append(dict(copy=name, verified=result.returncode == 0, verifier=message))
        i += 1
    return log


async def copies(genesis, chain):
    blocks = chain.blocks[:3]
    valid = Source(blocks)
    corrupt = Source(deepcopy(blocks))
    corrupt.snapshot.blocks[1].block["readings"][0]["mn"] += 1
    rid = blocks[1].block["readings"][0]
    proof = chain.get_reading_proof(f"{rid['station_id']}:{rid['seq']}")
    log = verify_copies(genesis, proof)
    rows = []
    for case, other in [("alterada", corrupt), ("parcial", Source(blocks[:2]))]:
        for reverse in (False, True):
            target = Ledger(genesis)
            sources = {"completa": valid, case: other}
            order = list(sources)[::(-1 if reverse else 1)]
            async with AsyncExitStack() as stack:
                nodes = await connect(stack, order + ["nuevo"], dict(sources, nuevo=target))
                await nodes["nuevo"].synchronize_chain()
            assert target.tip_hash == valid.snapshot.tip
            assert bool(target.rejected_candidates) == (case == "alterada")
            # Aislar también el orden en el selector, sin depender de la latencia TCP.
            replay = Ledger(genesis)
            await replay.verify_and_apply(tuple(ChainCandidate(n, sources[n].snapshot) for n in order))
            assert replay.tip_hash == target.tip_hash
            reason = dict(target.rejected_candidates).get(case, "válida de menor altura")
            rows.append(dict(source=case, first=order[0], reason=reason,
                             height=target.height, tip=target.tip_hash))
    i = 0
    while i < len(log):
        log[i].update(initial_height=blocks[-1].header["height"], original=valid.snapshot.tip,
                      final_height=rows[0]["height"], final_tip=rows[0]["tip"])
        i += 1
    log[0]["sync"] = "adoptada"
    log[1]["sync"] = rows[0]["reason"]
    export("A2", log)
    export("A5", rows)


def identities(seed, keys, genesis):
    ledger = Ledger(genesis)
    rows = []
    for nid in ["S1", "C101", "C102", "C103"]:
        private, public = keys[nid] if nid in keys else derive_keypair(seed, nid)
        reading = sign_reading(dict(station_id=nid, seq=0, timestamp=0,
                                    ph=7.8, mn=.02, cu=.005), private)
        signature = verify_reading_signature(reading, public)
        accepted = ledger.add_reading(reading)
        assert signature and accepted == (nid == "S1")
        rows.append(dict(station=nid, signed=signature, registered=ledger.is_station(nid),
                         admitted=accepted))
    candidate = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
    assert [r["station_id"] for r in candidate.block["readings"]] == ["S1"]
    export("A4", rows)
