"""Génère les scénarios d'automatisation Wokwi à partir des données TEST (2025).

Les scénarios agissent sur les CAPTEURS (set-control du BMP180, du DHT22 et de la photorésistance) ; ils ne
fournissent jamais les entrées du modèle. Chaque heure du modèle dure HOUR_MS = 6 000 ms simulées (compression x600).

Pour chaque scénario :
  src/firmware/scenarios/<nom>.yaml        scénario Wokwi (vérifie l'état attendu de chaque heure sur le port série)
  src/firmware/scenarios/<nom>.meta.json   valeurs appliquées, moyennes horaires attendues, état attendu,
                                           référence P_true(t+3h) (pour src/analyse_logs.py)

Usage (depuis Projet/, .venv activé) :  python src/make_scenarios.py
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src/firmware/scenarios"
SEED = 42

# ---- doit correspondre à src/firmware/include/config.h
HOUR_MS = 6000
FAST_PERIOD_MS = HOUR_MS // 12     # BMP180 + LDR : lectures à 250, 750, ... ms
DHT_PERIOD_MS = HOUR_MS // 3       # DHT22 : lectures à 1000, 3000, 5000 ms
P_VALID = (90000.0, 106000.0)
T_VALID = (-10.0, 60.0)
RH_VALID = (0.0, 100.0)
SHOT_DELAY_MS = 300                # attente avant capture d'écran (rafraîchissement I2C de l'écran)

pre = json.loads((ROOT / "artifacts/preprocessing.json").read_text(encoding="utf-8"))
FEATS = pre["feature_order"]
RANGES = json.loads((ROOT / "results/train_feature_ranges.json").read_text(encoding="utf-8"))["ranges"]
meas = pd.read_csv(ROOT / "data/processed/measurements.csv", parse_dates=["date"]).set_index("date")
split = json.loads((ROOT / "data/processed/split_manifest.json").read_text(encoding="utf-8"))
TEST_START = pd.Timestamp(split["sets"]["TEST"]["raw_start"])
TEST_END = pd.Timestamp(split["sets"]["TEST"]["raw_end"])


# --------------------------------------------------------------------------- description d'une heure
def hour_from_data(ts):
    """Heure TEST : valeurs mesurées (simulées) de measurements.csv, appliquées telles quelles aux capteurs."""
    assert TEST_START <= ts <= TEST_END, "uniquement des données TEST"
    r = meas.loc[ts]
    fut = ts + pd.Timedelta(hours=3)
    return {
        "date": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "P": [int(round(r.pressure_pa))], "T": [round(float(r.temperature_c), 1)],
        "RH": [round(float(r.humidity_pct), 1)], "L": [int(round(r.lux))],
        "P_true_future": float(meas.loc[fut, "pressure_true_pa"]) if fut in meas.index else None,
    }


def readings(values, n_reads, period_ms, set_period_ms):
    """Valeur vue par chaque lecture de l'heure : la dernière valeur appliquée avant l'instant de lecture."""
    out = []
    for j in range(n_reads):
        t = period_ms // 2 + j * period_ms
        out.append(values[min(t // set_period_ms, len(values) - 1)])
    return out


def set_period(values, n_reads, period_ms):
    # Valeurs listées : une par lecture (appliquées au début de chaque intervalle de lecture)
    return period_ms if len(values) > 1 else HOUR_MS


def hour_means(h):
    """Moyennes horaires attendues (lectures valides seulement) — même règle que le firmware."""
    p = [v for v in readings(h["P"], 12, FAST_PERIOD_MS, set_period(h["P"], 12, FAST_PERIOD_MS)) if P_VALID[0] <= v <= P_VALID[1]]
    t = [v for v in readings(h["T"], 3, DHT_PERIOD_MS, set_period(h["T"], 3, DHT_PERIOD_MS)) if T_VALID[0] <= v <= T_VALID[1]]
    rh = [v for v in readings(h["RH"], 3, DHT_PERIOD_MS, set_period(h["RH"], 3, DHT_PERIOD_MS)) if RH_VALID[0] <= v <= RH_VALID[1]]
    lux = readings(h["L"], 12, FAST_PERIOD_MS, set_period(h["L"], 12, FAST_PERIOD_MS))
    valid = bool(p and t and rh and lux)
    m = lambda xs: float(np.mean(xs)) if xs else None
    return {"p_pa": m(p), "t_c": m(t), "rh_pct": m(rh), "lux": m(lux), "valid": valid}


def features(hm):
    """Mêmes formules que le notebook (section 5) sur 4 heures consécutives [t-3h, t-2h, t-1h, t]."""
    h3, h2, h1, h0 = hm
    return {"P_t": h0["p_pa"], "dP_1h": h0["p_pa"] - h1["p_pa"], "dP_3h": h0["p_pa"] - h3["p_pa"],
            "T_t": h0["t_c"], "dT_3h": h0["t_c"] - h3["t_c"], "RH_t": h0["rh_pct"],
            "dRH_3h": h0["rh_pct"] - h3["rh_pct"], "lux_t": h0["lux"],
            "lux_mean_3h": (h2["lux"] + h1["lux"] + h0["lux"]) / 3.0}


def expected_states(hours):
    means = [hour_means(h) for h in hours]
    states = []
    for k in range(len(hours)):
        if k < 3:
            states.append("DEMARRAGE")
        elif not all(m["valid"] for m in means[k - 3:k + 1]):
            states.append("INVALIDE")
        else:
            f = features(means[k - 3:k + 1])
            ok = all(RANGES[n]["min"] <= f[n] <= RANGES[n]["max"] for n in FEATS)
            states.append("OK" if ok else "HORS_DOMAINE")
    return means, states


# --------------------------------------------------------------------------- écriture YAML
def control_events(h):
    """(décalage en ms dans l'heure, part-id, contrôle, valeur), triés par instant."""
    ev = []
    for key, part, ctrl, per in [("P", "bmp1", "pressure", FAST_PERIOD_MS), ("L", "ldr1", "lux", FAST_PERIOD_MS),
                                 ("T", "dht1", "temperature", DHT_PERIOD_MS), ("RH", "dht1", "humidity", DHT_PERIOD_MS)]:
        vals = h[key]
        sp = set_period(vals, 0, per)
        for i, v in enumerate(vals):
            ev.append((i * sp, part, ctrl, v))
        if key == "T":  # température du BMP180 (non utilisée par le modèle) : même valeur, bornée à sa plage
            ev.append((0, "bmp1", "temperature", float(min(85.0, max(-40.0, vals[0])))))
    return sorted(ev, key=lambda e: e[0])


def fmt(v):
    return str(int(v)) if float(v).is_integer() else f"{v:.1f}"


def write_scenario(name, title, hours, screenshots=None, notes="", truth_valid=True):
    """screenshots : {heure k : nom de fichier} ; capture prise pendant l'heure k+1, l'écran affichant encore l'heure k."""
    screenshots = screenshots or {}
    means, states = expected_states(hours)
    lines = [f"# Généré par src/make_scenarios.py — ne pas modifier à la main.", f"# {notes}" if notes else "#",
             f"name: '{title}'", "version: 1", "author: 'Projet TinyML 39'", "steps:"]

    def emit_hour(h, pending_shot=None):
        t = 0
        shot_done = pending_shot is None
        for off, part, ctrl, val in control_events(h):
            if off > t:
                if not shot_done and off - t > SHOT_DELAY_MS:
                    lines.append(f"  - delay: {SHOT_DELAY_MS}ms")
                    lines.append(f"  - take-screenshot: {{ part-id: oled1, save-to: 'screenshots/{pending_shot}' }}")
                    t += SHOT_DELAY_MS
                    shot_done = True
                lines.append(f"  - delay: {off - t}ms")
                t = off
            lines.append(f"  - set-control: {{ part-id: {part}, name: {ctrl}, value: {fmt(val)} }}")
        if not shot_done:
            lines.append(f"  - delay: {SHOT_DELAY_MS}ms")
            lines.append(f"  - take-screenshot: {{ part-id: oled1, save-to: 'screenshots/{pending_shot}' }}")

    # Valeurs de l'heure 0 appliquées avant le début de la première heure
    lines.append("  - wait-serial: 'PRET'")
    emit_hour(hours[0])
    for k in range(len(hours)):
        lines.append(f"  - wait-serial: 'ETAT,{k},{states[k]}'")
        if k + 1 < len(hours):
            emit_hour(hours[k + 1], screenshots.get(k))
        elif k in screenshots:
            lines.append(f"  - delay: {SHOT_DELAY_MS}ms")
            lines.append(f"  - take-screenshot: {{ part-id: oled1, save-to: 'screenshots/{screenshots[k]}' }}")
    (OUT / f"{name}.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta = {"name": name, "title": title, "notes": notes, "hour_ms": HOUR_MS, "n_hours": len(hours),
            "truth_valid": truth_valid,  # P_true(t+3h) n'a de sens que si la pression appliquée est celle des données
            "sim_time_s": len(hours) * HOUR_MS / 1000 + 5, "screenshots": screenshots,
            "hours": [{"k": k, **h, "expected_means": means[k], "expected_state": states[k]} for k, h in enumerate(hours)]}
    (OUT / f"{name}.meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"→ {name}: {len(hours)} h ({len(hours) * HOUR_MS / 1000:.0f} s simulées), états attendus : "
          + ", ".join(f"{s}×{states.count(s)}" for s in dict.fromkeys(states)))


def data_hours(start, n):
    t0 = pd.Timestamp(start, tz="UTC")
    return [hour_from_data(t0 + pd.Timedelta(hours=i)) for i in range(n)]


# --------------------------------------------------------------------------- scénarios
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "screenshots").mkdir(exist_ok=True)   # save-to est relatif au dossier du fichier scénario
rng = np.random.default_rng(SEED)

# Plus forte baisse de TEST : 2025-03-03 12:00 UTC (ΔP = -427 Pa en 3 h, notebook section 9).
# 48 h de prédictions (2025-03-02 00:00 -> 2025-03-03 23:00) en deux exécutions de 27 h
# (3 h de démarrage + 24 h), pour respecter la limite de 5 min par exécution du compte Wokwi gratuit.
write_scenario("10_test_48h_partie1", "TEST 2025-03-02 (24 h + 3 h de demarrage)",
               data_hours("2025-03-01 21:00", 27), screenshots={13: "oled_prediction_normale.png"},
               notes="Données TEST 2025-03-01 21:00 -> 2025-03-02 23:00 ; prédictions du 2025-03-02")
write_scenario("11_test_48h_partie2", "TEST 2025-03-03 (24 h + 3 h de demarrage, forte baisse)",
               data_hours("2025-03-02 21:00", 27), screenshots={15: "oled_forte_baisse.png"},
               notes="Données TEST 2025-03-02 21:00 -> 2025-03-03 23:00 ; heure 15 = 2025-03-03 12:00 (plus forte baisse)")

# Démarrage : pas de prédiction pendant les 3 premières heures
write_scenario("20_demarrage", "Demarrage : historique incomplet", data_hours("2025-06-10 08:00", 5),
               screenshots={1: "oled_demarrage.png"}, notes="Heures 0-2 : DEMARRAGE attendu ; heure 3 : première prédiction")

# Bruit : chaque lecture voit une valeur différente (bruit supplémentaire), la moyenne horaire le lisse
hrs = data_hours("2025-06-10 08:00", 8)
for h in hrs:
    h["P"] = [int(round(h["P"][0] + e)) for e in rng.normal(0, 30.0, 12)]          # σ = 30 Pa par lecture
    h["L"] = [int(min(100000, max(0, round(h["L"][0] * (1 + e))))) for e in rng.normal(0, 0.10, 12)]  # σ = 10 %, écrêté à LUX_MAX
    h["T"] = [round(h["T"][0] + e, 1) for e in rng.normal(0, 0.5, 3)]
    h["RH"] = [round(min(100.0, max(0.0, h["RH"][0] + e)), 1) for e in rng.normal(0, 2.0, 3)]
write_scenario("21_bruit", "Bruit de mesure supplementaire", hrs,
               notes="Bruit ajouté à chaque lecture (P σ=30 Pa, lux σ=10 %, T σ=0,5 °C, HR σ=2 %), moyenne horaire")

# Valeurs limites : pression hors du domaine TRAIN (valide pour le capteur), puis hors plage plausible (invalide)
hrs = data_hours("2025-06-11 00:00", 16)
for k in (4, 5):
    hrs[k]["P"] = [104500]          # valide (< 106 000 Pa) mais au-delà du max TRAIN (102 687 Pa) : HORS_DOMAINE
hrs[9]["P"] = [108000]              # hors plage plausible (> 106 000 Pa) : lecture invalide -> INVALIDE
hrs[9]["L"] = [100000]
write_scenario("22_valeur_limite", "Valeurs limites (hors domaine, hors plage)", hrs,
               notes="Heures 4-5 : P = 104 500 Pa (hors domaine TRAIN) ; heure 9 : P = 108 000 Pa (lecture invalide)", truth_valid=False)

# Défaut DHT22 : valeur physiquement impossible injectée sur le capteur (approximation d'une panne réelle)
hrs = data_hours("2025-06-12 00:00", 12)
hrs[3]["T"] = [70.0, hrs[3]["T"][0], hrs[3]["T"][0]]   # 1 lecture sur 3 invalide : heure encore valide
hrs[5]["T"] = [70.0]                                    # toute l'heure invalide : pas de prédiction pendant 4 h
write_scenario("23_defaut_dht22", "DHT22 en defaut (lecture invalide)", hrs, screenshots={6: "oled_capteur_defaut.png"},
               notes="Heure 3 : 1 lecture DHT22 invalide sur 3 ; heure 5 : toutes invalides (70 °C) -> INVALIDE heures 5-8")

# Transition rapide : chute de pression régulière de 150 Pa/h pendant 4 h, appliquée lecture par lecture
hrs = data_hours("2025-06-13 00:00", 10)
p0 = hrs[3]["P"][0]
for k in range(4, 10):
    start = p0 - 150 * min(k - 4, 4)
    slope = -150 if k < 8 else 0
    hrs[k]["P"] = [int(round(start + slope * (j + 0.5) / 12)) for j in range(12)]
write_scenario("24_transition_rapide", "Transition rapide (chute de 150 Pa/h)", hrs,
               notes="Heures 4-7 : chute continue de 150 Pa/h (lecture par lecture), puis palier", truth_valid=False)

print("Scénarios écrits dans", OUT.relative_to(ROOT))
