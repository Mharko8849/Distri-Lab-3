"""Reglas de consenso. Los tiempos están en segundos simulados y las distancias en km."""

from collections import defaultdict
from math import exp, hypot
from statistics import pvariance

# Mínimo, máximo, salto en cinco minutos y nombre del ruido en el génesis.
LIMITS = {
    "mn": (0, 10, 1.5, "mn_mg_per_l"),
    "cu": (0, 2, 0.35, "cu_mg_per_l"),
    "ph": (0, 14, 1.2, "ph"),
}
STEP = 300
DELTA = 600


def key(r):
    return r["station_id"], r["seq"]


def flag(r, rules, retro=False):
    return dict(station_id=r["station_id"], seq=r["seq"], rules=sorted(rules),
                status="FLAGGED" if rules else "ACCEPTED", retroactive=retro)


class RiverValidator:
    """La red usa κ=3. Otros valores se reservan para episodios experimentales."""

    def __init__(self, kappa=3):
        self.kappa = kappa

    def evaluate_block(self, genesis_header, prior_blocks, candidate_readings):
        params = genesis_header["nominal_params"]
        river = params["river"]
        stations = sorted(genesis_header["stations"], key=lambda s: s["position_km"])
        series = defaultdict(dict)
        marked = set()
        for block in prior_blocks[1:]:
            for r in block.block["readings"]:
                series[r["station_id"]][r["timestamp"]] = r
            marked.update(key(f) for f in block.header["flags"] if f["retroactive"])
        for r in candidate_readings:
            series[r["station_id"]][r["timestamp"]] = r

        # Cada tramo comparte retardo, atenuación y ruido entre todas sus muestras.
        links = {}
        for a, b in zip(stations, stations[1:]):
            dx = b["position_km"] - a["position_km"]
            delay = 3600 * dx / river["velocity_km_per_hour"]
            for field, (_, _, _, noise) in LIMITS.items():
                model = river[field]
                bg = model["background" if field == "ph" else "background_mg_per_l"]
                factor = exp(-model["attenuation_per_km"] * dx)
                sa, sb = (params["sensor_noise_stddev"][s["sensor_class"]][noise]
                          for s in (a, b))
                links[b["station_id"], field] = (
                    a["station_id"], delay, bg, factor, hypot(factor * sa, sb)
                )

        def compare_upstream(r, field):
            """Devuelve la desviación para R3 y si la lectura queda fuera de R2"""
            link = links.get((r["station_id"], field))
            if not link:
                return None, False
            upstream, delay, bg, factor, sigma = link
            target = r["timestamp"] - delay
            values = [bg + (v[field] - bg) * factor
                      for t, v in series[upstream].items() if abs(t - target) <= DELTA]
            if not values:
                return None, False

            y = r[field]
            lower = min(values)
            upper = max(values)
            margin = self.kappa * sigma

            # Comparamos en las unidades de la lectura para evitar redondeos al dividir
            outside = y < lower - margin or y > upper + margin
            z = (y - min(max(y, lower), upper)) / max(sigma, 1e-12)
            return z, outside

        current = {key(r): set() for r in candidate_readings}
        retro = {}
        for r in candidate_readings:
            sid, t = r["station_id"], r["timestamp"]
            rules = current[key(r)]
            window = [series[sid].get(t - i * STEP) for i in range(6)]
            for field, (lo, hi, jump, _) in LIMITS.items():
                if not lo <= r[field] <= hi or (
                    window[1] and abs(r[field] - window[1][field]) > jump
                ):
                    rules.add("R1")

                z, outside = compare_upstream(r, field)
                if outside:
                    rules.add("R2")

                if not all(window):
                    continue
                if pvariance(v[field] for v in window) < 1e-10:
                    rules.add("R3")
                if z is None or abs(z) <= 2:
                    continue

                # Ya comprobamos la muestra actual, faltan las cinco anteriores
                direction = 1 if z > 0 else -1
                i = 1
                while i < len(window):
                    error, _ = compare_upstream(window[i], field)
                    if error is None or error * direction <= 2:
                        break
                    i += 1

                if i < len(window):
                    continue
                rules.add("R3")
                # La primera vecina aporta evidencia posterior sobre la cabecera del río.
                source, delay, *_ = links[sid, field]
                if source != stations[0]["station_id"] or (z if field != "ph" else -z) <= 2:
                    continue
                for v in window:
                    target = v["timestamp"] - delay
                    old = min(series[source].values(),
                              key=lambda x: (abs(x["timestamp"] - target), x["seq"]))
                    if abs(old["timestamp"] - target) > STEP / 2:
                        continue
                    if key(old) in current:
                        current[key(old)].add("R3")
                    elif key(old) not in marked:
                        retro[key(old)] = flag(old, {"R3"}, True)

        return ([flag(r, current[key(r)]) for r in candidate_readings]
                + [retro[k] for k in sorted(retro)])
