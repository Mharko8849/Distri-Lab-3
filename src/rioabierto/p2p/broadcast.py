"""Datos de una difusión de aplicación."""

from dataclasses import dataclass
from re import fullmatch

from .chain_sync import CHAIN_GET, CHAIN_PAGE
from .transport import Message

BROADCAST_TYPE = "BROADCAST"
_CONTROL_TYPES = {"JOIN", "GOSSIP", "PING", "PONG", CHAIN_GET, CHAIN_PAGE, BROADCAST_TYPE}


@dataclass(frozen=True)
class Broadcast:
    message_id: str
    origin: str
    type: str
    payload: dict
    ttl: int

    def __post_init__(self) -> None:
        if not isinstance(self.message_id, str) or not fullmatch(r"[0-9a-f]{32}", self.message_id):
            raise ValueError("message_id debe tener 32 dígitos hexadecimales en minúsculas")
        Message(self.type, self.origin, self.payload)
        if self.type in _CONTROL_TYPES:
            raise ValueError("Los mensajes de control no se pueden difundir")
        if type(self.ttl) is not int or self.ttl < 0:
            raise ValueError("ttl debe ser un entero no negativo")
