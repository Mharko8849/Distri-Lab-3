import asyncio
import json
import subprocess
import sys
from pathlib import Path

from rioabierto.chain import ChainStorage, Ledger
from rioabierto.node.local import run_local
from rioabierto.node.prepare import prepare_run


ROOT = Path(__file__).resolve().parents[2]


def test_twelve_processes_confirm_and_verify_reading(tmp_path):

    scenario = json.loads((ROOT / "config/scenarios/base.json").read_text(encoding="utf-8"))
    scenario["time"].update(duration_hours=0.5, time_scale=3000)
    root = prepare_run(scenario, 42, tmp_path / "run")

    # El lanzador solo coordina el arranque, cada proceso escribe su propia cadena
    results = asyncio.run(run_local(root, timeout=45))
    pids = set()
    i = 0
    while i < len(results):
        result = results[i]
        pids.add(result["pid"])
        storage = ChainStorage(root / "nodes" / result["node"] / "storage")
        blocks = storage.load()
        assert len(blocks) == 2
        assert blocks[1].block["block_hash"] == results[0]["tip"]
        assert len(blocks[1].block["signatures"]) >= 4
        i += 1
    assert len(pids) == 12

    # Exportamos desde N1, que no tiene sensor ni una serie de mediciones
    storage = ChainStorage(root / "nodes/N1/storage")
    ledger = Ledger(storage.load()[0], storage=storage)
    proof = ledger.get_reading_proof("S5:0")
    assert proof is not None
    assert ledger.get_reading_proof("S2:0") is not None

    path = tmp_path / "proof.json"
    path.write_text(json.dumps(proof), encoding="utf-8")
    command = [sys.executable, "-I", ROOT / "verifier/verify.py", path, "--genesis", root / "genesis.json"]
    check = subprocess.run(command, cwd=tmp_path, capture_output=True, timeout=10)
    assert check.returncode == 0, check.stderr
    assert b"S5:0" in check.stdout
