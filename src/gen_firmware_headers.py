"""Génère les en-têtes C du firmware à partir des artefacts Python (aucune constante recopiée à la main).

Entrées (lecture seule) :
  artifacts/preprocessing.json   ordre des caractéristiques, normalisation, quantification, cible
  artifacts/test_vectors.json    10 exemples TEST pour le mode -DTEST_VECTORS
  artifacts/model_int8.h         modèle INT8 (tableau C) — copié à l'identique
  data/processed/measurements.csv + split_manifest.json   pour les plages TRAIN (« hors domaine »)

Sorties :
  src/firmware/include/model_constants.h
  src/firmware/include/test_vectors_data.h
  src/firmware/include/model_int8.h
  results/train_feature_ranges.json

Usage (depuis Projet/, .venv activé) :  python src/gen_firmware_headers.py
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts"
INC = ROOT / "src/firmware/include"
RES = ROOT / "results"
GEN_NOTE = "// Généré par src/gen_firmware_headers.py — NE PAS MODIFIER À LA MAIN.\n"


def notify(path):
    # Signale un fichier existant avant de le régénérer (pas d'écrasement silencieux)
    if path.exists():
        print(f"⚠ {path.relative_to(ROOT)} existe déjà : régénéré.")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def c_double(x):
    # repr() donne la représentation la plus courte qui redonne exactement le même double
    return repr(float(x))


def c_ident(name):
    return name.replace("-", "_")


# --------------------------------------------------------------------------- lecture des artefacts
pre = json.loads((ART / "preprocessing.json").read_text(encoding="utf-8"))
tv = json.loads((ART / "test_vectors.json").read_text(encoding="utf-8"))
feats = pre["feature_order"]
assert tv["feature_order"] == feats, "ordre des caractéristiques incohérent entre artefacts"
N = len(feats)

# --------------------------------------------------------------------------- plages TRAIN (mêmes formules que le notebook)
meas = pd.read_csv(ROOT / "data/processed/measurements.csv", parse_dates=["date"])
split = json.loads((ROOT / "data/processed/split_manifest.json").read_text(encoding="utf-8"))
tr_info = split["sets"]["TRAIN"]
lo, hi = pd.Timestamp(tr_info["raw_start"]), pd.Timestamp(tr_info["raw_end"])
d = meas[(meas["date"] >= lo) & (meas["date"] <= hi)].sort_values("date").reset_index(drop=True)
assert (d["date"].diff().dropna() == pd.Timedelta(hours=1)).all()
W, H = split["history_h"], split["horizon_h"]
P, T, RH, L = d["pressure_pa"], d["temperature_c"], d["humidity_pct"], d["lux"]
f = pd.DataFrame({
    "P_t": P, "dP_1h": P - P.shift(1), "dP_3h": P - P.shift(W),
    "T_t": T, "dT_3h": T - T.shift(W), "RH_t": RH, "dRH_3h": RH - RH.shift(W),
    "lux_t": L, "lux_mean_3h": L.rolling(3).mean(),
})
f["_target"] = d["pressure_true_pa"].shift(-H) - P          # uniquement pour reproduire le dropna du notebook
f = f.dropna()
assert len(f) == tr_info["n_samples"], "nombre d'échantillons TRAIN différent du notebook"
# Contrôle : les moyennes recalculées doivent égaler celles de preprocessing.json
for name in feats:
    assert abs(f[name].mean() - pre["feature_mean"][name]) < 1e-6 * max(1.0, abs(pre["feature_mean"][name])), name
ranges = {name: {"min": float(f[name].min()), "max": float(f[name].max())} for name in feats}
rng_path = notify(RES / "train_feature_ranges.json")
rng_path.write_text(json.dumps({
    "description": "Plages des caractéristiques sur TRAIN (2022-2023) ; au-delà : prédiction marquée « hors domaine »",
    "source": "data/processed/measurements.csv (TRAIN uniquement), mêmes formules que src/station_meteo.ipynb",
    "n_samples": len(f), "ranges": ranges}, indent=2, ensure_ascii=False), encoding="utf-8")
print("→", rng_path.relative_to(ROOT))

# --------------------------------------------------------------------------- model_constants.h
iq, oq, tg = pre["input_quantization"], pre["output_quantization"], pre["target"]
lines = [GEN_NOTE, "// Source : artifacts/preprocessing.json + plages TRAIN (results/train_feature_ranges.json)",
         "#pragma once", "#include <stdint.h>", "",
         f"#define N_FEATURES {N}", f"#define HORIZON_MIN {pre['horizon_min']}",
         f"#define STEP_MIN {pre['step_min']}", f"#define BUFFER_HOURS {pre['buffer_hours']}", ""]
lines += ["// Indice de chaque caractéristique dans le vecteur d'entrée (ordre exact de preprocessing.json)"]
lines += [f"#define FEAT_IDX_{c_ident(n)} {i}" for i, n in enumerate(feats)]
lines += ["", "static const char* const FEATURE_NAMES[N_FEATURES] = {" + ", ".join(f'"{n}"' for n in feats) + "};"]
lines += ["// Normalisation : x_norm = (x - mean) / std (statistiques TRAIN)"]
lines += ["static const double FEATURE_MEAN[N_FEATURES] = {" + ", ".join(c_double(pre["feature_mean"][n]) for n in feats) + "};"]
lines += ["static const double FEATURE_STD[N_FEATURES] = {" + ", ".join(c_double(pre["feature_std"][n]) for n in feats) + "};"]
lines += ["// Domaine connu : plages TRAIN de chaque caractéristique"]
lines += ["static const double FEATURE_TRAIN_MIN[N_FEATURES] = {" + ", ".join(c_double(ranges[n]["min"]) for n in feats) + "};"]
lines += ["static const double FEATURE_TRAIN_MAX[N_FEATURES] = {" + ", ".join(c_double(ranges[n]["max"]) for n in feats) + "};"]
lines += ["", "// Quantification INT8 : q = clip(round(x_norm / scale) + zero_point, -128, 127)",
          f"static const double INPUT_SCALE = {c_double(iq['scale'])};",
          f"static const int32_t INPUT_ZERO_POINT = {int(iq['zero_point'])};",
          f"static const double OUTPUT_SCALE = {c_double(oq['scale'])};",
          f"static const int32_t OUTPUT_ZERO_POINT = {int(oq['zero_point'])};",
          "", "// Cible : dP = y_norm * TARGET_STD + TARGET_MEAN ; P_pred(t+3h) = P_t + dP",
          f"static const double TARGET_MEAN = {c_double(tg['mean'])};",
          f"static const double TARGET_STD = {c_double(tg['std'])};",
          "", "// Conversion lumière (hypothèses du notebook)",
          f"static const double K_LUX = {c_double(pre['K_LUX'])};",
          f"static const double LUX_MAX = {c_double(pre['LUX_MAX'])};", ""]
p = notify(INC / "model_constants.h")
p.write_text("\n".join(lines), encoding="utf-8")
print("→", p.relative_to(ROOT))

# --------------------------------------------------------------------------- test_vectors_data.h
V = tv["vectors"]
lines = [GEN_NOTE, "// Source : artifacts/test_vectors.json (10 exemples TEST 2025)", "#pragma once",
         "#include <stdint.h>", '#include "model_constants.h"', "",
         f"#define N_TEST_VECTORS {len(V)}", "",
         "struct TestVector {",
         "  const char* date_utc;",
         "  double pressure_pa[4];      // heures t-3h, t-2h, t-1h, t (moyennes horaires)",
         "  double temperature_c[4];",
         "  double humidity_pct[4];",
         "  double lux[4];",
         "  double features[N_FEATURES];          // attendu (Python, arrondi 1e-4)",
         "  double features_normalized[N_FEATURES];",
         "  int8_t input_int8[N_FEATURES];",
         "  int8_t output_int8;",
         "  double p_pred_pa;",
         "  double p_true_pa;",
         "};", "",
         "static const TestVector TEST_VECTORS[N_TEST_VECTORS] = {"]
arr = lambda xs: "{" + ", ".join(c_double(x) for x in xs) + "}"
for v in V:
    r = v["raw_measurements_t-3h_to_t"]
    assert all(len(r[k]) == 4 for k in r)
    lines.append("  {\"%s\", %s, %s, %s, %s,\n   %s,\n   %s,\n   {%s}, %d, %s, %s}," % (
        v["date_utc"], arr(r["pressure_pa"]), arr(r["temperature_c"]), arr(r["humidity_pct"]), arr(r["lux"]),
        arr([v["features"][n] for n in feats]), arr(v["features_normalized"]),
        ", ".join(str(int(q)) for q in v["input_int8"]), int(v["output_int8_expected"]),
        c_double(v["P_pred_t+3h_pa"]), c_double(v["P_true_t+3h_pa_reference"])))
lines += ["};", ""]
p = notify(INC / "test_vectors_data.h")
p.write_text("\n".join(lines), encoding="utf-8")
print("→", p.relative_to(ROOT))

# --------------------------------------------------------------------------- copie à l'identique du modèle
src_h = ART / "model_int8.h"
dst_h = notify(INC / "model_int8.h")
dst_h.write_bytes(src_h.read_bytes())
sha = lambda b: hashlib.sha256(b).hexdigest()
assert sha(dst_h.read_bytes()) == sha(src_h.read_bytes())
print("→", dst_h.relative_to(ROOT), "(copie identique, sha256", sha(src_h.read_bytes())[:16] + "…)")
print("Généré le", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
