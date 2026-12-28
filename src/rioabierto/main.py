# Punto de entrada para un único nodo de RíoAbierto

import argparse
import asyncio
import json
import os
import sys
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


async def run(args) -> None:

    node = Node(args.node_dir, args.genesis, host=args.host, port=args.port,
                seeds=args.peer, advertised_host=args.advertised_host)

    async with node.member:
        report(node, "listening", port=node.member.local_peer.port, pid=os.getpid())
        await node.connect()

        elapsed = min(node.ledger.height * node.clock.block_seconds, node.clock.duration_seconds)
        report(node, "ready", peers=len(node.member.peers), height=node.ledger.height,
               elapsed=node.clock.real_seconds(elapsed))

        # El lanzador local espera a que todos estén listos antes de enviar la hora
        start_at = args.start_at
        if args.local:
            start_at = float(await asyncio.to_thread(sys.stdin.readline))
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
    parser.add_argument("--peer", type=peer_address, action="append", default=[], help="Contacto inicial host:puerto")
    start = parser.add_mutually_exclusive_group(required=True)
    start.add_argument("--start-at", type=float, help="Hora Unix de inicio común del episodio")
    start.add_argument("--local", action="store_true", help="Recibir la hora desde el lanzador local")

    try:
        asyncio.run(run(parser.parse_args()))
    except TimeoutError:
        parser.error("No se pudo sincronizar con dos pares en 45 segundos")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
