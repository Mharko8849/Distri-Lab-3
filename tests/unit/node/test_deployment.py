import asyncio
import json

import pytest

from rioabierto.main import wait_for_start
from rioabierto.node.deployment import prepare_network, start_network


def test_start_needs_every_node(tmp_path):

    markers = prepare_network(tmp_path, 42, 1, 300)
    assert len(markers) == 12
    assert len(set(markers)) == 12
    assert (tmp_path / "public/genesis.json").read_bytes() == (tmp_path / "run/genesis.json").read_bytes()

    i = 0
    while i < len(markers) - 1:
        markers[i].write_text("0", encoding="utf-8")
        i += 1

    with pytest.raises(TimeoutError, match="N2"):
        start_network(tmp_path, markers, timeout=0.05)
    assert not (tmp_path / "public/start_at").exists()


def test_shared_clock_and_late_node(tmp_path, monkeypatch):

    markers = prepare_network(tmp_path, 42, 2, 300)
    clock = tmp_path / "public/start_at"
    monkeypatch.setattr("rioabierto.node.deployment.time", lambda: 1000)

    async def launch():
        # Un nodo ya confirmó una hora simulada, que a 300x equivale a 12 segundos
        tasks = []
        i = 0
        while i < len(markers):
            elapsed = 12 if i == 1 else 0
            tasks.append(asyncio.create_task(wait_for_start(clock, markers[i].parent, elapsed)))
            i += 1

        origin = await asyncio.to_thread(start_network, tmp_path, markers, 5)
        assert origin == 989
        assert await asyncio.gather(*tasks) == [origin] * 12
        assert await wait_for_start(clock, markers[0].parent, 0) == origin

    asyncio.run(launch())
    assert set((tmp_path / "public").iterdir()) == {clock, tmp_path / "public/genesis.json"}


def test_restart_reuses_keys_and_resets_previous_signals(tmp_path):

    markers = prepare_network(tmp_path, 42, 1, 300)
    public = tmp_path / "public"
    genesis = (public / "genesis.json").read_bytes()
    manifest = json.loads((tmp_path / "run/run.json").read_text(encoding="utf-8"))
    markers[0].touch()
    (public / "start_at").touch()

    prepare_network(tmp_path, 42, 1, 300)
    assert not markers[0].exists()
    assert not (public / "start_at").exists()
    assert (public / "genesis.json").read_bytes() == genesis
    assert json.loads((tmp_path / "run/run.json").read_text(encoding="utf-8")) == manifest


def test_reject_new_seed_in_existing_volume(tmp_path):

    prepare_network(tmp_path, 42, 1, 300)
    with pytest.raises(ValueError, match="semilla"):
        prepare_network(tmp_path, 43, 1, 300)


@pytest.mark.parametrize("elapsed", ["nan", "inf", "-1"])
def test_invalid_progress_does_not_start_the_clock(tmp_path, elapsed):

    markers = prepare_network(tmp_path, 42, 1, 300)
    markers[0].write_text(elapsed, encoding="utf-8")
    with pytest.raises(ValueError, match="Tiempo transcurrido inválido"):
        start_network(tmp_path, markers)
    assert not (tmp_path / "public/start_at").exists()
