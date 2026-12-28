import json
from pathlib import Path

import pytest

from rioabierto.chain.canonical import canonical_hash
from rioabierto.chain.crypto import (
    derive_keypair,
    generate_keypair,
    public_key_from_private,
    sign_block_hash,
    sign_reading,
    verify_block_hash_signature,
    verify_reading_signature,
)

FIXTURE_S5 = Path(__file__).resolve().parents[2] / "fixtures" / "simulation" / "S5.jsonl"


def test_derive_keypair_is_deterministic_and_distinct_per_node():
    priv1, pub1 = derive_keypair(42, "S5")
    priv2, pub2 = derive_keypair(42, "S5")
    priv_other, pub_other = derive_keypair(42, "S2")

    assert (priv1, pub1) == (priv2, pub2)
    assert len(priv1) == 64
    assert len(pub1) == 64
    assert public_key_from_private(priv1) == pub1
    assert pub1 != pub_other
    assert priv1 != priv_other


def test_generate_keypair_produces_valid_keys():
    priv, pub = generate_keypair()
    assert len(priv) == 64
    assert len(pub) == 64
    assert public_key_from_private(priv) == pub


def test_sign_and_verify_fixture_readings_rejects_tampering():
    readings = [json.loads(line) for line in FIXTURE_S5.read_text(encoding="utf-8").splitlines()]
    priv_s5, pub_s5 = derive_keypair(42, "S5")
    _, pub_s2 = derive_keypair(42, "S2")

    for reading in readings:
        signed = sign_reading(reading, priv_s5)
        assert verify_reading_signature(signed, pub_s5) is True
        assert verify_reading_signature(signed, pub_s2) is False

        tampered = dict(signed)
        tampered["ph"] = signed["ph"] + 1e-9
        assert verify_reading_signature(tampered, pub_s5) is False

        tampered_seq = dict(signed)
        tampered_seq["seq"] = signed["seq"] + 1
        assert verify_reading_signature(tampered_seq, pub_s5) is False


def test_sign_and_verify_block_hash_domain_separation():
    priv_val, pub_val = derive_keypair(42, "S2")
    block_hash = canonical_hash({"height": 1, "prev_hash": "0" * 64})
    sig = sign_block_hash(block_hash, priv_val)

    assert verify_block_hash_signature(block_hash, sig, pub_val) is True
    # Alterar un carácter del hash falla
    bad_hash = ("1" if block_hash[0] != "1" else "2") + block_hash[1:]
    assert verify_block_hash_signature(bad_hash, sig, pub_val) is False

    # Una firma de lectura no puede pasar como firma de bloque ni viceversa
    reading = {"station_id": "S2", "seq": 0, "timestamp": 0, "mn": 0.0, "cu": 0.0, "ph": 7.8}
    signed_reading = sign_reading(reading, priv_val)
    assert verify_block_hash_signature(block_hash, signed_reading["signature"], pub_val) is False


def test_sign_reading_rejects_extra_or_invalid_fields():
    priv, _ = derive_keypair(42, "S5")
    with pytest.raises(ValueError):
        sign_reading({"station_id": "S5"}, priv)
    with pytest.raises(ValueError):
        sign_reading(
            {"station_id": "S5", "seq": 0, "timestamp": 0, "mn": 0.0, "cu": 0.0, "ph": 14.5},
            priv,
        )
