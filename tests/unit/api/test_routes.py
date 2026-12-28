import csv
import json
from io import StringIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rioabierto.api.routes import create_app
from rioabierto.chain import sign_block_hash, sign_reading
from rioabierto.node.prepare import prepare_run
from rioabierto.node.runtime import Node


ROOT = Path(__file__).resolve().parents[3]


def _key(root, identity):
    path = root / "nodes" / identity / "input/node.json"
    return json.loads(path.read_text(encoding="utf-8"))["private_key"]


@pytest.fixture
def node(tmp_path):

    scenario = json.loads((ROOT / "config/scenarios/base.json").read_text(encoding="utf-8"))
    scenario["time"]["duration_hours"] = 2
    root = prepare_run(scenario, 42, tmp_path / "run")
    full_node = Node(root / "nodes/N1", root / "genesis.json", host="127.0.0.1", port=0, seeds=[])
    ledger = full_node.ledger

    # La segunda lectura supera el límite de Mn y la tercera queda pendiente
    key = _key(root, "S5")
    reading = {"station_id": "S5", "seq": 0, "timestamp": 0, "mn": 0.02, "cu": 0.005, "ph": 7.8}
    assert ledger.add_reading(sign_reading(reading, key))
    reading.update(seq=1, timestamp=300, mn=11)
    assert ledger.add_reading(sign_reading(reading, key))
    reading.update(seq=12, timestamp=3600, mn=0.02)
    assert ledger.add_reading(sign_reading(reading, key))

    block = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
    i = 0
    while i < ledger.quorum:
        identity = ledger.validators[i]["validator_id"]
        signature = sign_block_hash(block.block["block_hash"], _key(root, identity))
        block.block["signatures"].append({"validator_id": identity, "signature": signature})
        i += 1
    assert ledger.append_committed_block(block)[0]
    return full_node


@pytest.fixture
def client(node):
    return TestClient(create_app(node))


def test_stations_match_public_genesis(client, node):
    response = client.get("/stations")
    assert response.json() == node.ledger.genesis.header["stations"]
    assert len(response.json()) == 10
    assert "private_key" not in response.text


def test_readings_include_both_ends_and_flagged_data(client):
    records = client.get("/readings?station=S5&from=0&to=300").json()
    assert len(records) == 2
    assert records[0]["reading_id"] == "S5:0"
    assert records[0]["status"] == "ACCEPTED"
    assert records[1]["status"] == "FLAGGED"
    assert records[1]["block_height"] == 1
    assert records[1]["rules"] == ["R1"]
    assert client.get("/readings?station=S5&from=300&to=300").json() == [records[1]]
    assert client.get("/readings?station=S0").json() == []


def test_pending_reading_is_not_public(client):
    assert client.get("/status").json()["pending_readings"] == 1
    assert client.get("/readings?station=S5&from=3600").json() == []
    assert client.get("/proof/S5:12").status_code == 404
    empty = client.get("/readings?station=S5&from=3600&format=csv")
    assert len(empty.text.splitlines()) == 1


def _csv_row(record):

    expected = record.copy()
    expected.update(expected.pop("reading"))
    expected["rules"] = json.dumps(expected["rules"])
    expected["retroactive"] = json.dumps(expected["retroactive"])

    fields = list(expected)
    i = 0
    while i < len(fields):
        field = fields[i]
        expected[field] = str(expected[field])
        i += 1
    return expected


def test_csv_preserves_all_json_fields(client):
    records = client.get("/readings?station=S5&format=json").json()
    response = client.get("/readings?station=S5&format=csv")
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(StringIO(response.text)))
    assert len(rows) == len(records) == 2

    i = 0
    while i < len(rows):
        assert rows[i] == _csv_row(records[i])
        i += 1


def test_headers_include_genesis_and_link_to_proof(client):
    headers = client.get("/chain/headers").json()
    assert len(headers) == 2
    assert headers[1]["header"]["prev_hash"] == headers[0]["block_hash"]
    assert client.get("/chain/headers?from=1").json() == [headers[1]]
    assert client.get("/chain/headers?from=2").json() == []

    proof = client.get("/proof/S5:1").json()
    assert proof["genesis_header"] == headers[0]["header"]
    assert proof["header"] == headers[1]["header"]
    assert proof["block_hash"] == headers[1]["block_hash"]
    assert len(proof["signatures"]) == 4


def test_status_without_peers(client, node):
    status = client.get("/status").json()
    assert status.pop("peers") == []
    assert status == node.engine.get_status()


@pytest.mark.parametrize("path", [
    "/readings", "/readings?station=S5&from=-1", "/readings?station=S5&from=1&to=0",
    "/readings?station=S5&from=nan", "/readings?station=S5&to=inf", "/readings?station=S5&format=xml",
    "/proof/S5:01", "/proof/S5:-1", "/proof/S5", "/chain/headers?from=-1", "/chain/headers?from=1.5",
])
def test_invalid_query(client, path):
    assert client.get(path).status_code == 422


def test_unknown_station_and_reading(client):
    assert client.get("/readings?station=N1").status_code == 404
    assert client.get("/proof/S5:999").status_code == 404


def test_api_is_read_only(client):
    assert client.post("/readings", json={}).status_code == 405
    assert client.delete("/stations").status_code == 405
    assert client.get("/truth/parameters.json").status_code == 404


def test_panel_includes_its_local_assets(client):
    response = client.get("/")
    assert response.url.path == "/panel/"
    assert response.status_code == 200
    assert "Estado del <em>río</em>" in response.text
    assert "Propagación" in response.text
    assert "https://" not in response.text

    assets = ["css/panel.css", "js/app.js", "js/river.js", "js/api.js", "js/charts.js", "terrain.webp", "rio.svg"]
    i = 0
    while i < len(assets):
        assert client.get("/panel/" + assets[i]).status_code == 200
        i += 1


def test_panel_serves_only_dashboard_files(client):
    assert client.get("/panel/%2e%2e/requirements.txt").status_code == 404
    assert client.get("/panel/data/run/truth/truth.jsonl").status_code == 404
    assert client.get("/panel/node/input/node.json").status_code == 404
