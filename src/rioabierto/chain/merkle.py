"""Árbol de Merkle binario con prefijos 0x00/0x01 y pruebas de inclusión."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from .canonical import canonical_bytes
from .crypto import is_hex64

EMPTY_MERKLE_ROOT = hashlib.sha256(b"").hexdigest()


def leaf_hash(reading: dict) -> bytes:
    """Calcula el hash hoja L_i = SHA-256(0x00 || canonical_bytes(reading))."""
    return hashlib.sha256(b"\x00" + canonical_bytes(reading)).digest()


def parent_hash(left: bytes, right: bytes) -> bytes:
    """Calcula un nodo interno H(0x01 || left || right) de 32 bytes."""
    if not isinstance(left, bytes) or not isinstance(right, bytes) or len(left) != 32 or len(right) != 32:
        raise ValueError("left y right deben ser hashes SHA-256 de 32 bytes")
    return hashlib.sha256(b"\x01" + left + right).digest()


def compute_merkle_root(readings: Sequence[dict]) -> str:
    """Calcula la raíz de Merkle en hexadecimal para una secuencia de lecturas."""
    if not readings:
        return EMPTY_MERKLE_ROOT

    level = [leaf_hash(reading) for reading in readings]
    while len(level) > 1:
        if len(level) % 2 == 1:
            level.append(level[-1])
        level = [parent_hash(level[i], level[i + 1]) for i in range(0, len(level), 2)]
    return level[0].hex()


def build_merkle_proof(readings: Sequence[dict], index: int) -> list[dict]:
    """Construye la prueba de inclusión desde la hoja en `index` hasta la raíz."""
    if type(index) is not int or not 0 <= index < len(readings):
        raise IndexError("El índice de la lectura está fuera de rango")

    level = [leaf_hash(reading) for reading in readings]
    proof: list[dict] = []
    idx = index

    while len(level) > 1:
        if len(level) % 2 == 1:
            level.append(level[-1])
        if idx % 2 == 0:
            sibling = level[idx + 1]
            position = "right"
        else:
            sibling = level[idx - 1]
            position = "left"
        proof.append({"position": position, "hash": sibling.hex()})
        level = [parent_hash(level[i], level[i + 1]) for i in range(0, len(level), 2)]
        idx //= 2

    return proof


def verify_merkle_proof(reading: dict, proof: Sequence[dict], expected_root: str) -> bool:
    """Verifica que `reading` pertenezca al árbol cuya raíz es `expected_root`."""
    if not isinstance(reading, dict) or not is_hex64(expected_root):
        return False
    if not isinstance(proof, Sequence) or isinstance(proof, (str, bytes, bytearray)):
        return False

    try:
        current = leaf_hash(reading)
    except (TypeError, ValueError):
        return False

    for step in proof:
        if not isinstance(step, dict) or set(step.keys()) != {"position", "hash"}:
            return False
        position = step["position"]
        sibling_hex = step["hash"]
        if position not in {"left", "right"} or not is_hex64(sibling_hex):
            return False
        sibling = bytes.fromhex(sibling_hex)
        if position == "left":
            current = parent_hash(sibling, current)
        else:
            current = parent_hash(current, sibling)

    return current.hex() == expected_root
