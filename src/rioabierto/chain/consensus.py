"""Motor de consenso PoA por quórum y propositor rotativo sobre difusión P2P."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from contextlib import suppress
from copy import deepcopy
from math import isfinite
from time import monotonic, time

from rioabierto.p2p.broadcast import Broadcast
from rioabierto.p2p.chain_sync import ChainBlock, ChainUnavailable

from .canonical import canonical_bytes, canonical_hash
from .crypto import (
    is_hex64,
    sign_block_hash,
    sign_bytes,
    verify_block_hash_signature,
    verify_bytes,
)
from .ledger import Ledger
from .models import proposer_for

logger = logging.getLogger(__name__)


def _rejection_bytes(height: int, round_num: int, block_hash: str) -> bytes:
    return canonical_bytes({
        "approve": False,
        "block_hash": block_hash,
        "height": height,
        "round": round_num,
    })


class ConsensusEngine:
    """Coordina la recolección de lecturas, propuestas, votos y confirmación PoA."""

    def __init__(
        self,
        node_id: str,
        ledger: Ledger,
        *,
        private_key_hex: str | None = None,
        send_broadcast: Callable[[str, dict], Awaitable[str]] | None = None,
        request_sync: Callable[[], Awaitable[None]] | None = None,
        round_timeout: float = 2.0,
        time_scale: float = 300.0,
    ) -> None:
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError("node_id debe ser una cadena no vacía")
        if not isfinite(round_timeout) or round_timeout <= 0:
            raise ValueError("round_timeout debe ser finito y positivo")
        if not isfinite(time_scale) or time_scale <= 0:
            raise ValueError("time_scale debe ser finito y positivo")

        self._node_id = node_id
        self._ledger = ledger
        self._private_key_hex = private_key_hex
        self._send_broadcast = send_broadcast
        self._request_sync = request_sync
        self._round_timeout = round_timeout
        self._time_scale = time_scale

        self._is_validator = ledger.is_validator(node_id)
        if self._is_validator and not is_hex64(private_key_hex):
            raise ValueError(f"El validador {node_id} requiere una clave privada Ed25519 válida")

        self._lock = asyncio.Lock()
        self._current_round = 0
        self._round_started_at = monotonic()
        self._proposed_rounds: set[tuple[int, int]] = set()
        self._my_votes: dict[tuple[int, int], bool] = {}
        self._voted_validators: dict[tuple[int, int], set[str]] = defaultdict(set)
        self._yes_votes: dict[tuple[int, int, str], dict[str, str]] = defaultdict(dict)
        self._no_votes: dict[tuple[int, int, str], dict[str, str]] = defaultdict(dict)
        self._valid_proposals: dict[tuple[int, int, str], ChainBlock] = {}
        self._future_proposals: dict[tuple[int, int], dict] = {}
        self._sync_task: asyncio.Task[None] | None = None
        self._loop_task: asyncio.Task[None] | None = None

    @property
    def ledger(self) -> Ledger:
        return self._ledger

    @property
    def current_round(self) -> int:
        return self._current_round

    def get_no_votes(self, height: int, round_num: int, block_hash: str) -> dict[str, str]:
        """Devuelve una copia de los votos en contra registrados para una propuesta."""
        return dict(self._no_votes.get((height, round_num, block_hash), {}))

    def get_status(self) -> dict:
        """Resumen de estado para el endpoint GET /status de la plataforma abierta."""
        next_height = self._ledger.height + 1
        proposer = None
        if next_height <= self._ledger.max_height:
            proposer = proposer_for(self._ledger.validators, next_height, self._current_round)

        if self._sync_task is not None and not self._sync_task.done():
            state = "syncing"
        elif proposer is None:
            state = "finished"
        elif (next_height, self._current_round) in self._my_votes or any(
            h == next_height and r == self._current_round for h, r, _ in self._valid_proposals
        ):
            state = "voting"
        elif (next_height, self._current_round) in self._proposed_rounds:
            state = "proposing"
        else:
            state = "collecting"
        return {
            "node_id": self._node_id,
            "height": self._ledger.height,
            "tip": self._ledger.tip_hash,
            "round": self._current_round,
            "state": state,
            "current_proposer": proposer,
            "is_validator": self._is_validator,
            "quorum_size": self._ledger.quorum,
            "pending_readings": self._ledger.pending_count,
        }

    async def start(self, *, start_at: float | None = None) -> None:
        """Inicia el bucle automático de ventanas y timeouts de ronda."""
        if self._loop_task is not None:
            return
        if start_at is not None and not isfinite(start_at):
            raise ValueError("start_at debe ser un tiempo Unix finito")
        self._round_started_at = monotonic()
        self._loop_task = asyncio.create_task(self._consensus_loop(start_at=start_at))

    async def stop(self) -> None:
        """Detiene el bucle de consenso y cualquier sincronización en curso."""
        for task in (self._loop_task, self._sync_task):
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        self._loop_task = None
        self._sync_task = None

    async def __aenter__(self) -> "ConsensusEngine":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        await self.stop()

    async def handle_broadcast(self, event: Broadcast) -> None:
        """Procesa mensajes READING, PROPOSE, VOTE y COMMIT sin mantener locks al difundir."""
        outgoing: list[tuple[str, dict]] = []
        needs_sync = False

        async with self._lock:
            if event.type == "READING":
                self._ledger.add_reading(event.payload)
            elif event.type == "PROPOSE":
                needs_sync = self._handle_propose_locked(event.payload, outgoing)
            elif event.type == "VOTE":
                self._handle_vote_locked(event.payload, outgoing)
            elif event.type == "COMMIT":
                needs_sync = self._handle_commit_locked(event.payload)

        await self._flush_outgoing(outgoing, needs_sync)

    async def propose_current_round(
        self,
        window_start: float | None = None,
        window_end: float | None = None,
    ) -> bool:
        """Propone un bloque para (height + 1, current_round) si corresponde a este nodo."""
        outgoing: list[tuple[str, dict]] = []

        async with self._lock:
            target_height = self._ledger.height + 1
            round_num = self._current_round
            if not self._is_validator or target_height > self._ledger.max_height:
                return False
            if proposer_for(self._ledger.validators, target_height, round_num) != self._node_id:
                return False
            if (target_height, round_num) in self._proposed_rounds:
                return False

            w_start, w_end = self._ledger.block_window(target_height)
            if window_start is not None and window_start != w_start:
                return False
            if window_end is not None and window_end != w_end:
                return False

            candidate = self._ledger.build_candidate_block(
                target_height, round_num, self._node_id, w_start, w_end,
            )
            block_hash = candidate.block["block_hash"]
            proposer_sig = sign_block_hash(block_hash, self._private_key_hex)  # type: ignore[arg-type]
            self._proposed_rounds.add((target_height, round_num))
            outgoing.append((
                "PROPOSE",
                {
                    "header": candidate.header,
                    "block_hash": block_hash,
                    "readings": candidate.block["readings"],
                    "proposer_signature": proposer_sig,
                },
            ))

        await self._flush_outgoing(outgoing, needs_sync=False)
        return True

    async def advance_round(self) -> int:
        """Avanza a la siguiente ronda para la altura actual y procesa propuestas en buffer."""
        outgoing: list[tuple[str, dict]] = []
        needs_sync = False

        async with self._lock:
            if self._ledger.height >= self._ledger.max_height:
                return self._current_round
            self._current_round += 1
            self._round_started_at = monotonic()
            target_height = self._ledger.height + 1
            buffered = self._future_proposals.pop((target_height, self._current_round), None)
            if buffered is not None:
                needs_sync = self._handle_propose_locked(buffered, outgoing)
            new_round = self._current_round

        await self._flush_outgoing(outgoing, needs_sync)
        return new_round

    async def _flush_outgoing(self, outgoing: list[tuple[str, dict]], needs_sync: bool) -> None:
        if self._send_broadcast is not None:
            for msg_type, payload in outgoing:
                await self._send_broadcast(msg_type, payload)

        if needs_sync and self._request_sync is not None:
            if self._sync_task is None or self._sync_task.done():
                self._sync_task = asyncio.create_task(self._run_sync())

    async def synchronize_chain(self) -> bool:
        """Al cambiar de cadena reiniciamos la ronda para la nueva altura"""
        if self._request_sync is None:
            return False
        prev_height = self._ledger.height
        prev_tip = self._ledger.tip_hash
        try:
            await self._request_sync()
        except ChainUnavailable:
            logger.debug("Sincronización diferida en %s: menos de dos fuentes disponibles", self._node_id)
            return False

        if self._ledger.height != prev_height or self._ledger.tip_hash != prev_tip:
            async with self._lock:
                self._reset_round_state()
        return True

    async def _run_sync(self) -> None:
        try:
            await self.synchronize_chain()
        except Exception as error:
            logger.debug("Error al sincronizar cadena en %s: %s", self._node_id, error)

    def _reset_round_state(self) -> None:
        committed_height = self._ledger.height
        self._current_round = 0
        self._round_started_at = monotonic()
        self._proposed_rounds = {k for k in self._proposed_rounds if k[0] > committed_height}
        self._my_votes = {k: v for k, v in self._my_votes.items() if k[0] > committed_height}
        for store in (self._voted_validators, self._future_proposals):
            for key in [k for k in store if k[0] <= committed_height]:
                del store[key]
        for store in (self._yes_votes, self._no_votes, self._valid_proposals):
            for key in [k for k in store if k[0] <= committed_height]:
                del store[key]

    def _handle_propose_locked(self, payload: dict, outgoing: list[tuple[str, dict]]) -> bool:
        if not isinstance(payload, dict):
            return False
        header = payload.get("header")
        block_hash = payload.get("block_hash")
        readings = payload.get("readings")
        proposer_sig = payload.get("proposer_signature")
        if (
            not isinstance(header, dict)
            or not is_hex64(block_hash)
            or not isinstance(readings, list)
            or not isinstance(proposer_sig, str)
        ):
            return False

        height = header.get("height")
        round_num = header.get("round")
        proposer = header.get("proposer")
        if type(height) is not int or type(round_num) is not int or height < 1 or round_num < 0:
            return False

        if height <= self._ledger.height or height > self._ledger.max_height:
            return False

        expected_proposer = proposer_for(self._ledger.validators, height, round_num)
        if proposer != expected_proposer:
            return False
        proposer_pub = next(
            val["public_key"] for val in self._ledger.validators if val["validator_id"] == proposer
        )
        if not verify_block_hash_signature(block_hash, proposer_sig, proposer_pub):
            return False
        try:
            if canonical_hash(header) != block_hash:
                return False
        except (TypeError, ValueError):
            return False

        if height > self._ledger.height + 1:
            return True

        if round_num > self._current_round:
            self._future_proposals.setdefault((height, round_num), deepcopy(payload))
            return False
        if round_num < self._current_round:
            return False

        candidate = ChainBlock(
            header=deepcopy(header),
            block={"block_hash": block_hash, "readings": deepcopy(readings), "signatures": []},
        )
        ok, reason = self._ledger.verify_block(candidate, check_quorum=False)
        if ok:
            self._valid_proposals[(height, round_num, block_hash)] = candidate
            if self._is_validator and (height, round_num) not in self._my_votes:
                sig = sign_block_hash(block_hash, self._private_key_hex)  # type: ignore[arg-type]
                self._my_votes[(height, round_num)] = True
                self._voted_validators[(height, round_num)].add(self._node_id)
                self._yes_votes[(height, round_num, block_hash)][self._node_id] = sig
                outgoing.append((
                    "VOTE",
                    {
                        "height": height,
                        "round": round_num,
                        "block_hash": block_hash,
                        "approve": True,
                        "reason": None,
                        "validator_id": self._node_id,
                        "signature": sig,
                    },
                ))
            self._try_commit_locked(height, round_num, block_hash, outgoing)
        else:
            if self._is_validator and (height, round_num) not in self._my_votes:
                sig = sign_bytes(
                    _rejection_bytes(height, round_num, block_hash),
                    self._private_key_hex,  # type: ignore[arg-type]
                )
                self._my_votes[(height, round_num)] = False
                self._voted_validators[(height, round_num)].add(self._node_id)
                self._no_votes[(height, round_num, block_hash)][self._node_id] = sig
                outgoing.append((
                    "VOTE",
                    {
                        "height": height,
                        "round": round_num,
                        "block_hash": block_hash,
                        "approve": False,
                        "reason": reason,
                        "validator_id": self._node_id,
                        "signature": sig,
                    },
                ))
        return False

    def _handle_vote_locked(self, payload: dict, outgoing: list[tuple[str, dict]]) -> None:
        if not isinstance(payload, dict):
            return
        height = payload.get("height")
        round_num = payload.get("round")
        block_hash = payload.get("block_hash")
        approve = payload.get("approve")
        validator_id = payload.get("validator_id")
        signature = payload.get("signature")

        if (
            type(height) is not int
            or type(round_num) is not int
            or height <= self._ledger.height
            or height > self._ledger.max_height
            or round_num < 0
            or not is_hex64(block_hash)
            or type(approve) is not bool
            or not isinstance(validator_id, str)
            or not isinstance(signature, str)
        ):
            return

        validator = next(
            (v for v in self._ledger.validators if v["validator_id"] == validator_id),
            None,
        )
        if validator is None:
            return

        if validator_id in self._voted_validators[(height, round_num)]:
            return

        if approve:
            if not verify_block_hash_signature(block_hash, signature, validator["public_key"]):
                return
            self._voted_validators[(height, round_num)].add(validator_id)
            self._yes_votes[(height, round_num, block_hash)][validator_id] = signature
            if height == self._ledger.height + 1:
                self._try_commit_locked(height, round_num, block_hash, outgoing)
        else:
            if not verify_bytes(_rejection_bytes(height, round_num, block_hash), signature, validator["public_key"]):
                return
            self._voted_validators[(height, round_num)].add(validator_id)
            self._no_votes[(height, round_num, block_hash)][validator_id] = signature

    def _try_commit_locked(
        self,
        height: int,
        round_num: int,
        block_hash: str,
        outgoing: list[tuple[str, dict]],
    ) -> None:
        candidate = self._valid_proposals.get((height, round_num, block_hash))
        if candidate is None:
            return
        votes = self._yes_votes.get((height, round_num, block_hash), {})
        if len(votes) < self._ledger.quorum:
            return

        signatures = [
            {"validator_id": vid, "signature": sig}
            for vid, sig in sorted(votes.items())
        ]
        committed = ChainBlock(
            header=candidate.header,
            block={
                "block_hash": block_hash,
                "readings": candidate.block["readings"],
                "signatures": signatures,
            },
        )
        ok, _ = self._ledger.append_committed_block(committed)
        if ok:
            self._reset_round_state()
            outgoing.append((
                "COMMIT",
                {
                    "header": committed.header,
                    "block_hash": block_hash,
                    "readings": committed.block["readings"],
                    "signatures": signatures,
                },
            ))

    def _handle_commit_locked(self, payload: dict) -> bool:
        if not isinstance(payload, dict):
            return False
        header = payload.get("header")
        block_hash = payload.get("block_hash")
        readings = payload.get("readings")
        signatures = payload.get("signatures")
        if (
            not isinstance(header, dict)
            or not is_hex64(block_hash)
            or not isinstance(readings, list)
            or not isinstance(signatures, list)
        ):
            return False

        height = header.get("height")
        if type(height) is not int or not 1 <= height <= self._ledger.max_height:
            return False
        if height < self._ledger.height:
            return False

        # En empate solo pedimos las copias si el hash puede ganar el desempate
        # Antes de sincronizar comprobamos la cabecera y el quórum más abajo
        if height == self._ledger.height and block_hash >= self._ledger.tip_hash:
            return False

        if height == self._ledger.height + 1 and header.get("prev_hash") == self._ledger.tip_hash:
            block = ChainBlock(
                header=deepcopy(header),
                block={"block_hash": block_hash, "readings": deepcopy(readings), "signatures": deepcopy(signatures)},
            )
            ok, _ = self._ledger.append_committed_block(block)
            if ok:
                self._reset_round_state()
            return False

        try:
            if canonical_hash(header) != block_hash:
                return False
        except (TypeError, ValueError):
            return False

        return self._ledger.verify_quorum_signatures(block_hash, signatures)

    async def _consensus_loop(self, *, start_at: float | None = None) -> None:
        episode_start = monotonic()
        if start_at is not None:
            episode_start += start_at - time()
        step_sleep = min(0.05, self._round_timeout / 4)
        active_window_height: int | None = None

        while True:
            await asyncio.sleep(step_sleep)
            next_height = self._ledger.height + 1
            if next_height > self._ledger.max_height:
                return

            _, window_end = self._ledger.block_window(next_height)
            window_ready_at = episode_start + window_end / self._time_scale
            now = monotonic()

            if now < window_ready_at:
                continue

            if active_window_height != next_height:
                active_window_height = next_height
                async with self._lock:
                    self._round_started_at = now
                await self.propose_current_round()
                continue

            async with self._lock:
                elapsed = monotonic() - self._round_started_at
            if elapsed >= self._round_timeout:
                await self.advance_round()
                await self.propose_current_round()
