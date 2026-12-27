"""Claves y firmas digitales Ed25519 para lecturas y votos de bloque."""

from __future__ import annotations

import hashlib
import re
from math import isfinite

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from .canonical import canonical_bytes

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX128_RE = re.compile(r"^[0-9a-f]{128}$")
READING_FIELDS = ("station_id", "seq", "timestamp", "mn", "cu", "ph")
READING_FIELD_SET = frozenset(READING_FIELDS)


def is_hex64(value: object) -> bool:
    """Indica si el valor es una cadena de 64 dígitos hexadecimales en minúsculas."""
    return isinstance(value, str) and HEX64_RE.fullmatch(value) is not None


def is_hex128(value: object) -> bool:
    """Indica si el valor es una cadena de 128 dígitos hexadecimales en minúsculas."""
    return isinstance(value, str) and HEX128_RE.fullmatch(value) is not None


def _load_private_key(private_hex: str) -> Ed25519PrivateKey:
    if not is_hex64(private_hex):
        raise ValueError("La clave privada debe tener 64 dígitos hexadecimales en minúsculas")
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_hex))


def _load_public_key(public_hex: str) -> Ed25519PublicKey:
    if not is_hex64(public_hex):
        raise ValueError("La clave pública debe tener 64 dígitos hexadecimales en minúsculas")
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex))


def generate_keypair() -> tuple[str, str]:
    """Genera un par (clave_privada_hex, clave_pública_hex) Ed25519 aleatorio."""
    private_key = Ed25519PrivateKey.generate()
    private_raw = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    public_raw = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private_raw.hex(), public_raw.hex()


def derive_keypair(seed: int, node_id: str) -> tuple[str, str]:
    """Deriva de forma determinista un par de claves Ed25519 desde semilla e ID de nodo."""
    if type(seed) is not int:
        raise ValueError("seed debe ser un entero")
    if not isinstance(node_id, str) or not node_id.strip():
        raise ValueError("node_id debe ser una cadena no vacía")
    material = f"rioabierto:ed25519:{seed}:{node_id}".encode("utf-8")
    private_raw = hashlib.sha256(material).digest()
    private_key = Ed25519PrivateKey.from_private_bytes(private_raw)
    public_raw = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private_raw.hex(), public_raw.hex()


def public_key_from_private(private_hex: str) -> str:
    """Obtiene la clave pública hexadecimal correspondiente a una clave privada."""
    private_key = _load_private_key(private_hex)
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


def sign_bytes(data: bytes, private_hex: str) -> str:
    """Firma bytes arbitrarios con Ed25519 y devuelve 128 dígitos hexadecimales."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data debe ser bytes o bytearray")
    private_key = _load_private_key(private_hex)
    return private_key.sign(bytes(data)).hex()


def verify_bytes(data: bytes, signature_hex: str, public_hex: str) -> bool:
    """Verifica una firma Ed25519; devuelve False ante firma o formato inválido."""
    if not isinstance(data, (bytes, bytearray)):
        return False
    if not is_hex128(signature_hex) or not is_hex64(public_hex):
        return False
    try:
        public_key = _load_public_key(public_hex)
        public_key.verify(bytes.fromhex(signature_hex), bytes(data))
    except (InvalidSignature, ValueError):
        return False
    return True


def _is_finite_number(value: object) -> bool:
    return (type(value) is int or type(value) is float) and isfinite(value)


def extract_unsigned_reading(reading: dict) -> dict:
    """Valida los 6 campos físicos de una lectura y devuelve una copia sin firma."""
    if not isinstance(reading, dict):
        raise ValueError("La lectura debe ser un diccionario")
    if set(reading.keys()) != READING_FIELD_SET:
        raise ValueError("La lectura sin firmar debe contener exactamente los 6 campos esperados")

    station_id = reading["station_id"]
    seq = reading["seq"]
    timestamp = reading["timestamp"]
    mn = reading["mn"]
    cu = reading["cu"]
    ph = reading["ph"]

    if not isinstance(station_id, str) or not station_id.strip():
        raise ValueError("station_id debe ser una cadena no vacía")
    if type(seq) is not int or seq < 0:
        raise ValueError("seq debe ser un entero no negativo")
    if not _is_finite_number(timestamp) or timestamp < 0:
        raise ValueError("timestamp debe ser un número finito no negativo")
    if not _is_finite_number(mn) or mn < 0:
        raise ValueError("mn debe ser un número finito no negativo")
    if not _is_finite_number(cu) or cu < 0:
        raise ValueError("cu debe ser un número finito no negativo")
    if not _is_finite_number(ph) or not 0 <= ph <= 14:
        raise ValueError("ph debe ser un número finito entre 0 y 14")

    return {
        "station_id": station_id,
        "seq": seq,
        "timestamp": timestamp,
        "mn": mn,
        "cu": cu,
        "ph": ph,
    }


def sign_reading(reading: dict, private_hex: str) -> dict:
    """Firma una lectura de estación sobre su representación JSON canónica."""
    unsigned = extract_unsigned_reading(reading)
    signature = sign_bytes(canonical_bytes(unsigned), private_hex)
    return {**unsigned, "signature": signature}


def verify_reading_signature(signed_reading: dict, public_hex: str) -> bool:
    """Verifica la estructura y la firma Ed25519 de una lectura firmada."""
    if not isinstance(signed_reading, dict):
        return False
    expected_keys = READING_FIELD_SET | {"signature"}
    if set(signed_reading.keys()) != expected_keys:
        return False
    signature = signed_reading.get("signature")
    if not is_hex128(signature):
        return False
    try:
        unsigned = {field: signed_reading[field] for field in READING_FIELDS}
        unsigned = extract_unsigned_reading(unsigned)
    except ValueError:
        return False
    return verify_bytes(canonical_bytes(unsigned), signature, public_hex)


def sign_block_hash(block_hash: str, private_hex: str) -> str:
    """Firma un hash de cabecera de bloque (64 hex en minúsculas)."""
    if not is_hex64(block_hash):
        raise ValueError("block_hash debe tener 64 dígitos hexadecimales en minúsculas")
    return sign_bytes(block_hash.encode("utf-8"), private_hex)


def verify_block_hash_signature(block_hash: str, signature_hex: str, public_hex: str) -> bool:
    """Verifica la firma de un validador sobre el hash de cabecera de un bloque."""
    if not is_hex64(block_hash):
        return False
    return verify_bytes(block_hash.encode("utf-8"), signature_hex, public_hex)
