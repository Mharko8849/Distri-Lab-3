import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from rioabierto.simulation.truth import save_episode


ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "config/scenarios/base.json"


def run_cli(directory, *args):

    # Ejecutamos el módulo en otro proceso para probar el comando tal como se usa en la terminal
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")

    return subprocess.run(
        [sys.executable, "-B", "-m", "rioabierto.simulation.cli", *args],
        cwd=directory, env=env, capture_output=True, text=True, timeout=10,
    )


def test_cli_matches_module(tmp_path, base_episode):

    save_episode(base_episode, tmp_path / "module")
    result = run_cli(tmp_path, "--scenario", BASE, "--seed", "42", "--time-scale", "3000")

    assert result.returncode == 0, result.stderr
    assert "Lecturas generadas: 2846" in result.stdout
    assert "Pérdidas: 34" in result.stdout

    expected = tmp_path / "module"
    actual = tmp_path / "data"
    files = list(expected.rglob("*.jsonl"))
    assert len(files) == len(list(actual.rglob("*.jsonl"))) == 11

    i = 0
    while i < len(files):
        output = actual / files[i].relative_to(expected)
        assert output.read_bytes() == files[i].read_bytes()
        i += 1

    parameters = json.loads((actual / "truth/parameters.json").read_text(encoding="utf-8"))
    assert parameters["scenario"]["time"]["time_scale"] == 3000


@pytest.mark.parametrize("scenario", ["base.json", "scale_20.json", "scale_40.json"])
def test_cli_reproducible_between_processes(tmp_path, monkeypatch, scenario):

    path = BASE.parent / scenario
    args = ["--scenario", path, "--seed", "42", "--duration-hours", "0.5"]
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    # El azar del simulador debe depender de la semilla elegida, incluso en otro proceso
    monkeypatch.setenv("PYTHONHASHSEED", "11")
    result = run_cli(first, *args)
    assert result.returncode == 0, result.stderr

    monkeypatch.setenv("PYTHONHASHSEED", "22")
    result = run_cli(second, *args)
    assert result.returncode == 0, result.stderr

    files = sorted((first / "data").rglob("*.json*"))
    other_files = sorted((second / "data").rglob("*.json*"))
    station_count = len(json.loads(path.read_text(encoding="utf-8"))["stations"])
    assert len(files) == len(other_files) == station_count + 2

    i = 0
    while i < len(files):
        assert files[i].relative_to(first) == other_files[i].relative_to(second)
        assert files[i].read_bytes() == other_files[i].read_bytes()
        i += 1


def test_cli_reference_series(tmp_path):

    result = run_cli(tmp_path, "--scenario", BASE, "--seed", "42", "--duration-hours", "0.5")
    assert result.returncode == 0, result.stderr
    assert "Lecturas generadas: 58" in result.stdout
    assert "Pérdidas: 2" in result.stdout

    # S5 emite las seis muestras y S9 conserva los huecos de las muestras 2 y 4
    examples = ROOT / "tests/fixtures/simulation"
    readings = tmp_path / "data/readings"
    assert (readings / "S5.jsonl").read_bytes() == (examples / "S5.jsonl").read_bytes()
    assert (readings / "S9.jsonl").read_bytes() == (examples / "S9.jsonl").read_bytes()


def test_cli_defaults_and_short_playback(tmp_path):

    # Usamos una copia local del escenario para comprobar que el comando no lo modifica
    scenario = tmp_path / "config/scenarios/base.json"
    scenario.parent.mkdir(parents=True)
    scenario.write_bytes(BASE.read_bytes())

    result = run_cli(
        tmp_path, "--duration-hours", "0.25", "--time-scale", "3000",
        "--play", "S5", "--output-dir", "prueba",
    )

    assert result.returncode == 0, result.stderr
    assert "Semilla: 42" in result.stderr
    assert "3000×" in result.stderr
    assert scenario.read_bytes() == BASE.read_bytes()
    assert not (tmp_path / "data").exists()

    series = tmp_path / "prueba/readings/S5.jsonl"
    parameters = json.loads((tmp_path / "prueba/truth/parameters.json").read_text(encoding="utf-8"))
    assert parameters["scenario"]["time"]["duration_hours"] == 0.25
    assert result.stdout == series.read_text(encoding="utf-8")
    lines = result.stdout.splitlines()
    assert len(lines) == 3
    assert json.loads(lines[2])["timestamp"] == 600
    assert len((tmp_path / "prueba/truth/truth.jsonl").read_text().splitlines()) == 30


def test_cli_uses_seed(tmp_path):

    first = run_cli(tmp_path, "--scenario", BASE, "--seed", "42", "--duration-hours", "1")
    path = tmp_path / "data/readings/S5.jsonl"
    assert first.returncode == 0, first.stderr
    original = path.read_bytes()

    second = run_cli(tmp_path, "--scenario", BASE, "--seed", "43", "--duration-hours", "1")
    assert second.returncode == 0, second.stderr
    assert path.read_bytes() != original


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--seed", "abc"),
        ("--time-scale", "0"),
        ("--time-scale", "nan"),
        ("--duration-hours", "-1"),
        ("--play", "S99"),
    ],
)

def test_cli_invalid_arguments(tmp_path, option, value):

    result = run_cli(tmp_path, "--scenario", BASE, option, value)

    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("content", [None, "{", "{}", "[]"])

def test_cli_invalid_scenario(tmp_path, content):

    path = tmp_path / "escenario.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    result = run_cli(tmp_path, "--scenario", path)

    assert result.returncode == 2
    assert "escenario.json" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "data").exists()


def test_cli_help(tmp_path):

    result = run_cli(tmp_path, "--help")

    assert result.returncode == 0
    assert "--scenario" in result.stdout
    assert "--play" in result.stdout
    assert not (tmp_path / "data").exists()
