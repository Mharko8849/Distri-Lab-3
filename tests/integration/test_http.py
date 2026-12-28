import asyncio
import json
import subprocess
import sys
from pathlib import Path
from time import time
from urllib.request import urlopen

from rioabierto.node.local import _close, _launch, _receive
from rioabierto.node.prepare import prepare_run


ROOT = Path(__file__).resolve().parents[2]


def _get(port, path):
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
        return response.read()


async def _episode(root):

    # Usamos los cinco validadores, tres de ellos también tienen sensor
    ids = ["N1", "N2", "S2", "S5", "S8"]
    processes = []
    seeds = []
    ports = []
    try:
        async with asyncio.timeout(45):
            i = 0
            while i < len(ids):
                process = await _launch(root, ids[i], seeds)
                processes.append(process)
                info = await _receive(process, "listening")
                if i < 2:
                    seeds.append(info["port"])
                    ports.append(info["api_port"])
                else:
                    assert info["api_port"] is None
                i += 1

            i = 0
            while i < len(processes):
                await _receive(processes[i], "ready")
                i += 1

            before = json.loads(await asyncio.to_thread(_get, ports[0], "/status"))
            assert before["height"] == 0
            assert len(before["peers"]) >= 2

            start = time() + 0.5
            i = 0
            while i < len(processes):
                processes[i].stdin.write(f"{start}\n".encode())
                await processes[i].stdin.drain()
                i += 1

            i = 0
            while i < len(processes):
                await _receive(processes[i], "finished")
                i += 1

            # La API debe seguir disponible una vez terminado el consenso
            first = json.loads(await asyncio.to_thread(_get, ports[0], "/status"))
            second = json.loads(await asyncio.to_thread(_get, ports[1], "/status"))
            assert first["node_id"] == "N1"
            assert second["node_id"] == "N2"
            assert first["state"] == second["state"] == "finished"
            assert first["tip"] == second["tip"]
            return await asyncio.to_thread(_get, ports[1], "/proof/S5:0")
    finally:
        async with asyncio.TaskGroup() as tasks:
            i = 0
            while i < len(processes):
                tasks.create_task(_close(processes[i]))
                i += 1


def test_verify_proof_downloaded_from_full_node(tmp_path):

    scenario = json.loads((ROOT / "config/scenarios/base.json").read_text(encoding="utf-8"))
    scenario["time"].update(duration_hours=0.5, time_scale=3000)
    root = prepare_run(scenario, 42, tmp_path / "run")
    proof = tmp_path / "proof.json"
    proof.write_bytes(asyncio.run(_episode(root)))

    command = [sys.executable, "-I", ROOT / "verifier/verify.py", proof, "--genesis", root / "genesis.json"]
    check = subprocess.run(command, cwd=tmp_path, capture_output=True, timeout=10)
    assert check.returncode == 0, check.stderr
    assert b"S5:0" in check.stdout
