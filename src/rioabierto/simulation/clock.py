# Reloj de emisión de las estaciones

from asyncio import sleep
from collections.abc import Awaitable, Callable
from math import ceil, isfinite
from time import monotonic, time


def sample_count(time_config: dict) -> int:

    duration = time_config["duration_hours"]
    interval = time_config["sample_interval_minutes"]

    if not isfinite(duration) or duration <= 0:
        raise ValueError("La duración del episodio debe ser finita y positiva")

    if not isfinite(interval) or interval <= 0:
        raise ValueError("El intervalo de muestreo debe ser finito y positivo")

    # Contamos desde las 00:00 sin incluir la primera muestra del día siguiente
    return ceil(duration * 60 / interval)


class SimulationClock:

    def __init__(self, time_config: dict, *, time_scale: float | None = None):

        self.samples = sample_count(time_config)
        self.time_scale = time_config["time_scale"] if time_scale is None else time_scale
        samples_per_block = time_config["samples_per_block"]

        if not isfinite(self.time_scale) or self.time_scale <= 0:
            raise ValueError("La escala de tiempo debe ser finita y positiva")

        if type(samples_per_block) is not int or samples_per_block <= 0:
            raise ValueError("La cantidad de muestras por bloque debe ser un entero positivo")

        # Estas tres duraciones están en segundos simulados
        self.interval_seconds = time_config["sample_interval_minutes"] * 60
        self.block_seconds = self.interval_seconds * samples_per_block
        self.duration_seconds = time_config["duration_hours"] * 3600

    def real_seconds(self, simulated_seconds: float) -> float:

        if not isfinite(simulated_seconds) or simulated_seconds < 0:
            raise ValueError("El tiempo simulado debe ser finito y no negativo")

        return simulated_seconds / self.time_scale

    async def play(
        self,
        readings: list[dict],
        emit: Callable[[dict], Awaitable[None]],
        *,
        start_at: float | None = None,
    ) -> None:

        # Si varias estaciones comparten una hora de inicio, la recibimos en segundos Unix
        origin = monotonic()
        if start_at is not None:
            if not isfinite(start_at):
                raise ValueError("La hora de inicio debe ser finita")

            origin += start_at - time()

        previous = -1
        i = 0
        while i < len(readings):
            reading = readings[i]
            timestamp = reading["timestamp"]

            if timestamp <= previous or timestamp >= self.duration_seconds:
                raise ValueError("Las lecturas deben estar en orden y dentro del episodio")

            # Si se perdió una muestra, el timestamp de la siguiente conserva ese salto
            deadline = origin + self.real_seconds(timestamp)
            await sleep(max(0.0, deadline - monotonic()))
            await emit(reading)

            previous = timestamp
            i += 1

        # El episodio dura lo mismo aunque se pierdan las últimas muestras
        end = origin + self.real_seconds(self.duration_seconds)
        await sleep(max(0.0, end - monotonic()))
