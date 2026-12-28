from collections import Counter
from math import ceil
from statistics import mean, median

from rioabierto.chain import canonical_bytes
from .worker import CUT, RESTORE


def milliseconds(start, end):
    if end < start:
        raise ValueError("La marca final es anterior a la inicial")
    return (end - start) / 1_000_000


def percentile95(values):
    if not values:
        raise ValueError("No hay observaciones para el percentil")
    return sorted(values)[ceil(0.95 * len(values)) - 1]


def block_metrics(records, blocks):
    # Varios nodos pueden anunciar el mismo COMMIT, usamos el primero con ese hash
    events = {}
    nodes = list(records.values())
    i = 0
    while i < len(nodes):
        log = nodes[i]["events"]
        j = 0
        while j < len(log):
            event = log[j]
            key = (event["type"], event["hash"])
            if key not in events or event["ns"] < events[key]:
                events[key] = event["ns"]
            j += 1
        i += 1

    rows = []
    confirmed = {}
    i = 1
    while i < len(blocks):
        block = blocks[i]
        digest = block.block["block_hash"]
        proposed = events["PROPOSE", digest]
        committed = events["COMMIT", digest]
        readings = block.block["readings"]
        size = len(canonical_bytes({"header": block.header, "block": block.block}))
        rows.append({
            "stations": len(records) - 2, "height": i, "round": block.header["round"],
            "proposer": block.header["proposer"], "block_hash": digest,
            "proposed_ns": proposed, "committed_ns": committed,
            "finality_ms": milliseconds(proposed, committed), "block_bytes": size,
            "readings": len(readings), "signatures": len(block.block["signatures"]),
        })
        j = 0
        while j < len(readings):
            reading = readings[j]
            confirmed[reading["station_id"], reading["seq"]] = (i, committed)
            j += 1
        i += 1
    return rows, confirmed


def summarize(records, blocks, seed):
    block_rows, confirmed = block_metrics(records, blocks)
    ids = list(records)
    messages = Counter()
    generated = 0
    i = 0
    while i < len(ids):
        messages.update(records[ids[i]]["messages"])
        generated += records[ids[i]]["generated"]
        i += 1

    rows = []
    propagation = []
    confirmation = []
    i = 0
    while i < len(ids):
        origin = ids[i]
        readings = records[origin]["readings"]
        keys = list(readings)
        j = 0
        while j < len(keys):
            message_id = keys[j]
            j += 1
            sender, seq, start = readings[message_id]
            if sender != origin:
                continue

            row = {"station": origin, "seq": seq, "emitted_ns": start, "messages": messages[message_id],
                   "height": "", "confirmation_ms": ""}
            if (origin, seq) in confirmed:
                height, end = confirmed[origin, seq]
                row["height"] = height
                row["confirmation_ms"] = milliseconds(start, end)
                confirmation.append(row["confirmation_ms"])

            # Un par sin recepción deja una celda vacía y reduce la cobertura
            k = 0
            while k < len(ids):
                peer = ids[k]
                received = records[peer]["readings"].get(message_id)
                if peer != origin and received is not None:
                    delay = milliseconds(start, received[2])
                    row[f"{peer}_ms"] = delay
                    propagation.append(delay)
                else:
                    row[f"{peer}_ms"] = ""
                k += 1
            rows.append(row)
        i += 1
    if len(confirmation) != len(confirmed) or not confirmation or not propagation:
        raise RuntimeError("Faltan registros de emisión, recepción o confirmación")

    sizes = []
    times = []
    i = 0
    while i < len(block_rows):
        sizes.append(block_rows[i]["block_bytes"])
        times.append(block_rows[i]["finality_ms"])
        i += 1
    summary = {
        "seed": seed, "stations": len(ids) - 2, "processes": len(ids), "blocks": len(block_rows),
        "generated": generated, "emitted": len(rows), "confirmed": len(confirmation), "received": len(propagation),
        "expected": len(rows) * (len(ids) - 1),
        "propagation_median_ms": median(propagation), "propagation_p95_ms": percentile95(propagation),
        "confirmation_median_ms": median(confirmation), "confirmation_p95_ms": percentile95(confirmation),
        "finality_mean_ms": mean(times), "block_mean_bytes": mean(sizes),
        "messages_per_reading": messages.total() / len(rows),
    }
    return summary, block_rows, rows


def partition_rows(records, blocks):
    rows = []
    validators = Counter()
    blocked = Counter()
    nodes = list(records.values())
    i = 0
    while i < len(nodes):
        before, isolated, finished = nodes[i]["snapshots"]
        if before["elapsed_s"] >= CUT or not 6 < isolated["elapsed_s"] < RESTORE:
            raise RuntimeError("Las muestras de A3 quedaron fuera del intervalo previsto")
        if before["height"] != 1 or isolated["height"] != 1 or before["tip"] != isolated["tip"]:
            raise RuntimeError("La cadena no se mantuvo en el primer bloque durante el corte")
        if before["tip"] != blocks[1].block["block_hash"] or finished["tip"] != blocks[2].block["block_hash"]:
            raise RuntimeError("Los procesos de A3 no coinciden en los bloques")
        if finished["height"] != 2 or finished["elapsed_s"] <= RESTORE:
            raise RuntimeError("El segundo bloque debe confirmarse después de la reconexión")
        if before["validator"]:
            validators[before["group"]] += 1
        blocked[isolated["group"]] += isolated["blocked"]
        rows.extend([before, isolated, finished])
        i += 1
    if not blocked["A"] or not blocked["B"]:
        raise RuntimeError("Falta evidencia del corte en ambos sentidos")
    if validators != {"A": 3, "B": 2} or blocks[2].header["round"] < 1:
        raise RuntimeError("No se observó el cambio de ronda tras la partición 3/2")
    return rows
