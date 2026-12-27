# Guardamos por separado lo que emite cada estación y lo que conoce el evaluador

import json
import re
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .generator import Episode


READING_FIELDS = {"station_id", "seq", "timestamp", "mn", "cu", "ph"}


def _write_jsonl(path: Path, records: list[dict], station_id: str | None = None) -> None:

    with path.open("w", encoding="utf-8", newline="\n") as file:
        i = 0
        while i < len(records):
            record = records[i]

            # Si se cuela una etiqueta o una lectura ajena, frenamos la exportación
            if station_id is not None:
                if set(record) != READING_FIELDS or record["station_id"] != station_id:
                    raise ValueError(f"Lectura inválida para la estación {station_id}")

            line = json.dumps(record, ensure_ascii=False, allow_nan=False)
            file.write(line + "\n")
            i += 1


def _write_parameters(path: Path, episode: Episode) -> None:

    # Guardamos el escenario usado y los sorteos para poder revisar el experimento
    segments = []
    i = 0
    while i < len(episode.segments):
        segments.append(asdict(episode.segments[i]))
        i += 1

    faults = {}
    stations = list(episode.faults)
    i = 0
    while i < len(stations):
        station_id = stations[i]
        plan = episode.faults[station_id]
        faults[station_id] = asdict(plan) if plan is not None else None
        i += 1

    parameters = {
        "seed": episode.seed,
        "scenario": episode.scenario,
        "segments": segments,
        "faults": faults,
    }

    with path.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(parameters, file, indent=2, ensure_ascii=False, allow_nan=False)
        file.write("\n")


def save_episode(episode: Episode, output_dir: str | Path = "data") -> None:

    # Solo los archivos de readings se entregan a las estaciones
    root = Path(output_dir)
    readings_dir = root / "readings"
    truth_dir = root / "truth"

    if readings_dir.is_symlink() or truth_dir.is_symlink():
        raise ValueError("Las carpetas de lecturas y evaluación deben estar separadas")

    readings_dir.mkdir(parents=True, exist_ok=True)
    truth_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    station_ids = list(episode.readings)
    existing = list(readings_dir.glob("*.jsonl"))
    i = 0
    while i < len(existing):
        if existing[i].stem not in episode.readings:
            raise ValueError("Hay archivos de otras estaciones, usa otra carpeta para este episodio")
        i += 1

    # Preparamos todos los archivos antes de reemplazar los de una ejecución anterior
    with TemporaryDirectory(dir=root) as directory:
        temp = Path(directory)
        temp_readings = temp / "readings"
        temp_readings.mkdir()

        i = 0
        while i < len(station_ids):
            station_id = station_ids[i]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", station_id):
                raise ValueError(f"Identificador de estación inválido: {station_id}")

            path = temp_readings / f"{station_id}.jsonl"
            _write_jsonl(path, episode.readings[station_id], station_id)
            i += 1

        # El evaluador conserva también las muestras perdidas, con reported en null
        truth_path = temp / "truth.jsonl"
        _write_jsonl(truth_path, episode.truth)
        truth_path.chmod(0o600)

        parameters_path = temp / "parameters.json"
        _write_parameters(parameters_path, episode)
        parameters_path.chmod(0o600)

        i = 0
        while i < len(station_ids):
            filename = f"{station_ids[i]}.jsonl"
            (temp_readings / filename).replace(readings_dir / filename)
            i += 1

        truth_path.replace(truth_dir / "truth.jsonl")
        parameters_path.replace(truth_dir / "parameters.json")
