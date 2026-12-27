"""Transporte de cadenas candidatas y contrato con el verificador del rol 3."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from math import isfinite
from typing import TYPE_CHECKING, Protocol
from uuid import uuid4

from .transport import Message

if TYPE_CHECKING:
    from .membership import Peer

CHAIN_GET = "CHAIN_GET"
CHAIN_PAGE = "CHAIN_PAGE"


@dataclass(frozen=True)
class ChainBlock:
    header: dict
    block: dict


@dataclass(frozen=True)
class ChainSnapshot:
    tip: str
    blocks: tuple[ChainBlock, ...]


@dataclass(frozen=True)
class ChainCandidate:
    peer_id: str
    snapshot: ChainSnapshot


class ChainBackend(Protocol):
    def committed_snapshot(self) -> ChainSnapshot:
        """Devuelve una copia coherente de la cadena desde génesis, en orden de altura."""

    async def verify_and_apply(self, candidates: tuple[ChainCandidate, ...]) -> None:
        """Verifica las copias y compara las válidas con la cadena local antes de adoptar una."""


class ChainUnavailable(RuntimeError):
    """No hay suficientes copias completas para pasar al verificador."""


class ChainSync:
    def __init__(
        self,
        backend: ChainBackend | None,
        send: Callable[[str, int, Message], Awaitable[None]],
        timeout: float,
    ) -> None:
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("chain_sync_timeout debe ser finito y positivo")
        self._backend = backend
        self._send = send
        self._timeout = timeout
        self._pending: dict[str, tuple[str, asyncio.Future[dict]]] = {}
        self._lock = asyncio.Lock()

    async def synchronize(self, local: Peer, peers: tuple[Peer, ...]) -> None:
        if self._backend is None:
            raise RuntimeError("La sincronización requiere un ChainBackend")
        # Identidades con el mismo destino TCP no cuentan como fuentes independientes.
        sources = {(peer.host, peer.port): peer for peer in peers}
        if len(sources) < 2:
            raise ChainUnavailable("La sincronización requiere al menos dos pares disponibles")

        async with self._lock:
            downloads = await asyncio.gather(*(self._download(local, peer) for peer in sources.values()))
            candidates = tuple(candidate for candidate in downloads if candidate is not None)
            if len(candidates) < 2:
                raise ChainUnavailable("No se recibieron cadenas completas de al menos dos pares")
            await self._backend.verify_and_apply(candidates)

    async def respond(self, local: Peer, requester: Peer, request: dict) -> None:
        request_id = request.get("request_id")
        height = request.get("height")
        expected_tip = request.get("tip")
        if (
            not isinstance(request_id, str) or not request_id or type(height) is not int or height < 0
            or (expected_tip is not None and not isinstance(expected_tip, str))
        ):
            return

        page = {"request_id": request_id, "error": "chain_unavailable"}
        if self._backend is not None:
            snapshot = self._backend.committed_snapshot()
            if expected_tip is not None and snapshot.tip != expected_tip:
                page["error"] = "tip_changed"
            elif height < len(snapshot.blocks):
                entry = snapshot.blocks[height]
                page = {
                    "request_id": request_id, "height": height, "tip": snapshot.tip,
                    "length": len(snapshot.blocks), "header": entry.header, "block": entry.block,
                }

        reply = Message(CHAIN_PAGE, local.node_id, page)
        try:
            await self._send(requester.host, requester.port, reply)
        except ValueError:
            await self._send(requester.host, requester.port, Message(CHAIN_PAGE, local.node_id, {
                "request_id": request_id, "error": "page_unavailable",
            }))

    def receive_page(self, message: Message) -> None:
        request_id = message.payload.get("request_id")
        pending = self._pending.get(request_id) if isinstance(request_id, str) else None
        if pending is not None:
            sender, response = pending
            if sender == message.sender and not response.done():
                response.set_result(message.payload)

    async def _download(self, local: Peer, peer: Peer) -> ChainCandidate | None:
        blocks = []
        tip = ""
        length = 1
        try:
            async with asyncio.timeout(self._timeout):
                while len(blocks) < length:
                    height = len(blocks)
                    page = await self._request_page(local, peer, height, tip or None)
                    page_tip, page_length = page.get("tip"), page.get("length")
                    if (
                        "error" in page or type(page.get("height")) is not int or page["height"] != height
                        or not isinstance(page_tip, str) or not page_tip
                        or type(page_length) is not int or page_length <= height
                        or not isinstance(page.get("header"), dict) or not isinstance(page.get("block"), dict)
                        or (tip and (tip != page_tip or length != page_length))
                    ):
                        return None
                    tip, length = page_tip, page_length
                    blocks.append(ChainBlock(page["header"], page["block"]))
        except TimeoutError:
            return None

        return ChainCandidate(peer.node_id, ChainSnapshot(tip, tuple(blocks)))

    async def _request_page(self, local: Peer, peer: Peer, height: int, tip: str | None) -> dict:
        request_id = uuid4().hex
        response = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (peer.node_id, response)
        request = Message(CHAIN_GET, local.node_id, {
            "peer": asdict(local), "request_id": request_id, "height": height, "tip": tip,
        })
        try:
            await self._send(peer.host, peer.port, request)
            return await response
        finally:
            del self._pending[request_id]
