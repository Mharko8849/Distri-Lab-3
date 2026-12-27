"""Puerto de integración entre Cadena (Rol 3) y Validación Espacial (Rol 4)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from rioabierto.p2p.chain_sync import ChainBlock

VALID_FLAG_STATUSES = frozenset({"ACCEPTED", "FLAGGED"})
FLAG_ENTRY_KEYS = frozenset({"station_id", "seq", "status", "rules", "retroactive"})


class SpatialValidator(Protocol):
    """Contrato determinista que debe implementar el Rol 4 para validar bloques."""

    def evaluate_block(
        self,
        genesis_header: dict,
        prior_blocks: tuple[ChainBlock, ...],
        candidate_readings: tuple[dict, ...],
    ) -> list[dict]:
        """Devuelve la lista determinista y ordenada de flags para el bloque h."""


class AcceptAllValidator:
    """Implementación por defecto para Rol 3 cuando aún no se inyecta Rol 4."""

    def evaluate_block(
        self,
        genesis_header: dict,
        prior_blocks: tuple[ChainBlock, ...],
        candidate_readings: tuple[dict, ...],
    ) -> list[dict]:
        return [
            {
                "station_id": reading["station_id"],
                "seq": reading["seq"],
                "status": "ACCEPTED",
                "rules": [],
                "retroactive": False,
            }
            for reading in candidate_readings
        ]


def validate_flags_structure(
    flags: list[dict],
    candidate_readings: Sequence[dict],
    committed_keys: set[tuple[str, int]],
) -> bool:
    """Valida el formato e invariantes de las entradas de flags normales y retroactivos."""
    if not isinstance(flags, list):
        return False

    current_entries: list[dict] = []
    retroactive_entries: list[dict] = []
    seen_retro: set[tuple[str, int]] = set()

    for entry in flags:
        if not isinstance(entry, dict) or set(entry.keys()) != FLAG_ENTRY_KEYS:
            return False
        station_id = entry["station_id"]
        seq = entry["seq"]
        status = entry["status"]
        rules = entry["rules"]
        retroactive = entry["retroactive"]

        if not isinstance(station_id, str) or not station_id:
            return False
        if type(seq) is not int or seq < 0:
            return False
        if status not in VALID_FLAG_STATUSES:
            return False
        if type(retroactive) is not bool:
            return False
        if not isinstance(rules, list) or not all(isinstance(r, str) and r for r in rules):
            return False
        if len(set(rules)) != len(rules) or rules != sorted(rules):
            return False
        if status == "ACCEPTED" and rules:
            return False
        if status == "FLAGGED" and not rules:
            return False

        if retroactive:
            if current_entries is None:
                return False
            key = (station_id, seq)
            if status != "FLAGGED" or key not in committed_keys or key in seen_retro:
                return False
            seen_retro.add(key)
            retroactive_entries.append(entry)
        else:
            if retroactive_entries:
                # Las entradas retroactivas deben ir después de las del bloque actual.
                return False
            current_entries.append(entry)

    if len(current_entries) != len(candidate_readings):
        return False

    for entry, reading in zip(current_entries, candidate_readings):
        if (entry["station_id"], entry["seq"]) != (reading["station_id"], reading["seq"]):
            return False

    retro_keys = [(e["station_id"], e["seq"]) for e in retroactive_entries]
    if retro_keys != sorted(retro_keys):
        return False

    return True
