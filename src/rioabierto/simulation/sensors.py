# Modelo de medición de los sensores

from math import isfinite
from random import Random


def _noise(key: str, stddev: float) -> float:

    if not isfinite(stddev) or stddev < 0:
        raise ValueError("La desviación estándar del ruido debe ser finita y no negativa")

    rng = Random(key)
    return rng.normalvariate(0, stddev)


def sensor_noise(
    station: dict,
    sensor_classes: dict,
    *,
    seed: int,
    seq: int,
) -> dict[str, float]:

    # Genera el error de cada variable según la clase de la estación

    stddev = sensor_classes[station["sensor_class"]]["noise_stddev"]

    # Si se pierde una muestra, el ruido de las siguientes sigue siendo el mismo
    key = f"sensor:{seed}:{station['station_id']}:{seq}"

    return {
        "mn": _noise(key + ":mn", stddev["mn_mg_per_l"]),
        "cu": _noise(key + ":cu", stddev["cu_mg_per_l"]),
        "ph": _noise(key + ":ph", stddev["ph"]),
    }


def measure(true_values: dict[str, float], noise: dict[str, float]) -> dict[str, float]:

    # Suma el ruido y limita la medición sin modificar los valores reales del río

    mn = true_values["mn"] + noise["mn"]
    cu = true_values["cu"] + noise["cu"]
    ph = true_values["ph"] + noise["ph"]

    if not isfinite(mn) or not isfinite(cu) or not isfinite(ph):
        raise ValueError("Los valores de la medición deben ser finitos")

    # Con poco metal disuelto, el ruido puede dejar la medición por debajo de cero
    return {
        "mn": max(0.0, mn),
        "cu": max(0.0, cu),
        "ph": min(14.0, max(0.0, ph)),
    }
