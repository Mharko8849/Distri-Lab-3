"""Registros por nodo para los experimentos de red."""

from __future__ import annotations

import csv
from dataclasses import astuple, dataclass, fields
from pathlib import Path
from time import time_ns
from typing import TYPE_CHECKING

from .broadcast import BROADCAST_TYPE
from .chain_sync import CHAIN_GET, CHAIN_PAGE

if TYPE_CHECKING:
    from .broadcast import Broadcast
    from .transport import Message


@dataclass(frozen=True)
class FrameRecord:
    node_id: str
    direction: str
    timestamp_ns: int
    message_type: str
    sender: str
    message_id: str | None
    application_type: str | None
    request_id: str | None
    block_height: int | None
    size_bytes: int


@dataclass(frozen=True)
class PropagationRecord:
    node_id: str
    direction: str
    timestamp_ns: int
    message_id: str
    origin: str
    application_type: str


class NetworkMetrics:
    """Conserva una fila por trama TCP y otra por emisión o primera recepción."""

    def __init__(self, node_id: str) -> None:
        self.node_id = node_id
        self._frames: list[FrameRecord] = []
        self._propagation: list[PropagationRecord] = []

    @property
    def frames(self) -> tuple[FrameRecord, ...]:
        return tuple(self._frames)

    @property
    def propagation(self) -> tuple[PropagationRecord, ...]:
        return tuple(self._propagation)

    def record_frame(self, direction: str, message: Message, size_bytes: int) -> None:
        message_id = application_type = request_id = block_height = None
        if message.type == BROADCAST_TYPE:
            message_id = message.payload.get("message_id")
            application_type = message.payload.get("type")
        elif message.type in {CHAIN_GET, CHAIN_PAGE}:
            request_id = message.payload.get("request_id")
            block_height = message.payload.get("height")
        self._frames.append(FrameRecord(
            self.node_id, direction, time_ns(), message.type, message.sender,
            message_id if isinstance(message_id, str) else None,
            application_type if isinstance(application_type, str) else None,
            request_id if isinstance(request_id, str) else None,
            block_height if type(block_height) is int else None, size_bytes,
        ))

    def record_propagation(self, direction: str, event: Broadcast) -> None:
        self._propagation.append(PropagationRecord(
            self.node_id, direction, time_ns(), event.message_id, event.origin, event.type,
        ))

    def write_csv(self, directory: str | Path) -> None:
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        for name, schema, records in (
            ("frames.csv", FrameRecord, self._frames),
            ("propagation.csv", PropagationRecord, self._propagation),
        ):
            with (root / name).open("w", encoding="utf-8", newline="") as file:
                writer = csv.writer(file)
                writer.writerow(field.name for field in fields(schema))
                writer.writerows(astuple(record) for record in records)
