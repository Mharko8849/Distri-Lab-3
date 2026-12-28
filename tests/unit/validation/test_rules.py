"""Casos de frontera y voto con el validador usado por la red."""
import asyncio
import json
import subprocess
import sys
from copy import deepcopy
from math import exp, hypot, nextafter
from pathlib import Path

import pytest

from rioabierto.chain.canonical import canonical_hash
from rioabierto.chain.crypto import sign_block_hash, sign_reading
from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.chain.validation_port import validate_flags_structure
from rioabierto.p2p.chain_sync import ChainBlock
from rioabierto.validation import RiverValidator, key
from tests.unit.chain.test_consensus import _setup_validators


@pytest.fixture
def genesis():
    return build_seeded_network_keys(json.loads(Path("config/scenarios/base.json").read_text()), 42)[1]


def sample(i, sid="S0", mn=0.02, ph=7.8):
    return dict(station_id=sid, seq=i, timestamp=i*300, mn=mn, cu=0.005, ph=ph)


def evaluate(g, rows, *past):
    return RiverValidator().evaluate_block(g.header, (g, *past), tuple(rows))


@pytest.mark.parametrize("rows,expected", [
    ([sample(0, mn=10)], []),
    ([sample(0, mn=10.01)], ["R1"]),
    ([sample(0), sample(1, mn=1.52)], []),
    ([sample(0), sample(1, mn=2)], ["R1"]),
    ([sample(0), sample(2, mn=2)], []),
    ([sample(8, "S1")], []),
    ([sample(0, mn=5), sample(8, "S1")], ["R2"]),
    ([sample(0), sample(8, "S1", ph=8.7)], ["R2"]),
    ([sample(0), sample(8, "S1", mn=0.1)], []),
    ([sample(i) for i in range(6)], ["R3"]),
    ([sample(i) for i in (0, 1, 2, 4, 5, 6)], []),
])
def test_rules(genesis, rows, expected):
    assert evaluate(genesis, rows)[-1]["rules"] == expected


@pytest.mark.parametrize("sign", [-1, 1], ids=["inferior", "superior"])
def test_envelope_boundaries(genesis, sign):
    a = exp(-0.03 * 4)
    margin = 3 * hypot(a * .03, .15)
    prediction = .02 + 2*a
    edge = prediction + sign*margin

    # Probamos el límite y los dos números representables más cercanos
    inside = nextafter(edge, prediction)
    outside = nextafter(edge, edge + sign)
    cases = [(edge, []), (inside, []), (outside, ["R2"]),
             (edge - sign*1e-8, []), (edge + sign*1e-8, ["R2"])]

    i = 0
    while i < len(cases):
        value, expected = cases[i]
        rows = [sample(0, mn=2.02), sample(8, "S1", value)]
        assert evaluate(genesis, rows)[1]["rules"] == expected
        i += 1


def test_retroactive_once(genesis):
    source = [sample(i, mn=1+i*.01, ph=7+i*.01) for i in range(7)]
    first = ChainBlock({"flags": evaluate(genesis, source)}, {"readings": source})
    before = deepcopy(first)
    rows = [sample(8+i, "S1", 3+i*.1, 7+i*.01) for i in range(6)]
    flags = evaluate(genesis, rows, first)
    assert validate_flags_structure(flags, rows, set(map(key, source)))
    assert first == before
    assert [f["seq"] for f in flags if f["retroactive"]] == list(range(6))
    assert "R3" not in flags[4]["rules"] and "R3" in flags[5]["rules"]
    second = ChainBlock({"flags": flags}, {"readings": rows})
    later = evaluate(genesis, [sample(14, "S1", 3.6)], first, second)
    assert [f["seq"] for f in later if f["retroactive"]] == [6]


def test_determinism(genesis):
    rows = [sample(0, mn=4), sample(8, "S1")]
    code = """import json,sys
from rioabierto.validation import RiverValidator
g,rows=json.load(sys.stdin)
print(json.dumps(RiverValidator().evaluate_block(g,(),sorted(rows,key=lambda r:r['timestamp']))))"""
    for order in (rows, rows[::-1]):
        output = subprocess.check_output([sys.executable, "-c", code],
                                         input=json.dumps([genesis.header, order]), text=True)
        assert json.loads(output) == evaluate(genesis, rows)


@pytest.mark.parametrize("error", ["missing", "wrong", "accepted"])
def test_negative_vote(error):
    async def run():
        _, keys, _, bus = _setup_validators()
        ledger = bus.engines["S5"].ledger
        assert ledger.add_reading(sign_reading(sample(0, mn=11), keys["S0"][0]))
        block = ledger.build_candidate_block(1, 0, "S5", 0, 3600)
        for engine in bus.engines.values():
            assert engine.ledger.verify_block(block, check_quorum=False)[0]
        flags = block.header["flags"]
        if error == "missing":
            flags.clear()
        elif error == "wrong":
            flags[0]["rules"] = ["R2"]
        else:
            flags[0].update(status="ACCEPTED", rules=[])
        digest = canonical_hash(block.header)
        assert digest != block.block["block_hash"]
        await bus.make_sender("S5")("PROPOSE", dict(
            header=block.header, block_hash=digest, readings=block.block["readings"],
            proposer_signature=sign_block_hash(digest, keys["S5"][0])))
        assert len(bus.engines["S2"].get_no_votes(1, 0, digest)) >= 4
    asyncio.run(run())


def test_drift_and_recovery(genesis):
    source = [sample(i, ph=7.8+i*.001) for i in range(7)]
    drift = [sample(i+8, "S1", mn=.02+i*.001, ph=8.6+i*.01) for i in range(6)]
    rows = source + drift + [sample(14, "S1")]
    for r in rows:
        r["cu"] += r["seq"] * .0001
    flags = evaluate(genesis, rows)
    assert "R3" not in flags[-3]["rules"]
    assert "R3" in flags[-2]["rules"]
    assert "R3" not in flags[-1]["rules"]


def test_jump_across_blocks(genesis):
    before = ChainBlock({"flags": []}, {"readings": [sample(11)]})
    assert evaluate(genesis, [sample(12, mn=3)], before)[0]["rules"] == ["R1"]
