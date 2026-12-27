from copy import deepcopy

import pytest

from rioabierto.simulation.river import generate_segments, true_concentration
from rioabierto.simulation.sensors import measure, sensor_noise


@pytest.mark.parametrize(
    ("station_id", "sensor_class", "mn_stddev", "cu_stddev", "ph_stddev"),
    [
        ("S0", "mining", 0.03, 0.01, 0.05),
        ("S1", "citizen", 0.15, 0.05, 0.20),
        ("S2", "institutional", 0.03, 0.01, 0.05),
    ],
)

def test_noise_by_sensor_class(base_scenario, station_id, sensor_class, mn_stddev, cu_stddev, ph_stddev):

    station = {"station_id": station_id, "sensor_class": sensor_class}
    classes = base_scenario["sensor_classes"]
    noise = sensor_noise(station, classes, seed=42, seq=10)

    # Repetimos el mismo sorteo con desviación 1 para comprobar la escala de cada variable
    reference = deepcopy(classes)
    reference[sensor_class]["noise_stddev"] = {"mn_mg_per_l": 1, "cu_mg_per_l": 1, "ph": 1}
    standard = sensor_noise(station, reference, seed=42, seq=10)

    assert noise["mn"] == pytest.approx(standard["mn"] * mn_stddev)
    assert noise["cu"] == pytest.approx(standard["cu"] * cu_stddev)
    assert noise["ph"] == pytest.approx(standard["ph"] * ph_stddev)
    assert len(set(standard.values())) == 3


def test_noise_reproducibility(base_scenario):

    classes = base_scenario["sensor_classes"]
    s1 = base_scenario["stations"][1]
    s3 = base_scenario["stations"][3]

    first = sensor_noise(s1, classes, seed=42, seq=12)

    assert first != sensor_noise(s1, classes, seed=43, seq=12)
    assert first != sensor_noise(s1, classes, seed=42, seq=13)
    assert first != sensor_noise(s3, classes, seed=42, seq=12)
    assert first == sensor_noise(s1, classes, seed=42, seq=12)


def test_measure_without_noise(base_scenario):

    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["noise_stddev"] = {"mn_mg_per_l": 0, "cu_mg_per_l": 0, "ph": 0}
    station = base_scenario["stations"][1]
    values = {"mn": 0.02, "cu": 0.005, "ph": 7.8}

    noise = sensor_noise(station, classes, seed=42, seq=0)

    assert measure(values, noise) == values


def test_measure_preserves_river_values(base_scenario):

    segments = generate_segments(base_scenario, seed=42)
    values = true_concentration(8, 30, base_scenario["river"], segments=segments)
    original = values.copy()
    noise = {"mn": 0.02, "cu": -0.01, "ph": 0.05}

    reading = measure(values, noise)

    assert values == original
    assert reading["mn"] == pytest.approx(original["mn"] + 0.02)
    assert reading["cu"] == pytest.approx(original["cu"] - 0.01)
    assert reading["ph"] == pytest.approx(original["ph"] + 0.05)


@pytest.mark.parametrize(("ph_noise", "expected_ph"), [(-8, 0), (7, 14)])

def test_measure_physical_limits(ph_noise, expected_ph):

    values = {"mn": 0.02, "cu": 0.005, "ph": 7.8}
    noise = {"mn": -0.05, "cu": -0.02, "ph": ph_noise}

    assert measure(values, noise) == {"mn": 0, "cu": 0, "ph": expected_ph}


@pytest.mark.parametrize("stddev", [-0.1, float("nan"), float("inf")])

def test_invalid_noise_stddev(base_scenario, stddev):

    classes = deepcopy(base_scenario["sensor_classes"])
    classes["mining"]["noise_stddev"]["ph"] = stddev

    with pytest.raises(ValueError):
        sensor_noise(base_scenario["stations"][0], classes, seed=42, seq=0)


def test_measure_rejects_nonfinite_values():

    values = {"mn": 0.02, "cu": 0.005, "ph": 7.8}
    noise = {"mn": float("nan"), "cu": 0, "ph": 0}

    with pytest.raises(ValueError):
        measure(values, noise)
