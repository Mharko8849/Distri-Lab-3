"""Construcción y validación del bloque génesis desde escenarios de RíoAbierto."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from operator import itemgetter

from rioabierto.p2p.chain_sync import ChainBlock

from .canonical import canonical_hash
from .crypto import derive_keypair, is_hex64
from .models import GENESIS_PREV_HASH

DEFAULT_EXTRA_VALIDATORS = ("N1", "N2")


def _extract_nominal_params(scenario: dict) -> dict:
    time_cfg = scenario["time"]
    river_cfg = scenario["river"]
    sensor_classes = scenario["sensor_classes"]

    return {
        "time": {
            "duration_hours": time_cfg["duration_hours"],
            "sample_interval_minutes": time_cfg["sample_interval_minutes"],
            "samples_per_block": time_cfg["samples_per_block"],
        },
        "river": {
            "velocity_km_per_hour": river_cfg["velocity_km_per_hour"],
            "event": deepcopy(river_cfg["event"]),
            "mn": deepcopy(river_cfg["mn"]),
            "cu": deepcopy(river_cfg["cu"]),
            "ph": deepcopy(river_cfg["ph"]),
        },
        "sensor_noise_stddev": {
            sensor_class: deepcopy(class_cfg["noise_stddev"])
            for sensor_class, class_cfg in sensor_classes.items()
        },
    }


def build_genesis(
    scenario: dict,
    station_public_keys: dict[str, str],
    validator_public_keys: dict[str, str] | None = None,
    extra_validators: Sequence[str] = DEFAULT_EXTRA_VALIDATORS,
) -> ChainBlock:
    """Construye el bloque génesis (height = 0) con estaciones, validadores y parámetros nominales."""
    val_keys = validator_public_keys or {}
    sorted_stations = sorted(scenario["stations"], key=itemgetter("position_km", "station_id"))

    stations: list[dict] = []
    validators: list[dict] = []
    seen_stations: set[str] = set()
    seen_validators: set[str] = set()

    for station in sorted_stations:
        station_id = station["station_id"]
        if station_id in seen_stations:
            raise ValueError(f"Estación duplicada en escenario: {station_id}")
        seen_stations.add(station_id)

        pub_key = station_public_keys.get(station_id)
        if not is_hex64(pub_key):
            raise ValueError(f"Falta clave pública válida para estación {station_id}")

        stations.append({
            "station_id": station_id,
            "sensor_class": station["sensor_class"],
            "position_km": station["position_km"],
            "public_key": pub_key,
        })

        if station.get("is_validator"):
            v_pub = val_keys.get(station_id, pub_key)
            if not is_hex64(v_pub):
                raise ValueError(f"Falta clave pública válida para validador {station_id}")
            validators.append({"validator_id": station_id, "public_key": v_pub})
            seen_validators.add(station_id)

    for extra_id in extra_validators:
        if extra_id in seen_validators:
            raise ValueError(f"Validador duplicado en génesis: {extra_id}")
        v_pub = val_keys.get(extra_id) or station_public_keys.get(extra_id)
        if not is_hex64(v_pub):
            raise ValueError(f"Falta clave pública válida para validador {extra_id}")
        validators.append({"validator_id": extra_id, "public_key": v_pub})
        seen_validators.add(extra_id)

    if not validators:
        raise ValueError("El bloque génesis debe definir al menos un validador")

    header = {
        "height": 0,
        "prev_hash": GENESIS_PREV_HASH,
        "stations": stations,
        "validators": validators,
        "nominal_params": _extract_nominal_params(scenario),
    }
    genesis_hash = canonical_hash(header)
    block = {
        "block_hash": genesis_hash,
        "readings": [],
        "signatures": [],
    }
    genesis = ChainBlock(header=header, block=block)
    validate_genesis_block(genesis)
    return genesis


def build_seeded_network_keys(
    scenario: dict,
    seed: int,
    extra_validators: Sequence[str] = DEFAULT_EXTRA_VALIDATORS,
) -> tuple[dict[str, tuple[str, str]], ChainBlock]:
    """Deriva claves reproducibles para todos los nodos y construye el bloque génesis."""
    keypairs: dict[str, tuple[str, str]] = {}
    station_public_keys: dict[str, str] = {}
    validator_public_keys: dict[str, str] = {}

    for station in scenario["stations"]:
        station_id = station["station_id"]
        priv, pub = derive_keypair(seed, station_id)
        keypairs[station_id] = (priv, pub)
        station_public_keys[station_id] = pub
        if station.get("is_validator"):
            validator_public_keys[station_id] = pub

    for extra_id in extra_validators:
        if extra_id not in keypairs:
            priv, pub = derive_keypair(seed, extra_id)
            keypairs[extra_id] = (priv, pub)
        validator_public_keys[extra_id] = keypairs[extra_id][1]

    genesis = build_genesis(
        scenario,
        station_public_keys=station_public_keys,
        validator_public_keys=validator_public_keys,
        extra_validators=extra_validators,
    )
    return keypairs, genesis


def validate_genesis_block(block: ChainBlock) -> None:
    """Verifica la estructura, unicidad y hash de un bloque génesis."""
    if not isinstance(block, ChainBlock):
        raise ValueError("El génesis debe ser un ChainBlock")
    header = block.header
    body = block.block
    if not isinstance(header, dict) or not isinstance(body, dict):
        raise ValueError("Cabecera y cuerpo del génesis deben ser diccionarios")

    expected_header_keys = {"height", "prev_hash", "stations", "validators", "nominal_params"}
    if set(header.keys()) != expected_header_keys:
        raise ValueError("Campos inválidos en la cabecera del génesis")
    if header["height"] != 0 or type(header["height"]) is not int:
        raise ValueError("El génesis debe tener height == 0")
    if header["prev_hash"] != GENESIS_PREV_HASH:
        raise ValueError("El génesis debe tener prev_hash igual a 64 ceros")

    stations = header["stations"]
    validators = header["validators"]
    if not isinstance(stations, list) or not isinstance(validators, list) or not validators:
        raise ValueError("stations y validators del génesis deben ser listas válidas")

    seen_stations: set[str] = set()
    for st in stations:
        if not isinstance(st, dict) or set(st.keys()) != {"station_id", "sensor_class", "position_km", "public_key"}:
            raise ValueError("Registro de estación inválido en génesis")
        sid = st["station_id"]
        if not isinstance(sid, str) or not sid.strip() or sid in seen_stations:
            raise ValueError("station_id inválido o duplicado en génesis")
        if not is_hex64(st["public_key"]):
            raise ValueError(f"Clave pública inválida para estación {sid}")
        seen_stations.add(sid)

    seen_validators: set[str] = set()
    for val in validators:
        if not isinstance(val, dict) or set(val.keys()) != {"validator_id", "public_key"}:
            raise ValueError("Registro de validador inválido en génesis")
        vid = val["validator_id"]
        if not isinstance(vid, str) or not vid.strip() or vid in seen_validators:
            raise ValueError("validator_id inválido o duplicado en génesis")
        if not is_hex64(val["public_key"]):
            raise ValueError(f"Clave pública inválida para validador {vid}")
        seen_validators.add(vid)

    if not isinstance(header["nominal_params"], dict):
        raise ValueError("nominal_params del génesis debe ser un diccionario")

    if set(body.keys()) != {"block_hash", "readings", "signatures"}:
        raise ValueError("Cuerpo inválido en el génesis")
    if body["readings"] != [] or body["signatures"] != []:
        raise ValueError("El génesis no debe contener lecturas ni firmas de quórum")
    if body["block_hash"] != canonical_hash(header):
        raise ValueError("El block_hash del génesis no coincide con su cabecera")
