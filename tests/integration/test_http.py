import asyncio
import csv
import json
import subprocess
import sys
from pathlib import Path
from time import time
from urllib.request import urlopen

import pytest

from rioabierto.node.local import _close, _launch, _receive
from rioabierto.node.prepare import prepare_run


ROOT = Path(__file__).resolve().parents[2]


def _get(port, path):
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
        return response.read()


def _snapshot(port):

    # Pedimos la misma muestra por las rutas que usa el panel
    query = "/readings?station=S5&from=0&to=0"
    return {
        "status": json.loads(_get(port, "/status")),
        "stations": json.loads(_get(port, "/stations")),
        "headers": json.loads(_get(port, "/chain/headers?from=0")),
        "records": json.loads(_get(port, query)),
        "csv": _get(port, query + "&format=csv").decode("utf-8"),
        "proof": _get(port, "/proof/S5:0"),
        "panel": _get(port, "/panel/").decode("utf-8"),
    }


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
                assert info["pid"] == process.pid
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
            first = await asyncio.to_thread(_snapshot, ports[0])
            second = await asyncio.to_thread(_snapshot, ports[1])
            return first, second
    finally:
        async with asyncio.TaskGroup() as tasks:
            i = 0
            while i < len(processes):
                tasks.create_task(_close(processes[i]))
                i += 1


@pytest.fixture(scope="module")
def episode(tmp_path_factory):

    # Compartimos las respuestas de una sola ejecución con cinco procesos TCP
    scenario = json.loads((ROOT / "config/scenarios/base.json").read_text(encoding="utf-8"))
    scenario["time"].update(duration_hours=0.5, time_scale=3000)
    root = prepare_run(scenario, 42, tmp_path_factory.mktemp("http") / "run")
    return root, asyncio.run(_episode(root))


def test_both_nodes_publish_the_station_reading(episode):

    root, nodes = episode
    first, second = nodes
    assert first["status"]["node_id"] == "N1"
    assert second["status"]["node_id"] == "N2"
    assert first["status"]["state"] == second["status"]["state"] == "finished"
    assert first["status"]["height"] == second["status"]["height"] == 1
    assert first["status"]["tip"] == second["status"]["tip"]
    assert first["records"] == second["records"]
    assert len(first["records"]) == 1
    assert first["csv"] == second["csv"]
    assert first["panel"] == second["panel"]
    assert "js/app.js" in first["panel"]

    # S5 recibe la medición sin firma y la firma dentro de su proceso
    with (root / "nodes/S5/input/readings.jsonl").open(encoding="utf-8") as file:
        source = json.loads(file.readline())
    record = first["records"][0]
    assert record["reading_id"] == "S5:0"
    assert record["block_height"] == 1
    reading = record["reading"].copy()
    assert reading.pop("signature")
    assert reading == source

    rows = list(csv.DictReader(first["csv"].splitlines()))
    assert len(rows) == 1
    expected = record.copy()
    expected.update(expected.pop("reading"))
    expected["rules"] = json.dumps(expected["rules"])
    expected["retroactive"] = json.dumps(expected["retroactive"])
    assert rows[0].keys() == expected.keys()
    fields = list(expected)
    i = 0
    while i < len(fields):
        field = fields[i]
        assert rows[0][field] == str(expected[field])
        i += 1


@pytest.mark.parametrize("index", [0, 1], ids=["N1", "N2"])
def test_verify_proof_downloaded_from_full_node(episode, index, tmp_path):

    root, nodes = episode
    node = nodes[index]
    genesis = json.loads((root / "genesis.json").read_text(encoding="utf-8"))
    assert node["stations"] == genesis["stations"]
    assert node["headers"][0]["header"] == genesis
    package = json.loads(node["proof"])
    assert package["reading"] == node["records"][0]["reading"]
    assert package["header"] == node["headers"][1]["header"]
    assert package["block_hash"] == node["headers"][1]["block_hash"] == node["status"]["tip"]

    proof = tmp_path / "proof.json"
    proof.write_bytes(node["proof"])

    command = [sys.executable, "-I", ROOT / "verifier/verify.py", proof, "--genesis", root / "genesis.json"]
    check = subprocess.run(command, cwd=tmp_path, capture_output=True, timeout=10)
    assert check.returncode == 0, check.stderr
    assert b"S5:0" in check.stdout

    # Cambiamos un solo bit de la copia descargada y repetimos la verificación aislada
    step = package["merkle_proof"][0]
    sibling = bytearray.fromhex(step["hash"])
    sibling[0] ^= 1
    step["hash"] = sibling.hex()
    proof.write_text(json.dumps(package), encoding="utf-8")
    check = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert check.returncode == 1
    assert "raíz de Merkle" in check.stderr
