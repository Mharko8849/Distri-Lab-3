import json
from pathlib import Path

import pytest

from rioabierto.simulation.generator import generate_episode


@pytest.fixture(scope="module")

def base_scenario():

    scenario = Path(__file__).resolve().parents[3] / "config/scenarios/base.json"
    return json.loads(scenario.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")

def base_episode(base_scenario):
    return generate_episode(base_scenario, seed=42)
