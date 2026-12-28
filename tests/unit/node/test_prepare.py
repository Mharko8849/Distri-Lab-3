import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from rioabierto.chain import ChainStorage, Ledger, public_key_from_private, sign_block_hash, sign_reading
from rioabierto.node.prepare import prepare_run


ROOT = Path(__file__).resolve().parents[3]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def scenario():
    config = read_json(ROOT / "config/scenarios/base.json")
    config["time"]["duration_hours"] = 0.25
    return config


def test_each_node_has_its_own_inputs_and_the_same_genesis(tmp_path, scenario):
    root = prepare_run(scenario, 42, tmp_path / "run")
    genesis = read_json(root / "genesis.json")
    assert (root / "truth/truth.jsonl").is_file()
    assert read_json(root / "truth/parameters.json")["seed"] == 42
    assert len(list((root / "nodes").iterdir())) == 12

    public_keys = {}
    i = 0
    while i < 12:
        node_id = f"S{i}" if i < 10 else f"N{i - 9}"
        node = root / "nodes" / node_id
        inputs = node / "input"
        config = read_json(inputs / "node.json")
        assert config["node_id"] == node_id
        assert config["time_scale"] == scenario["time"]["time_scale"]
        public_keys[node_id] = public_key_from_private(config["private_key"])
        if os.name == "posix":
            assert stat.S_IMODE((inputs / "node.json").stat().st_mode) == 0o600

        expected = {inputs / "node.json"}
        if i < 10:
            expected.add(inputs / "readings.jsonl")
            with (inputs / "readings.jsonl").open(encoding="utf-8") as file:
                sample = json.loads(file.readline())
            assert sample["station_id"] == node_id
            assert set(sample) == {"station_id", "seq", "timestamp", "mn", "cu", "ph"}
        assert set(inputs.iterdir()) == expected

        blocks = ChainStorage(node / "storage").load()
        assert len(blocks) == 1
        assert blocks[0].header == genesis
        i += 1

    assert len(set(public_keys.values())) == 12
    i = 0
    while i < 10:
        station = genesis["stations"][i]
        assert station["public_key"] == public_keys[station["station_id"]]
        i += 1

    validators = ["S2", "S5", "S8", "N1", "N2"]
    assert len(genesis["validators"]) == len(validators)
    i = 0
    while i < len(validators):
        identity = validators[i]
        assert genesis["validators"][i] == {"validator_id": identity, "public_key": public_keys[identity]}
        i += 1


def test_seed_repeats_readings_but_not_private_keys(tmp_path, scenario):
    first = prepare_run(scenario, 42, tmp_path / "first")
    second = prepare_run(scenario, 42, tmp_path / "second")
    series = "nodes/S5/input/readings.jsonl"
    assert (first / series).read_bytes() == (second / series).read_bytes()
    assert (first / "genesis.json").read_bytes() != (second / "genesis.json").read_bytes()


def test_restart_keeps_confirmed_block_and_verifiable_proof(tmp_path, scenario):
    root = prepare_run(scenario, 42, tmp_path / "run")
    nodes = root / "nodes"
    storage = ChainStorage(nodes / "N1/storage")
    genesis = storage.load()[0]
    ledger = Ledger(genesis, storage=storage)

    with (nodes / "S5/input/readings.jsonl").open(encoding="utf-8") as file:
        reading = json.loads(file.readline())
    key = read_json(nodes / "S5/input/node.json")["private_key"]
    assert ledger.add_reading(sign_reading(reading, key))

    block = ledger.build_candidate_block(1, 0, "S5", 0, 900)
    i = 0
    while i < ledger.quorum:
        identity = ledger.validators[i]["validator_id"]
        private = read_json(nodes / identity / "input/node.json")["private_key"]
        signature = sign_block_hash(block.block["block_hash"], private)
        block.block["signatures"].append({"validator_id": identity, "signature": signature})
        i += 1
    assert ledger.append_committed_block(block)[0]

    prepare_run(scenario, 42, root)
    restored = Ledger(genesis, storage=storage)
    assert restored.height == 1
    assert restored.tip_hash == ledger.tip_hash
    assert read_json(nodes / "S5/input/node.json")["private_key"] == key
    assert len(ChainStorage(nodes / "N2/storage").load()) == 1

    proof = tmp_path / "proof.json"
    proof.write_text(json.dumps(restored.get_reading_proof("S5:0")), encoding="utf-8")
    command = [sys.executable, "-I", ROOT / "verifier/verify.py", proof, "--genesis", root / "genesis.json"]
    result = subprocess.run(command, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_cannot_reuse_directory_for_another_episode(tmp_path, scenario):
    root = prepare_run(scenario, 42, tmp_path / "run")
    original = (root / "genesis.json").read_bytes()
    with pytest.raises(ValueError, match="otra carpeta"):
        prepare_run(scenario, 43, root)
    scenario["time"]["duration_hours"] = 2
    with pytest.raises(ValueError, match="otra carpeta"):
        prepare_run(scenario, 42, root)
    assert (root / "genesis.json").read_bytes() == original


@pytest.mark.parametrize("path", ["nodes/S0/input/node.json", "nodes/S0/input/readings.jsonl",
                                  "nodes/N1/storage/chain.jsonl", "truth/parameters.json"])
def test_missing_files_are_not_silently_replaced(tmp_path, scenario, path):
    root = prepare_run(scenario, 42, tmp_path / "run")
    (root / path).unlink()
    with pytest.raises(ValueError):
        prepare_run(scenario, 42, root)
    assert not (root / path).exists()


@pytest.mark.parametrize("path", ["nodes/S5/input/node.json", "nodes/N1/storage/chain.jsonl"])
def test_cannot_mix_keys_or_chains_from_other_runs(tmp_path, scenario, path):
    first = prepare_run(scenario, 42, tmp_path / "first")
    second = prepare_run(scenario, 42, tmp_path / "second")
    (first / path).write_bytes((second / path).read_bytes())
    with pytest.raises(ValueError):
        prepare_run(scenario, 42, first)


def test_rejects_unexpected_files_in_node_inputs(tmp_path, scenario):
    root = prepare_run(scenario, 42, tmp_path / "run")
    (root / "nodes/N1/input/readings.jsonl").touch()
    with pytest.raises(ValueError, match="entrada de N1"):
        prepare_run(scenario, 42, root)


@pytest.mark.parametrize("identity", ["../extra", "N1", "S1"])
def test_invalid_station_id_leaves_no_partial_run(tmp_path, scenario, identity):
    scenario["stations"][0]["station_id"] = identity
    with pytest.raises(ValueError, match="Identificador"):
        prepare_run(scenario, 42, tmp_path / "run")
    assert not (tmp_path / "run").exists()
