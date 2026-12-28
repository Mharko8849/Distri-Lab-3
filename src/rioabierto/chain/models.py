"""Modelos auxiliares y reglas de quórum/propositor para bloques PoA."""

from __future__ import annotations

from collections.abc import Sequence

GENESIS_PREV_HASH = "0" * 64


def reading_id(reading: dict) -> str:
    """Identificador canónico legible de una lectura: '<station_id>:<seq>'."""
    return f"{reading['station_id']}:{reading['seq']}"


def reading_key(reading: dict) -> tuple[str, int]:
    """Clave única de una lectura dentro de la cadena: (station_id, seq)."""
    return (reading["station_id"], reading["seq"])


def reading_sort_key(reading: dict) -> tuple[float, str, int]:
    """Orden canónico de lecturas dentro de un bloque: (timestamp, station_id, seq)."""
    return (reading["timestamp"], reading["station_id"], reading["seq"])


def quorum_size(validator_count: int) -> int:
    """Calcula el quórum mínimo PoA: floor(2V / 3) + 1."""
    if type(validator_count) is not int or validator_count < 1:
        raise ValueError("validator_count debe ser un entero positivo")
    return (2 * validator_count) // 3 + 1


def proposer_for(validators: Sequence[dict], height: int, round_num: int) -> str:
    """Devuelve el validator_id del propositor para (height, round_num): (h + r) mod V."""
    if not validators:
        raise ValueError("La lista de validadores no puede estar vacía")
    if type(height) is not int or height < 1:
        raise ValueError("height debe ser un entero mayor o igual a 1")
    if type(round_num) is not int or round_num < 0:
        raise ValueError("round_num debe ser un entero no negativo")
    idx = (height + round_num) % len(validators)
    return validators[idx]["validator_id"]
