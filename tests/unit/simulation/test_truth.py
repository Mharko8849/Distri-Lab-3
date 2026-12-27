import json
from copy import deepcopy
from dataclasses import asdict

import pytest

from rioabierto.simulation.generator import generate_episode
from rioabierto.simulation.truth import save_episode


def _read_jsonl(path):

    records = []
    with path.open(encoding="utf-8") as file:
        line = file.readline()
        while line:
            records.append(json.loads(line))
            line = file.readline()

    return records


def test_saved_episode(base_episode, tmp_path):

    save_episode(base_episode, tmp_path)

    truth_path = tmp_path / "truth" / "truth.jsonl"
    truth = _read_jsonl(truth_path)
    assert truth == base_episode.truth
    assert len(truth) == 2880
    assert truth_path.stat().st_mode & 0o077 == 0

    files = sorted((tmp_path / "readings").glob("*.jsonl"))
    assert len(files) == 10

    total = 0
    i = 0
    while i < len(files):
        station_id = files[i].stem
        readings = _read_jsonl(files[i])
        assert readings == base_episode.readings[station_id]
        total += len(readings)
        i += 1

    assert total == 2846


def test_private_parameters_reproduce_episode(base_scenario, tmp_path):

    scenario = deepcopy(base_scenario)
    scenario["time"]["duration_hours"] = 0.5
    episode = generate_episode(scenario, seed=42)

    # Si luego preparamos otro ensayo, el anterior conserva sus propios parámetros
    scenario["time"]["duration_hours"] = 1
    save_episode(episode, tmp_path)

    path = tmp_path / "truth/parameters.json"
    parameters = json.loads(path.read_text(encoding="utf-8"))
    assert path.stat().st_mode & 0o077 == 0
    assert not (tmp_path / "readings/parameters.json").exists()
    assert parameters["seed"] == 42
    assert parameters["scenario"]["time"]["duration_hours"] == 0.5
    assert parameters["faults"]["S5"] is None
    assert parameters["faults"]["S9"] == asdict(episode.faults["S9"])
    assert len(parameters["segments"]) == 9

    i = 0
    while i < len(episode.segments):
        assert parameters["segments"][i] == asdict(episode.segments[i])
        i += 1

    assert generate_episode(parameters["scenario"], parameters["seed"]) == episode


def test_dropout_only_appears_in_truth(base_episode, tmp_path):

    save_episode(base_episode, tmp_path)
    readings = _read_jsonl(tmp_path / "readings" / "S1.jsonl")
    truth = _read_jsonl(tmp_path / "truth" / "truth.jsonl")

    # En S1 la secuencia salta del 97 al 99, pero el evaluador conserva la 98
    assert readings[97]["seq"] == 97
    assert readings[98]["seq"] == 99

    lost = truth[288 + 98]
    assert lost["station_id"] == "S1"
    assert lost["seq"] == 98
    assert lost["timestamp"] == 98 * 300
    assert lost["label"] == "dropout"
    assert lost["reported"] is None
    assert set(lost["true_values"]) == {"mn", "cu", "ph"}


def test_repeat_export_replaces_previous_readings(base_scenario, tmp_path):

    scenario = deepcopy(base_scenario)
    scenario["time"]["duration_hours"] = 1
    episode = generate_episode(scenario, seed=42)
    save_episode(episode, tmp_path)

    # Si ahora S1 pierde todas las muestras, su archivo debe quedar vacío
    scenario["sensor_classes"]["citizen"]["dropout_probability_per_sample"] = 1
    updated = generate_episode(scenario, seed=42)
    save_episode(updated, tmp_path)

    assert (tmp_path / "readings" / "S1.jsonl").read_bytes() == b""
    assert _read_jsonl(tmp_path / "truth" / "truth.jsonl") == updated.truth


@pytest.mark.parametrize("field", ["label", "reported", "true_values", "station_id"])

def test_reject_private_fields_and_wrong_station(base_scenario, tmp_path, field):

    scenario = deepcopy(base_scenario)
    scenario["time"]["duration_hours"] = 1
    episode = generate_episode(scenario, seed=42)
    episode.readings["S5"][0][field] = "S0"

    with pytest.raises(ValueError, match="S5"):
        save_episode(episode, tmp_path)

    assert not list(tmp_path.rglob("*.jsonl"))


def test_invalid_truth_keeps_previous_export(base_scenario, tmp_path):

    scenario = deepcopy(base_scenario)
    scenario["time"]["duration_hours"] = 1
    episode = generate_episode(scenario, seed=42)
    save_episode(episode, tmp_path)

    invalid = generate_episode(scenario, seed=43)
    invalid.truth[0]["true_values"]["ph"] = float("nan")

    with pytest.raises(ValueError):
        save_episode(invalid, tmp_path)

    assert _read_jsonl(tmp_path / "readings" / "S0.jsonl") == episode.readings["S0"]
    assert _read_jsonl(tmp_path / "truth" / "truth.jsonl") == episode.truth


def test_reject_station_path(base_scenario, tmp_path):

    scenario = deepcopy(base_scenario)
    scenario["time"]["duration_hours"] = 1
    scenario["stations"][0]["station_id"] = "../S0"
    episode = generate_episode(scenario, seed=42)

    with pytest.raises(ValueError, match="Identificador"):
        save_episode(episode, tmp_path)


def test_reject_mixed_scenarios(base_episode, tmp_path):

    readings = tmp_path / "readings"
    readings.mkdir()
    previous = readings / "S20.jsonl"
    previous.touch()

    with pytest.raises(ValueError, match="otras estaciones"):
        save_episode(base_episode, tmp_path)

    assert previous.exists()


def test_reject_shared_truth_directory(base_episode, tmp_path):

    readings = tmp_path / "readings"
    readings.mkdir()
    (tmp_path / "truth").symlink_to(readings, target_is_directory=True)

    with pytest.raises(ValueError, match="separadas"):
        save_episode(base_episode, tmp_path)

    assert not (readings / "truth.jsonl").exists()
