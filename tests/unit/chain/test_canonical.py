import json
import math
from pathlib import Path

import pytest

from rioabierto.chain.canonical import canonical_bytes, canonical_hash, sha256_hex
from rioabierto.chain.crypto import derive_keypair, sign_reading, verify_reading_signature

FIXTURE_S5 = Path(__file__).resolve().parents[2] / "fixtures" / "simulation" / "S5.jsonl"


def test_two_nodes_get_identical_hash_and_verifiable_signature_regardless_of_key_order():
    raw_reading = json.loads(FIXTURE_S5.read_text(encoding="utf-8").splitlines()[0])

    # Nodo A construye el objeto en un orden de claves y con -0.0
    node_a_reading = {
        "ph": raw_reading["ph"],
        "cu": raw_reading["cu"],
        "mn": -0.0 if raw_reading["mn"] == 0.0 else raw_reading["mn"],
        "timestamp": raw_reading["timestamp"],
        "seq": raw_reading["seq"],
        "station_id": raw_reading["station_id"],
    }
    # Nodo B construye el objeto en otro orden de claves
    node_b_reading = {
        "station_id": raw_reading["station_id"],
        "seq": raw_reading["seq"],
        "timestamp": raw_reading["timestamp"],
        "mn": raw_reading["mn"],
        "cu": raw_reading["cu"],
        "ph": raw_reading["ph"],
    }

    assert canonical_bytes(node_a_reading) == canonical_bytes(node_b_reading)
    assert canonical_hash(node_a_reading) == canonical_hash(node_b_reading)

    # También con -0.0 explícito frente a 0.0
    assert canonical_bytes({"v": -0.0}) == canonical_bytes({"v": 0.0}) == b'{"v":0.0}'

    priv, pub = derive_keypair(42, "S5")
    signed_a = sign_reading(node_a_reading, priv)
    signed_b = sign_reading(node_b_reading, priv)

    assert signed_a["signature"] == signed_b["signature"]
    assert verify_reading_signature(signed_a, pub)
    assert verify_reading_signature(signed_b, pub)


def test_nested_objects_and_utf8_canonicalization():
    obj1 = {"b": [1, {"z": "río", "a": True}], "a": None}
    obj2 = {"a": None, "b": (1, {"a": True, "z": "río"})}

    raw1 = canonical_bytes(obj1)
    raw2 = canonical_bytes(obj2)
    assert raw1 == raw2
    assert raw1 == '{"a":null,"b":[1,{"a":true,"z":"río"}]}'.encode("utf-8")
    assert canonical_hash(obj1) == sha256_hex(raw1)


@pytest.mark.parametrize("bad_float", [math.nan, math.inf, -math.inf])
def test_canonical_rejects_nonfinite_floats(bad_float):
    with pytest.raises(ValueError):
        canonical_bytes({"ph": bad_float})


def test_canonical_rejects_non_string_keys_and_unsupported_types():
    with pytest.raises(TypeError):
        canonical_bytes({1: "a"})
    with pytest.raises(TypeError):
        canonical_bytes({"bad": {1, 2, 3}})
