import csv
import json
from pathlib import Path


def read(folder, name):
    with (folder / f"{name}.csv").open(encoding="utf-8") as file:
        return list(csv.DictReader(file))


def series(rows, field, mode=None):
    values = []
    i = 0
    while i < len(rows):
        if mode is None or rows[i]["dedup"] == str(mode):
            values.append(float(rows[i][field]))
        i += 1
    return values


def plot(folder):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    summary = read(folder, "summary")
    comparison = read(folder, "dedup")
    sizes = series(summary, "stations")
    blue = "#165772"
    orange = "#c65025"
    fig, axes = plt.subplots(2, 3, figsize=(13, 7), layout="constrained")
    fig.suptitle(f"RíoAbierto  /  Escalabilidad en TCP local  ·  Semilla {run['seed']}  ·  300×", fontsize=16)
    charts = [
        ("Propagación", "ms", "propagation_median_ms", "propagation_p95_ms"),
        ("Confirmación de lecturas", "ms", "confirmation_median_ms", "confirmation_p95_ms"),
        ("Finalización del bloque", "ms · media", "finality_mean_ms", None),
        ("Difusión en la red", "mensajes / lectura", "messages_per_reading", None),
        ("Tamaño del bloque", "bytes · media", "block_mean_bytes", None),
        ("Comparación controlada · TTL 6", "mensajes / lectura", None, None),
    ]
    i = 0
    while i < len(charts):
        ax = axes.flat[i]
        title, unit, field, p95 = charts[i]
        if field is None:
            ax.plot(sizes, series(comparison, "messages_per_reading", True), "o-", color=blue, label="Con dedup.")
            ax.plot(sizes, series(comparison, "messages_per_reading", False), "s--", color=orange, label="Sin dedup.")
            ax.legend()
        else:
            ax.plot(sizes, series(summary, field), "o-", color=blue, label="Mediana")
            if p95:
                ax.plot(sizes, series(summary, p95), "s--", color=orange, label="P95")
                ax.legend()
        ax.set(title=title, ylabel=unit, xticks=sizes, xlabel="Estaciones", ylim=(0, None))
        ax.grid(axis="y", alpha=0.25)
        ax.spines[["right", "top"]].set_visible(False)
        i += 1
    fig.savefig(folder / "scalability.png", dpi=150)
    plt.close(fig)

    data = read(folder, "partition")
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True, layout="constrained")
    fig.suptitle("A3  /  Altura observada en los doce procesos  ·  Quórum de 4", fontsize=15)
    i = 0
    while i < 2:
        ax = axes[i]
        group = ["A", "B"][i]
        ax.axvspan(run["cut_s"], run["restore_s"], color=orange, alpha=0.13, label="Partición")
        j = 0
        while j < len(data):
            row = data[j]
            if row["group"] == group:
                color = orange if row["phase"] == "isolated" else blue
                ax.scatter(float(row["elapsed_s"]), int(row["height"]), color=color, alpha=0.7)
            j += 1
        ax.axvline(6, color=orange, ls=":", label="Cierre de ventana")
        ax.set(title=f"Grupo {group} · {3-i} validadores", xlabel="Segundos reales desde el inicio",
               yticks=[0, 1, 2], ylim=(-0.1, 2.4))
        ax.grid(axis="y", alpha=0.25)
        ax.legend(loc="lower left")
        i += 1
    axes[0].set_ylabel("Bloques confirmados")
    fig.savefig(folder / "partition.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    plot(Path("results/performance"))
