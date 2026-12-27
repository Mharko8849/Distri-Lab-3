import asyncio
from contextlib import AsyncExitStack
from dataclasses import asdict

import pytest

from rioabierto.p2p.chain_sync import ChainBlock, ChainSnapshot, ChainUnavailable
from rioabierto.p2p.membership import Membership, Peer
from rioabierto.p2p.metrics import NetworkMetrics
from rioabierto.p2p.transport import Message, send_message, start_listener


HOST = "127.0.0.1"
TIMING = {"gossip_interval": 0.03, "heartbeat_interval": 0.03, "chain_sync_timeout": 1.0}


def _snapshot(tip, length):
    return ChainSnapshot(tip, tuple(
        ChainBlock({"height": height}, {"readings": [height]}) for height in range(length)
    ))


class Backend:
    def __init__(self, current, accepted=None):
        self.current = current
        self.accepted = accepted
        self.calls = []

    def committed_snapshot(self):
        return self.current

    async def verify_and_apply(self, candidates):
        self.calls.append(candidates)
        for candidate in candidates:
            if candidate.snapshot == self.accepted:
                self.current = candidate.snapshot


async def _wait_for_peers(node, expected):
    async with asyncio.timeout(5):
        while {peer.node_id for peer in node.peers} != expected:
            await asyncio.sleep(0.01)


async def _start_sources(stack, node, **sources):
    seeds = [(HOST, node.local_peer.port)]
    for node_id, backend in sources.items():
        await stack.enter_async_context(Membership(node_id, HOST, 0, seeds=seeds, chain_backend=backend, **TIMING))
    await _wait_for_peers(node, set(sources))


def test_complete_copies_from_distinct_sources_go_to_backend():
    async def run():
        good = _snapshot("good", 4)
        rejected = _snapshot("rejected", 5)
        local = Backend(_snapshot("genesis", 1), accepted=good)
        metrics = NetworkMetrics("S0")
        async with AsyncExitStack() as stack:
            node = await stack.enter_async_context(Membership(
                "S0", HOST, 0, chain_backend=local, metrics=metrics, **TIMING,
            ))
            await _start_sources(stack, node, S1=Backend(good), S2=Backend(rejected))
            await node.synchronize_chain()
        assert len(local.calls) == 1
        assert {candidate.peer_id: candidate.snapshot for candidate in local.calls[0]} == {
            "S1": good, "S2": rejected,
        }
        assert local.current == good
        pages = [frame for frame in metrics.frames if frame.message_type == "CHAIN_PAGE"]
        requests = [frame for frame in metrics.frames if frame.message_type == "CHAIN_GET"]
        assert len(pages) == len(requests) == 9
        assert {frame.request_id: frame.block_height for frame in pages} == {
            frame.request_id: frame.block_height for frame in requests
        }
        assert all(frame.direction == "received" and frame.size_bytes > 0 for frame in pages)

    asyncio.run(run())


def test_silent_peer_times_out_without_blocking_two_other_copies():
    async def run():
        chain = _snapshot("committed", 2)
        local = Backend(_snapshot("genesis", 1), accepted=chain)
        requested = asyncio.Event()

        async def ignore_requests(message):
            if message.type == "CHAIN_GET":
                requested.set()

        async with AsyncExitStack() as stack:
            node = await stack.enter_async_context(Membership("S0", HOST, 0, chain_backend=local, **TIMING))
            await _start_sources(stack, node, S1=Backend(chain), S2=Backend(chain))
            listener = await stack.enter_async_context(await start_listener(HOST, 0, ignore_requests))
            peer = Peer("S3", HOST, listener.sockets[0].getsockname()[1])
            await send_message(HOST, node.local_peer.port, Message("GOSSIP", peer.node_id, {
                "peer": asdict(peer), "peers": [],
            }))
            await _wait_for_peers(node, {"S1", "S2", "S3"})
            await node.synchronize_chain()
        assert requested.is_set()
        assert len(local.calls) == 1
        assert {candidate.peer_id for candidate in local.calls[0]} == {"S1", "S2"}
        assert local.current == chain

    asyncio.run(run())


def test_changing_tip_cannot_complete_second_copy():
    class ChangingBackend(Backend):
        def committed_snapshot(self):
            previous = self.current
            self.current = _snapshot("new-tip", 3)
            return previous

    async def run():
        genesis = _snapshot("genesis", 1)
        local = Backend(genesis)
        async with AsyncExitStack() as stack:
            node = await stack.enter_async_context(Membership("S0", HOST, 0, chain_backend=local, **TIMING))
            await _start_sources(stack, node, S1=Backend(_snapshot("stable", 3)),
                                 S2=ChangingBackend(_snapshot("old-tip", 2)))
            with pytest.raises(ChainUnavailable, match="cadenas completas"):
                await node.synchronize_chain()
        assert local.calls == []
        assert local.current == genesis

    asyncio.run(run())


def test_two_ids_at_one_tcp_endpoint_do_not_count_as_two_sources():
    async def run():
        local = Backend(_snapshot("genesis", 1))
        async with Membership("S0", HOST, 0, chain_backend=local) as node:
            async with Membership("S1", HOST, 0) as source:
                peers = (source.local_peer, Peer("S2", HOST, source.local_peer.port))
                for peer in peers:
                    await send_message(HOST, node.local_peer.port, Message("GOSSIP", peer.node_id, {
                        "peer": asdict(peer), "peers": [],
                    }))
                await _wait_for_peers(node, {"S1", "S2"})
                with pytest.raises(ChainUnavailable, match="dos pares disponibles"):
                    await node.synchronize_chain()
        assert local.calls == []

    asyncio.run(run())
