import json
from pathlib import Path

import pytest


@pytest.fixture(scope="module")

def base_scenario():

    scenario = Path(__file__).resolve().parents[3] / "config/scenarios/base.json"
    return json.loads(scenario.read_text(encoding="utf-8"))
