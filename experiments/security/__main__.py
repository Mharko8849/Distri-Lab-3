"""Ejecutar desde la raíz con PYTHONPATH=src python -m experiments.security."""
import argparse
import asyncio
import csv
import sys

from . import detection, network
from .detection import OUT


def figures(seed):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def read(name):
        with (OUT / f"{name}.csv").open(encoding="utf-8") as file:
            return list(csv.DictReader(file))

    fig, (river, curve) = plt.subplots(1, 2, figsize=(12, 4), layout="constrained")
    rows = [r for r in read("S0") if r["scenario"] == "A1"]
    hours = [float(r["time_s"]) / 3600 for r in rows]
    for field, label in [("real_mn", "Real"), ("mn", "Reportado")]:
        river.plot(hours, [float(r[field]) for r in rows], label=label)
    river.axvspan(3, 6, alpha=.1, color="red", label="Intervención")
    first = min((float(r["detected_s"]) for r in rows
                 if r["event"] == "True" and r["detected_s"]), default=None)
    if first is not None:
        river.axvline(first/3600, ls=":", color="black", label="Primera alerta")
    river.set(title="A1 · Subreporte en S0", xlabel="Hora simulada", ylabel="Mn (mg/L)", xlim=(0, 12))
    river.legend()
    data = read("R2")
    curve.plot([100*float(r["fpr"]) for r in data], [100*float(r["tpr"]) for r in data], "o-")
    for r in data:
        curve.annotate("κ=" + r["kappa"], (100*float(r["fpr"]), 100*float(r["tpr"])),
                       xytext=(6, -12 if r["kappa"] == "1" else 0), textcoords="offset points")
    curve.set(title=f"R2 · Sensibilidad en S1 · semilla {seed}", xlabel="FPR (%)",
              ylabel="TPR (%)", xlim=(-1, max(40, 110*max(float(r["fpr"]) for r in data))), ylim=(-4, 105))
    fig.savefig(OUT / "deteccion.png", dpi=150)
    plt.close(fig)

    fig, axes = plt.subplots(2, 2, figsize=(10, 6), layout="constrained")
    a2, a3, a4, a5 = axes.flat
    a2.bar(["Control", "Alterada"], [int(r["verified"] == "True") for r in read("A2")])
    a2.set(title="A2 · Verificación de inclusión", yticks=[0, 1], yticklabels=["Rechazada", "Válida"])
    phases = ["inicio", "aislada", "recuperada"]
    a3.bar(phases, [sum(int(r["votes"]) for r in read("A3") if r["phase"] == p) for p in phases])
    a3.axhline(4, ls="--", color="firebrick", label="Quórum")
    a3.set(title="A3 · Votos favorables emitidos")
    a3.legend()
    a4.bar(["Registrada", "Externas"], [sum(r["admitted"] == "True" for r in read("A4")
                                         if r["registered"] == group) for group in ("True", "False")])
    a4.set(title="A4 · Lecturas admitidas", yticks=[0, 1])
    a5.bar(["Alterada 1", "Alterada 2", "Parcial 1", "Parcial 2"],
           [int(r["height"]) for r in read("A5")])
    a5.set(title="A5 · Altura elegida según orden de fuentes", yticks=[0, 1, 2])
    fig.savefig(OUT / "red.png", dpi=150)
    plt.close(fig)


async def main(seed):
    if not __debug__:
        raise RuntimeError("Ejecutar sin -O para conservar las comprobaciones")
    keys, genesis, baseline = detection.run(seed)
    network.identities(seed, keys, genesis)
    await network.copies(genesis, baseline)
    await network.partition(keys, genesis, baseline.blocks[1].block["readings"][0])
    figures(seed)
    print(f"Semilla {seed}. Evidencia en {OUT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    # En Windows Selector evita aceptaciones pendientes al cerrar los grupos TCP.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=factory) as runner:
        runner.run(main(parser.parse_args().seed))

