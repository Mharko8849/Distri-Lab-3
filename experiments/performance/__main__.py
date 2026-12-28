import argparse
import asyncio
import csv
import json
import platform
from pathlib import Path
from tempfile import TemporaryDirectory

from rioabierto.chain import canonical_hash
from .metrics import partition_rows, summarize
from .network import episode, ROOT
from .overhead import measure
from .worker import CUT, RESTORE


def save(folder, name, rows):
    with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def source_hash():
    # La huella cubre también cambios locales aunque todavía no exista un commit
    import hashlib

    paths = sorted((ROOT / "src").rglob("*.py"))
    paths.extend(sorted(Path(__file__).parent.glob("*.py")))
    paths.extend(sorted((ROOT / "config/scenarios").glob("*.json")))
    digest = hashlib.sha256()
    i = 0
    while i < len(paths):
        digest.update(paths[i].read_bytes())
        i += 1
    return digest.hexdigest()


async def run(seed, output):
    output.mkdir(parents=True, exist_ok=True)
    summaries = []
    blocks = []
    overhead = []
    sizes = [10, 20, 40]
    i = 0
    while i < len(sizes):
        count = sizes[i]
        print(f"Escalabilidad: {count} estaciones y dos nodos completos", flush=True)
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            records, chain = await episode(directory, count, seed)
            summary, block_rows, rows = summarize(records, chain, seed)
            summary["genesis"] = canonical_hash(chain[0].header)
            summaries.append(summary)
            blocks.extend(block_rows)
            save(output, f"readings_{count}", rows)
            print(summary, flush=True)

            # Repetimos los mismos mensajes firmados de S0 con ambas políticas
            samples = []
            j = 1
            while j < len(chain):
                readings = chain[j].block["readings"]
                k = 0
                while k < len(readings):
                    if readings[k]["station_id"] == "S0":
                        samples.append(readings[k])
                    k += 1
                j += 1
            ids = list(records)
            ids.remove("S0")
            ids.insert(0, "S0")
            overhead.append(await measure(ids, samples, True))
            overhead.append(await measure(ids, samples, False))
        i += 1

    save(output, "summary", summaries)
    save(output, "blocks", blocks)
    save(output, "dedup", overhead)
    print("A3: partición 3/2 y recuperación automática", flush=True)
    with TemporaryDirectory() as folder:
        records, chain = await episode(Path(folder), 10, seed, partition=True)
        partition = partition_rows(records, chain)
        save(output, "partition", partition)
        summary, block_rows, rows = summarize(records, chain, seed)
        save(output, "partition_blocks", block_rows)
        save(output, "partition_summary", [summary])
        save(output, "partition_readings", rows)
        print(summary, flush=True)

    manifest = {
        "seed": seed, "source_sha256": source_hash(), "python": platform.python_version(),
        "platform": platform.system(), "stations": sizes, "duration_hours": 2,
        "time_scale": 300, "fanout": 4, "ttl": 8, "quorum": 4,
        "partition_scale": 1200, "cut_s": CUT, "restore_s": RESTORE,
        "command": f"PYTHONPATH=src python -m experiments.performance --seed {seed}",
    }
    (output / "run.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    from .figures import plot
    plot(output)
    print(f"Resultados en {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Mediciones de la red TCP y partición A3")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-dir", type=Path, default=Path("results/performance"))
    args = parser.parse_args()
    asyncio.run(run(args.seed, args.output_dir))
