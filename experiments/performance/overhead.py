import asyncio
from contextlib import AsyncExitStack
from dataclasses import asdict

from rioabierto.p2p.membership import Membership
from rioabierto.p2p.metrics import NetworkMetrics
from rioabierto.p2p.transport import Message, send_message


HOST = "127.0.0.1"
TTL = 6
FANOUT = 2


class ControlledNetwork(Membership):
    # El contador solo sirve para esperar a que acaben los reenvíos de una lectura
    async def _send(self, host, port, message):
        if message.type == "BROADCAST":
            self.pending["frames"] += 1
        await super()._send(host, port, message)

    async def _receive(self, message):
        await super()._receive(message)
        if message.type == "BROADCAST":
            self.pending["frames"] -= 1


async def link(nodes):
    # Dos enlaces por nodo y la misma topología dirigida para las dos mediciones
    i = 0
    while i < len(nodes):
        j = 1
        while j <= FANOUT:
            neighbor = (2 * i + j) % len(nodes)
            if neighbor != i:
                peer = nodes[neighbor].local_peer
                gossip = Message("GOSSIP", peer.node_id, {"peer": asdict(peer), "peers": []})
                await send_message(HOST, nodes[i].local_peer.port, gossip)
            j += 1
        i += 1

    async with asyncio.timeout(5):
        i = 0
        while i < len(nodes):
            expected = {(2 * i + 1) % len(nodes), (2 * i + 2) % len(nodes)}
            expected.discard(i)
            while len(nodes[i].peers) != len(expected):
                await asyncio.sleep(0.01)
            i += 1


async def measure(ids, readings, dedup):
    nodes = []
    stats = []
    pending = {"frames": 0}
    async with AsyncExitStack() as stack:
        i = 0
        while i < len(ids):
            metrics = NetworkMetrics(ids[i])
            node = ControlledNetwork(ids[i], HOST, 0, metrics=metrics, broadcast_fanout=FANOUT,
                                     gossip_interval=3600, heartbeat_interval=3600,
                                     experimental_forward_duplicates=not dedup)
            node.pending = pending
            await stack.enter_async_context(node)
            nodes.append(node)
            stats.append(metrics)
            i += 1
        await link(nodes)

        i = 0
        while i < len(readings):
            async with asyncio.timeout(10):
                await nodes[0].broadcast("READING", readings[i], ttl=TTL)
                while pending["frames"]:
                    await asyncio.sleep(0.001)
            i += 1

    sent = 0
    received = 0
    size = 0
    i = 0
    while i < len(stats):
        frames = stats[i].frames
        j = 0
        while j < len(frames):
            frame = frames[j]
            if frame.direction == "sent" and frame.application_type == "READING":
                sent += 1
                size += frame.size_bytes
            j += 1
        if i != 0:
            received += len(stats[i].propagation)
        i += 1
    return {
        "stations": len(ids) - 2, "dedup": dedup, "ttl": TTL, "fanout": FANOUT,
        "readings": len(readings), "received": received, "expected": len(readings) * (len(ids) - 1),
        "sent": sent, "messages_per_reading": sent / len(readings), "bytes_per_reading": size / len(readings),
    }
