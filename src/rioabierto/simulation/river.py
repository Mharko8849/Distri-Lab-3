# Modelo físico del río del enunciado

from math import exp, isfinite, pi, sin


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


def true_concentration(
    time_hours: float,
    distance_km: float,
    river: dict,
) -> dict[str, float]:

    """Calcula Mn y Cu en mg/L y el pH del río antes de aplicar ruido o fallas"""

    # A la misma estación llegan juntos los tres efectos de la descarga
    delay = transport_delay(distance_km, river["velocity_km_per_hour"])
    intensity = event_profile(time_hours - delay, **river["event"])

    mn = river["mn"]
    cu = river["cu"]
    ph = river["ph"]

    # Cada variable pierde intensidad a su propio ritmo a medida que avanza el pulso
    mn_factor = attenuation(distance_km, mn["attenuation_per_km"])
    cu_factor = attenuation(distance_km, cu["attenuation_per_km"])
    ph_factor = attenuation(distance_km, ph["attenuation_per_km"])

    # El pH natural sigue el horario de la estación aunque el pulso aún no haya llegado
    natural_ph = ph_background(time_hours, ph["background"], **ph["diurnal_cycle"])

    return {
        "mn": mn["background_mg_per_l"] + mn["delta_mg_per_l"] * mn_factor * intensity,
        "cu": cu["background_mg_per_l"] + cu["delta_mg_per_l"] * cu_factor * intensity,
        "ph": natural_ph + ph["delta"] * ph_factor * intensity,
    }
