import asyncio
from copy import deepcopy

import pytest

from rioabierto.simulation import clock
from rioabierto.simulation.clock import SimulationClock


class FakeTimer:

    # Avanzamos el tiempo sin esperar casi cinco minutos en cada prueba
    def __init__(self):
        self.now = 0.0
        self.send_time = 0.0
        self.emissions = []

    def monotonic(self):
        return self.now

    async def sleep(self, seconds):
        assert seconds >= 0
        self.now += seconds

    async def emit(self, reading):
        self.emissions.append((reading["seq"], self.now))
        self.now += self.send_time


@pytest.fixture

def timer(monkeypatch):

    timer = FakeTimer()
    monkeypatch.setattr(clock, "monotonic", timer.monotonic)
    monkeypatch.setattr(clock, "sleep", timer.sleep)

    return timer


@pytest.mark.parametrize(
    ("scale", "interval", "block", "duration"),
    [(None, 1, 12, 288), (3000, 0.1, 1.2, 28.8), (6000, 0.05, 0.6, 14.4)],
)

def test_episode_timing(base_scenario, scale, interval, block, duration):

    config = base_scenario["time"].copy()
    simulation = SimulationClock(config, time_scale=scale)

    assert simulation.samples == 288
    assert simulation.real_seconds(simulation.interval_seconds) == pytest.approx(interval)
    assert simulation.real_seconds(simulation.block_seconds) == pytest.approx(block)
    assert simulation.real_seconds(simulation.duration_seconds) == pytest.approx(duration)
    assert config == base_scenario["time"]


def test_short_episode_with_custom_window(base_scenario):

    config = base_scenario["time"].copy()
    config.update(duration_hours=0.5, sample_interval_minutes=7, samples_per_block=3)
    simulation = SimulationClock(config)

    # En media hora caben los minutos 0, 7, 14, 21 y 28
    assert simulation.samples == 5
    assert simulation.block_seconds == 21 * 60
    assert simulation.real_seconds(simulation.duration_seconds) == 6


def test_clock_preserves_gaps_and_readings(base_episode, base_scenario, timer):

    readings = base_episode.readings["S1"]
    original = deepcopy(readings)
    simulation = SimulationClock(base_scenario["time"], time_scale=3000)

    asyncio.run(simulation.play(readings, timer.emit))

    # S1 pierde la muestra 98 y entre las dos emisiones pasan 0,2 segundos
    assert timer.emissions[97] == pytest.approx((97, 9.7))
    assert timer.emissions[98] == pytest.approx((99, 9.9))
    assert len(timer.emissions) == len(readings)
    assert readings == original
    assert timer.now == pytest.approx(28.8)


def test_send_time_does_not_accumulate(base_scenario, timer):

    simulation = SimulationClock(base_scenario["time"])
    timer.send_time = 0.25
    readings = [{"seq": 0, "timestamp": 0}, {"seq": 1, "timestamp": 300}]

    asyncio.run(simulation.play(readings, timer.emit))

    assert timer.emissions == [(0, 0), (1, 1)]
    assert timer.now == 288


def test_clock_catches_up_after_slow_send(base_scenario, timer):

    simulation = SimulationClock(base_scenario["time"])
    timer.send_time = 1.5
    readings = [
        {"seq": 0, "timestamp": 0},
        {"seq": 1, "timestamp": 300},
        {"seq": 4, "timestamp": 1200},
    ]

    asyncio.run(simulation.play(readings, timer.emit))

    assert timer.emissions == [(0, 0), (1, 1.5), (4, 4)]


def test_shared_start_and_missing_first_sample(base_scenario, timer, monkeypatch):

    monkeypatch.setattr(clock, "time", lambda: 1000)
    simulation = SimulationClock(base_scenario["time"])
    readings = [{"seq": 1, "timestamp": 300}]

    asyncio.run(simulation.play(readings, timer.emit, start_at=1005))

    assert timer.emissions == [(1, 6)]
    assert timer.now == 293


def test_empty_series_keeps_episode_duration(base_scenario, timer):

    simulation = SimulationClock(base_scenario["time"])
    asyncio.run(simulation.play([], timer.emit))

    assert timer.emissions == []
    assert timer.now == 288


@pytest.mark.parametrize("scale", [0, -1, float("inf"), float("nan")])

def test_invalid_time_scale(base_scenario, scale):

    with pytest.raises(ValueError):
        SimulationClock(base_scenario["time"], time_scale=scale)


@pytest.mark.parametrize("size", [0, -1, 1.5])

def test_invalid_block_size(base_scenario, size):

    config = base_scenario["time"].copy()
    config["samples_per_block"] = size

    with pytest.raises(ValueError):
        SimulationClock(config)


@pytest.mark.parametrize("timestamp", [-1, 0, 86400, float("nan")])

def test_invalid_reading_time(base_scenario, timer, timestamp):

    simulation = SimulationClock(base_scenario["time"])
    readings = [{"seq": 0, "timestamp": 0}, {"seq": 1, "timestamp": timestamp}]

    with pytest.raises(ValueError):
        asyncio.run(simulation.play(readings, timer.emit))
