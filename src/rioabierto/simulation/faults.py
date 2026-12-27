# Fallas de los sensores ciudadanos

from dataclasses import dataclass
from math import ceil, isclose, isfinite
from random import Random

from .sensors import measure, sensor_noise


@dataclass(frozen=True)
class FaultPlan:

    # La estación mantiene la misma falla durante el episodio
    kind: str
    start_hour: float = 0.0


def ph_drift(
    station: dict,
    sensor_classes: dict,
    *,
    time_hours: float,
    start_hour: float,
) -> float:

    # Solo las estaciones ciudadanas pueden presentar esta falla
    if station["sensor_class"] != "citizen":
        return 0.0

    if not isfinite(time_hours) or not isfinite(start_hour) or start_hour < 0:
        raise ValueError("Las horas deben ser finitas y el inicio de la deriva no puede ser negativo")

    if time_hours <= start_hour:
        return 0.0

    rate = sensor_classes["citizen"]["faults"]["drift"]["ph_per_hour"]

    if not isfinite(rate):
        raise ValueError("La pendiente de la deriva debe ser finita")

    # Aunque se pierda una muestra, el sensor sigue acumulando el sesgo
    elapsed_hours = time_hours - start_hour

    return rate * elapsed_hours


def _freeze_duration(sensor_classes: dict) -> float:

    duration = sensor_classes["citizen"]["faults"]["stuck_at"]["duration_hours"]

    if not isfinite(duration) or duration <= 0:
        raise ValueError("La duración del congelamiento debe ser finita y positiva")

    return duration


def _frozen_values(
    station: dict,
    sensor_classes: dict,
    time_hours: float,
    start_hour: float,
    last_emitted: dict | None,
) -> dict[str, float] | None:

    if station["sensor_class"] != "citizen":
        return None

    if not isfinite(time_hours) or not isfinite(start_hour) or start_hour < 0:
        raise ValueError("Las horas deben ser finitas y el inicio del congelamiento no puede ser negativo")

    # Al convertir minutos a horas, el redondeo puede alargar la falla una muestra
    end_hour = start_hour + _freeze_duration(sensor_classes)
    if time_hours < start_hour or time_hours >= end_hour:
        return None

    if isclose(time_hours, end_hour, rel_tol=0, abs_tol=1e-12):
        return None

    if last_emitted is None:
        raise ValueError("Para congelar el sensor hace falta una lectura emitida antes de la falla")

    # Si se perdió la muestra anterior, usamos la última que sí salió de la estación
    return {
        "mn": last_emitted["mn"],
        "cu": last_emitted["cu"],
        "ph": last_emitted["ph"],
    }


def stuck_at(
    station: dict,
    sensor_classes: dict,
    *,
    time_hours: float,
    start_hour: float,
    reading: dict,
    last_emitted: dict | None,
) -> dict:

    # Partimos de la lectura actual para conservar su hora y su número de secuencia
    result = reading.copy()

    frozen = _frozen_values(station, sensor_classes, time_hours, start_hour, last_emitted)
    if frozen is not None:
        result.update(frozen)

    return result


def spike_multiplier(
    station: dict,
    sensor_classes: dict,
    *,
    seed: int,
    seq: int,
) -> float:

    # Se usa cuando a la estación le tocó la falla de picos para este episodio
    if station["sensor_class"] != "citizen":
        return 1.0

    spikes = sensor_classes["citizen"]["faults"]["spikes"]
    probability = spikes["probability_per_sample"]
    minimum = spikes["error_multiplier_min"]
    maximum = spikes["error_multiplier_max"]

    if not 0 <= probability <= 1:
        raise ValueError("La probabilidad de un pico debe estar entre 0 y 1")

    if not isfinite(minimum) or not isfinite(maximum) or not 1 < minimum <= maximum:
        raise ValueError("Los factores del pico deben ser finitos, mayores que 1 y estar ordenados")

    # Cada muestra tiene su propio sorteo, independiente del ruido del sensor
    rng = Random(f"spike:{seed}:{station['station_id']}:{seq}")

    if rng.random() >= probability:
        return 1.0

    return rng.uniform(minimum, maximum)


def should_drop_sample(
    station: dict,
    sensor_classes: dict,
    *,
    seed: int,
    seq: int,
) -> bool:

    # Cualquier estación ciudadana puede perder una muestra, incluso si funciona bien
    if station["sensor_class"] != "citizen":
        return False

    probability = sensor_classes["citizen"]["dropout_probability_per_sample"]

    if not 0 <= probability <= 1:
        raise ValueError("La probabilidad de perder una muestra debe estar entre 0 y 1")

    # Usamos el número de muestra previsto aunque la anterior se haya perdido
    rng = Random(f"dropout:{seed}:{station['station_id']}:{seq}")

    return rng.random() < probability


def select_fault(station: dict, scenario: dict, *, seed: int) -> FaultPlan | None:

    # Este sorteo se hace una vez por estación, antes de generar sus muestras
    if station["sensor_class"] != "citizen":
        return None

    classes = scenario["sensor_classes"]
    faults = classes["citizen"]["faults"]
    probability = faults["probability_per_episode"]

    if not 0 <= probability <= 1:
        raise ValueError("La probabilidad de falla por episodio debe estar entre 0 y 1")

    rng = Random(f"fault:{seed}:{station['station_id']}")
    if rng.random() >= probability:
        return None

    kind = rng.choice(("drift", "stuck_at", "spikes"))

    # Los picos se sortean muestra a muestra desde el inicio del episodio
    if kind == "spikes":
        return FaultPlan(kind)

    time = scenario["time"]
    interval = time["sample_interval_minutes"]
    duration = time["duration_hours"]

    if not isfinite(interval) or not isfinite(duration) or interval <= 0 or duration <= 0:
        raise ValueError("El intervalo y la duración del episodio deben ser positivos y finitos")

    samples = ceil(duration * 60 / interval)

    if kind == "drift":
        # Dejamos al menos un intervalo para que el sesgo empiece a crecer
        start_seq = rng.randrange(max(1, samples - 1))
    else:
        # Buscamos la primera emisión real por si se perdieron las muestras iniciales
        i = 0
        while i < samples and should_drop_sample(station, classes, seed=seed, seq=i):
            i += 1

        if i + 1 >= samples:
            return None

        frozen_hours = _freeze_duration(classes)
        frozen_samples = ceil(frozen_hours * 60 / interval)

        # En un episodio corto el congelamiento puede continuar hasta el final
        last_start = max(i + 1, samples - frozen_samples)
        start_seq = rng.randint(i + 1, last_start)

    return FaultPlan(kind, start_seq * interval / 60)


def measure_sample(
    station: dict,
    scenario: dict,
    true_values: dict[str, float],
    *,
    seed: int,
    seq: int,
    fault: FaultPlan | None,
    last_emitted: dict | None,
) -> tuple[dict[str, float] | None, str | None]:

    # La etiqueta se guarda aparte para el evaluador, nunca viaja con la lectura
    classes = scenario["sensor_classes"]
    if should_drop_sample(station, classes, seed=seed, seq=seq):
        return None, "dropout"

    time_hours = seq * scenario["time"]["sample_interval_minutes"] / 60
    bias = 0.0
    multiplier = 1.0
    label = None

    if fault is not None and station["sensor_class"] == "citizen":
        if fault.kind == "drift":
            bias = ph_drift(station, classes, time_hours=time_hours, start_hour=fault.start_hour)
            if bias != 0:
                label = "drift"

        elif fault.kind == "spikes":
            multiplier = spike_multiplier(station, classes, seed=seed, seq=seq)
            if multiplier > 1:
                label = "spikes"

        elif fault.kind == "stuck_at":
            frozen = _frozen_values(station, classes, time_hours, fault.start_hour, last_emitted)
            if frozen is not None:
                return frozen, "stuck_at"

        else:
            raise ValueError("Tipo de falla desconocido")

    noise = sensor_noise(station, classes, seed=seed, seq=seq)
    reading = measure(true_values, noise, ph_bias=bias, noise_multiplier=multiplier)

    return reading, label
