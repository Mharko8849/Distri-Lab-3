# Arranque local de un proceso por nodo, con puertos asignados por el sistema

import argparse
import asyncio
import json
import sys
from pathlib import Path
from time import time


async def _receive(process, event: str) -> dict:

    line = await process.stdout.readline()
    if not line:
        raise RuntimeError(f"El proceso {process.pid} terminó antes de enviar {event}")
    message = json.loads(line)
    if message["event"] != event:
        raise RuntimeError(f"Se esperaba {event} de {message['node']}")
    return message


async def _launch(root: Path, node_id: str, seeds: list[int], api_port: int = 0):

    command = [
        sys.executable, "-m", "rioabierto.main", "--local",
        "--node-dir", str(root / "nodes" / node_id), "--genesis", str(root / "genesis.json"),
    ]
    if node_id in ("N1", "N2"):
        command.extend(["--api-port", str(api_port)])

    i = 0
    while i < len(seeds):
        command.extend(["--peer", f"127.0.0.1:{seeds[i]}"])
        i += 1

    return await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )


async def _close(process) -> None:

    process.stdin.close()
    try:
        await asyncio.wait_for(process.wait(), timeout=3)
    except TimeoutError:
        process.kill()
        await process.wait()


async def run_local(root: Path, timeout: float = 600, *, api_port: int = 0,
                    keep_alive: bool = False) -> list[dict]:

    # N1 y N2 sirven de contactos iniciales, después cada nodo mantiene su vista
    header = json.loads((root / "genesis.json").read_text(encoding="utf-8"))
    ids = ["N1", "N2"]
    i = 0
    while i < len(header["stations"]):
        ids.append(header["stations"][i]["station_id"])
        i += 1

    processes = []
    seeds = []
    try:
        async with asyncio.timeout(timeout):
            i = 0
            while i < len(ids):
                port = api_port + 1 if i == 1 and api_port else api_port
                process = await _launch(root, ids[i], seeds, port)
                processes.append(process)
                if i < 2:
                    info = await _receive(process, "listening")
                    seeds.append(info["port"])
                    print(f"API {ids[i]}: http://127.0.0.1:{info['api_port']}", flush=True)
                i += 1

            elapsed = 0
            i = 0
            while i < len(processes):
                if i >= 2:
                    await _receive(processes[i], "listening")
                ready = await _receive(processes[i], "ready")
                if ready["node"] != ids[i]:
                    raise RuntimeError(f"La identidad local no coincide con {ids[i]}")
                elapsed = max(elapsed, ready["elapsed"])
                i += 1

            # Al reiniciar el grupo retomamos desde la última ventana confirmada
            start_at = time() + 0.75 - elapsed
            print(f"Nodos conectados: {len(ids)} | Inicio común: {start_at:.3f}", flush=True)
            i = 0
            while i < len(processes):
                processes[i].stdin.write(f"{start_at}\n".encode())
                await processes[i].stdin.drain()
                i += 1

            results = []
            i = 0
            while i < len(processes):
                result = await _receive(processes[i], "finished")
                result["pid"] = processes[i].pid
                results.append(result)
                print(f"{ids[i]} | PID {result['pid']} | Altura {result['height']} | "
                      f"Lecturas {result['readings']}", flush=True)
                if result["tip"] != results[0]["tip"]:
                    raise RuntimeError("Los nodos terminaron con hashes distintos")
                i += 1

            print(f"Hash final común: {results[0]['tip']}", flush=True)

        if keep_alive:
            print("API disponible para consultas, pulsa Ctrl+C para cerrar la red", flush=True)
            await asyncio.Event().wait()
        return results
    finally:
        async with asyncio.TaskGroup() as tasks:
            i = 0
            while i < len(processes):
                tasks.create_task(_close(processes[i]))
                i += 1


def main() -> None:

    parser = argparse.ArgumentParser(description="Levanta la red local de RíoAbierto por TCP")
    parser.add_argument("--run-dir", type=Path, default=Path("data/runs/base-42"))
    parser.add_argument("--timeout", type=float, default=600, help="Plazo en segundos reales")
    parser.add_argument("--api-port", type=int, default=8001, help="Puerto HTTP de N1, N2 usa el siguiente")
    parser.add_argument("--keep-alive", action="store_true", help="Mantener la red abierta para consultas")
    args = parser.parse_args()
    if not 0 <= args.api_port <= 65534:
        parser.error("El puerto HTTP inicial debe estar entre 0 y 65534")

    try:
        asyncio.run(run_local(args.run_dir, args.timeout, api_port=args.api_port, keep_alive=args.keep_alive))
    except TimeoutError:
        parser.error("Se agotó el tiempo de espera para completar el episodio")
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
