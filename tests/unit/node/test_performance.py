import asyncio

import pytest

from experiments.performance.metrics import milliseconds, partition_rows, percentile95, summarize
from experiments.performance.overhead import measure
from rioabierto.chain import canonical_bytes
from rioabierto.p2p.chain_sync import ChainBlock


def test_percentile_uses_nearest_rank_and_real_milliseconds():
    assert percentile95(list(range(20, 0, -1))) == 19
    assert percentile95([2.5]) == 2.5
    assert milliseconds(100, 1_500_100) == 1.5
    with pytest.raises(ValueError):
        percentile95([])
    with pytest.raises(ValueError):
        milliseconds(100, 99)


def test_first_commit_and_missing_receivers():
    # Dos emisiones y cuatro destinos posibles, solo tres recepciones
    records = {
        "S0": {
            "generated": 2, "messages": {"a": 2, "b": 1},
            "readings": {"a": ["S0", 0, 0], "b": ["S0", 1, 10_000_000]},
            "events": [{"type": "PROPOSE", "hash": "final", "ns": 20_000_000}],
        },
        "N1": {
            "generated": 0, "messages": {"a": 1},
            "readings": {"a": ["S0", 0, 1_000_000], "b": ["S0", 1, 13_000_000]},
            "events": [{"type": "COMMIT", "hash": "final", "ns": 28_000_000}],
        },
        "N2": {
            "generated": 0, "messages": {}, "readings": {"a": ["S0", 0, 2_000_000]},
            "events": [{"type": "COMMIT", "hash": "final", "ns": 25_000_000}],
        },
    }
    header = {"round": 1, "proposer": "S0"}
    body = {"block_hash": "final", "readings": [{"station_id": "S0", "seq": 0}], "signatures": []}
    summary, blocks, rows = summarize(records, [None, ChainBlock(header, body)], 42)
    assert summary["received"] == 3
    assert summary["expected"] == 4
    assert summary["propagation_median_ms"] == 2
    assert summary["propagation_p95_ms"] == 3
    assert summary["messages_per_reading"] == 2
    assert summary["confirmed"] == 1
    assert summary["confirmation_median_ms"] == 25
    assert summary["finality_mean_ms"] == 5
    assert blocks[0]["block_bytes"] == len(canonical_bytes({"header": header, "block": body}))
    assert rows[1]["N2_ms"] == rows[1]["confirmation_ms"] == ""


def test_partition_requires_a_stalled_chain_and_a_new_round():
    chain = [None, ChainBlock({"round": 0}, {"block_hash": "first"}),
             ChainBlock({"round": 1}, {"block_hash": "second"})]
    records = {}
    i = 0
    while i < 5:
        before = {"group": "A" if i < 3 else "B", "validator": True,
                  "elapsed_s": 4.7, "height": 1, "tip": "first"}
        isolated = dict(before, elapsed_s=7.2, blocked=3)
        after = dict(before, elapsed_s=8.4, height=2, tip="second")
        records[i] = {"snapshots": [before, isolated, after]}
        i += 1

    assert len(partition_rows(records, chain)) == 15
    chain[2].header["round"] = 0
    with pytest.raises(RuntimeError, match="ronda"):
        partition_rows(records, chain)
    records[0]["snapshots"][1]["height"] = 2
    with pytest.raises(RuntimeError, match="corte"):
        partition_rows(records, chain)


def test_comparison_uses_same_tcp_topology_and_bounded_forwarding():
    ids = ["N1", "N2"]
    i = 0
    while i < 10:
        ids.append(f"S{i}")
        i += 1
    ids.remove("S0")
    ids.insert(0, "S0")
    samples = [{"station_id": "S0", "seq": 0}]
    normal = asyncio.run(measure(ids, samples, True))
    repeated = asyncio.run(measure(ids, samples, False))
    assert normal["received"] == repeated["received"] == 11
    assert normal["ttl"] == repeated["ttl"] == 6
    assert normal["fanout"] == repeated["fanout"] == 2
    assert normal["sent"] < repeated["sent"] <= 126
