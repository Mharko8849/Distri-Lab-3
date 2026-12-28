import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from rioabierto.chain import ChainStorage, verify_reading_signature
from rioabierto.node.prepare import prepare_run
from rioabierto.node.runtime import Node
from rioabierto.p2p.broadcast import Broadcast


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def run(tmp_path):
    scenario = json.loads((ROOT / "config/scenarios/base.json").read_text(encoding="utf-8"))
    scenario["time"]["duration_hours"] = 0.25
    return prepare_run(scenario, 42, tmp_path / "episode")


def load_node(root, node_id):
    return Node(root / "nodes" / node_id, root / "genesis.json", host="127.0.0.1", port=0, seeds=[])


@pytest.mark.parametrize("node_id,station,validator", [
    ("S0", True, False),
    ("S5", True, True),
    ("N1", False, True),
])
def test_roles_come_from_genesis(run, node_id, station, validator):
    node = load_node(run, node_id)
    assert bool(node.readings) == station
    assert node.engine.get_status()["is_validator"] == validator
    assert node.engine.get_status()["quorum_size"] == 4


def test_refuse_private_key_from_another_node(run):
    path = run / "nodes/S5/input/node.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    other = json.loads((run / "nodes/S0/input/node.json").read_text(encoding="utf-8"))
    config["private_key"] = other["private_key"]
    path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="clave privada"):
        load_node(run, "S5")


def test_refuse_readings_from_another_node(run):
    series = run / "nodes/S5/input/readings.jsonl"
    series.write_bytes((run / "nodes/S2/input/readings.jsonl").read_bytes())
    with pytest.raises(ValueError, match="lectura ajena"):
        load_node(run, "S5")


def test_emit_signs_only_the_station_reading(run):
    node = load_node(run, "S0")
    node.member.broadcast = AsyncMock()
    asyncio.run(node._emit(node.readings[0]))
    kind, signed = node.member.broadcast.call_args.args
    assert kind == "READING"
    assert verify_reading_signature(signed, node.ledger.get_stations()[0]["public_key"])
    assert "signature" not in node.readings[0]


def test_reject_chain_from_a_different_genesis(run):
    storage = ChainStorage(run / "nodes/N1/storage")
    genesis = storage.load()[0]
    genesis.header["stations"][0]["position_km"] = 1
    storage.save([genesis])
    with pytest.raises(ValueError, match="génesis"):
        load_node(run, "N1")


def test_reading_target_follows_current_round(run):
    node = load_node(run, "S0")
    event = Broadcast(uuid4().hex, "S0", "READING", {"timestamp": 0}, 8)
    assert node._reading_target(event) == "S5"
    asyncio.run(node.engine.advance_round())
    assert node._reading_target(event) == "S8"
    assert node._reading_target(Broadcast(uuid4().hex, "S5", "VOTE", {}, 8)) is None
    assert node._reading_target(Broadcast(uuid4().hex, "S0", "READING", {}, 8)) is None
