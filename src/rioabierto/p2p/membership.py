"""Incorporación por semillas e intercambio de vistas parciales."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from dataclasses import asdict, dataclass
from math import isfinite
from random import sample
from uuid import uuid4

from .broadcast import BROADCAST_TYPE, Broadcast
from .chain_sync import CHAIN_GET, CHAIN_PAGE, ChainBackend, ChainSync
from .metrics import NetworkMetrics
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


@dataclass
class _Contact:
    peer: Peer
    available: bool = False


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
        heartbeat_interval: float = 1.0,
        peer_timeout: float = 3.0,
        broadcast_fanout: int = 3,
        preferred_peer: Callable[[Broadcast], str | None] | None = None,
        on_message: Callable[[Message], Awaitable[None]] | None = None,
        on_broadcast: Callable[[Broadcast], Awaitable[None]] | None = None,
        chain_backend: ChainBackend | None = None,
        chain_sync_timeout: float = 15.0,
        metrics: NetworkMetrics | None = None,
        experimental_forward_duplicates: bool = False,
    ) -> None:
        if type(view_size) is not int or view_size < 1:
            raise ValueError("view_size debe ser un entero positivo")
        if type(gossip_fanout) is not int or gossip_fanout < 1:
            raise ValueError("gossip_fanout debe ser un entero positivo")
        if not isfinite(gossip_interval) or gossip_interval <= 0:
            raise ValueError("gossip_interval debe ser finito y positivo")
        if not isfinite(heartbeat_interval) or heartbeat_interval <= 0:
            raise ValueError("heartbeat_interval debe ser finito y positivo")
        if not isfinite(peer_timeout) or peer_timeout <= 0:
            raise ValueError("peer_timeout debe ser finito y positivo")
        if type(broadcast_fanout) is not int or broadcast_fanout < 1:
            raise ValueError("broadcast_fanout debe ser un entero positivo")
        if metrics is not None and metrics.node_id != node_id:
            raise ValueError("Las métricas deben pertenecer a este nodo")

        self._node_id = node_id
        self._bind_host = host
        self._bind_port = port
        self._advertised_host = host if advertised_host is None else advertised_host
        self._seeds = tuple(dict.fromkeys(seeds))
        self._view_size = view_size
        self._gossip_fanout = gossip_fanout
        self._gossip_interval = gossip_interval
        self._heartbeat_interval = heartbeat_interval
        self._peer_timeout = peer_timeout
        self._broadcast_fanout = broadcast_fanout
        self._preferred_peer = preferred_peer
        self._on_message = on_message
        self._on_broadcast = on_broadcast
        self._metrics = metrics
        self._experimental_forward_duplicates = experimental_forward_duplicates
        self._chain_sync = ChainSync(chain_backend, self._send, chain_sync_timeout)
        self._seen_broadcasts: set[str] = set()
        self._contacts: dict[str, _Contact] = {}
        self._pending_probes: dict[str, tuple[str, asyncio.Future[None]]] = {}
        self._local_peer: Peer | None = None
        self._server: asyncio.Server | None = None
        self._tasks: tuple[asyncio.Task[None], ...] = ()

    @property
    def local_peer(self) -> Peer:
        if self._local_peer is None:
            raise RuntimeError("La membresía todavía no tiene un listener activo")
        return self._local_peer

    @property
    def peers(self) -> tuple[Peer, ...]:
        """Devuelve una copia de los pares disponibles en la vista parcial."""
        return tuple(contact.peer for contact in self._contacts.values() if contact.available)

    async def __aenter__(self) -> "Membership":
        if self._server is not None:
            raise RuntimeError("La membresía ya está activa")

        server = await start_listener(self._bind_host, self._bind_port, self._receive, metrics=self._metrics)
        try:
            bound_port = server.sockets[0].getsockname()[1]
            self._local_peer = Peer(self._node_id, self._advertised_host, bound_port)
        except ValueError:
            server.close()
            await server.wait_closed()
            raise

        self._server = server
        self._tasks = (
            asyncio.create_task(self._gossip_loop()),
            asyncio.create_task(self._heartbeat_loop()),
        )
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        self._server.close()
        self._local_peer = None
        for task in self._tasks:
            task.cancel()
        try:
            for task in self._tasks:
                with suppress(asyncio.CancelledError):
                    await task
        finally:
            await self._server.wait_closed()
            self._contacts.clear()
            self._pending_probes.clear()
            self._seen_broadcasts.clear()
            self._server = None
            self._tasks = ()

    async def broadcast(self, message_type: str, payload: dict, *, ttl: int = 8) -> str:
        """Publica un mensaje local y devuelve el identificador de la difusión."""
        event = Broadcast(uuid4().hex, self.local_peer.node_id, message_type, payload, ttl)
        await self._deliver_broadcast(event)
        return event.message_id

    async def synchronize_chain(self) -> None:
        """Descarga copias de pares distintos y las entrega al backend de cadena."""
        await self._chain_sync.synchronize(self.local_peer, self.peers)

    async def _deliver_broadcast(self, event: Broadcast, previous_hop: str | None = None) -> None:
        first_seen = event.message_id not in self._seen_broadcasts
        if not first_seen and not self._experimental_forward_duplicates:
            return
        # Registrar antes de esperar permite descartar copias recibidas en paralelo.
        self._seen_broadcasts.add(event.message_id)
        if first_seen and self._metrics is not None:
            self._metrics.record_propagation("emitted" if previous_hop is None else "received", event)

        operations = []
        if event.ttl > 0:
            local = self.local_peer
            eligible = [peer for peer in self.peers if peer.node_id not in (previous_hop, event.origin)]
            targets = sample(eligible, min(len(eligible), self._broadcast_fanout))
            # Si la aplicación conoce un destino prioritario, ocupa uno de los cupos
            if self._preferred_peer is not None and len(eligible) > len(targets):
                preferred = self._preferred_peer(event)
                i = 0
                while preferred is not None and i < len(eligible):
                    peer = eligible[i]
                    if peer.node_id == preferred and peer not in targets:
                        targets[-1] = peer
                        break
                    i += 1

            forwarded = asdict(event)
            forwarded["ttl"] -= 1
            wire = Message(BROADCAST_TYPE, local.node_id, forwarded)
            operations.extend(self._send(peer.host, peer.port, wire) for peer in targets)
        if first_seen and self._on_broadcast is not None:
            operations.append(self._on_broadcast(event))
        await asyncio.gather(*operations)

    def _gossip_message(self) -> Message:
        return Message("GOSSIP", self.local_peer.node_id, {
            "peer": asdict(self.local_peer),
            "peers": [asdict(peer) for peer in self.peers],
        })

    def _merge(self, sender: Peer, advertised: list[Peer]) -> None:
        local = self.local_peer
        # Los contactos anunciados por terceros se confirman mediante un PONG.
        candidates = {peer.node_id: _Contact(peer) for peer in advertised}
        candidates.update(self._contacts)
        candidates.pop(local.node_id, None)
        candidates.pop(sender.node_id, None)
        others = [
            contact for contact in candidates.values()
            if (contact.peer.host, contact.peer.port) != (local.host, local.port)
        ]
        selected = sample(others, min(len(others), self._view_size - 1))
        direct = self._contacts.get(sender.node_id)
        if direct is None or direct.peer != sender:
            direct = _Contact(sender)
        direct.available = True
        self._contacts = {contact.peer.node_id: contact for contact in (direct, *selected)}

    async def _receive(self, message: Message) -> None:
        if self._local_peer is None:
            return
        if message.type == BROADCAST_TYPE:
            try:
                event = Broadcast(**message.payload)
            except (TypeError, ValueError) as error:
                logger.debug("Difusión descartada: %s", error)
                return
            await self._deliver_broadcast(event, previous_hop=message.sender)
            return
        if message.type == CHAIN_PAGE:
            self._chain_sync.receive_page(message)
            return
        if message.type == "PONG":
            probe_id = message.payload.get("probe_id")
            pending = self._pending_probes.get(probe_id) if isinstance(probe_id, str) else None
            if pending is not None:
                expected_sender, response = pending
                if message.sender == expected_sender and not response.done():
                    response.set_result(None)
            return
        if message.type not in {"JOIN", "GOSSIP", "PING", CHAIN_GET}:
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

        if message.type == CHAIN_GET:
            await self._chain_sync.respond(local, sender, message.payload)
        elif message.type == "PING":
            probe_id = message.payload.get("probe_id")
            if isinstance(probe_id, str) and probe_id:
                reply = Message("PONG", local.node_id, {"probe_id": probe_id})
                await self._send(sender.host, sender.port, reply)
        elif message.type == "JOIN":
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

    async def _heartbeat_loop(self) -> None:
        while True:
            contacts = tuple(self._contacts.values())
            await asyncio.gather(*(self._probe(contact) for contact in contacts))
            await asyncio.sleep(self._heartbeat_interval)

    async def _probe(self, contact: _Contact) -> None:
        local = self.local_peer
        peer = contact.peer
        probe_id = uuid4().hex
        response = asyncio.get_running_loop().create_future()
        self._pending_probes[probe_id] = (peer.node_id, response)
        ping = Message("PING", local.node_id, {"peer": asdict(local), "probe_id": probe_id})
        try:
            async with asyncio.timeout(self._peer_timeout):
                await self._send(peer.host, peer.port, ping)
                await response
        except TimeoutError:
            # Durante la espera, gossip puede haber reemplazado el contacto.
            if self._contacts.get(peer.node_id) is contact:
                del self._contacts[peer.node_id]
                logger.debug("Par %s retirado por timeout", peer.node_id)
        else:
            if self._contacts.get(peer.node_id) is contact:
                contact.available = True
        finally:
            del self._pending_probes[probe_id]

    async def _send(self, host: str, port: int, message: Message) -> None:
        try:
            await send_message(host, port, message, metrics=self._metrics)
        except (OSError, UnicodeError) as error:
            logger.debug("No se pudo enviar %s a %s:%d: %s", message.type, host, port, error)
