import asyncio
import csv

from experiments.performance.compare_dedup import compare


def _read_csv(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_dedup_experiment_compares_same_readings_and_network_bounds(tmp_path):
    summaries = asyncio.run(compare(seed=42, count=3, output=tmp_path))
    assert [(row["mode"], row["ttl"], row["fanout"], row["messages_sent"]) for row in summaries] == [
        ("with_dedup", 4, 2, 18), ("without_dedup", 4, 2, 24),
    ]
    assert summaries[0]["bytes_sent"] < summaries[1]["bytes_sent"]
    assert len(_read_csv(tmp_path / "summary.csv")) == 2

    readings = _read_csv(tmp_path / "readings.csv")
    assert [row["seq"] for row in readings if row["mode"] == "with_dedup"] == ["0", "1", "2"]
    assert [row["seq"] for row in readings if row["mode"] == "without_dedup"] == ["0", "1", "2"]

    repeated = _read_csv(tmp_path / "without_dedup" / "E" / "frames.csv")
    assert sum(row["application_type"] == "READING" and row["direction"] == "received" for row in repeated) == 6
    assert len(_read_csv(tmp_path / "without_dedup" / "E" / "propagation.csv")) == 3
    assert not _read_csv(tmp_path / "without_dedup" / "F" / "propagation.csv")
