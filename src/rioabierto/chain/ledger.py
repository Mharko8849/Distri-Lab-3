"""Registro verificado de bloques, elección de cadena y contrato ChainBackend."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from math import ceil, isfinite

from rioabierto.p2p.chain_sync import ChainBlock, ChainCandidate, ChainSnapshot

from .canonical import canonical_hash
from .crypto import (
    is_hex64,
    verify_block_hash_signature,
    verify_reading_signature,
)
from .genesis import validate_genesis_block
from .merkle import build_merkle_proof, compute_merkle_root
from .models import proposer_for, quorum_size, reading_id, reading_key, reading_sort_key
from .storage import ChainStorage
from rioabierto.validation import RiverValidator
from .validation_port import SpatialValidator, validate_flags_structure

BLOCK_HEADER_KEYS = frozenset({
    "height",
    "round",
    "prev_hash",
    "window_start",
    "window_end",
    "merkle_root",
    "proposer",
    "flags",
})
BLOCK_BODY_KEYS = frozenset({"block_hash", "readings", "signatures"})


def is_better_chain(
    candidate_blocks: Sequence[ChainBlock],
    current_blocks: Sequence[ChainBlock],
) -> bool:
    """Regla de elección de cadena: mayor altura y, en empate, menor hash en la punta."""
    cand_height = len(candidate_blocks) - 1
    curr_height = len(current_blocks) - 1
    if cand_height != curr_height:
        return cand_height > curr_height
    cand_tip = candidate_blocks[-1].block["block_hash"]
    curr_tip = current_blocks[-1].block["block_hash"]
    return cand_tip < curr_tip


class Ledger:
    """Mantiene la cadena verificada de bloques, lecturas pendientes y consultas abiertas."""

    def __init__(
        self,
        genesis: ChainBlock,
        *,
        spatial_validator: SpatialValidator | None = None,
        storage: ChainStorage | None = None,
    ) -> None:
        validate_genesis_block(genesis)
        self._genesis = deepcopy(genesis)
        self._genesis_hash = self._genesis.block["block_hash"]
        self._spatial_validator: SpatialValidator = spatial_validator or RiverValidator()
        self._storage = storage

        self._stations_by_id: dict[str, dict] = {
            st["station_id"]: deepcopy(st) for st in self._genesis.header["stations"]
        }
        self._validators: tuple[dict, ...] = tuple(
            deepcopy(val) for val in self._genesis.header["validators"]
        )
        self._validators_by_id: dict[str, dict] = {
            val["validator_id"]: val for val in self._validators
        }
        self._quorum = quorum_size(len(self._validators))

        time_cfg = self._genesis.header["nominal_params"]["time"]
        self.interval_seconds: float = time_cfg["sample_interval_minutes"] * 60
        self.block_seconds: float = self.interval_seconds * time_cfg["samples_per_block"]
        self.duration_seconds = time_cfg["duration_hours"] * 3600
        if not isfinite(self.block_seconds) or self.block_seconds <= 0:
            raise ValueError("La duración del bloque debe ser finita y positiva")
        if not isfinite(self.duration_seconds) or self.duration_seconds <= 0:
            raise ValueError("La duración del episodio debe ser finita y positiva")
        self.max_height = ceil(self.duration_seconds / self.block_seconds)

        self._blocks: list[ChainBlock] = [deepcopy(self._genesis)]
        self._committed_readings: dict[tuple[str, int], tuple[int, int]] = {}
        self._effective_flags: dict[tuple[str, int], dict] = {}
        self._pending_readings: dict[tuple[str, int], dict] = {}
        self.rejected_candidates: list[tuple[str, str]] = []

        if self._storage is not None:
            loaded = self._storage.load()
            if loaded is not None:
                ok, reason = self._verify_full_chain(loaded)
                if not ok:
                    raise ValueError(f"La cadena almacenada en disco es inválida: {reason}")
                self._adopt_verified_chain(list(loaded), persist=False)
            else:
                self._storage.save(self._blocks)

    @property
    def genesis(self) -> ChainBlock:
        return deepcopy(self._genesis)

    @property
    def genesis_hash(self) -> str:
        return self._genesis_hash

    @property
    def height(self) -> int:
        return len(self._blocks) - 1

    @property
    def tip_hash(self) -> str:
        return self._blocks[-1].block["block_hash"]

    @property
    def quorum(self) -> int:
        return self._quorum

    @property
    def validators(self) -> tuple[dict, ...]:
        return self._validators

    @property
    def blocks(self) -> tuple[ChainBlock, ...]:
        return tuple(deepcopy(b) for b in self._blocks)

    @property
    def pending_count(self) -> int:
        return len(self._pending_readings)

    def is_validator(self, node_id: str) -> bool:
        return node_id in self._validators_by_id

    def is_station(self, station_id: str) -> bool:
        return station_id in self._stations_by_id

    def block_window(self, height: int) -> tuple[float, float]:
        """Calcula la ventana en segundos simulados a partir del génesis"""
        if type(height) is not int or not 1 <= height <= self.max_height:
            raise ValueError("Altura fuera del episodio")

        # Si el episodio termina a mitad de una ventana, cerramos ahí mismo
        start = (height - 1) * self.block_seconds
        end = min(height * self.block_seconds, self.duration_seconds)
        return start, end

    def _valid_window(self, height: int, start: float, end: float) -> bool:
        if type(height) is not int or not 1 <= height <= self.max_height:
            return False
        if type(start) not in (int, float) or type(end) not in (int, float):
            return False
        return (start, end) == self.block_window(height)

    def _clean_pending(self) -> None:
        # Una lectura que quedó fuera de su bloque ya no cabe en los siguientes
        cutoff = self.height * self.block_seconds
        keys = list(self._pending_readings)
        i = 0
        while i < len(keys):
            key = keys[i]
            if key in self._committed_readings or self._pending_readings[key]["timestamp"] < cutoff:
                del self._pending_readings[key]
            i += 1

    def add_reading(self, reading: dict) -> bool:
        """Valida firma y registro de una lectura y la agrega al pool de pendientes."""
        if not isinstance(reading, dict):
            return False
        station_id = reading.get("station_id")
        if not isinstance(station_id, str) or station_id not in self._stations_by_id:
            return False
        pub_key = self._stations_by_id[station_id]["public_key"]
        if not verify_reading_signature(reading, pub_key):
            return False
        if not self.height * self.block_seconds <= reading["timestamp"] < self.duration_seconds:
            return False

        key = (station_id, reading["seq"])
        if key in self._committed_readings or key in self._pending_readings:
            return False

        self._pending_readings[key] = deepcopy(reading)
        return True

    def build_candidate_block(
        self,
        height: int,
        round_num: int,
        proposer_id: str,
        window_start: float,
        window_end: float,
    ) -> ChainBlock:
        """Construye un bloque candidato para la altura y ventana dadas."""
        if height != self.height + 1:
            raise ValueError(f"Altura esperada {self.height + 1}, recibida {height}")
        if not self._valid_window(height, window_start, window_end):
            raise ValueError("La ventana no corresponde a la altura del bloque")

        eligible = []
        pending = list(self._pending_readings.values())
        i = 0
        while i < len(pending):
            reading = pending[i]
            if window_start <= reading["timestamp"] < window_end:
                eligible.append(deepcopy(reading))
            i += 1

        eligible.sort(key=reading_sort_key)

        prior = tuple(self._blocks)
        flags = self._spatial_validator.evaluate_block(
            self._genesis.header, prior, tuple(eligible),
        )
        merkle_root = compute_merkle_root(eligible)

        header = {
            "height": height,
            "round": round_num,
            "prev_hash": self.tip_hash,
            "window_start": window_start,
            "window_end": window_end,
            "merkle_root": merkle_root,
            "proposer": proposer_id,
            "flags": flags,
        }
        block_hash = canonical_hash(header)
        return ChainBlock(
            header=header,
            block={
                "block_hash": block_hash,
                "readings": eligible,
                "signatures": [],
            },
        )

    def verify_block(
        self,
        candidate: ChainBlock,
        prior_blocks: Sequence[ChainBlock] | None = None,
        *,
        check_quorum: bool = True,
    ) -> tuple[bool, str | None]:
        """Verifica enlace, propositor, lecturas, Merkle, flags y quórum de un bloque."""
        if not isinstance(candidate, ChainBlock):
            return False, "El candidato debe ser un ChainBlock"
        header = candidate.header
        body = candidate.block
        if not isinstance(header, dict) or not isinstance(body, dict):
            return False, "Cabecera o cuerpo inválidos"
        if set(header.keys()) != BLOCK_HEADER_KEYS:
            return False, "Campos inválidos en la cabecera del bloque"
        if set(body.keys()) != BLOCK_BODY_KEYS:
            return False, "Campos inválidos en el cuerpo del bloque"

        prior = self._blocks if prior_blocks is None else list(prior_blocks)
        if not prior:
            return False, "Falta el bloque génesis previo"
        expected_height = len(prior)

        height = header["height"]
        round_num = header["round"]
        prev_hash = header["prev_hash"]
        window_start = header["window_start"]
        window_end = header["window_end"]
        merkle_root = header["merkle_root"]
        proposer = header["proposer"]
        flags = header["flags"]

        if type(height) is not int or height != expected_height:
            return False, f"Altura inválida: esperada {expected_height}, recibida {height}"
        if type(round_num) is not int or round_num < 0:
            return False, "Ronda inválida"
        if prev_hash != prior[-1].block["block_hash"]:
            return False, "prev_hash no coincide con el bloque anterior"

        expected_proposer = proposer_for(self._validators, height, round_num)
        if proposer != expected_proposer:
            return False, f"Propositor inválido: esperado {expected_proposer}, recibido {proposer}"

        if not self._valid_window(height, window_start, window_end):
            return False, "La ventana no corresponde a la altura del bloque"

        readings = body["readings"]
        if not isinstance(readings, list):
            return False, "readings debe ser una lista"

        if prior_blocks is None:
            committed_keys = set(self._committed_readings.keys())
        else:
            committed_keys = {
                (r["station_id"], r["seq"])
                for blk in prior[1:]
                for r in blk.block["readings"]
            }

        seen_in_block: set[tuple[str, int]] = set()
        prev_sort_key = None
        for reading in readings:
            if not isinstance(reading, dict):
                return False, "Lectura con formato inválido"
            station_id = reading.get("station_id")
            if not isinstance(station_id, str) or station_id not in self._stations_by_id:
                return False, f"Estación no registrada en génesis: {station_id}"
            pub_key = self._stations_by_id[station_id]["public_key"]
            if not verify_reading_signature(reading, pub_key):
                return False, f"Firma inválida en lectura de {station_id}"
            if not window_start <= reading["timestamp"] < window_end:
                return False, "Lectura fuera de la ventana temporal del bloque"

            key = (station_id, reading["seq"])
            if key in seen_in_block or key in committed_keys:
                return False, f"Lectura duplicada {station_id}:{reading['seq']}"
            seen_in_block.add(key)

            sort_key = reading_sort_key(reading)
            if prev_sort_key is not None and sort_key < prev_sort_key:
                return False, "Las lecturas no respetan el orden canónico"
            prev_sort_key = sort_key

        if not is_hex64(merkle_root) or compute_merkle_root(readings) != merkle_root:
            return False, "merkle_root no coincide con las lecturas del bloque"

        if not validate_flags_structure(flags, readings, committed_keys):
            return False, "Estructura de flags inválida"

        expected_flags = self._spatial_validator.evaluate_block(
            self._genesis.header, tuple(prior), tuple(readings),
        )
        if flags != expected_flags:
            return False, "Los flags de validación espacial no coinciden"

        try:
            computed_hash = canonical_hash(header)
        except (TypeError, ValueError):
            return False, "Cabecera no serializable canónicamente"

        if body["block_hash"] != computed_hash:
            return False, "block_hash no coincide con la cabecera"

        signatures = body["signatures"]
        if not isinstance(signatures, list):
            return False, "signatures debe ser una lista"

        if check_quorum:
            if not self.verify_quorum_signatures(computed_hash, signatures):
                return False, "Quórum de firmas inválido o insuficiente"

        return True, None

    def verify_quorum_signatures(self, block_hash: str, signatures: list[dict]) -> bool:
        seen_validators: set[str] = set()
        for entry in signatures:
            if not isinstance(entry, dict) or set(entry.keys()) != {"validator_id", "signature"}:
                return False
            validator_id = entry["validator_id"]
            signature = entry["signature"]
            if not isinstance(validator_id, str) or validator_id in seen_validators:
                return False
            validator = self._validators_by_id.get(validator_id)
            if validator is None:
                return False
            if not verify_block_hash_signature(block_hash, signature, validator["public_key"]):
                return False
            seen_validators.add(validator_id)
        return len(seen_validators) >= self._quorum

    def append_committed_block(self, block: ChainBlock) -> tuple[bool, str | None]:
        """Verifica con quórum completo y agrega un bloque confirmado a la cadena local."""
        ok, reason = self.verify_block(block, check_quorum=True)
        if not ok:
            return False, reason

        normalized = ChainBlock(
            header=deepcopy(block.header),
            block={
                "block_hash": block.block["block_hash"],
                "readings": deepcopy(block.block["readings"]),
                "signatures": sorted(
                    deepcopy(block.block["signatures"]),
                    key=lambda item: item["validator_id"],
                ),
            },
        )
        height = normalized.header["height"]
        self._blocks.append(normalized)
        self._index_block(height, normalized)

        self._clean_pending()

        if self._storage is not None:
            self._storage.save(self._blocks)
        return True, None

    def _index_block(self, height: int, block: ChainBlock) -> None:
        for idx, reading in enumerate(block.block["readings"]):
            self._committed_readings[reading_key(reading)] = (height, idx)
        for flag in block.header["flags"]:
            key = (flag["station_id"], flag["seq"])
            previous = self._effective_flags.get(key)
            if flag["retroactive"] and previous is not None:
                merged_rules = sorted(set(previous["rules"]) | set(flag["rules"]))
                self._effective_flags[key] = {
                    "status": "FLAGGED",
                    "rules": merged_rules,
                    "retroactive": True,
                    "flag_block_height": height,
                }
            else:
                self._effective_flags[key] = {
                    "status": flag["status"],
                    "rules": list(flag["rules"]),
                    "retroactive": flag["retroactive"],
                    "flag_block_height": height,
                }

    def _verify_full_chain(self, blocks: Sequence[ChainBlock]) -> tuple[bool, str | None]:
        if not blocks:
            return False, "Cadena vacía"
        if blocks[0].header != self._genesis.header or blocks[0].block != self._genesis.block:
            return False, "El bloque génesis no coincide con el génesis confiable"
        for idx in range(1, len(blocks)):
            ok, reason = self.verify_block(blocks[idx], prior_blocks=blocks[:idx], check_quorum=True)
            if not ok:
                return False, f"Bloque {idx} inválido: {reason}"
        return True, None

    def _adopt_verified_chain(self, new_blocks: list[ChainBlock], *, persist: bool = True) -> None:
        self._blocks = [deepcopy(blk) for blk in new_blocks]
        self._committed_readings.clear()
        self._effective_flags.clear()
        for height in range(1, len(self._blocks)):
            self._index_block(height, self._blocks[height])

        # La cadena elegida ya cerró todas las ventanas de la copia anterior
        self._clean_pending()

        if persist and self._storage is not None:
            self._storage.save(self._blocks)

    # --- Contrato ChainBackend (Rol 2) ---

    def committed_snapshot(self) -> ChainSnapshot:
        """Devuelve una instantánea inmutable desde génesis hasta la punta actual."""
        return ChainSnapshot(
            tip=self.tip_hash,
            blocks=tuple(deepcopy(blk) for blk in self._blocks),
        )

    async def verify_and_apply(self, candidates: tuple[ChainCandidate, ...]) -> None:
        """Verifica copias candidatas y adopta la mejor cadena válida si supera a la local."""
        best_blocks: list[ChainBlock] = self._blocks

        for candidate in candidates:
            snap = candidate.snapshot
            if not snap.blocks:
                self.rejected_candidates.append((candidate.peer_id, "Cadena vacía"))
                continue
            if snap.tip != snap.blocks[-1].block.get("block_hash"):
                self.rejected_candidates.append((candidate.peer_id, "La punta no coincide con el último bloque"))
                continue
            ok, reason = self._verify_full_chain(snap.blocks)
            if not ok:
                self.rejected_candidates.append((candidate.peer_id, reason or "Cadena inválida"))
                continue
            cand_blocks = list(snap.blocks)
            if is_better_chain(cand_blocks, best_blocks):
                best_blocks = cand_blocks

        if best_blocks is not self._blocks:
            self._adopt_verified_chain(best_blocks, persist=True)

    # --- Consultas para la API abierta (Rol 5) ---

    def get_stations(self) -> list[dict]:
        """Devuelve el registro de estaciones del bloque génesis."""
        return deepcopy(self._genesis.header["stations"])

    def get_headers(self, from_height: int = 0) -> list[dict]:
        """Devuelve las cabeceras de bloque y su block_hash desde `from_height`."""
        if type(from_height) is not int or from_height < 0:
            raise ValueError("from_height debe ser un entero no negativo")
        return [
            {
                "block_hash": blk.block["block_hash"],
                "header": deepcopy(blk.header),
            }
            for blk in self._blocks[from_height:]
        ]

    def query_readings(
        self,
        *,
        station_id: str | None = None,
        from_ts: float | None = None,
        to_ts: float | None = None,
    ) -> list[dict]:
        """Consulta lecturas confirmadas con su estado efectivo y altura de bloque."""
        results: list[dict] = []
        for height in range(1, len(self._blocks)):
            for reading in self._blocks[height].block["readings"]:
                if station_id is not None and reading["station_id"] != station_id:
                    continue
                ts = reading["timestamp"]
                if from_ts is not None and ts < from_ts:
                    continue
                if to_ts is not None and ts > to_ts:
                    continue
                flag = self._effective_flags[reading_key(reading)]
                results.append({
                    "reading_id": reading_id(reading),
                    "reading": deepcopy(reading),
                    "block_height": height,
                    "status": flag["status"],
                    "rules": list(flag["rules"]),
                    "retroactive": flag["retroactive"],
                    "flag_block_height": flag["flag_block_height"],
                })
        return results

    def get_reading_proof(self, rid: str) -> dict | None:
        """Devuelve lectura, prueba de inclusión de Merkle, cabecera y firmas del quórum."""
        if not isinstance(rid, str) or ":" not in rid:
            return None
        station_id, seq_text = rid.split(":", 1)
        try:
            seq = int(seq_text)
        except ValueError:
            return None
        location = self._committed_readings.get((station_id, seq))
        if location is None:
            return None

        height, index = location
        blk = self._blocks[height]
        readings = blk.block["readings"]
        return {
            "reading_id": rid,
            "reading": deepcopy(readings[index]),
            "merkle_proof": build_merkle_proof(readings, index),
            "header": deepcopy(blk.header),
            "block_hash": blk.block["block_hash"],
            "signatures": deepcopy(blk.block["signatures"]),
            "genesis_header": deepcopy(self._genesis.header),
        }
