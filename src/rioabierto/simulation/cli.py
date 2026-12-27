# Simulador de RíoAbierto desde la terminal

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .clock import SimulationClock
from .generator import generate_episode
from .truth import save_episode


def build_parser() -> argparse.ArgumentParser:

    parser = argparse.ArgumentParser(
        prog="python -m rioabierto.simulation.cli",
        description="Genera las series de las estaciones y el registro de verdad del río",
        allow_abbrev=False,
    )

    parser.add_argument(
        "--scenario", type=Path, default=Path("config/scenarios/base.json"),
        help="Archivo JSON del escenario (por defecto: %(default)s)",
    )
    parser.add_argument("--seed", type=int, default=42, help="Semilla del episodio (por defecto: 42)")
    parser.add_argument(
        "--output-dir", type=Path, default=Path("data"),
        help="Carpeta de salida (por defecto: %(default)s). Reemplaza las series anteriores",
    )
    parser.add_argument(
        "--duration-hours", type=float,
        help="Duración simulada en horas, por ejemplo 0.25 para simular 15 minutos",
    )
    parser.add_argument(
        "--time-scale", type=float,
        help="Velocidad de reproducción (por defecto: la del escenario). Usa 3000 para el modo rápido",
    )
    parser.add_argument(
        "--play", metavar="ESTACIÓN",
        help="Después de guardar el episodio, reproduce una estación en la terminal, por ejemplo S5",
    )

    return parser


async def _emit(reading: dict) -> None:

    # Mostramos cada lectura cuando le toca salir, sin incluir datos del evaluador
    print(json.dumps(reading, ensure_ascii=False, allow_nan=False), flush=True)


def main(argv: list[str] | None = None) -> None:

    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        scenario = json.loads(args.scenario.read_text(encoding="utf-8"))

        # Estos cambios solo se aplican a la ejecución actual
        if args.duration_hours is not None:
            scenario["time"]["duration_hours"] = args.duration_hours

        if args.time_scale is not None:
            scenario["time"]["time_scale"] = args.time_scale

        clock = SimulationClock(scenario["time"])
        episode = generate_episode(scenario, seed=args.seed)

        if args.play is not None and args.play not in episode.readings:
            parser.error(f"La estación {args.play} no existe en el escenario")

        save_episode(episode, args.output_dir)

    except json.JSONDecodeError as error:
        parser.error(f"JSON inválido en {args.scenario}, línea {error.lineno}, columna {error.colno}")
    except KeyError as error:
        parser.error(f"Falta un campo o una referencia en {args.scenario}: {error}")
    except (TypeError, AttributeError) as error:
        parser.error(f"Revisa la estructura y los tipos de datos de {args.scenario}: {error}")
    except (ValueError, OverflowError, OSError) as error:
        parser.error(str(error))

    series = list(episode.readings.values())
    emitted = 0
    i = 0
    while i < len(series):
        emitted += len(series[i])
        i += 1

    # Con --play dejamos la salida estándar solo para las lecturas JSONL
    summary = sys.stderr if args.play is not None else sys.stdout
    total = len(episode.truth)

    print(f"Escenario: {args.scenario} | Semilla: {episode.seed}", file=summary)
    print(f"Estaciones: {len(episode.readings)} | Muestras previstas: {total}", file=summary)
    print(f"Lecturas generadas: {emitted} | Pérdidas: {total - emitted}", file=summary)
    print(f"Archivos guardados en: {args.output_dir}", file=summary)

    if args.play is not None:
        seconds = clock.real_seconds(clock.duration_seconds)
        print(f"Reproduciendo {args.play} a {clock.time_scale:g}× durante {seconds:g} s", file=summary)
        asyncio.run(clock.play(episode.readings[args.play], _emit))


if __name__ == "__main__":
    main()
