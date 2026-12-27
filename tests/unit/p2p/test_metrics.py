import asyncio
import csv
import json
from dataclasses import asdict

from rioabierto.p2p.membership import Membership
from rioabierto.p2p.metrics import NetworkMetrics
from rioabierto.p2p.transport import Message, send_message


HOST = "127.0.0.1"


def test_metrics_track_duplicate_frames_and_only_first_propagation(tmp_path):
    sender_metrics = NetworkMetrics("S0")
    receiver_metrics = NetworkMetrics("S1")

    async def run():
        delivered = asyncio.Queue()
        async with Membership("S0", HOST, 0, metrics=sender_metrics, gossip_interval=0.03) as sender:
            seeds = [(HOST, sender.local_peer.port)]
            async with Membership("S1", HOST, 0, seeds=seeds, metrics=receiver_metrics,
                                  on_broadcast=delivered.put) as receiver:
                async with asyncio.timeout(5):
                    while not sender.peers:
                        await asyncio.sleep(0.01)
                reading = {"seq": 5, "note": "Río"}
                message_id = await sender.broadcast("READING", reading, ttl=1)
                event = await asyncio.wait_for(delivered.get(), timeout=2)
                wire = Message("BROADCAST", "S0", asdict(event))
                encoded = (json.dumps(asdict(wire), ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
                await send_message(HOST, receiver.local_peer.port, wire, metrics=sender_metrics)
                async with asyncio.timeout(5):
                    while sum(frame.message_id == message_id for frame in receiver_metrics.frames) < 2:
                        await asyncio.sleep(0.01)
                assert delivered.empty()
                return message_id, len(encoded)

    message_id, size = asyncio.run(run())
    for metrics, direction in ((sender_metrics, "sent"), (receiver_metrics, "received")):
        copies = [frame for frame in metrics.frames if frame.message_id == message_id]
        assert [(frame.direction, frame.application_type, frame.size_bytes) for frame in copies] == [
            (direction, "READING", size), (direction, "READING", size),
        ]
        assert any(frame.message_type == "JOIN" for frame in metrics.frames)
        metrics.write_csv(tmp_path / metrics.node_id)
        with (tmp_path / metrics.node_id / "frames.csv").open(encoding="utf-8", newline="") as file:
            assert sum(row["message_id"] == message_id for row in csv.DictReader(file)) == 2

    emitted, = sender_metrics.propagation
    received, = receiver_metrics.propagation
    assert (emitted.direction, received.direction) == ("emitted", "received")
    assert emitted.message_id == received.message_id == message_id
    assert emitted.timestamp_ns <= received.timestamp_ns
    with (tmp_path / "S1" / "propagation.csv").open(encoding="utf-8", newline="") as file:
        assert list(csv.DictReader(file)) == [{
            "node_id": "S1", "direction": "received", "timestamp_ns": str(received.timestamp_ns),
            "message_id": message_id, "origin": "S0", "application_type": "READING",
        }]
