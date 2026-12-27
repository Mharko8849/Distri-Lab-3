# Modelo físico del río del enunciado

from dataclasses import dataclass
from math import exp, isfinite, pi, sin
from operator import itemgetter
from random import Random


def event_profile(
    time_hours: float,
    *,
    start_hour: float,
    rise_hours: float,
    plateau_hours: float,
    decay_time_constant_hours: float,
) -> float:
    
    """
    Calcula la intensidad relativa S(t) de la descarga, entre 0 y 1

    El tiempo se expresa en horas desde el inicio del episodio. Para evaluar
    una estación aguas abajo, se pasa el tiempo con el retardo ya descontado
    """

    if rise_hours <= 0 or decay_time_constant_hours <= 0:
        raise ValueError("La subida y la constante de decaimiento deben ser positivas")
    
    if plateau_hours < 0:
        raise ValueError("La duración de la meseta no puede ser negativa")

    elapsed = time_hours - start_hour
    if elapsed < 0:
        return 0.0

    # A mitad de la subida, la descarga alcanza la mitad de su intensidad
    if elapsed < rise_hours:
        return elapsed / rise_hours

    decay_elapsed = elapsed - rise_hours - plateau_hours
    if decay_elapsed < 0:
        return 1.0

    return exp(-decay_elapsed / decay_time_constant_hours)


def transport_delay(distance_km: float, velocity_km_per_hour: float) -> float:

    # Devuelve en horas cuánto tarda el pulso en recorrer la distancia indicada
    if not isfinite(distance_km) or distance_km < 0:
        raise ValueError("La distancia debe ser finita y no negativa")
    
    if not isfinite(velocity_km_per_hour) or velocity_km_per_hour <= 0:
        raise ValueError("La velocidad de la corriente debe ser finita y positiva")

    # Conservamos las fracciones de hora: hasta S1, por ejemplo, son 40 minutos
    return distance_km / velocity_km_per_hour


def attenuation(distance_km: float, attenuation_per_km: float) -> float:
    
    # Calcula qué fracción del efecto de la descarga queda tras recorrer el río
    if not isfinite(distance_km) or distance_km < 0:
        raise ValueError("La distancia debe ser finita y no negativa")
    
    if not isfinite(attenuation_per_km) or attenuation_per_km < 0:
        raise ValueError("El coeficiente de atenuación debe ser finito y no negativo")

    """En la descarga el factor vale 1. Cuanto mayor sea el coeficiente,
    más rápido se reduce el efecto con la distancia"""
    return exp(-attenuation_per_km * distance_km)


def ph_background(
    time_hours: float,
    background: float,
    *,
    amplitude: float,
    period_hours: float,
    phase_shift_hours: float,
) -> float:

    #Calcula el pH natural del río a la hora de la medición

    if not isfinite(time_hours) or not isfinite(phase_shift_hours):
        raise ValueError("La hora y el desfase deben ser finitos")

    if not isfinite(background):
        raise ValueError("El pH de fondo debe ser finito")

    if not isfinite(amplitude) or amplitude < 0:
        raise ValueError("La amplitud debe ser finita y no negativa")

    if not isfinite(period_hours) or period_hours <= 0:
        raise ValueError("El período debe ser finito y positivo")

    # Usamos la hora de la estación, sin descontar el retardo de la descarga
    angle = 2 * pi * (time_hours - phase_shift_hours) / period_hours

    return background + amplitude * sin(angle)


@dataclass(frozen=True)
class RiverSegment:

    """Condiciones del río entre dos estaciones durante todo el episodio"""

    start_km: float
    end_km: float
    velocity_km_per_hour: float
    mn_per_km: float
    cu_per_km: float
    ph_per_km: float


def _variation(key: str, stddev: float) -> float:

    if not isfinite(stddev) or stddev < 0:
        raise ValueError("La desviación estándar del tramo debe ser finita y no negativa")

    # Cada sorteo tiene su propia semilla y no depende del orden de los demás
    rng = Random(key)
    return exp(rng.normalvariate(0, stddev))


def generate_segments(scenario: dict, seed: int) -> list[RiverSegment]:

    """Genera una sola vez los tramos que compartirán todas las estaciones"""

    stations = sorted(scenario["stations"], key=itemgetter("position_km"))
    river = scenario["river"]
    variability = river["segment_variability"]
    velocity_stddev = variability["log_velocity_stddev"]
    attenuation_stddev = variability["log_attenuation_stddev"]

    if not stations or stations[0]["position_km"] != 0:
        raise ValueError("El recorrido debe empezar en el km 0")

    segments = []
    i = 1
    while i < len(stations):
        upstream = stations[i - 1]
        downstream = stations[i]
        start = upstream["position_km"]
        end = downstream["position_km"]

        if not isfinite(end) or end <= start:
            raise ValueError("Cada tramo debe tener una longitud finita y positiva")

        key = f"river:{seed}:{upstream['station_id']}:{downstream['station_id']}"

        # El agua lleva una sola velocidad, pero cada variable se atenúa a su ritmo
        segment = RiverSegment(
            start_km=start,
            end_km=end,
            velocity_km_per_hour=river["velocity_km_per_hour"] * _variation(key + ":v", velocity_stddev),
            mn_per_km=river["mn"]["attenuation_per_km"] * _variation(key + ":mn", attenuation_stddev),
            cu_per_km=river["cu"]["attenuation_per_km"] * _variation(key + ":cu", attenuation_stddev),
            ph_per_km=river["ph"]["attenuation_per_km"] * _variation(key + ":ph", attenuation_stddev),
        )

        segments.append(segment)
        i += 1

    return segments


def segment_transport(
    distance_km: float,
    segments: list[RiverSegment],
) -> tuple[float, float, float, float]:

    """Devuelve el retardo en horas y los factores acumulados de Mn, Cu y pH"""

    if not isfinite(distance_km) or distance_km < 0:
        raise ValueError("La distancia debe ser finita y no negativa")

    position = 0.0
    delay = 0.0
    mn_factor = 1.0
    cu_factor = 1.0
    ph_factor = 1.0

    i = 0
    while position < distance_km:
        if i >= len(segments):
            raise ValueError("La distancia supera el recorrido de los tramos")

        segment = segments[i]
        if segment.start_km != position or segment.end_km <= position:
            raise ValueError("Los tramos deben ser consecutivos y avanzar aguas abajo")

        # Si la consulta cae dentro del tramo, recorremos solo la parte necesaria
        end = min(distance_km, segment.end_km)
        length = end - position

        # Los tiempos se suman y las fracciones que quedan se multiplican
        delay += transport_delay(length, segment.velocity_km_per_hour)
        mn_factor *= attenuation(length, segment.mn_per_km)
        cu_factor *= attenuation(length, segment.cu_per_km)
        ph_factor *= attenuation(length, segment.ph_per_km)

        position = end
        i += 1

    return delay, mn_factor, cu_factor, ph_factor


def true_concentration(
    time_hours: float,
    distance_km: float,
    river: dict,
    *,
    segments: list[RiverSegment] | None = None,
) -> dict[str, float]:

    """Calcula Mn y Cu en mg/L y el pH del río antes de aplicar ruido o fallas"""

    mn = river["mn"]
    cu = river["cu"]
    ph = river["ph"]

    # Sin tramos mantenemos el modelo nominal del ejemplo de la sección 4.2
    if segments is None:
        delay = transport_delay(distance_km, river["velocity_km_per_hour"])
        mn_factor = attenuation(distance_km, mn["attenuation_per_km"])
        cu_factor = attenuation(distance_km, cu["attenuation_per_km"])
        ph_factor = attenuation(distance_km, ph["attenuation_per_km"])
    else:
        delay, mn_factor, cu_factor, ph_factor = segment_transport(distance_km, segments)

    intensity = event_profile(time_hours - delay, **river["event"])

    # El pH natural sigue el horario de la estación aunque el pulso aún no haya llegado
    natural_ph = ph_background(time_hours, ph["background"], **ph["diurnal_cycle"])

    return {
        "mn": mn["background_mg_per_l"] + mn["delta_mg_per_l"] * mn_factor * intensity,
        "cu": cu["background_mg_per_l"] + cu["delta_mg_per_l"] * cu_factor * intensity,
        "ph": natural_ph + ph["delta"] * ph_factor * intensity,
    }
