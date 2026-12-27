from copy import deepcopy

import pytest

from rioabierto.simulation.faults import (
    FaultPlan,
    measure_sample,
    ph_drift,
    select_fault,
    should_drop_sample,
    spike_multiplier,
    stuck_at,
)
from rioabierto.simulation.sensors import measure, sensor_noise


@pytest.mark.parametrize(
    ("time_hours", "expected_bias"),
    [
        (7.5, 0.0),
        (8, 0.0),
        (8 + 5 / 60, 0.0025),
        (8.5, 0.015),
        (10, 0.06),
    ],
)

def test_ph_drift_over_time(base_scenario, time_hours, expected_bias):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]

    bias = ph_drift(station, classes, time_hours=time_hours, start_hour=8)

    assert bias == pytest.approx(expected_bias)


@pytest.mark.parametrize("sensor_class", ["mining", "institutional"])

def test_ph_drift_only_affects_citizens(base_scenario, sensor_class):

    station = {"sensor_class": sensor_class}
    classes = base_scenario["sensor_classes"]

    assert ph_drift(station, classes, time_hours=10, start_hour=8) == 0


def test_ph_drift_uses_configured_rate(base_scenario):

    station = base_scenario["stations"][1]
    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["faults"]["drift"]["ph_per_hour"] = 0.05

    assert ph_drift(station, classes, time_hours=10, start_hour=8) == pytest.approx(0.1)


def test_ph_drift_with_noise(base_scenario):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]
    bias = ph_drift(station, classes, time_hours=10, start_hour=8)

    values = {"mn": 0.02, "cu": 0.005, "ph": 7.8}
    noise = {"mn": 0.01, "cu": 0.002, "ph": -0.02}
    reading = measure(values, noise, ph_bias=bias)

    assert reading == pytest.approx({"mn": 0.03, "cu": 0.007, "ph": 7.84})
    assert values["ph"] == 7.8


@pytest.mark.parametrize(
    ("ph", "ph_noise", "expected"),
    [(13.98, 0, 14), (0.01, -0.04, 0.03)],
)

def test_ph_drift_before_limits(ph, ph_noise, expected):

    values = {"mn": 0.02, "cu": 0.005, "ph": ph}
    noise = {"mn": 0, "cu": 0, "ph": ph_noise}

    reading = measure(values, noise, ph_bias=0.06)

    assert reading["ph"] == pytest.approx(expected)


@pytest.mark.parametrize(
    ("time_hours", "start_hour"),
    [(10, -1), (float("nan"), 8), (10, float("inf"))],
)

def test_ph_drift_invalid_time(base_scenario, time_hours, start_hour):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]

    with pytest.raises(ValueError):
        ph_drift(station, classes, time_hours=time_hours, start_hour=start_hour)


def test_stuck_at_three_hours(base_scenario):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]
    interval = base_scenario["time"]["sample_interval_minutes"]

    last_emitted = None
    frozen_count = 0

    # Empezamos a las 07:50 y simulamos que la muestra de las 07:55 se perdió
    i = 94
    while i <= 132:
        if i == 95:
            i += 1
            continue

        reading = {
            "seq": i,
            "timestamp": i * interval * 60,
            "mn": i / 100,
            "cu": i / 1000,
            "ph": 7.8,
        }

        result = stuck_at(
            station, classes, time_hours=i * interval / 60, start_hour=8,
            reading=reading, last_emitted=last_emitted,
        )

        if 96 <= i < 132:
            assert result["mn"] == 0.94
            assert result["cu"] == 0.094
            assert result["seq"] == i
            assert result["timestamp"] == i * interval * 60
            frozen_count += 1
        else:
            # A las 11:00 el sensor vuelve a informar la medición actual
            assert result == reading

        last_emitted = result
        i += 1

    assert frozen_count == 36


def test_stuck_at_recovery_at_every_start_time(base_scenario):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]
    previous = {"mn": 0.02, "cu": 0.005, "ph": 7.8}
    current = {"mn": 1.2, "cu": 0.3, "ph": 6.2}

    # En un día hay 288 intervalos y la falla dura 36 de ellos
    i = 1
    while i + 36 <= 288:
        last_frozen = stuck_at(
            station, classes, time_hours=(i + 35) / 12, start_hour=i / 12,
            reading=current, last_emitted=previous,
        )
        recovered = stuck_at(
            station, classes, time_hours=(i + 36) / 12, start_hour=i / 12,
            reading=current, last_emitted=previous,
        )

        assert last_frozen == previous
        assert recovered == current
        i += 1


def test_stuck_at_preserves_original_readings(base_scenario):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]
    previous = {"mn": 0.02, "cu": 0.005, "ph": 7.8}
    current = {"mn": 1.2, "cu": 0.3, "ph": 6.2}

    result = stuck_at(
        station, classes, time_hours=8, start_hour=8,
        reading=current, last_emitted=previous,
    )

    assert result == previous
    assert result is not previous
    assert current == {"mn": 1.2, "cu": 0.3, "ph": 6.2}


@pytest.mark.parametrize("sensor_class", ["mining", "institutional"])

def test_stuck_at_only_affects_citizens(base_scenario, sensor_class):

    station = {"sensor_class": sensor_class}
    classes = base_scenario["sensor_classes"]
    current = {"mn": 1.2, "cu": 0.3, "ph": 6.2}

    result = stuck_at(
        station, classes, time_hours=9, start_hour=8,
        reading=current, last_emitted=None,
    )

    assert result == current


def test_stuck_at_configured_duration(base_scenario):

    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["faults"]["stuck_at"]["duration_hours"] = 0.5
    station = base_scenario["stations"][1]
    current = {"mn": 1.2, "cu": 0.3, "ph": 6.2}

    result = stuck_at(
        station, classes, time_hours=8.5, start_hour=8,
        reading=current, last_emitted=None,
    )

    assert result == current


def test_stuck_at_needs_previous_reading(base_scenario):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]
    current = {"mn": 1.2, "cu": 0.3, "ph": 6.2}

    with pytest.raises(ValueError, match="lectura emitida"):
        stuck_at(
            station, classes, time_hours=8, start_hour=8,
            reading=current, last_emitted=None,
        )


def test_spike_only_multiplies_noise(base_scenario):

    station = base_scenario["stations"][1]
    classes = deepcopy(base_scenario["sensor_classes"])
    spikes = classes["citizen"]["faults"]["spikes"]

    # Le forzamos un pico de 10 para saber exactamente cuánto debería medir el sensor
    spikes["probability_per_sample"] = 1
    spikes["error_multiplier_min"] = 10
    spikes["error_multiplier_max"] = 10

    factor = spike_multiplier(station, classes, seed=42, seq=96)
    values = {"mn": 1.0, "cu": 0.2, "ph": 7.5}
    noise = {"mn": -0.03, "cu": 0.005, "ph": 0.02}
    reading = measure(values, noise, noise_multiplier=factor)

    assert reading == pytest.approx({"mn": 0.7, "cu": 0.25, "ph": 7.7})
    assert values == {"mn": 1.0, "cu": 0.2, "ph": 7.5}
    assert noise == {"mn": -0.03, "cu": 0.005, "ph": 0.02}


def test_spike_before_physical_limits():

    values = {"mn": 0.02, "cu": 0.005, "ph": 13.5}
    noise = {"mn": -0.01, "cu": -0.001, "ph": 0.1}

    reading = measure(values, noise, noise_multiplier=10)

    assert reading == {"mn": 0, "cu": 0, "ph": 14}


def test_spike_zero_probability(base_scenario):

    station = base_scenario["stations"][1]
    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["faults"]["spikes"]["probability_per_sample"] = 0

    assert spike_multiplier(station, classes, seed=42, seq=96) == 1


@pytest.mark.parametrize("sensor_class", ["mining", "institutional"])

def test_spike_only_affects_citizens(base_scenario, sensor_class):

    station = {"sensor_class": sensor_class}
    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["faults"]["spikes"]["probability_per_sample"] = 1

    assert spike_multiplier(station, classes, seed=42, seq=96) == 1


def test_spike_reproducibility(base_scenario):

    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["faults"]["spikes"]["probability_per_sample"] = 1
    s1 = base_scenario["stations"][1]
    s3 = base_scenario["stations"][3]

    factor = spike_multiplier(s1, classes, seed=42, seq=96)

    assert 8 <= factor <= 12
    assert factor != spike_multiplier(s1, classes, seed=43, seq=96)
    assert factor != spike_multiplier(s1, classes, seed=42, seq=97)
    assert factor != spike_multiplier(s3, classes, seed=42, seq=96)
    assert factor == spike_multiplier(s1, classes, seed=42, seq=96)


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("probability_per_sample", -0.01),
        ("probability_per_sample", 1.1),
        ("error_multiplier_min", 0),
        ("error_multiplier_max", 7),
        ("error_multiplier_max", float("inf")),
    ],
)

def test_invalid_spike_config(base_scenario, parameter, value):

    station = base_scenario["stations"][1]
    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["faults"]["spikes"][parameter] = value

    with pytest.raises(ValueError):
        spike_multiplier(station, classes, seed=42, seq=96)


@pytest.mark.parametrize(("probability", "expected"), [(0, False), (1, True)])

def test_dropout_probability_limits(base_scenario, probability, expected):

    station = base_scenario["stations"][1]
    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["dropout_probability_per_sample"] = probability

    assert should_drop_sample(station, classes, seed=42, seq=0) is expected


@pytest.mark.parametrize("sensor_class", ["mining", "institutional"])

def test_dropout_only_affects_citizens(base_scenario, sensor_class):

    station = {"sensor_class": sensor_class}
    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["dropout_probability_per_sample"] = 1

    assert not should_drop_sample(station, classes, seed=42, seq=0)


def test_dropout_independent_of_other_faults(base_scenario):

    station = base_scenario["stations"][1]
    classes = base_scenario["sensor_classes"]
    without_faults = deepcopy(classes)
    without_faults["citizen"]["faults"]["probability_per_episode"] = 0

    # Con la misma semilla se pierden las mismas muestras aunque cambiemos el orden
    lost = []
    i = 0
    while i < 288:
        if should_drop_sample(station, classes, seed=42, seq=i):
            lost.append(i)
        i += 1

    assert 0 < len(lost) < 288

    i = 287
    while i >= 0:
        assert should_drop_sample(station, without_faults, seed=42, seq=i) == (i in lost)
        i -= 1


def test_dropout_before_and_during_stuck_at(base_scenario):

    # Con semilla 42, S4 pierde las muestras de las 07:55 y las 09:50
    station = base_scenario["stations"][4]
    classes = base_scenario["sensor_classes"]
    last_emitted = None
    emitted = []

    i = 94
    while i <= 132:
        if not should_drop_sample(station, classes, seed=42, seq=i):
            reading = {"seq": i, "timestamp": i * 300, "mn": i / 100, "cu": 0.02, "ph": 7.5}
            last_emitted = stuck_at(
                station, classes, time_hours=i / 12, start_hour=8,
                reading=reading, last_emitted=last_emitted,
            )
            emitted.append(last_emitted)

        i += 1

    # A las 08:00 repite el valor de las 07:50 y conserva la secuencia que le toca
    assert emitted[1]["seq"] == 96
    assert emitted[1]["timestamp"] == 8 * 3600
    assert emitted[1]["mn"] == 0.94

    # La pérdida dentro de la falla no retrasa la recuperación de las 11:00
    assert len(emitted) == 37
    assert emitted[-2]["mn"] == 0.94
    assert emitted[-1]["seq"] == 132
    assert emitted[-1]["mn"] == 1.32


@pytest.mark.parametrize("probability", [-0.01, 1.1, float("nan")])

def test_invalid_dropout_probability(base_scenario, probability):

    station = base_scenario["stations"][1]
    classes = deepcopy(base_scenario["sensor_classes"])
    classes["citizen"]["dropout_probability_per_sample"] = probability

    with pytest.raises(ValueError):
        should_drop_sample(station, classes, seed=42, seq=0)


@pytest.mark.parametrize("sensor_class", ["mining", "institutional"])

def test_no_episode_fault_for_non_citizens(base_scenario, sensor_class):

    station = {"sensor_class": sensor_class}
    assert select_fault(station, base_scenario, seed=42) is None


def test_episode_without_faults_can_still_lose_samples(base_scenario):

    scenario = deepcopy(base_scenario)
    station = scenario["stations"][1]
    citizen = scenario["sensor_classes"]["citizen"]
    citizen["faults"]["probability_per_episode"] = 0
    citizen["dropout_probability_per_sample"] = 1

    fault = select_fault(station, scenario, seed=42)
    assert fault is None

    reading, label = measure_sample(
        station, scenario, {"mn": 1, "cu": 0.2, "ph": 7.5},
        seed=42, seq=0, fault=fault, last_emitted=None,
    )
    assert reading is None
    assert label == "dropout"


def test_episode_selection_reproducible(base_scenario):

    scenario = deepcopy(base_scenario)
    station = scenario["stations"][1]
    scenario["sensor_classes"]["citizen"]["faults"]["probability_per_episode"] = 1
    kinds = set()

    i = 0
    while i < 30:
        plan = select_fault(station, scenario, seed=i)
        assert plan == select_fault(station, scenario, seed=i)
        assert 0 <= plan.start_hour < 24

        if plan.kind == "stuck_at":
            assert 0 < plan.start_hour <= 21

        kinds.add(plan.kind)
        i += 1

    assert kinds == {"drift", "stuck_at", "spikes"}


@pytest.mark.parametrize("probability", [-0.1, 1.1, float("nan")])

def test_invalid_episode_probability(base_scenario, probability):

    scenario = deepcopy(base_scenario)
    scenario["sensor_classes"]["citizen"]["faults"]["probability_per_episode"] = probability

    with pytest.raises(ValueError):
        select_fault(scenario["stations"][1], scenario, seed=42)


def test_episode_freeze_needs_an_emission(base_scenario):

    scenario = deepcopy(base_scenario)
    station = scenario["stations"][1]
    citizen = scenario["sensor_classes"]["citizen"]
    citizen["faults"]["probability_per_episode"] = 1
    scenario["time"]["duration_hours"] = 1

    # Con esta semilla le toca congelamiento a S1 en un episodio corto
    plan = select_fault(station, scenario, seed=1)
    assert plan == FaultPlan("stuck_at", 5 / 60)

    citizen["dropout_probability_per_sample"] = 1
    assert select_fault(station, scenario, seed=1) is None


@pytest.mark.parametrize("kind", ["drift", "stuck_at", "spikes"])

def test_dropout_independent_of_episode_plan(base_scenario, kind):

    station = base_scenario["stations"][4]
    values = {"mn": 1.0, "cu": 0.2, "ph": 7.5}
    plan = FaultPlan(kind)

    # La muestra 95 de S4 se pierde con esta semilla, sin importar la falla asignada
    reading, label = measure_sample(
        station, base_scenario, values, seed=42, seq=95, fault=plan, last_emitted=values,
    )

    assert reading is None
    assert label == "dropout"


def test_episode_drift_only_labels_affected_samples(base_scenario):

    station = base_scenario["stations"][1]
    values = {"mn": 1.0, "cu": 0.2, "ph": 7.5}
    plan = FaultPlan("drift", start_hour=8)

    i = 96
    while i <= 97:
        reading, label = measure_sample(
            station, base_scenario, values, seed=42, seq=i, fault=plan, last_emitted=None,
        )
        noise = sensor_noise(station, base_scenario["sensor_classes"], seed=42, seq=i)
        expected = measure(values, noise)

        if i == 96:
            assert label is None
        else:
            expected["ph"] += 0.0025
            assert label == "drift"

        assert reading == pytest.approx(expected)
        i += 1


def test_episode_freeze_and_recovery(base_scenario):

    station = base_scenario["stations"][4]
    values = {"mn": 1.0, "cu": 0.2, "ph": 7.5}
    plan = FaultPlan("stuck_at", start_hour=8)
    last_emitted = None
    frozen_count = 0

    i = 94
    while i <= 132:
        reading, label = measure_sample(
            station, base_scenario, values, seed=42, seq=i, fault=plan, last_emitted=last_emitted,
        )

        if i in (95, 118):
            assert (reading, label) == (None, "dropout")
        elif 96 <= i < 132:
            assert label == "stuck_at"
            assert reading == last_emitted
            frozen_count += 1
        else:
            noise = sensor_noise(station, base_scenario["sensor_classes"], seed=42, seq=i)
            assert reading == measure(values, noise)
            assert label is None

        if reading is not None:
            last_emitted = reading
        i += 1

    # El congelamiento duró 36 intervalos, pero se perdió una de esas muestras
    assert frozen_count == 35


@pytest.mark.parametrize("probability", [0, 1])

def test_episode_spikes_only_label_actual_peaks(base_scenario, probability):

    scenario = deepcopy(base_scenario)
    classes = scenario["sensor_classes"]
    station = scenario["stations"][1]
    classes["citizen"]["faults"]["spikes"]["probability_per_sample"] = probability
    values = {"mn": 1.0, "cu": 0.2, "ph": 7.5}

    reading, label = measure_sample(
        station, scenario, values, seed=42, seq=0, fault=FaultPlan("spikes"), last_emitted=None,
    )

    noise = sensor_noise(station, classes, seed=42, seq=0)
    multiplier = spike_multiplier(station, classes, seed=42, seq=0)
    assert reading == measure(values, noise, noise_multiplier=multiplier)
    assert label == ("spikes" if probability == 1 else None)
