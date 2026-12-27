import json
from pathlib import Path

import pytest

from rioabierto.simulation.generator import generate_episode
from rioabierto.simulation.river import generate_segments, segment_transport


SCENARIOS = Path(__file__).resolve().parents[3] / "config/scenarios"


@pytest.mark.parametrize("size", [20, 40])
def test_scale_keeps_previous_stations_and_settings(base_scenario, size):

    path = SCENARIOS / f"scale_{size}.json"
    scenario = json.loads(path.read_text(encoding="utf-8"))
    stations = scenario["stations"]

    assert len(stations) == size
    assert scenario["time"] == base_scenario["time"]
    assert scenario["river"] == base_scenario["river"]
    assert scenario["sensor_classes"] == base_scenario["sensor_classes"]

    previous = base_scenario
    if size == 40:
        previous = json.loads((SCENARIOS / "scale_20.json").read_text(encoding="utf-8"))

    # El número de la estación indica cuándo se agregó, no su posición en el río
    i = 0
    while i < len(previous["stations"]):
        assert previous["stations"][i] in stations
        i += 1

    assert stations[0]["position_km"] == 0
    assert stations[-1]["position_km"] == 75

    expected_ids = set()
    station_ids = set()
    validators = set()
    i = 0
    while i < size:
        station = stations[i]
        station_id = station["station_id"]
        station_ids.add(station_id)
        expected_ids.add(f"S{i}")

        if i > 0:
            assert stations[i - 1]["position_km"] < station["position_km"]

        if station not in base_scenario["stations"]:
            assert station["sensor_class"] == "citizen"
            assert station["is_validator"] is False

        if station["is_validator"]:
            validators.add(station_id)

        i += 1

    assert station_ids == expected_ids
    assert validators == {"S2", "S5", "S8"}


@pytest.mark.parametrize("size", [20, 40])
def test_scale_nominal_transport(base_scenario, size):

    path = SCENARIOS / f"scale_{size}.json"
    scenario = json.loads(path.read_text(encoding="utf-8"))

    # Sin variabilidad, dividir un tramo conserva el retardo y la atenuación
    scenario["river"]["segment_variability"]["log_velocity_stddev"] = 0
    scenario["river"]["segment_variability"]["log_attenuation_stddev"] = 0
    segments = generate_segments(scenario, seed=42)
    base = generate_segments({**scenario, "stations": base_scenario["stations"]}, seed=42)

    i = 0
    while i < len(base_scenario["stations"]):
        km = base_scenario["stations"][i]["position_km"]
        assert segment_transport(km, segments) == pytest.approx(segment_transport(km, base))
        i += 1


@pytest.mark.parametrize(("size", "expected_losses"), [(20, 94), (40, 209)])
def test_scale_full_day(size, expected_losses):

    path = SCENARIOS / f"scale_{size}.json"
    scenario = json.loads(path.read_text(encoding="utf-8"))
    episode = generate_episode(scenario, seed=42)

    assert len(episode.segments) == size - 1
    assert len(episode.readings) == size
    assert len(episode.truth) == size * 288

    # Contamos las pérdidas de cada estación usando su secuencia original
    losses = 0
    i = 0
    while i < size:
        station = scenario["stations"][i]
        station_id = station["station_id"]
        readings = episode.readings[station_id]

        emitted = 0
        seq = 0
        while seq < 288:
            record = episode.truth[i * 288 + seq]
            assert record["station_id"] == station_id
            assert record["seq"] == seq
            assert record["timestamp"] == seq * 300

            if record["label"] == "dropout":
                assert station["sensor_class"] == "citizen"
                assert record["reported"] is None
                losses += 1
            else:
                assert readings[emitted] == {
                    "station_id": station_id,
                    "seq": seq,
                    "timestamp": seq * 300,
                    **record["reported"],
                }
                emitted += 1

            seq += 1

        assert emitted == len(readings)
        i += 1

    assert losses == expected_losses
