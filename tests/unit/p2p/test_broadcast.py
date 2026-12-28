import asyncio
from contextlib import AsyncExitStack
from dataclasses import asdict
from uuid import uuid4

import pytest

from rioabierto.p2p.broadcast import BROADCAST_TYPE, Broadcast
from rioabierto.p2p.membership import Membership
from rioabierto.p2p.transport import Message, send_message


HOST = "127.0.0.1"


async def _wait_for(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


async def _nodes(stack, *names, fanout=3, preferred_peer=None):
    nodes = {}
    delivered = {name: [] for name in names}

    async def record(event, node_id):
        delivered[node_id].append(event)

    for name in names:
        nodes[name] = await stack.enter_async_context(Membership(
            name, HOST, 0, gossip_interval=60, heartbeat_interval=60,
            broadcast_fanout=fanout, preferred_peer=preferred_peer,
            on_broadcast=lambda event, node_id=name: record(event, node_id),
        ))
    return nodes, delivered


async def _set_neighbors(nodes, graph):
    for name, neighbors in graph.items():
        for neighbor in neighbors:
            peer = nodes[neighbor].local_peer
            message = Message("GOSSIP", peer.node_id, {"peer": asdict(peer), "peers": []})
            await send_message(HOST, nodes[name].local_peer.port, message)
        await _wait_for(lambda: {peer.node_id for peer in nodes[name].peers} == set(neighbors))


def _trace_receipts(monkeypatch):
    receipts = []
    receive = Membership._receive

    async def trace(node, message):
        await receive(node, message)
        if message.type == BROADCAST_TYPE:
            receipts.append((node._node_id, message.sender, message.payload["message_id"]))

    monkeypatch.setattr(Membership, "_receive", trace)
    return receipts


def _trace_sends(monkeypatch):
    transmissions = []
    send = Membership._send

    async def trace(node, host, port, message):
        if message.type == BROADCAST_TYPE:
            transmissions.append((message.sender, port, message.payload["message_id"]))
        await send(node, host, port, message)

    monkeypatch.setattr(Membership, "_send", trace)
    return transmissions


def test_diamond_processes_and_forwards_a_duplicate_only_once(monkeypatch):
    receipts = _trace_receipts(monkeypatch)
    transmissions = _trace_sends(monkeypatch)

    async def run():
        async with AsyncExitStack() as stack:
            nodes, delivered = await _nodes(stack, "A", "B", "C", "D", "E")
            await _set_neighbors(nodes, {"A": "BC", "B": "AD", "C": "AD", "D": "E"})
            reading = {"station_id": "A", "seq": 96, "signature": "firma-de-prueba"}
            message_id = await nodes["A"].broadcast("READING", reading, ttl=3)

            await _wait_for(lambda: sum(node == "D" for node, _, _ in receipts) == 2)
            await _wait_for(lambda: len(delivered["E"]) == 1)
            assert {sender for node, sender, uid in receipts if node == "D" and uid == message_id} == {"B", "C"}
            assert [item for item in transmissions if item[0] == "D"] == [
                ("D", nodes["E"].local_peer.port, message_id),
            ]
            assert [len(events) for events in delivered.values()] == [1, 1, 1, 1, 1]
            for name, ttl in {"A": 3, "B": 2, "C": 2, "D": 1, "E": 0}.items():
                assert delivered[name][0] == Broadcast(message_id, "A", "READING", reading, ttl)

    asyncio.run(run())


def test_ttl_exhaustion_stops_forwarding_and_publications_get_unique_ids(monkeypatch):
    receipts = _trace_receipts(monkeypatch)
    transmissions = _trace_sends(monkeypatch)

    async def run():
        async with AsyncExitStack() as stack:
            nodes, delivered = await _nodes(stack, "A", "B", "C")
            await _set_neighbors(nodes, {"A": "B", "B": "AC"})
            local = await nodes["A"].broadcast("VOTE", {"height": 8}, ttl=0)
            one_hop = await nodes["A"].broadcast("VOTE", {"height": 8}, ttl=1)
            await _wait_for(lambda: ("B", "A", one_hop) in receipts)

            assert local != one_hop
            assert [event.message_id for event in delivered["A"]] == [local, one_hop]
            assert [(event.message_id, event.ttl) for event in delivered["B"]] == [(one_hop, 0)]
            assert delivered["C"] == []
            assert transmissions == [("A", nodes["B"].local_peer.port, one_hop)]

    asyncio.run(run())


def test_fanout_bounds_relays_and_skips_origin_and_previous_hop(monkeypatch):
    transmissions = _trace_sends(monkeypatch)

    async def run():
        async with AsyncExitStack() as stack:
            nodes, delivered = await _nodes(stack, "A", "B", "C", "D", "E", "F", fanout=2)
            await _set_neighbors(nodes, {"A": "B", "B": "C", "C": "ABDEF"})
            message_id = await nodes["A"].broadcast("PROPOSE", {"height": 1}, ttl=3)
            await _wait_for(lambda: sum(len(delivered[name]) for name in "DEF") == 2)

            targets = [port for sender, port, uid in transmissions if sender == "C" and uid == message_id]
            assert len(set(targets)) == len(targets) == 2
            assert set(targets) <= {nodes[name].local_peer.port for name in "DEF"}

            # El mismo límite se aplica cuando el nodo con más vecinos inicia el envío.
            local_id = await nodes["C"].broadcast("COMMIT", {"height": 1}, ttl=1)
            assert len([port for sender, port, uid in transmissions if sender == "C" and uid == local_id]) == 2
            await _wait_for(lambda: sum(
                event.message_id == local_id for events in delivered.values() for event in events
            ) == 3)

    asyncio.run(run())


def test_preferred_peer_uses_an_existing_fanout_slot(monkeypatch):
    transmissions = _trace_sends(monkeypatch)

    async def run():
        async with AsyncExitStack() as stack:
            nodes, delivered = await _nodes(stack, "A", "B", "C", "D", fanout=2,
                                            preferred_peer=lambda event: "D")
            await _set_neighbors(nodes, {"A": "BCD"})

            # La selección inicial deja fuera a D a propósito
            def choose(peers, count):
                return sorted(peers, key=lambda peer: peer.node_id)[:count]

            monkeypatch.setattr("rioabierto.p2p.membership.sample", choose)
            await nodes["A"].broadcast("READING", {"timestamp": 0}, ttl=1)
            await _wait_for(lambda: len(delivered["D"]) == 1)
            assert len(transmissions) == 2
            assert len(delivered["B"]) + len(delivered["C"]) <= 1

    asyncio.run(run())


@pytest.mark.parametrize("ttl", [-1, True, 0.5])
def test_invalid_ttl_is_rejected(ttl):
    with pytest.raises(ValueError, match="ttl"):
        Broadcast(uuid4().hex, "A", "READING", {}, ttl)
