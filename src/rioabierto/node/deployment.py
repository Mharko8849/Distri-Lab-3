# El preparador de Compose se queda hasta que los doce nodos se hayan conectado

import argparse
import json
from math import isfinite
from pathlib import Path
from shutil import copyfile
from time import monotonic, sleep, time

from rioabierto.node.prepare import _node_ids, prepare_run


def prepare_network(root: Path, seed: int, duration: float, scale: float) -> list[Path]:

    scenario = json.loads(Path("config/scenarios/base.json").read_text(encoding="utf-8"))
    scenario["time"].update(duration_hours=duration, time_scale=scale)
    run = prepare_run(scenario, seed, root / "run")

    public = root / "public"
    public.mkdir(exist_ok=True)
    copyfile(run / "genesis.json", public / "genesis.json")
    (public / "start_at").unlink(missing_ok=True)

    # Al levantar la red otra vez descartamos los avisos del arranque anterior
    markers = []
    nodes = _node_ids(scenario)
    i = 0
    while i < len(nodes):
        marker = run / "nodes" / nodes[i] / "storage" / "ready"
        marker.unlink(missing_ok=True)
        markers.append(marker)
        i += 1
    return markers


def start_network(root: Path, markers: list[Path], timeout: float = 90) -> float:

    deadline = monotonic() + timeout
    elapsed = 0
    i = 0
    while i < len(markers):
        marker = markers[i]
        if monotonic() >= deadline:
            raise TimeoutError(f"Falta el aviso de {marker.parent.parent.name}")
        if not marker.is_file():
            sleep(0.1)
            continue

        # Retomamos desde la última ventana confirmada, igual que en el lanzador local
        if marker.is_symlink():
            raise ValueError("El aviso de inicio no puede ser un enlace")
        seconds = float(marker.read_text(encoding="utf-8"))
        if not isfinite(seconds) or seconds < 0:
            raise ValueError("Tiempo transcurrido inválido")
        elapsed = max(elapsed, seconds)
        i += 1

    start_at = time() + 1 - elapsed
    public = root / "public"
    temp = public / "start.tmp"
    temp.write_text(str(start_at), encoding="utf-8")
    temp.replace(public / "start_at")
    return start_at


def main() -> None:

    parser = argparse.ArgumentParser(description="Prepara el escenario base de Compose")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--duration-hours", type=float, default=24)
    parser.add_argument("--time-scale", type=float, default=300)
    args = parser.parse_args()

    root = Path("/data")
    try:
        markers = prepare_network(root, args.seed, args.duration_hours, args.time_scale)
        print(f"Semilla: {args.seed} | Nodos preparados: {len(markers)}")

        # Compose ya puede montar los archivos y arrancar los nodos
        Path("/tmp/prepared").touch()
        start_at = start_network(root, markers)
        print(f"Nodos conectados: {len(markers)} | Inicio común: {start_at}")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
