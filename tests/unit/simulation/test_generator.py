from copy import deepcopy
from math import exp

import pytest

from rioabierto.simulation.generator import generate_episode
from rioabierto.simulation.river import true_concentration
from rioabierto.simulation.sensors import measure, sensor_noise


def test_nominal_pulse_at_every_station(base_scenario):

    # Dejamos solo el modelo físico para comprobar la ecuación de la sección 4.2
    scenario = deepcopy(base_scenario)
    river = scenario["river"]
    river["segment_variability"]["log_velocity_stddev"] = 0
    river["segment_variability"]["log_attenuation_stddev"] = 0
    river["ph"]["diurnal_cycle"]["amplitude"] = 0

    classes = scenario["sensor_classes"]
    classes["citizen"]["faults"]["probability_per_episode"] = 0
    classes["citizen"]["dropout_probability_per_sample"] = 0
    sensors = list(classes.values())
    i = 0
    while i < len(sensors):
        sensors[i]["noise_stddev"] = {"mn_mg_per_l": 0, "cu_mg_per_l": 0, "ph": 0}
        i += 1

    episode = generate_episode(scenario, seed=42)

    # Desde el inicio de la subida contamos intervalos de cinco minutos
    # A las seis horas ya pasaron dos horas de decaimiento
    phases = [(-1, 0), (0, 0), (6, 0.5), (12, 1), (48, 1), (72, exp(-1))]
    i = 0
    while i < len(scenario["stations"]):
        station = scenario["stations"][i]
        km = station["position_km"]
        start = round((2 + km / 6) * 12)
        readings = episode.readings[station["station_id"]]
        assert len(readings) == 288

        j = 0
        while j < len(phases):
            offset, intensity = phases[j]
            reading = readings[start + offset]
            assert reading["timestamp"] == (start + offset) * 300
            assert reading["mn"] == pytest.approx(0.02 + 7 * exp(-0.03 * km) * intensity)
            assert reading["cu"] == pytest.approx(0.005 + 1.2 * exp(-0.06 * km) * intensity)
            assert reading["ph"] == pytest.approx(7.8 - 3 * exp(-0.04 * km) * intensity)
            j += 1

        i += 1


def test_base_episode(base_episode):

    assert base_episode.seed == 42
    assert len(base_episode.segments) == 9
    assert len(base_episode.readings) == 10
    assert len(base_episode.truth) == 2880

    # S5 es institucional, así que debe emitir las 288 muestras del día
    readings = base_episode.readings["S5"]
    assert len(readings) == 288
    assert readings[0]["timestamp"] == 0
    assert readings[-1]["timestamp"] == 23 * 3600 + 55 * 60


def test_readings_match_evaluation_records(base_episode):

    fields = {"station_id", "seq", "timestamp", "mn", "cu", "ph"}
    emitted = {}

    i = 0
    while i < 10:
        station_id = f"S{i}"
        readings = base_episode.readings[station_id]
        j = 0
        while j < len(readings):
            reading = readings[j]
            assert set(reading) == fields
            assert reading["station_id"] == station_id
            assert reading["timestamp"] == reading["seq"] * 300
            emitted[station_id, reading["seq"]] = reading
            j += 1
        i += 1

    assert len(emitted) == 2846

    i = 0
    while i < len(base_episode.truth):
        record = base_episode.truth[i]
        key = (record["station_id"], record["seq"])
        assert record["seq"] == i % 288
        assert record["timestamp"] == record["seq"] * 300

        if record["label"] == "dropout":
            assert record["reported"] is None
            assert key not in emitted
        else:
            reading = emitted.pop(key)
            assert reading["mn"] == record["reported"]["mn"]
            assert reading["cu"] == record["reported"]["cu"]
            assert reading["ph"] == record["reported"]["ph"]

        i += 1

    assert not emitted


def test_s5_uses_shared_river_and_sensor_noise(base_scenario, base_episode):

    # Las 08:00 corresponden a la muestra 96 de S5
    s5 = base_scenario["stations"][5]
    values = true_concentration(
        8, s5["position_km"], base_scenario["river"], segments=base_episode.segments,
    )
    noise = sensor_noise(s5, base_scenario["sensor_classes"], seed=42, seq=96)
    expected = measure(values, noise)

    assert base_episode.readings["S5"][96] == {
        "station_id": "S5", "seq": 96, "timestamp": 28800, **expected,
    }


def test_dropout_keeps_the_gap(base_episode):

    # Con esta semilla S1 pierde la muestra 98 y pasa de la 97 a la 99
    readings = base_episode.readings["S1"]
    assert readings[97]["seq"] == 97
    assert readings[98]["seq"] == 99
    assert readings[98]["timestamp"] - readings[97]["timestamp"] == 600


def test_freeze_only_repeats_sensor_values(base_episode):

    # En S9 el congelamiento empieza a las 06:25 y termina a las 09:25
    readings = base_episode.readings["S9"]
    by_seq = {}

    i = 0
    while i < len(readings):
        reading = readings[i]
        by_seq[reading["seq"]] = (reading["mn"], reading["cu"], reading["ph"])
        i += 1

    i = 77
    while i < 113:
        assert by_seq[i] == by_seq[76]
        i += 1

    assert by_seq[113] != by_seq[76]


def test_reproducible_episode(base_scenario, base_episode):

    scenario = deepcopy(base_scenario)
    scenario["stations"].reverse()
    scenario["time"]["time_scale"] = 3000
    original = deepcopy(scenario)

    assert generate_episode(scenario, seed=42) == base_episode
    assert scenario == original
    assert generate_episode(scenario, seed=43).readings != base_episode.readings


def test_short_episode_with_all_citizen_samples_lost(base_scenario):

    scenario = deepcopy(base_scenario)
    scenario["time"]["duration_hours"] = 0.5
    scenario["time"]["sample_interval_minutes"] = 10
    scenario["sensor_classes"]["citizen"]["dropout_probability_per_sample"] = 1
    episode = generate_episode(scenario, seed=42)

    assert len(episode.truth) == 30
    assert episode.readings["S1"] == []
    assert len(episode.readings["S0"]) == 3
    assert episode.readings["S0"][-1]["timestamp"] == 1200


def test_duplicate_station_id(base_scenario):

    scenario = deepcopy(base_scenario)
    scenario["stations"][1]["station_id"] = "S0"

    with pytest.raises(ValueError, match="S0"):
        generate_episode(scenario, seed=42)


@pytest.mark.parametrize(
    ("parameter", "value"),
    [("duration_hours", 0), ("duration_hours", float("inf")), ("sample_interval_minutes", -1)],
)

def test_invalid_episode_time(base_scenario, parameter, value):

    scenario = deepcopy(base_scenario)
    scenario["time"][parameter] = value

    with pytest.raises(ValueError):
        generate_episode(scenario, seed=42)
