import asyncio
from contextlib import AsyncExitStack
from dataclasses import asdict
from socket import socket

from rioabierto.p2p.membership import Membership, Peer
from rioabierto.p2p.transport import Message, send_message, start_listener


HOST = "127.0.0.1"


def _ids(node):
    return {peer.node_id for peer in node.peers}


async def _wait_for(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def test_join_and_periodic_gossip_discover_other_peers():
    async def run():
        async with Membership("S0", HOST, 0, gossip_interval=0.02) as seed:
            seeds = [(HOST, seed.local_peer.port)]
            async with Membership("S1", HOST, 0, seeds=seeds, gossip_interval=0.02) as first:
                await _wait_for(lambda: _ids(first) == {"S0"} and _ids(seed) == {"S1"})
                async with Membership("S2", HOST, 0, seeds=seeds, gossip_interval=0.02) as second:
                    await _wait_for(lambda: _ids(first) == {"S0", "S2"})
                    await _wait_for(lambda: _ids(second) == {"S0", "S1"})
                    assert _ids(seed) == {"S1", "S2"}

    asyncio.run(run())


def test_bootstrap_retries_until_seed_is_available():
    async def run():
        with socket() as reserved:
            reserved.bind((HOST, 0))
            port = reserved.getsockname()[1]
            async with Membership("S1", HOST, 0, seeds=[(HOST, port)], gossip_interval=0.02) as node:
                await asyncio.sleep(0.06)
                assert node.peers == ()
                reserved.close()
                async with Membership("S0", HOST, port, gossip_interval=0.02) as seed:
                    await _wait_for(lambda: _ids(node) == {"S0"} and _ids(seed) == {"S1"})

    asyncio.run(run())


def test_partial_view_excludes_self_and_respects_capacity():
    async def run():
        async with AsyncExitStack() as stack:
            node = await stack.enter_async_context(Membership("S0", HOST, 0, view_size=2))
            neighbors = []
            for node_id in ("S1", "S2", "S3"):
                neighbors.append(await stack.enter_async_context(Membership(node_id, HOST, 0)))
            sender, second, third = (neighbor.local_peer for neighbor in neighbors)
            advertised = [node.local_peer, second, third]
            await send_message(HOST, node.local_peer.port, Message("GOSSIP", sender.node_id, {
                "peer": asdict(sender),
                "peers": [asdict(peer) for peer in advertised],
            }))
            await _wait_for(lambda: len(node.peers) == 2)
            assert sender in node.peers
            assert len(_ids(node) & {"S2", "S3"}) == 1
            assert "S0" not in _ids(node)

    asyncio.run(run())


def test_peer_that_accepts_tcp_without_a_matching_pong_times_out():
    async def run():
        probes = asyncio.Queue()

        async def respond_with_wrong_id(message):
            if message.type == "PING":
                probes.put_nowait(message)
                await send_message(HOST, observer.local_peer.port, Message("PONG", "S1", {
                    "probe_id": "otra-sonda",
                }))
                await send_message(HOST, observer.local_peer.port, Message("PONG", "S2", {
                    "probe_id": message.payload["probe_id"],
                }))

        async with Membership("S0", HOST, 0, heartbeat_interval=0.03, peer_timeout=0.25) as observer:
            async with await start_listener(HOST, 0, respond_with_wrong_id) as server:
                peer = Peer("S1", HOST, server.sockets[0].getsockname()[1])
                await send_message(HOST, observer.local_peer.port, Message("GOSSIP", peer.node_id, {
                    "peer": asdict(peer), "peers": [],
                }))
                await _wait_for(lambda: _ids(observer) == {"S1"})
                await asyncio.wait_for(probes.get(), timeout=2)
                await _wait_for(lambda: observer.peers == ())

    asyncio.run(run())


def test_departure_removes_only_dead_peer_and_restart_can_rejoin():
    async def run():
        timing = {"heartbeat_interval": 0.03, "peer_timeout": 0.25, "gossip_interval": 0.03}
        async with Membership("S0", HOST, 0, **timing) as observer:
            seeds = [(HOST, observer.local_peer.port)]
            async with Membership("S1", HOST, 0, seeds=seeds, **timing) as healthy:
                async with Membership("S2", HOST, 0, seeds=seeds, **timing) as departing:
                    await _wait_for(lambda: _ids(observer) == {"S1", "S2"})
                    old_address = departing.local_peer

                await _wait_for(lambda: _ids(observer) == {"S1"})
                await send_message(HOST, observer.local_peer.port, Message("GOSSIP", "S1", {
                    "peer": asdict(healthy.local_peer), "peers": [asdict(old_address)],
                }))
                await asyncio.sleep(timing["peer_timeout"] * 1.5)
                assert _ids(observer) == {"S1"}

                async with Membership("S2", HOST, old_address.port, seeds=seeds, **timing) as restarted:
                    await _wait_for(lambda: _ids(observer) == {"S1", "S2"})
                    await _wait_for(lambda: _ids(restarted) == {"S0", "S1"})

    asyncio.run(run())


def test_invalid_join_is_ignored_and_other_messages_are_dispatched():
    async def run():
        messages = asyncio.Queue()
        async with Membership("S0", HOST, 0, on_message=messages.put) as node:
            port = node.local_peer.port
            await send_message(HOST, port, Message("JOIN", "S1", {"peer": asdict(Peer("S2", HOST, 41002))}))
            reading = Message("READING", "S1", {"seq": 96})
            await send_message(HOST, port, reading)
            assert await asyncio.wait_for(messages.get(), timeout=2) == reading
            assert node.peers == ()

    asyncio.run(run())
