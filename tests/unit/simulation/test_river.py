from copy import deepcopy
from math import exp

import pytest

from rioabierto.simulation.river import (
    RiverSegment,
    attenuation,
    event_profile,
    generate_segments,
    ph_background,
    segment_transport,
    transport_delay,
    true_concentration,
)


@pytest.fixture(scope="module")

def base_event(base_scenario):
    return base_scenario["river"]["event"]


@pytest.mark.parametrize(
    ("time_hours", "expected"),
    [
        (-1, 0.0),  # El retardo aguas abajo puede dejar el tiempo en negativo
        (1.5, 0.0),
        (2, 0.0),
        (2.5, 0.5),
        (3, 1.0),
        (4.5, 1.0),
        (6, 1.0),
        (7, exp(-0.5)),
        (8, exp(-1)),
    ],
)

def test_event_profile_base(base_event, time_hours, expected):
    assert event_profile(time_hours, **base_event) == pytest.approx(expected)


def test_event_profile_custom_timing():

    # Con estos parámetros la subida va de 01:00 a 03:00 y la meseta hasta las 04:00
    event = {
        "start_hour": 1,
        "rise_hours": 2,
        "plateau_hours": 1,
        "decay_time_constant_hours": 4,
    }
    assert event_profile(2, **event) == pytest.approx(0.5)
    assert event_profile(3.5, **event) == 1.0
    assert event_profile(8, **event) == pytest.approx(exp(-1))


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("rise_hours", 0),
        ("plateau_hours", -1),
        ("decay_time_constant_hours", 0),
    ],
)

def test_event_profile_invalid_duration(base_event, parameter, value):

    with pytest.raises(ValueError):
        event_profile(2, **{**base_event, parameter: value})


def test_transport_delay_base_stations(base_scenario):

    stations = base_scenario["stations"]
    velocity = base_scenario["river"]["velocity_km_per_hour"]
    expected_minutes = [0, 40, 90, 150, 220, 300, 410, 520, 630, 750]
    assert len(stations) == len(expected_minutes)

    i = 0
    while i < len(stations):
        station = stations[i]
        delay = transport_delay(station["position_km"], velocity)
        assert delay * 60 == pytest.approx(expected_minutes[i]), station["station_id"]
        i += 1


def test_transport_delay_custom_velocity():
    assert transport_delay(30, 12) == pytest.approx(2.5)


@pytest.mark.parametrize(
    ("distance", "velocity"),
    [(-1, 6), (30, 0), (30, -6), (float("nan"), 6), (30, float("inf"))],
)

def test_transport_delay_invalid_inputs(distance, velocity):

    with pytest.raises(ValueError):
        transport_delay(distance, velocity)


@pytest.fixture(scope="module")

def s5(base_scenario):

    stations = base_scenario["stations"]

    i = 0
    while i < len(stations) and stations[i]["station_id"] != "S5":
        i += 1

    assert i < len(stations), "Falta la estación S5 en el escenario base."
    return stations[i]


def test_event_profile_at_s5(base_scenario, base_event, s5):

    delay = transport_delay(s5["position_km"], base_scenario["river"]["velocity_km_per_hour"])
    assert delay == pytest.approx(5)

    # En S5 vemos a las 07:00 lo que ocurrió a las 02:00 en la descarga
    assert event_profile(7 - delay, **base_event) == 0.0
    assert event_profile(7.5 - delay, **base_event) == pytest.approx(0.5)
    assert event_profile(8 - delay, **base_event) == 1.0


@pytest.mark.parametrize(
    ("variable", "expected"),
    [("mn", 0.4066), ("cu", 0.1653), ("ph", 0.3012)],
)

def test_attenuation_at_s5(base_scenario, s5, variable, expected):

    coefficient = base_scenario["river"][variable]["attenuation_per_km"]
    factor = attenuation(s5["position_km"], coefficient)

    # El ejemplo de la sección 4.2 redondea los factores a cuatro decimales
    assert factor == pytest.approx(expected, abs=0.00005)


def test_attenuation_at_source():
    assert attenuation(0, 0.03) == 1.0


def test_attenuation_without_loss():
    assert attenuation(30, 0) == 1.0


@pytest.mark.parametrize(
    ("distance", "coefficient"),
    [(-1, 0.03), (30, -0.03), (float("inf"), 0.03), (30, float("nan"))],
)

def test_attenuation_invalid_inputs(distance, coefficient):
    with pytest.raises(ValueError):
        attenuation(distance, coefficient)


@pytest.mark.parametrize(
    ("time_hours", "expected"),
    [(3, 7.8), (9, 7.65), (15, 7.8), (21, 7.95)],
)

def test_ph_background_base(base_scenario, time_hours, expected):

    ph = base_scenario["river"]["ph"]
    value = ph_background(time_hours, ph["background"], **ph["diurnal_cycle"])

    assert value == pytest.approx(expected)


def test_ph_background_repeats_daily(base_scenario):

    ph = base_scenario["river"]["ph"]
    cycle = ph["diurnal_cycle"]

    today = ph_background(8, ph["background"], **cycle)
    tomorrow = ph_background(8 + 24, ph["background"], **cycle)

    assert tomorrow == pytest.approx(today)


def test_ph_background_without_cycle(base_scenario):

    # Para reproducir el ejemplo de S5, dejamos el pH de fondo fijo en 7,8
    ph = base_scenario["river"]["ph"]
    cycle = ph["diurnal_cycle"].copy()
    cycle["amplitude"] = 0

    assert ph_background(8, ph["background"], **cycle) == 7.8


def test_ph_background_custom_cycle():

    value = ph_background(5, 7.2, amplitude=0.1, period_hours=12, phase_shift_hours=2)

    assert value == pytest.approx(7.3)


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("time_hours", float("nan")),
        ("background", float("inf")),
        ("amplitude", -0.1),
        ("period_hours", 0),
        ("period_hours", -24),
        ("phase_shift_hours", float("inf")),
    ],
)

def test_ph_background_invalid_inputs(base_scenario, parameter, value):

    ph = base_scenario["river"]["ph"]
    inputs = {"time_hours": 8, "background": ph["background"], **ph["diurnal_cycle"]}
    inputs[parameter] = value

    with pytest.raises(ValueError):
        ph_background(**inputs)


def test_true_concentration_s5_example(base_scenario, s5):

    # El ejemplo de la sección 4.2 ignora el ciclo diurno solo para esta comparación
    river = deepcopy(base_scenario["river"])
    river["ph"]["diurnal_cycle"]["amplitude"] = 0

    values = true_concentration(8, s5["position_km"], river)

    assert values["mn"] == pytest.approx(2.87, abs=0.005)
    assert values["cu"] == pytest.approx(0.203, abs=0.0005)
    assert values["ph"] == pytest.approx(6.90, abs=0.005)


def test_true_concentration_s5_diurnal_cycle(base_scenario, s5):

    # A las 09:00 el pulso está en la meseta y el pH natural en su mínimo
    values = true_concentration(9, s5["position_km"], base_scenario["river"])

    assert values["ph"] == pytest.approx(7.65 - 3.0 * exp(-1.2))


def test_true_concentration_base_stations(base_scenario):

    river = base_scenario["river"]
    stations = base_scenario["stations"]
    cycle = river["ph"]["diurnal_cycle"]

    i = 0
    while i < len(stations):
        distance = stations[i]["position_km"]
        arrival = 2 + distance / 6

        # Al empezar la subida aún tenemos los valores de fondo
        start = true_concentration(arrival, distance, river)
        assert start["mn"] == pytest.approx(0.02)
        assert start["cu"] == pytest.approx(0.005)
        assert start["ph"] == pytest.approx(ph_background(arrival, 7.8, **cycle))

        # Una hora después llega la meseta con la atenuación de cada variable
        plateau = true_concentration(arrival + 1, distance, river)
        natural_ph = ph_background(arrival + 1, 7.8, **cycle)
        assert plateau["mn"] == pytest.approx(0.02 + 7.0 * exp(-0.03 * distance))
        assert plateau["cu"] == pytest.approx(0.005 + 1.2 * exp(-0.06 * distance))
        assert plateau["ph"] == pytest.approx(natural_ph - 3.0 * exp(-0.04 * distance))

        i += 1


@pytest.mark.parametrize(
    ("time_hours", "intensity"),
    [(6.5, 0.0), (7.5, 0.5), (13, exp(-1))],
)

def test_true_concentration_s5_pulse(base_scenario, s5, time_hours, intensity):

    river = base_scenario["river"]
    values = true_concentration(time_hours, s5["position_km"], river)
    natural_ph = ph_background(time_hours, 7.8, **river["ph"]["diurnal_cycle"])

    assert values["mn"] == pytest.approx(0.02 + 7.0 * exp(-0.9) * intensity)
    assert values["cu"] == pytest.approx(0.005 + 1.2 * exp(-1.8) * intensity)
    assert values["ph"] == pytest.approx(natural_ph - 3.0 * exp(-1.2) * intensity)


def test_segments_same_seed(base_scenario):

    original = deepcopy(base_scenario)
    segments = generate_segments(base_scenario, seed=42)

    assert len(segments) == 9
    assert segments == generate_segments(base_scenario, seed=42)
    assert segments != generate_segments(base_scenario, seed=43)
    assert base_scenario == original

    i = 0
    while i < len(segments):
        assert segments[i].start_km == base_scenario["stations"][i]["position_km"]
        assert segments[i].end_km == base_scenario["stations"][i + 1]["position_km"]
        i += 1


def test_segments_shared_upstream(base_scenario):

    # Si simulamos solo hasta S5, el río recorrido hasta ahí sigue siendo el mismo
    shorter = deepcopy(base_scenario)
    shorter["stations"] = shorter["stations"][:6]
    shorter["stations"].reverse()

    full_route = generate_segments(base_scenario, seed=42)
    short_route = generate_segments(shorter, seed=42)

    assert short_route == full_route[:5]
    assert segment_transport(30, short_route) == segment_transport(30, full_route)


def test_segments_without_variability(base_scenario):

    scenario = deepcopy(base_scenario)
    river = scenario["river"]
    river["segment_variability"]["log_velocity_stddev"] = 0
    river["segment_variability"]["log_attenuation_stddev"] = 0
    segments = generate_segments(scenario, seed=42)

    i = 0
    while i < len(scenario["stations"]):
        distance = scenario["stations"][i]["position_km"]
        time_hours = 2.5 + distance / 6

        nominal = true_concentration(time_hours, distance, river)
        actual = true_concentration(time_hours, distance, river, segments=segments)
        assert actual == pytest.approx(nominal)
        i += 1


def test_segment_transport_two_speeds():

    # Los primeros 4 km toman una hora y los siguientes 5 km toman dos
    segments = [
        RiverSegment(0, 4, 4, 0.01, 0.02, 0.03),
        RiverSegment(4, 9, 2.5, 0.04, 0.05, 0.06),
    ]

    delay, mn, cu, ph = segment_transport(9, segments)

    assert delay == pytest.approx(3)
    assert mn == pytest.approx(exp(-0.24))
    assert cu == pytest.approx(exp(-0.33))
    assert ph == pytest.approx(exp(-0.42))

    # A los 6,5 km solo llevamos la mitad del segundo tramo
    assert segment_transport(6.5, segments) == pytest.approx(
        (2, exp(-0.14), exp(-0.205), exp(-0.27))
    )


def test_segment_concentration_at_s5(base_scenario, s5):

    river = base_scenario["river"]
    segments = generate_segments(base_scenario, seed=42)
    distance = s5["position_km"]
    delay, mn, cu, ph = segment_transport(distance, segments)

    # Con la variabilidad activa la llegada de la meseta depende de la semilla
    time_hours = 3 + delay
    values = true_concentration(time_hours, distance, river, segments=segments)
    natural_ph = ph_background(time_hours, 7.8, **river["ph"]["diurnal_cycle"])

    assert delay != pytest.approx(5)
    assert values["mn"] == pytest.approx(0.02 + 7.0 * mn)
    assert values["cu"] == pytest.approx(0.005 + 1.2 * cu)
    assert values["ph"] == pytest.approx(natural_ph - 3.0 * ph)


def test_segment_transport_at_source(base_scenario):

    segments = generate_segments(base_scenario, seed=42)
    assert segment_transport(0, segments) == (0, 1, 1, 1)


@pytest.mark.parametrize("distance", [-1, 76])

def test_segment_transport_outside_route(base_scenario, distance):

    segments = generate_segments(base_scenario, seed=42)
    with pytest.raises(ValueError):
        segment_transport(distance, segments)


def test_segments_invalid_variability(base_scenario):

    scenario = deepcopy(base_scenario)
    scenario["river"]["segment_variability"]["log_attenuation_stddev"] = -0.15

    with pytest.raises(ValueError):
        generate_segments(scenario, seed=42)


def test_segments_duplicate_position(base_scenario):

    scenario = deepcopy(base_scenario)
    scenario["stations"][1]["position_km"] = 0

    with pytest.raises(ValueError):
        generate_segments(scenario, seed=42)
