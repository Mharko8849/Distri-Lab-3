import json
import subprocess
import sys
from pathlib import Path

import pytest

from rioabierto.chain.crypto import sign_reading
from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.chain.ledger import Ledger
from tests.unit.chain.test_ledger_and_sync import _sign_block


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def example():
    scenario = json.loads((ROOT / "config/scenarios/base.json").read_text(encoding="utf-8"))
    keys, genesis = build_seeded_network_keys(scenario, 42)
    ledger = Ledger(genesis)

    # Con tres hojas podemos probar los dos lados del camino y la hoja impar
    i = 0
    while i < 3:
        reading = dict(station_id="S0", seq=i, timestamp=i * 300, mn=0.02, cu=-0.0, ph=7.8)
        assert ledger.add_reading(sign_reading(reading, keys["S0"][0]))
        i += 1

    block = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
    signed = _sign_block(block, keys, ["S2", "S5", "S8", "N1"])
    assert ledger.append_committed_block(signed)[0]
    return genesis.header, ledger.get_reading_proof("S0:1")


def run_verifier(folder, genesis, proof):
    (folder / "genesis.json").write_text(json.dumps(genesis), encoding="utf-8")
    (folder / "proof.json").write_text(json.dumps(proof), encoding="utf-8")
    command = [sys.executable, "-I", ROOT / "verifier/verify.py", "proof.json", "--genesis", "genesis.json"]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=10)


def test_valid_proof_with_negative_zero(tmp_path, example):
    genesis, proof = example
    result = run_verifier(tmp_path, genesis, proof)
    assert result.returncode == 0, result.stderr
    assert "S0:1" in result.stdout


def test_one_bit_changed_in_merkle_path(tmp_path, example):
    genesis, proof = example
    step = proof["merkle_proof"][0]
    sibling = bytearray.fromhex(step["hash"])
    sibling[0] ^= 1
    step["hash"] = sibling.hex()

    result = run_verifier(tmp_path, genesis, proof)
    assert result.returncode == 1
    assert "raíz de Merkle" in result.stderr


def test_changed_flag_invalidates_header(tmp_path, example):
    genesis, proof = example
    proof["header"]["flags"][1].update(status="FLAGGED", rules=["R1"])
    result = run_verifier(tmp_path, genesis, proof)
    assert result.returncode == 1
    assert "hash de la cabecera" in result.stderr


def test_proof_cannot_replace_trusted_genesis(tmp_path, example):
    genesis, proof = example
    proof["genesis_header"]["validators"].pop()
    result = run_verifier(tmp_path, genesis, proof)
    assert result.returncode == 1
    assert "génesis" in result.stderr


def test_station_must_be_registered(tmp_path, example):
    genesis, proof = example
    proof["reading"]["station_id"] = "S100"
    proof["reading_id"] = "S100:1"
    result = run_verifier(tmp_path, genesis, proof)
    assert result.returncode == 1
    assert "Estación no registrada" in result.stderr


@pytest.mark.parametrize("case", ["insuficiente", "repetido", "desconocido", "firma"])
def test_invalid_quorum(tmp_path, example, case):
    genesis, proof = example
    votes = proof["signatures"]
    if case == "insuficiente":
        votes.pop()
    elif case == "repetido":
        votes[3] = votes[0]
    elif case == "desconocido":
        votes[3]["validator_id"] = "S0"
    else:
        votes[3]["signature"] = "00" * 64

    result = run_verifier(tmp_path, genesis, proof)
    assert result.returncode == 1
    assert "Prueba inválida" in result.stderr


def test_malformed_proof_does_not_crash(tmp_path, example):
    genesis, proof = example
    proof["merkle_proof"] = [None]
    result = run_verifier(tmp_path, genesis, proof)
    assert result.returncode == 1
    assert "estructura JSON incorrecta" in result.stderr
    assert "Traceback" not in result.stderr
