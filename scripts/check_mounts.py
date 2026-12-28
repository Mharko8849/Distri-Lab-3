# Make envía este archivo por la entrada estándar de cada contenedor

import json
import os
import sys
from pathlib import Path


def check_paths(node_id: str) -> None:

    # Docker monta estas tres subcarpetas del volumen dentro del contenedor
    expected = {
        "/public": "/public",
        "/node/input": f"/run/nodes/{node_id}/input",
        "/node/storage": f"/run/nodes/{node_id}/storage",
    }
    with Path("/proc/self/mountinfo").open(encoding="utf-8") as file:
        line = file.readline()
        while line:
            fields = line.split()
            source = fields[3]
            target = fields[4]
            if target in expected:
                assert source.endswith(expected[target]), f"Montaje incorrecto en {target}"
                del expected[target]
            line = file.readline()
    assert not expected, "Faltan montajes del nodo"


def check_mounts(node_id: str) -> None:

    check_paths(node_id)
    inputs = Path("/node/input")
    storage = Path("/node/storage")
    public = Path("/public")

    assert os.getuid() != 0, "El nodo se ejecuta como root"
    assert not os.access(public, os.W_OK), "El nodo puede modificar el génesis"
    assert not os.access(inputs, os.W_OK), "El nodo puede modificar sus entradas"
    assert os.access(storage, os.W_OK), "El nodo no puede guardar bloques"
    assert (storage / "chain.jsonl").is_file(), "Falta la cadena local"
    assert set(os.listdir(public)) == {"genesis.json", "start_at"}, "Revisa la carpeta pública"
    assert set(os.listdir("/node")) == {"input", "storage"}, "Hay carpetas ajenas al nodo"
    assert not os.listdir("/data"), "El nodo tiene acceso a la carpeta del preparador"
    assert not Path("/app/config").exists(), "Se incluyó el escenario completo en la imagen del nodo"

    config = json.loads((inputs / "node.json").read_text(encoding="utf-8"))
    assert config["node_id"] == node_id, "La identidad pertenece a otro nodo"

    expected = {"node.json"}
    if node_id.startswith("S"):
        expected.add("readings.jsonl")
        with (inputs / "readings.jsonl").open(encoding="utf-8") as file:
            line = file.readline()
            while line:
                assert json.loads(line)["station_id"] == node_id, "La serie contiene una lectura ajena"
                line = file.readline()
    assert set(os.listdir(inputs)) == expected, "Revisa los archivos de entrada"

    print(f"{node_id}: permisos y archivos correctos")


if __name__ == "__main__":
    check_mounts(sys.argv[1].upper())
