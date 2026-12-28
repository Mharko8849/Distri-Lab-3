# Punto de entrada para un único nodo de RíoAbierto

import argparse
import asyncio
import json
import os
import socket
import sys
from contextlib import nullcontext
from math import isfinite
from pathlib import Path

from rioabierto.node.runtime import Node


def peer_address(text: str) -> tuple[str, int]:

    host, _, port = text.rpartition(":")
    if not host or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise argparse.ArgumentTypeError("Usa una dirección del tipo host:puerto")
    return host, int(port)


def report(node: Node, event: str, **details) -> None:

    message = {"node": node.node_id, "event": event, **details}
    print(json.dumps(message), flush=True)


async def wait_for_start(path: Path, storage: Path, elapsed: float) -> float:

    # Un nodo que se reincorpora usa la hora que ya recibió el resto
    if not path.is_file():
        temp = storage / "ready.tmp"
        temp.write_text(str(elapsed), encoding="utf-8")
        temp.replace(storage / "ready")

        try:
            async with asyncio.timeout(100):
                while not path.is_file():
                    await asyncio.sleep(0.1)
        except TimeoutError:
            raise ValueError("El preparador no publicó la hora de inicio") from None

    return float(path.read_text(encoding="utf-8"))


async def run(args) -> None:

    # En Compose anunciamos la IP del contenedor para evitar una consulta DNS por envío
    advertised_host = args.advertised_host
    if args.start_file and advertised_host:
        advertised_host = socket.gethostbyname(advertised_host)

    node = Node(args.node_dir, args.genesis, host=args.host, port=args.port,
                seeds=args.peer, advertised_host=advertised_host)

    api = nullcontext()
    if node.node_id in ("N1", "N2"):
        # Las estaciones no necesitan cargar FastAPI ni abrir otro puerto
        from rioabierto.api.server import ApiServer

        port = args.api_port
        if port is None:
            port = 8001 if node.node_id == "N1" else 8002
        api = ApiServer(node, args.api_host, port)
    elif args.api_port is not None:
        raise ValueError("Solo N1 y N2 ofrecen la API HTTP")

    async with node.member, api as api_port:
        report(node, "listening", port=node.member.local_peer.port, pid=os.getpid(), api_port=api_port)
        await node.connect()

        confirmed = min(node.ledger.height * node.clock.block_seconds, node.clock.duration_seconds)
        elapsed = node.clock.real_seconds(confirmed)
        report(node, "ready", peers=len(node.member.peers), height=node.ledger.height, elapsed=elapsed)

        # El lanzador local espera a que todos estén listos antes de enviar la hora
        start_at = args.start_at
        if args.local:
            start_at = float(await asyncio.to_thread(sys.stdin.readline))
        elif args.start_file:
            start_at = await wait_for_start(args.start_file, args.node_dir / "storage", elapsed)
        if not isfinite(start_at):
            raise ValueError("La hora de inicio debe ser un tiempo Unix finito")

        await node.play(start_at)
        report(node, "finished", height=node.ledger.height, tip=node.ledger.tip_hash,
               readings=len(node.ledger.query_readings()))

        # Seguimos atendiendo a los pares que necesiten recuperar la cadena
        if args.local:
            await asyncio.to_thread(sys.stdin.readline)
        else:
            await asyncio.Event().wait()


def main() -> None:

    parser = argparse.ArgumentParser(description="Ejecuta un nodo de RíoAbierto")
    parser.add_argument("--node-dir", required=True, type=Path)
    parser.add_argument("--genesis", required=True, type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--advertised-host", help="Nombre que usarán los demás pares para conectar")
    parser.add_argument("--port", type=int, default=0, help="Puerto TCP, 0 para asignarlo automáticamente")
    parser.add_argument("--api-host", default="127.0.0.1", help="Dirección de escucha HTTP")
    parser.add_argument("--api-port", type=int, help="Puerto HTTP de N1 o N2, 0 para elegir uno libre")
    parser.add_argument("--peer", type=peer_address, action="append", default=[], help="Contacto inicial host:puerto")
    start = parser.add_mutually_exclusive_group(required=True)
    start.add_argument("--start-at", type=float, help="Hora Unix de inicio común del episodio")
    start.add_argument("--start-file", type=Path, help="Archivo con la hora común publicada por Compose")
    start.add_argument("--local", action="store_true", help="Recibir la hora desde el lanzador local")

    try:
        args = parser.parse_args()
        if args.api_port is not None and not 0 <= args.api_port <= 65535:
            parser.error("El puerto HTTP debe estar entre 0 y 65535")
        asyncio.run(run(args))
    except TimeoutError:
        parser.error("No se pudo sincronizar con dos pares en 45 segundos")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
