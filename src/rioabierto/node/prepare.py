# Preparamos los archivos de una ejecución antes de arrancar los nodos

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from rioabierto.chain import ChainStorage, build_genesis, canonical_hash, generate_keypair
from rioabierto.chain.genesis import DEFAULT_EXTRA_VALIDATORS
from rioabierto.simulation.clock import SimulationClock
from rioabierto.simulation.generator import generate_episode
from rioabierto.simulation.truth import save_episode


def _node_ids(scenario: dict) -> list[str]:

    stations = scenario["stations"]
    ids = []
    i = 0
    while i < len(stations):
        node_id = stations[i]["station_id"]
        if not isinstance(node_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", node_id):
            raise ValueError("Identificador de estación inválido")
        if node_id in ids or node_id in DEFAULT_EXTRA_VALIDATORS:
            raise ValueError(f"Identificador repetido o reservado: {node_id}")

        ids.append(node_id)
        i += 1

    ids.extend(DEFAULT_EXTRA_VALIDATORS)
    return ids


def _save_json(path: Path, data: dict) -> None:

    with path.open("x", encoding="utf-8", newline="\n") as file:
        json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)
        file.write("\n")


def _create_run(root: Path, scenario: dict, seed: int, ids: list[str]) -> None:

    episode = generate_episode(scenario, seed)
    save_episode(episode, root)

    # La semilla reproduce el río, cada identidad recibe una clave aleatoria
    public_keys = {}
    i = 0
    while i < len(ids):
        node_id = ids[i]
        inputs = root / "nodes" / node_id / "input"
        inputs.mkdir(parents=True, mode=0o700)
        private_key, public_keys[node_id] = generate_keypair()

        config = {
            "node_id": node_id,
            "private_key": private_key,
            "time_scale": scenario["time"]["time_scale"],
        }
        _save_json(inputs / "node.json", config)
        (inputs / "node.json").chmod(0o600)

        # N1 y N2 validan bloques sin emitir mediciones
        if node_id in episode.readings:
            series = root / "readings" / f"{node_id}.jsonl"
            series.rename(inputs / "readings.jsonl")
        i += 1

    (root / "readings").rmdir()

    # Los validadores que también son estaciones usan la misma identidad
    genesis = build_genesis(scenario, public_keys)
    _save_json(root / "genesis.json", genesis.header)

    i = 0
    while i < len(ids):
        storage = root / "nodes" / ids[i] / "storage"
        storage.mkdir(mode=0o700)
        ChainStorage(storage).save([genesis])
        i += 1


def _manifest(root: Path, scenario: dict, seed: int, ids: list[str]) -> dict:

    truth = root / "truth"
    records = truth / "truth.jsonl"
    parameters = truth / "parameters.json"
    if truth.is_symlink() or records.is_symlink() or parameters.is_symlink():
        raise ValueError("Los archivos de evaluación no pueden ser enlaces simbólicos")
    if not records.is_file() or not parameters.is_file():
        raise ValueError("Faltan los archivos privados del evaluador")

    # Solo comparamos archivos fijos, la cadena de cada nodo irá creciendo
    genesis = root / "genesis.json"
    if not genesis.is_file() or genesis.is_symlink():
        raise ValueError("Falta el génesis público")
    genesis_hash = canonical_hash(json.loads(genesis.read_text(encoding="utf-8")))
    files = [genesis]
    i = 0
    while i < len(ids):
        node = root / "nodes" / ids[i]
        inputs = node / "input"
        storage = node / "storage"
        chain = storage / "chain.jsonl"
        if node.is_symlink() or inputs.is_symlink() or storage.is_symlink():
            raise ValueError(f"Carpeta de nodo inválida: {ids[i]}")
        if not chain.is_file() or chain.is_symlink():
            raise ValueError(f"Falta la cadena local de {ids[i]}")

        # Basta leer la primera línea, el nodo validará el resto al arrancar
        with chain.open(encoding="utf-8") as file:
            first = json.loads(file.readline())
        if first["block"]["block_hash"] != genesis_hash or canonical_hash(first["header"]) != genesis_hash:
            raise ValueError(f"La cadena de {ids[i]} pertenece a otra ejecución")

        expected = [inputs / "node.json"]
        if ids[i] not in DEFAULT_EXTRA_VALIDATORS:
            expected.append(inputs / "readings.jsonl")
        if not inputs.is_dir() or set(inputs.iterdir()) != set(expected):
            raise ValueError(f"Revisa los archivos de entrada de {ids[i]}")
        files.extend(expected)
        i += 1

    hashes = {}
    i = 0
    while i < len(files):
        path = files[i]
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Archivo de ejecución inválido: {path}")
        hashes[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
        i += 1

    return {"seed": seed, "scenario_hash": canonical_hash(scenario), "files": hashes}


def prepare_run(scenario: dict, seed: int, output_dir: str | Path) -> Path:

    root = Path(output_dir)
    SimulationClock(scenario["time"])
    ids = _node_ids(scenario)

    if root.is_symlink():
        raise ValueError("La carpeta de ejecución no puede ser un enlace simbólico")

    if root.exists():
        manifest = root / "run.json"
        if not manifest.is_file() or manifest.is_symlink() or (root / "nodes").is_symlink():
            raise ValueError("La carpeta ya existe y no contiene una ejecución válida")

        saved = json.loads(manifest.read_text(encoding="utf-8"))
        if saved["seed"] != seed or saved["scenario_hash"] != canonical_hash(scenario):
            raise ValueError("La semilla o el escenario cambiaron, usa otra carpeta para iniciar un episodio")
        if saved != _manifest(root, scenario, seed, ids):
            raise ValueError("Los archivos de la ejecución cambiaron, revisa los datos antes de reiniciar")
        return root

    # Publicamos la carpeta solo cuando están listos todos los nodos
    root.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root.parent) as directory:
        temp = Path(directory) / "run"
        temp.mkdir(mode=0o700)
        _create_run(temp, scenario, seed, ids)
        _save_json(temp / "run.json", _manifest(temp, scenario, seed, ids))
        temp.rename(root)

    return root


def main() -> None:

    parser = argparse.ArgumentParser(description="Prepara las identidades y las series de RíoAbierto")
    parser.add_argument("--scenario", type=Path, default=Path("config/scenarios/base.json"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--duration-hours", type=float)
    parser.add_argument("--time-scale", type=float)
    args = parser.parse_args()

    try:
        scenario = json.loads(args.scenario.read_text(encoding="utf-8"))
        if args.duration_hours is not None:
            scenario["time"]["duration_hours"] = args.duration_hours
        if args.time_scale is not None:
            scenario["time"]["time_scale"] = args.time_scale

        output = args.output_dir or Path("data/runs") / f"{args.scenario.stem}-{args.seed}"
        root = prepare_run(scenario, args.seed, output)
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
        parser.error(str(error))

    print(f"Ejecución lista: {root} | Semilla: {args.seed}")
    print(f"Nodos: {len(_node_ids(scenario))} | Génesis público: {root / 'genesis.json'}")


if __name__ == "__main__":
    main()
