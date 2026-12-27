"""Transporte de mensajes entre procesos por TCP."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import asdict, dataclass
from math import isfinite
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .metrics import NetworkMetrics

MAX_FRAME_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 5.0

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Message:
    type: str
    sender: str
    payload: dict

    def __post_init__(self) -> None:
        if not isinstance(self.type, str) or not self.type.strip():
            raise ValueError("type debe ser una cadena no vacía")
        if not isinstance(self.sender, str) or not self.sender.strip():
            raise ValueError("sender debe ser una cadena no vacía")
        if not isinstance(self.payload, dict):
            raise ValueError("payload debe ser un objeto JSON")


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"Valor fuera del formato JSON: {value}")


def _parse_float(value: str) -> float:
    result = float(value)
    if not isfinite(result):
        _reject_nonfinite(value)
    return result


def _decode_message(frame: bytes) -> Message:
    envelope = json.loads(
        frame.decode("utf-8"), parse_float=_parse_float, parse_constant=_reject_nonfinite,
    )
    if not isinstance(envelope, dict) or envelope.keys() != {"type", "sender", "payload"}:
        raise ValueError("El mensaje debe contener type, sender y payload")
    return Message(**envelope)


async def _close_connection(writer: asyncio.StreamWriter) -> None:
    writer.close()
    with suppress(OSError):
        await writer.wait_closed()


async def start_listener(
    host: str,
    port: int,
    on_message: Callable[[Message], Awaitable[None]],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    metrics: NetworkMetrics | None = None,
) -> asyncio.Server:
    """Escucha mensajes y entrega a on_message cada sobre válido."""

    async def receive(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(timeout):
                frame = await reader.readuntil(b"\n")
            message = _decode_message(frame)
            if metrics is not None:
                metrics.record_frame("received", message, len(frame))
        except (
            OSError, ValueError, RecursionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError,
        ) as error:
            logger.debug("Mensaje P2P descartado: %s", error)
            return
        finally:
            await _close_connection(writer)

        await on_message(message)

    return await asyncio.start_server(receive, host, port, limit=MAX_FRAME_BYTES - 1)


async def send_message(
    host: str,
    port: int,
    message: Message,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    metrics: NetworkMetrics | None = None,
) -> None:
    """Envía un sobre por TCP y cierra la conexión."""
    frame = (json.dumps(asdict(message), ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    if len(frame) > MAX_FRAME_BYTES:
        raise ValueError("El mensaje P2P supera el tamaño máximo")

    async with asyncio.timeout(timeout):
        _, writer = await asyncio.open_connection(host, port)
        try:
            writer.write(frame)
            await writer.drain()
            if metrics is not None:
                metrics.record_frame("sent", message, len(frame))
        finally:
            await _close_connection(writer)
