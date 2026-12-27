"""Compara los mensajes y bytes por lectura con reenvío deduplicado y sin él."""

import argparse
import asyncio
import csv
import json
from collections import Counter
from contextlib import AsyncExitStack
from dataclasses import asdict
from pathlib import Path

from rioabierto.p2p.broadcast import BROADCAST_TYPE
from rioabierto.p2p.membership import Membership
from rioabierto.p2p.metrics import NetworkMetrics
from rioabierto.p2p.transport import Message, send_message
from rioabierto.simulation.generator import generate_episode


HOST = "127.0.0.1"
ORIGIN = "S5"
TTL = 4
FANOUT = 2
TOPOLOGY = {
    ORIGIN: ("A", "B"), "A": ("C",), "B": ("C",), "C": ("D",), "D": ("E",), "E": ("F",), "F": (),
}
ARRIVAL_TTL = {"A": 3, "B": 3, "C": 2, "D": 1, "E": 0}
BASE_SCENARIO = Path(__file__).resolve().parents[2] / "config" / "scenarios" / "base.json"


class _ExperimentNode(Membership):
    def __init__(self, metrics: NetworkMetrics, completed: asyncio.Queue, *, forward_duplicates: bool) -> None:
        super().__init__(
            metrics.node_id, HOST, 0, metrics=metrics, broadcast_fanout=FANOUT,
            experimental_forward_duplicates=forward_duplicates, gossip_interval=3600, heartbeat_interval=3600,
        )
        self._completed = completed

    async def _receive(self, message: Message) -> None:
        await super()._receive(message)
        if message.type == BROADCAST_TYPE:
            self._completed.put_nowait((self._node_id, message.payload["message_id"], message.payload["ttl"]))


async def _load_topology(nodes: dict[str, _ExperimentNode]) -> None:
    # Cargar la misma vista inicial mediante anuncios TCP en los dos modos.
    for node_id, neighbors in TOPOLOGY.items():
        for neighbor in neighbors:
            peer = nodes[neighbor].local_peer
            await send_message(HOST, nodes[node_id].local_peer.port, Message("GOSSIP", peer.node_id, {
                "peer": asdict(peer), "peers": [],
            }))

    async with asyncio.timeout(5):
        while any({peer.node_id for peer in nodes[node_id].peers} != set(neighbors)
                  for node_id, neighbors in TOPOLOGY.items()):
            await asyncio.sleep(0.01)


async def _measure(
    readings: list[dict], *, forward_duplicates: bool,
) -> tuple[list[dict], dict[str, NetworkMetrics]]:
    completed = asyncio.Queue()
    metrics = {node_id: NetworkMetrics(node_id) for node_id in TOPOLOGY}
    mode = "without_dedup" if forward_duplicates else "with_dedup"
    expected = {"A": 1, "B": 1, "C": 2, "D": 1, "E": 1}
    if forward_duplicates:
        expected.update(D=2, E=2)

    async with AsyncExitStack() as stack:
        nodes = {}
        for node_id, records in metrics.items():
            nodes[node_id] = await stack.enter_async_context(_ExperimentNode(
                records, completed, forward_duplicates=forward_duplicates,
            ))
        await _load_topology(nodes)

        publications = []
        for reading in readings:
            message_id = await nodes[ORIGIN].broadcast("READING", reading, ttl=TTL)
            received = Counter()
            async with asyncio.timeout(5):
                for _ in range(sum(expected.values())):
                    receiver, received_id, ttl = await completed.get()
                    if received_id != message_id or ttl != ARRIVAL_TTL.get(receiver):
                        raise RuntimeError(f"Recepción inesperada en {mode}: {receiver}, TTL {ttl}")
                    received[receiver] += 1
            if received != expected:
                raise RuntimeError(f"El tráfico de {mode} no coincide con la topología: {received}")
            publications.append((reading["seq"], message_id))

    messages = Counter()
    sent_bytes = Counter()
    for records in metrics.values():
        for frame in records.frames:
            if frame.direction == "sent" and frame.application_type == "READING":
                messages[frame.message_id] += 1
                sent_bytes[frame.message_id] += frame.size_bytes

    if not completed.empty() or any(messages[message_id] != sum(expected.values()) for _, message_id in publications):
        raise RuntimeError(f"Cantidad inesperada de reenvíos en {mode}")
    rows = [
        {"mode": mode, "seq": seq, "message_id": message_id,
         "messages_sent": messages[message_id], "bytes_sent": sent_bytes[message_id]}
        for seq, message_id in publications
    ]
    return rows, metrics


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


async def compare(seed: int, count: int, output: Path) -> list[dict]:
    scenario = json.loads(BASE_SCENARIO.read_text(encoding="utf-8"))
    series = generate_episode(scenario, seed=seed).readings[ORIGIN]
    if not 1 <= count <= len(series):
        raise ValueError(f"readings debe estar entre 1 y {len(series)}")

    summaries = []
    per_reading = []
    metrics_by_mode = {}
    for forward_duplicates in (False, True):
        rows, metrics = await _measure(series[:count], forward_duplicates=forward_duplicates)
        mode = rows[0]["mode"]
        metrics_by_mode[mode] = metrics
        messages = sum(row["messages_sent"] for row in rows)
        size_bytes = sum(row["bytes_sent"] for row in rows)
        summaries.append({
            "mode": mode, "scenario": BASE_SCENARIO.stem, "seed": seed, "readings": count,
            "ttl": TTL, "fanout": FANOUT, "messages_sent": messages, "bytes_sent": size_bytes,
            "messages_per_reading": messages / count, "bytes_per_reading": size_bytes / count,
        })
        per_reading.extend(rows)
    for mode, metrics in metrics_by_mode.items():
        for node_id, records in metrics.items():
            records.write_csv(output / mode / node_id)
    _write_csv(output / "summary.csv", summaries)
    _write_csv(output / "readings.csv", per_reading)
    return summaries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--readings", type=int, default=24)
    parser.add_argument("--output-dir", type=Path, default=Path("results/deduplication"))
    args = parser.parse_args()
    try:
        summaries = asyncio.run(compare(args.seed, args.readings, args.output_dir))
    except (ValueError, RuntimeError, TimeoutError) as error:
        parser.exit(1, f"No se completó la comparación: {error or 'timeout de recepción'}\n")
    for row in summaries:
        print(f"{row['mode']}: {row['messages_per_reading']:g} mensajes y "
              f"{row['bytes_per_reading']:.2f} bytes por lectura")
    print(f"CSV guardados en {args.output_dir}")


if __name__ == "__main__":
    main()
