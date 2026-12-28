import json
from pathlib import Path

from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.simulation.river import true_concentration
from rioabierto.validation import RiverValidator


ROOT = Path(__file__).resolve().parents[2]


def test_r2_accepts_nominal_pulse_and_flags_underreported_manganese():

    scenario = json.loads((ROOT / "config/scenarios/base.json").read_text(encoding="utf-8"))
    _, genesis = build_seeded_network_keys(scenario, 42)
    validator = RiverValidator()

    # Desde S0 hasta S1 hay 4 km a 6 km/h, o sea 40 minutos de viaje
    source = true_concentration(4, 0, scenario["river"])
    source.update(station_id="S0", seq=48, timestamp=14400)
    downstream = true_concentration(4 + 40 / 60, 4, scenario["river"])
    downstream.update(station_id="S1", seq=56, timestamp=16800)

    clean = validator.evaluate_block(genesis.header, (genesis,), (source, downstream))
    assert clean[0]["status"] == clean[1]["status"] == "ACCEPTED"

    # El margen de R2 con κ igual a 3 es de unos 0,457 mg/L para este tramo
    altered = downstream.copy()
    altered["mn"] -= 0.65
    flags = validator.evaluate_block(genesis.header, (genesis,), (source, altered))
    assert flags[0] == clean[0]
    assert flags[1]["station_id"] == "S1"
    assert flags[1]["status"] == "FLAGGED"
    assert flags[1]["rules"] == ["R2"]
