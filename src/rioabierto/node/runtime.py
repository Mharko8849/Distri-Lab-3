# Un proceso une su serie, su cadena y sus conexiones TCP

import asyncio
import json
from pathlib import Path
from time import time

from rioabierto.chain import ChainStorage, ConsensusEngine, Ledger, canonical_hash
from rioabierto.chain import proposer_for, public_key_from_private, sign_reading
from rioabierto.chain.crypto import extract_unsigned_reading
from rioabierto.p2p.broadcast import Broadcast
from rioabierto.p2p.chain_sync import ChainBlock
from rioabierto.p2p.membership import Membership
from rioabierto.simulation.clock import SimulationClock


def _load_ledger(genesis_path: Path, directory: Path) -> Ledger:

    # Usamos la cabecera pública para comprobar incluso el primer bloque del disco
    header = json.loads(genesis_path.read_text(encoding="utf-8"))
    genesis = ChainBlock(header, {
        "block_hash": canonical_hash(header),
        "readings": [],
        "signatures": [],
    })
    storage = ChainStorage(directory / "storage")
    if not storage.path.is_file():
        raise ValueError("Falta la cadena del nodo, revisa la preparación")
    return Ledger(genesis, storage=storage)


def _check_identity(ledger: Ledger, node_id: str, private_key: str) -> None:

    if not ledger.is_station(node_id) and not ledger.is_validator(node_id):
        raise ValueError("El nodo no está registrado en el génesis")

    public_key = public_key_from_private(private_key)
    entries = ledger.get_stations() + list(ledger.validators)
    i = 0
    while i < len(entries):
        entry = entries[i]
        identity = entry.get("station_id", entry.get("validator_id"))
        if identity == node_id and public_key != entry["public_key"]:
            raise ValueError(f"La clave privada no corresponde a {node_id}")
        i += 1


def _load_readings(path: Path, node_id: str) -> list[dict]:

    readings = []
    with path.open(encoding="utf-8") as file:
        line = file.readline()
        while line:
            reading = extract_unsigned_reading(json.loads(line))
            if reading["station_id"] != node_id:
                raise ValueError(f"La serie contiene una lectura ajena a {node_id}")
            readings.append(reading)
            line = file.readline()
    return readings


class Node:

    def __init__(self, directory: Path, genesis_path: Path, *, host: str, port: int,
                 seeds: list[tuple[str, int]], advertised_host: str | None = None,
                 membership_class: type[Membership] = Membership):

        inputs = directory / "input"
        config = json.loads((inputs / "node.json").read_text(encoding="utf-8"))
        self.node_id = config["node_id"]
        self._private_key = config["private_key"]
        self.ledger = _load_ledger(genesis_path, directory)
        _check_identity(self.ledger, self.node_id, self._private_key)

        timing = self.ledger.genesis.header["nominal_params"]["time"]
        self.clock = SimulationClock(timing, time_scale=config["time_scale"])
        self.readings = []
        if self.ledger.is_station(self.node_id):
            self.readings = _load_readings(inputs / "readings.jsonl", self.node_id)

        self.engine = ConsensusEngine(
            self.node_id, self.ledger, private_key_hex=self._private_key,
            send_broadcast=self._send, request_sync=self._sync, time_scale=self.clock.time_scale,
        )
        # En los experimentos usamos la misma red con registros de tiempo y cortes controlados
        self.member = membership_class(
            self.node_id, host, port, seeds=seeds, advertised_host=advertised_host,
            on_broadcast=self.engine.handle_broadcast, chain_backend=self.ledger,
            gossip_interval=0.25, heartbeat_interval=0.25, broadcast_fanout=4,
            preferred_peer=self._reading_target,
        )

    def _reading_target(self, event: Broadcast) -> str | None:

        if event.type != "READING":
            return None

        # La difusión ocurre antes de verificar la lectura en la cadena
        timestamp = event.payload.get("timestamp")
        if type(timestamp) not in (int, float) or not 0 <= timestamp < self.clock.duration_seconds:
            return None

        height = int(timestamp // self.clock.block_seconds) + 1
        if height <= self.ledger.height:
            return None

        # Al cambiar de hora puede estar pendiente el cierre de la ventana anterior
        round_num = self.engine.current_round if height == self.ledger.height + 1 else 0
        return proposer_for(self.ledger.validators, height, round_num)

    async def _send(self, kind: str, payload: dict) -> str:
        return await self.member.broadcast(kind, payload)

    async def _sync(self) -> None:
        await self.member.synchronize_chain()

    async def connect(self) -> None:

        # Antes de emitir necesitamos al menos dos fuentes para comparar las copias
        async with asyncio.timeout(45):
            while len(self.member.peers) < 2 or not await self.engine.synchronize_chain():
                await asyncio.sleep(0.1)

    async def _emit(self, reading: dict) -> None:

        # Si nos reincorporamos, las ventanas confirmadas ya quedaron atrás
        if reading["timestamp"] < self.ledger.height * self.ledger.block_seconds:
            return
        signed = sign_reading(reading, self._private_key)
        await self.member.broadcast("READING", signed)

    async def _wait_for_chain(self, start_at: float) -> None:

        # Si perdimos el último COMMIT no habrá otro bloque que nos avise
        retry_at = start_at + self.clock.real_seconds(self.clock.duration_seconds) + 3
        disconnected = False
        while self.ledger.height < self.ledger.max_height:
            if len(self.member.peers) < 2:
                disconnected = True
            elif disconnected or time() >= retry_at:
                disconnected = not await self.engine.synchronize_chain()
                retry_at = max(retry_at, time() + 5)
            await asyncio.sleep(0.2)

    async def play(self, start_at: float) -> None:

        await self.engine.start(start_at=start_at)
        try:
            async with asyncio.TaskGroup() as tasks:
                if self.ledger.is_station(self.node_id):
                    tasks.create_task(self.clock.play(self.readings, self._emit, start_at=start_at))
                tasks.create_task(self._wait_for_chain(start_at))
        finally:
            await self.engine.stop()
