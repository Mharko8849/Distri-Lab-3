import asyncio
import json
import os
import random
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from time import monotonic_ns, time

from rioabierto.main import report
from rioabierto.node.runtime import Node
from rioabierto.p2p.membership import Membership
from rioabierto.p2p.metrics import NetworkMetrics


# El segundo bloque se propone a los 6 segundos, con la red ya dividida
CUT = 5.0
RESTORE = 7.5
GROUP_A = {"N1", "S2", "S5", "S0", "S1", "S3"}


class Measurements(NetworkMetrics):

    def __init__(self, node_id):
        super().__init__(node_id)
        self.readings = {}
        self.messages = Counter()
        self.events = []

    def record_frame(self, direction, message, size_bytes):
        # El transporte avisa al enviar y al recibir, contamos cada envío una sola vez
        if direction == "sent" and message.type == "BROADCAST":
            payload = message.payload
            if payload["type"] == "READING":
                self.messages[payload["message_id"]] += 1

    def record_propagation(self, direction, event):
        now = monotonic_ns()
        payload = event.payload
        if event.type == "READING":
            self.readings[event.message_id] = [event.origin, payload["seq"], now]
        elif direction == "emitted" and event.type in ("PROPOSE", "COMMIT", "VOTE"):
            header = payload.get("header", payload)
            self.events.append({
                "type": event.type, "height": header["height"], "round": header["round"],
                "hash": payload["block_hash"], "ns": now, "approve": payload.get("approve"),
            })


class MeasuredNetwork(Membership):

    def __init__(self, node_id, *args, **kwargs):
        self.stats = Measurements(node_id)
        super().__init__(node_id, *args, metrics=self.stats, **kwargs)
        self.other_ports = set()
        self.blocked = 0
        self.start_at = 0

    async def _send(self, host, port, message):
        # El corte cubre también los contactos iniciales, gossip y sincronización
        if port in self.other_ports and CUT <= time() - self.start_at < RESTORE:
            self.blocked += 1
            return
        await super()._send(host, port, message)


def snapshot(node, phase):
    votes = 0
    events = node.member.stats.events
    i = 0
    while i < len(events):
        event = events[i]
        if event["type"] == "VOTE" and event["height"] == 2 and event["approve"]:
            votes += 1
        i += 1
    return {
        "phase": phase, "node": node.node_id, "pid": os.getpid(),
        "group": "A" if node.node_id in GROUP_A else "B",
        "validator": node.ledger.is_validator(node.node_id),
        "elapsed_s": round(time() - node.member.start_at, 5),
        "height": node.ledger.height, "round": node.engine.current_round,
        "block_round": node.ledger.blocks[-1].header.get("round"),
        "votes_h2": votes,
        "tip": node.ledger.tip_hash, "blocked": node.member.blocked,
    }


async def observe_cut(node, snapshots):
    start = node.member.start_at
    await asyncio.sleep(max(0, start + CUT - 0.3 - time()))
    snapshots.append(snapshot(node, "before"))
    await asyncio.sleep(max(0, start + RESTORE - 0.3 - time()))
    snapshots.append(snapshot(node, "isolated"))


async def run(root, identity, seed, contacts):
    random.seed(f"{seed}:{identity}")
    seeds = []
    i = 0
    while i < len(contacts):
        seeds.append(("127.0.0.1", int(contacts[i])))
        i += 1

    directory = root / "nodes" / identity
    node = Node(directory, root / "genesis.json", host="127.0.0.1", port=0,
                seeds=seeds, membership_class=MeasuredNetwork)
    api = nullcontext()
    if identity in ("N1", "N2"):
        from rioabierto.api.server import ApiServer
        api = ApiServer(node, "127.0.0.1", 0)

    network = node.member
    async with network, api:
        report(node, "listening", port=network.local_peer.port)
        await node.connect()
        report(node, "ready")
        config = json.loads(await asyncio.to_thread(sys.stdin.readline))
        network.start_at = config["start"]
        network.other_ports = set(config["blocked_ports"])
        snapshots = []
        async with asyncio.TaskGroup() as tasks:
            if network.other_ports:
                tasks.create_task(observe_cut(node, snapshots))
            tasks.create_task(node.play(network.start_at))

        snapshots.append(snapshot(node, "finished"))
        report(node, "finished", tip=node.ledger.tip_hash)
        # Seguimos atendiendo a los demás hasta que todos terminen
        await asyncio.to_thread(sys.stdin.readline)

    stats = network.stats
    data = {"snapshots": snapshots, "generated": len(node.readings),
            "readings": stats.readings, "messages": stats.messages,
            "events": stats.events}
    (directory / "metrics.json").write_text(json.dumps(data), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4:]))
