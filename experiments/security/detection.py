"""A1 y sensibilidad de R2. Sólo este evaluador abre la verdad de terreno."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from rioabierto.chain.crypto import sign_block_hash, sign_reading
from rioabierto.chain.genesis import build_seeded_network_keys
from rioabierto.chain.ledger import Ledger
from rioabierto.chain.models import proposer_for
from rioabierto.simulation.generator import generate_episode
from rioabierto.simulation.truth import save_episode
from rioabierto.validation import RiverValidator, key

OUT = Path("results/security")


def export(name, rows):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def metrics(positive, alerts, population):
    tp = len(positive & alerts)
    fp = len(alerts - positive)
    fn = len(positive - alerts)
    tn = len(population - (positive | alerts))
    return dict(tp=tp, fp=fp, fn=fn, tn=tn,
                tpr=tp/(tp+fn) if tp+fn else "N/A",
                fpr=fp/(fp+tn) if fp+tn else "N/A")


def record(genesis, keys, readings):
    """Bloques horarios del escenario base con cuatro firmas y verificación del Ledger."""
    ledger = Ledger(genesis)
    for r in readings:
        if not ledger.add_reading(sign_reading(r, keys[r["station_id"]][0])):
            raise ValueError(key(r))
    for h in range(1, 25):
        proposer = proposer_for(ledger.validators, h, 0)
        block = ledger.build_candidate_block(h, 0, proposer, (h-1)*3600, h*3600)
        for v in ledger.validators[:ledger.quorum]:
            vid = v["validator_id"]
            signature = sign_block_hash(block.block["block_hash"], keys[vid][0])
            block.block["signatures"].append(dict(validator_id=vid, signature=signature))
        ok, reason = ledger.append_committed_block(block)
        if not ok:
            raise ValueError(reason)
    return ledger


def run(seed):
    scenario = json.loads(Path("config/scenarios/base.json").read_text(encoding="utf-8"))
    keys, genesis = build_seeded_network_keys(scenario, seed)
    episode = generate_episode(scenario, seed)
    with TemporaryDirectory() as folder:
        save_episode(episode, folder)
        path = Path(folder) / "truth/truth.jsonl"
        truth = {key(r): r for r in map(json.loads, path.read_text().splitlines())
                 if r["reported"] is not None}
    rows = [r for station in episode.readings.values() for r in station]
    baseline = record(genesis, keys, rows)
    attacked = []
    positives = set()
    for r in rows:
        if r["station_id"] == "S0" and 10800 <= r["timestamp"] < 21600:
            r = dict(r, mn=min(r["mn"], 2), cu=min(r["cu"], .4), ph=max(r["ph"], 7))
            positives.add(key(r))
        attacked.append(r)
    ledger = record(genesis, keys, attacked)
    source = {k for k in truth if k[0] == "S0"}
    summary = []
    series = []
    for name, chain, events in [("control", baseline, set()), ("A1", ledger, positives)]:
        alerts = {}
        for b in chain.blocks[1:]:
            for f in b.header["flags"]:
                if f["station_id"] == "S0" and f["rules"]:
                    alerts.setdefault(key(f), (b.header["window_end"], f))
        first = min((alerts[k][0] for k in events & alerts.keys()), default=None)
        summary.append(dict(seed=seed, scenario=name, **metrics(events, set(alerts), source),
                            delay_s=first-10800 if first else "N/A"))
        for b in chain.blocks[1:]:
            for r in b.block["readings"]:
                if r["station_id"] != "S0":
                    continue
                time, flag = alerts.get(key(r), ("", {}))
                series.append(dict(scenario=name, time_s=r["timestamp"], event=key(r) in events,
                                   detected_s=time, rules="+".join(flag.get("rules", [])),
                                   retroactive=flag.get("retroactive", ""),
                                   **{f"real_{k}": v for k, v in truth[key(r)]["true_values"].items()},
                                   mn=r["mn"], cu=r["cu"], ph=r["ph"]))
    export("A1", summary)
    export("S0", series)

    # Control específico de R2 en S1. El episodio original no se modifica.
    probe = []
    injected = set()
    for r in rows:
        if r["station_id"] == "S1" and 14400 <= r["timestamp"] < 21600:
            r = dict(r, mn=max(0, r["mn"] - .65))
            injected.add(key(r))
        probe.append(r)
    population = {k for k, v in truth.items() if k[0] == "S1" and v["timestamp"] >= 2400}
    targets = injected | {k for k in population if truth[k]["label"]}
    curve = []
    for kappa in (1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6):
        flags = RiverValidator(kappa).evaluate_block(genesis.header, (genesis,), tuple(probe))
        alerts = {key(f) for f in flags if "R2" in f["rules"]} & population
        curve.append(dict(seed=seed, kappa=kappa, **metrics(targets, alerts, population)))
    export("R2", curve)
    return keys, genesis, baseline

