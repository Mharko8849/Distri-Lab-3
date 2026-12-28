"""Serialización JSON canónica en UTF-8 y funciones hash SHA-256."""

from __future__ import annotations

import hashlib
import json
from math import isfinite
from typing import Any


def normalize_json_value(value: Any) -> Any:
    """Normaliza recursivamente valores JSON y rechaza tipos o números no finitos."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("Los números flotantes en JSON canónico deben ser finitos")
        return 0.0 if value == 0.0 else value
    if isinstance(value, (list, tuple)):
        return [normalize_json_value(item) for item in value]
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Las claves de un objeto JSON deben ser cadenas")
            normalized[key] = normalize_json_value(item)
        return normalized
    raise TypeError(f"Tipo no soportado en serialización canónica: {type(value).__name__}")


def canonical_bytes(obj: Any) -> bytes:
    """Convierte un objeto JSON a su representación canónica en bytes UTF-8."""
    normalized = normalize_json_value(obj)
    serialized = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return serialized.encode("utf-8")


def sha256_bytes(data: bytes) -> bytes:
    """Devuelve el digest SHA-256 crudo de 32 bytes."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data debe ser bytes o bytearray")
    return hashlib.sha256(data).digest()


def sha256_hex(data: bytes) -> str:
    """Devuelve el digest SHA-256 como 64 dígitos hexadecimales en minúsculas."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data debe ser bytes o bytearray")
    return hashlib.sha256(data).hexdigest()


def canonical_hash(obj: Any) -> str:
    """Calcula el hash SHA-256 en hexadecimal sobre la serialización canónica."""
    return sha256_hex(canonical_bytes(obj))
