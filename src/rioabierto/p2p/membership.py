"""Incorporación por semillas e intercambio de vistas parciales."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from dataclasses import asdict, dataclass
from math import isfinite
from random import sample

from .transport import Message, send_message, start_listener

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Peer:
    node_id: str
    host: str
    port: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.node_id, str) or not self.node_id.strip()
            or not self.node_id.isprintable() or len(self.node_id) > 255
        ):
            raise ValueError("node_id debe ser una cadena no vacía de hasta 255 caracteres")
        if (
            not isinstance(self.host, str) or not 0 < len(self.host) <= 255
            or not self.host.isprintable() or any(char.isspace() for char in self.host)
            or self.host in {"0.0.0.0", "::"}
        ):
            raise ValueError("host debe identificar una dirección anunciable")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("port debe ser un entero entre 1 y 65535")


class Membership:
    """Mantiene una vista local acotada y abre el listener del proceso."""

    def __init__(
        self,
        node_id: str,
        host: str,
        port: int,
        *,
        seeds: Iterable[tuple[str, int]] = (),
        advertised_host: str | None = None,
        view_size: int = 8,
        gossip_fanout: int = 2,
        gossip_interval: float = 1.0,
        on_message: Callable[[Message], Awaitable[None]] | None = None,
    ) -> None:
        if type(view_size) is not int or view_size < 1:
            raise ValueError("view_size debe ser un entero positivo")
        if type(gossip_fanout) is not int or gossip_fanout < 1:
            raise ValueError("gossip_fanout debe ser un entero positivo")
        if not isfinite(gossip_interval) or gossip_interval <= 0:
            raise ValueError("gossip_interval debe ser finito y positivo")

        self._node_id = node_id
        self._bind_host = host
        self._bind_port = port
        self._advertised_host = host if advertised_host is None else advertised_host
        self._seeds = tuple(dict.fromkeys(seeds))
        self._view_size = view_size
        self._gossip_fanout = gossip_fanout
        self._gossip_interval = gossip_interval
        self._on_message = on_message
        self._peers: dict[str, Peer] = {}
        self._local_peer: Peer | None = None
        self._server: asyncio.Server | None = None
        self._gossip_task: asyncio.Task[None] | None = None

    @property
    def local_peer(self) -> Peer:
        if self._local_peer is None:
            raise RuntimeError("La membresía todavía no tiene un listener activo")
        return self._local_peer

    @property
    def peers(self) -> tuple[Peer, ...]:
        """Devuelve una copia de la vista parcial actual."""
        return tuple(self._peers.values())

    async def __aenter__(self) -> "Membership":
        if self._server is not None:
            raise RuntimeError("La membresía ya está activa")

        server = await start_listener(self._bind_host, self._bind_port, self._receive)
        try:
            bound_port = server.sockets[0].getsockname()[1]
            self._local_peer = Peer(self._node_id, self._advertised_host, bound_port)
        except ValueError:
            server.close()
            await server.wait_closed()
            raise

        self._server = server
        self._gossip_task = asyncio.create_task(self._gossip_loop())
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        self._server.close()
        self._local_peer = None
        self._gossip_task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await self._gossip_task
        finally:
            await self._server.wait_closed()
            self._peers.clear()
            self._server = None
            self._gossip_task = None

    def _gossip_message(self) -> Message:
        return Message("GOSSIP", self.local_peer.node_id, {
            "peer": asdict(self.local_peer),
            "peers": [asdict(peer) for peer in self.peers],
        })

    def _merge(self, sender: Peer, advertised: list[Peer]) -> None:
        local = self.local_peer
        candidates = {peer.node_id: peer for peer in advertised}
        # Una referencia indirecta no reemplaza una dirección que ya conocemos.
        candidates.update(self._peers)
        candidates.pop(local.node_id, None)
        candidates.pop(sender.node_id, None)
        others = [peer for peer in candidates.values() if (peer.host, peer.port) != (local.host, local.port)]
        selected = sample(others, min(len(others), self._view_size - 1))
        self._peers = {peer.node_id: peer for peer in (sender, *selected)}

    async def _receive(self, message: Message) -> None:
        if self._local_peer is None:
            return
        if message.type not in {"JOIN", "GOSSIP"}:
            if self._on_message is not None:
                await self._on_message(message)
            return

        try:
            sender = Peer(**message.payload["peer"])
            if sender.node_id != message.sender:
                raise ValueError("El identificador de peer debe coincidir con sender")
            descriptors = message.payload["peers"] if message.type == "GOSSIP" else []
            if not isinstance(descriptors, list):
                raise ValueError("peers debe ser una lista")
            advertised = [Peer(**descriptor) for descriptor in descriptors]
        except (KeyError, TypeError, ValueError) as error:
            logger.debug("Anuncio de membresía descartado: %s", error)
            return

        local = self.local_peer
        if sender.node_id == local.node_id or (sender.host, sender.port) == (local.host, local.port):
            return

        if message.type == "JOIN":
            # La semilla comparte sus contactos aunque deba desalojar uno de su vista.
            reply = self._gossip_message()
            self._merge(sender, advertised)
            await self._send(sender.host, sender.port, reply)
        else:
            self._merge(sender, advertised)

    async def _gossip_loop(self) -> None:
        while True:
            peers = self.peers
            if peers:
                targets = sample(peers, min(len(peers), self._gossip_fanout))
                message = self._gossip_message()
                await asyncio.gather(*(self._send(peer.host, peer.port, message) for peer in targets))
            elif self._seeds:
                local = self.local_peer
                join = Message("JOIN", local.node_id, {"peer": asdict(local)})
                await asyncio.gather(*(self._send(host, port, join) for host, port in self._seeds))

            await asyncio.sleep(self._gossip_interval)

    @staticmethod
    async def _send(host: str, port: int, message: Message) -> None:
        try:
            await send_message(host, port, message)
        except (OSError, UnicodeError) as error:
            logger.debug("No se pudo enviar %s a %s:%d: %s", message.type, host, port, error)
