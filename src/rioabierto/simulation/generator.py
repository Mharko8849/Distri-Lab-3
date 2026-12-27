# Generación de las series de un episodio del río

from dataclasses import dataclass
from math import ceil, isfinite
from operator import itemgetter

from .faults import FaultPlan, measure_sample, select_fault
from .river import RiverSegment, generate_segments, true_concentration


@dataclass
class Episode:

    # Cada estación recibe únicamente su propia serie de lecturas
    readings: dict[str, list[dict]]
    truth: list[dict]
    seed: int
    segments: list[RiverSegment]
    faults: dict[str, FaultPlan | None]


def generate_episode(scenario: dict, seed: int) -> Episode:

    time = scenario["time"]
    duration = time["duration_hours"]
    interval = time["sample_interval_minutes"]

    if not isfinite(duration) or duration <= 0:
        raise ValueError("La duración del episodio debe ser finita y positiva")

    if not isfinite(interval) or interval <= 0:
        raise ValueError("El intervalo de muestreo debe ser finito y positivo")

    # La primera muestra es a las 00:00 y el final del episodio queda fuera
    samples = ceil(duration * 60 / interval)
    stations = sorted(scenario["stations"], key=itemgetter("position_km"))
    segments = generate_segments(scenario, seed)

    readings = {}
    truth = []
    faults = {}

    i = 0
    while i < len(stations):
        station = stations[i]
        station_id = station["station_id"]

        if station_id in readings:
            raise ValueError(f"El identificador de estación {station_id} está repetido")

        readings[station_id] = []
        faults[station_id] = select_fault(station, scenario, seed=seed)
        last_emitted = None

        seq = 0
        while seq < samples:
            minutes = seq * interval
            true_values = true_concentration(
                minutes / 60, station["position_km"], scenario["river"], segments=segments,
            )

            reported, label = measure_sample(
                station, scenario, true_values, seed=seed, seq=seq,
                fault=faults[station_id], last_emitted=last_emitted,
            )

            # El modelo usa horas y la lectura lleva los segundos desde el inicio
            sample = {
                "station_id": station_id,
                "seq": seq,
                "timestamp": minutes * 60,
            }

            if reported is not None:
                readings[station_id].append({**sample, **reported})
                last_emitted = reported

            # Si se pierde la muestra, el evaluador igual necesita saber qué pasó
            truth.append({
                **sample,
                "true_values": true_values,
                "reported": reported,
                "label": label,
            })

            seq += 1

        i += 1

    return Episode(readings=readings, truth=truth, seed=seed, segments=segments, faults=faults)
