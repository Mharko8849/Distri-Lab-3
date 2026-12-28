import asyncio
import json
import sys
from pathlib import Path
from time import time

from rioabierto.chain import ChainStorage
from rioabierto.node.local import _close, _receive
from rioabierto.node.prepare import prepare_run
from .worker import GROUP_A


ROOT = Path(__file__).resolve().parents[2]


async def launch(root, ids, seed, partition):
    processes = []
    ports = {}
    contacts = []
    try:
        async with asyncio.timeout(180):
            i = 0
            while i < len(ids):
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "experiments.performance.worker", str(root), ids[i], str(seed),
                    *contacts, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                )
                processes.append(process)
                if i < 2:
                    info = await _receive(process, "listening")
                    ports[ids[i]] = info["port"]
                    contacts.append(str(info["port"]))
                i += 1

            i = 0
            while i < len(ids):
                if i >= 2:
                    info = await _receive(processes[i], "listening")
                    ports[ids[i]] = info["port"]
                await _receive(processes[i], "ready")
                i += 1

            start = time() + 1
            i = 0
            while i < len(ids):
                blocked = []
                if partition:
                    j = 0
                    while j < len(ids):
                        if (ids[i] in GROUP_A) != (ids[j] in GROUP_A):
                            blocked.append(ports[ids[j]])
                        j += 1
                config = json.dumps({"start": start, "blocked_ports": blocked})
                processes[i].stdin.write((config + "\n").encode())
                await processes[i].stdin.drain()
                i += 1

            tips = set()
            i = 0
            while i < len(ids):
                result = await _receive(processes[i], "finished")
                tips.add(result["tip"])
                i += 1
            if len(tips) != 1:
                raise RuntimeError("Los procesos finalizaron con cadenas distintas")
    finally:
        async with asyncio.TaskGroup() as tasks:
            i = 0
            while i < len(processes):
                tasks.create_task(_close(processes[i]))
                i += 1

    records = {}
    i = 0
    while i < len(ids):
        if processes[i].returncode != 0:
            raise RuntimeError(f"El proceso de {ids[i]} terminó con error")
        path = root / "nodes" / ids[i] / "metrics.json"
        records[ids[i]] = json.loads(path.read_text(encoding="utf-8"))
        i += 1
    return records


async def episode(folder, count, seed, partition=False):
    name = "base" if count == 10 else f"scale_{count}"
    path = ROOT / "config/scenarios" / f"{name}.json"
    scenario = json.loads(path.read_text(encoding="utf-8"))
    scenario["time"].update(duration_hours=2, time_scale=1200 if partition else 300)
    ids = ["N1", "N2"]
    i = 0
    while i < count:
        ids.append(scenario["stations"][i]["station_id"])
        i += 1
    root = prepare_run(scenario, seed, folder / "run")
    records = await launch(root, ids, seed, partition)
    blocks = ChainStorage(root / "nodes/N1/storage").load()
    if len(blocks) != 3:
        raise RuntimeError("Falta una de las dos ventanas del experimento")
    return records, blocks
