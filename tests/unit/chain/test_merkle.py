import hashlib
import json
from pathlib import Path

import pytest

from rioabierto.chain.canonical import canonical_bytes
from rioabierto.chain.crypto import derive_keypair, sign_reading
from rioabierto.chain.merkle import (
    EMPTY_MERKLE_ROOT,
    build_merkle_proof,
    compute_merkle_root,
    leaf_hash,
    parent_hash,
    verify_merkle_proof,
)

FIXTURE_S5 = Path(__file__).resolve().parents[2] / "fixtures" / "simulation" / "S5.jsonl"


def _signed_fixture_readings(count: int) -> list[dict]:
    priv, _ = derive_keypair(42, "S5")
    raw = [json.loads(line) for line in FIXTURE_S5.read_text(encoding="utf-8").splitlines()]
    result = []
    for i in range(count):
        base = dict(raw[i % len(raw)])
        base["seq"] = i
        base["timestamp"] = i * 300
        result.append(sign_reading(base, priv))
    return result


def test_figure_2_four_readings_merkle_tree():
    readings = _signed_fixture_readings(4)
    r1, r2, r3, r4 = readings

    l1 = hashlib.sha256(b"\x00" + canonical_bytes(r1)).digest()
    l2 = hashlib.sha256(b"\x00" + canonical_bytes(r2)).digest()
    l3 = hashlib.sha256(b"\x00" + canonical_bytes(r3)).digest()
    l4 = hashlib.sha256(b"\x00" + canonical_bytes(r4)).digest()

    h12 = parent_hash(l1, l2)
    h34 = parent_hash(l3, l4)
    h1234 = parent_hash(h12, h34).hex()

    assert compute_merkle_root(readings) == h1234

    proof_r2 = build_merkle_proof(readings, 1)
    assert proof_r2 == [
        {"position": "left", "hash": l1.hex()},
        {"position": "right", "hash": h34.hex()},
    ]
    assert verify_merkle_proof(r2, proof_r2, h1234) is True


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 12])
def test_merkle_proofs_for_various_sizes(count):
    readings = _signed_fixture_readings(count)
    root = compute_merkle_root(readings)
    for idx, reading in enumerate(readings):
        proof = build_merkle_proof(readings, idx)
        assert verify_merkle_proof(reading, proof, root) is True


def test_empty_and_single_reading_merkle_trees():
    assert compute_merkle_root([]) == EMPTY_MERKLE_ROOT
    single = _signed_fixture_readings(1)
    assert compute_merkle_root(single) == leaf_hash(single[0]).hex()
    assert build_merkle_proof(single, 0) == []
    assert verify_merkle_proof(single[0], [], compute_merkle_root(single)) is True


def test_single_bit_alterations_fail_verification():
    readings = _signed_fixture_readings(4)
    root = compute_merkle_root(readings)
    target = readings[2]
    proof = build_merkle_proof(readings, 2)

    assert verify_merkle_proof(target, proof, root) is True

    # 1. Alterar un valor numérico en la lectura
    bad_reading = dict(target)
    bad_reading["cu"] = target["cu"] + 1e-12
    assert verify_merkle_proof(bad_reading, proof, root) is False

    # 2. Alterar un nibble en la firma de la lectura
    bad_sig_reading = dict(target)
    sig = target["signature"]
    bad_sig_reading["signature"] = ("0" if sig[0] != "0" else "1") + sig[1:]
    assert verify_merkle_proof(bad_sig_reading, proof, root) is False

    # 3. Alterar un nibble en un hash hermano de la prueba
    bad_proof = [dict(step) for step in proof]
    h = bad_proof[0]["hash"]
    bad_proof[0]["hash"] = ("a" if h[0] != "a" else "b") + h[1:]
    assert verify_merkle_proof(target, bad_proof, root) is False

    # 4. Invertir dirección left/right
    swapped_proof = [dict(step) for step in proof]
    swapped_proof[0]["position"] = "right" if swapped_proof[0]["position"] == "left" else "left"
    assert verify_merkle_proof(target, swapped_proof, root) is False

    # 5. Alterar un bit de la raíz esperada
    bad_root = ("0" if root[0] != "0" else "1") + root[1:]
    assert verify_merkle_proof(target, proof, bad_root) is False
