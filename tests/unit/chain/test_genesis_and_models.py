import json
from pathlib import Path

import pytest

from rioabierto.chain.canonical import canonical_hash
from rioabierto.chain.genesis import build_seeded_network_keys, validate_genesis_block
from rioabierto.chain.models import proposer_for, quorum_size
from rioabierto.chain.validation_port import AcceptAllValidator, validate_flags_structure

SCENARIOS_DIR = Path(__file__).resolve().parents[3] / "config" / "scenarios"


def test_base_genesis_and_quorum_and_proposer_rotation():
    scenario = json.loads((SCENARIOS_DIR / "base.json").read_text(encoding="utf-8"))
    keys1, genesis1 = build_seeded_network_keys(scenario, seed=42)
    keys2, genesis2 = build_seeded_network_keys(scenario, seed=42)

    assert keys1 == keys2
    assert genesis1 == genesis2
    validate_genesis_block(genesis1)

    stations = genesis1.header["stations"]
    validators = genesis1.header["validators"]
    assert [s["station_id"] for s in stations] == [f"S{i}" for i in range(10)]
    assert [v["validator_id"] for v in validators] == ["S2", "S5", "S8", "N1", "N2"]
    assert quorum_size(len(validators)) == 4

    # Rotación (h + r) mod V
    assert proposer_for(validators, height=1, round_num=0) == "S5"
    assert proposer_for(validators, height=1, round_num=1) == "S8"
    assert proposer_for(validators, height=4, round_num=0) == "N2"
    assert proposer_for(validators, height=5, round_num=0) == "S2"
    assert "segment_variability" not in genesis1.header["nominal_params"]["river"]


@pytest.mark.parametrize("filename,expected_count", [("scale_20.json", 20), ("scale_40.json", 40)])
def test_scale_scenarios_preserve_validators_and_register_all_stations(filename, expected_count):
    scenario = json.loads((SCENARIOS_DIR / filename).read_text(encoding="utf-8"))
    _, genesis = build_seeded_network_keys(scenario, seed=42)
    assert len(genesis.header["stations"]) == expected_count
    assert [v["validator_id"] for v in genesis.header["validators"]] == ["S2", "S5", "S8", "N1", "N2"]


def test_validate_flags_structure_accepts_normal_and_retroactive():
    scenario = json.loads((SCENARIOS_DIR / "base.json").read_text(encoding="utf-8"))
    _, genesis = build_seeded_network_keys(scenario, seed=42)
    readings = (
        {"station_id": "S0", "seq": 12, "timestamp": 3600, "mn": 1.0, "cu": 0.1, "ph": 7.0},
        {"station_id": "S1", "seq": 12, "timestamp": 3600, "mn": 1.2, "cu": 0.1, "ph": 6.8},
    )
    validator = AcceptAllValidator()
    flags = validator.evaluate_block(genesis.header, (genesis,), readings)
    assert validate_flags_structure(flags, readings, committed_keys={("S0", 0)}) is True

    # Agregar flag retroactivo válido sobre ("S0", 0)
    flags_with_retro = flags + [
        {"station_id": "S0", "seq": 0, "status": "FLAGGED", "rules": ["R2"], "retroactive": True}
    ]
    assert validate_flags_structure(flags_with_retro, readings, committed_keys={("S0", 0)}) is True

    # Flag retroactivo sobre lectura inexistente falla
    assert validate_flags_structure(flags_with_retro, readings, committed_keys=set()) is False

    # Flag ACCEPTED con regla no vacía falla
    bad_flags = [{"station_id": "S0", "seq": 12, "status": "ACCEPTED", "rules": ["R1"], "retroactive": False}, flags[1]]
    assert validate_flags_structure(bad_flags, readings, committed_keys=set()) is False
    assert canonical_hash(genesis.header) == genesis.block["block_hash"]
