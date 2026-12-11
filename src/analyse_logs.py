"""Analyse des journaux série Wokwi (results/wokwi_logs/*.log) produits par src/firmware/run_scenarios.sh.

Pour chaque scénario :
  - états observés (DEMARRAGE / OK / INVALIDE / HORS_DOMAINE) contre états attendus (scenarios/*.meta.json) ;
  - chaîne capteurs : moyennes horaires lues par l'ESP32 contre valeurs appliquées par le scénario ;
  - fidélité à Python : les caractéristiques calculées par l'ESP32 passent dans le modèle TFLite INT8 en Python ;
    la sortie int8 doit être identique à celle de l'ESP32 ;
  - qualité : MAE / RMSE de P_pred(t+3h) contre P_true(t+3h) (scénarios tirés des données TEST), comparés à la
    persistance et à la prédiction Python calculée sur les valeurs appliquées ;
  - temps (simulateur Wokwi) : acquisition, prétraitement, inférence, total ; médiane et p95.

Sorties : results/wokwi_hourly.csv, results/wokwi_summary.json, results/wokwi_timing.csv,
          figures/wokwi_48h_prediction.png, figures/wokwi_temps_esp32.png

Usage (depuis Projet/, .venv activé) :  python src/analyse_logs.py
"""

import json
import os
import re
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import tensorflow as tf

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "results/wokwi_logs"
SCEN = ROOT / "src/firmware/scenarios"
RES, FIG = ROOT / "results", ROOT / "figures"
pre = json.loads((ROOT / "artifacts/preprocessing.json").read_text(encoding="utf-8"))
FEATS = pre["feature_order"]
MEAN = np.array([pre["feature_mean"][f] for f in FEATS])
STD = np.array([pre["feature_std"][f] for f in FEATS])
S_IN, Z_IN = pre["input_quantization"]["scale"], pre["input_quantization"]["zero_point"]
S_OUT, Z_OUT = pre["output_quantization"]["scale"], pre["output_quantization"]["zero_point"]
Y_MEAN, Y_STD = pre["target"]["mean"], pre["target"]["std"]

itp = tf.lite.Interpreter(model_path=str(ROOT / "artifacts/model_int8.tflite"),
                          experimental_op_resolver_type=tf.lite.experimental.OpResolverType.BUILTIN_REF)
itp.allocate_tensors()
I_IN, I_OUT = itp.get_input_details()[0]["index"], itp.get_output_details()[0]["index"]


def python_int8(f):
    """Chaîne Python du notebook : normalisation (float32), quantification (arrondi + écrêtage), TFLite INT8."""
    x = ((np.asarray(f, float) - MEAN) / STD).astype(np.float32)
    q = np.clip(np.round(x.astype(np.float64) / S_IN) + Z_IN, -128, 127).astype(np.int8)
    itp.set_tensor(I_IN, q.reshape(1, -1))
    itp.invoke()
    qo = int(itp.get_tensor(I_OUT)[0, 0])
    return q, qo, ((qo - Z_OUT) * S_OUT) * Y_STD + Y_MEAN


def features_from_means(hm):
    h3, h2, h1, h0 = hm
    return [h0["p_pa"], h0["p_pa"] - h1["p_pa"], h0["p_pa"] - h3["p_pa"], h0["t_c"], h0["t_c"] - h3["t_c"],
            h0["rh_pct"], h0["rh_pct"] - h3["rh_pct"], h0["lux"], (h2["lux"] + h1["lux"] + h0["lux"]) / 3.0]


def parse_log(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    # wokwi-cli (--serial-log-file) perd le saut de ligne après une ligne reconnue par wait-serial (PRET, ETAT,k) :
    # on recoupe les lignes devant chaque préfixe connu.
    text = re.sub(r"(?<=[^\n])(LOGHDR,|LOG,|ETAT,|PREVISION,|TVHDR,|TV,|TEST_VECTORS,)", r"\n\1", text)
    lines = text.splitlines()
    hdr = next((l for l in lines if l.startswith("LOGHDR,")), None)
    out = {"init": next((l for l in lines if l.startswith("INIT,")), None),
           "bench": next((l for l in lines if l.startswith("BENCH,")), None),
           "mem": next((l for l in lines if l.startswith("MEM,")), None), "rows": None}
    if hdr:
        cols = hdr.split(",")[1:]
        rows = [l.split(",")[1:] for l in lines if l.startswith("LOG,") and len(l.split(",")) - 1 == len(cols)]
        df = pd.DataFrame(rows, columns=cols)
        for c in df.columns:
            if c not in ("state", "trend"):
                df[c] = pd.to_numeric(df[c], errors="coerce")
        out["rows"] = df
    return out


def kv(line):
    return {k: v for k, v in (p.split("=", 1) for p in line.split(",")[1:] if "=" in p)} if line else {}


def mae_rmse(a, b):
    e = np.asarray(a, float) - np.asarray(b, float)
    return (float(np.mean(np.abs(e))), float(np.sqrt(np.mean(e ** 2)))) if len(e) else (None, None)


all_rows, summary = [], {"scenarios": {}}
for meta_path in sorted(SCEN.glob("*.meta.json")):
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    name = meta["name"]
    log_path = LOGS / f"{name}.log"
    if not log_path.exists():
        print(f"(pas de journal pour {name})")
        continue
    parsed = parse_log(log_path)
    df = parsed["rows"]
    if df is None or df.empty:
        print(f"{name} : aucune ligne LOG")
        continue
    hours = meta["hours"]
    df = df[df["hour"] < len(hours)].copy()
    df["scenario"] = name
    df["expected_state"] = [hours[int(k)]["expected_state"] for k in df["hour"]]
    df["date"] = [hours[int(k)].get("date") for k in df["hour"]]
    truth_ok = meta.get("truth_valid", True)   # False si la pression appliquée a été modifiée artificiellement
    df["p_true_future"] = [hours[int(k)].get("P_true_future") if truth_ok else None for k in df["hour"]]
    for c in ("p_pa", "t_c", "rh_pct", "lux"):
        df[f"exp_{c}"] = [hours[int(k)]["expected_means"][c] for k in df["hour"]]
    # Python sur les caractéristiques calculées par l'ESP32 (fidélité de l'inférence embarquée)
    fcols = [f"f_{f}" for f in FEATS]
    qcols = [f"q_{f}" for f in FEATS]
    py_qout, py_qin_eq, py_ref = [], [], []
    for _, r in df.iterrows():
        k = int(r["hour"])
        if r["state"] in ("OK", "HORS_DOMAINE"):
            q, qo, _ = python_int8(r[fcols].to_numpy(float))
            py_qout.append(qo)
            py_qin_eq.append(bool((q == r[qcols].to_numpy(int)).all()))
            # Python sur les valeurs APPLIQUÉES par le scénario (référence sans la chaîne capteurs simulée)
            f_ref = features_from_means([hours[j]["expected_means"] for j in range(k - 3, k + 1)])
            _, _, dp_ref = python_int8(f_ref)
            py_ref.append(f_ref[0] + dp_ref)
        else:
            py_qout.append(np.nan)
            py_qin_eq.append(np.nan)
            py_ref.append(np.nan)
    df["py_q_out_on_esp_features"] = py_qout
    df["py_q_in_equal"] = py_qin_eq
    df["py_p_pred_on_applied_values"] = py_ref
    all_rows.append(df)

    pred = df[df["state"].isin(["OK", "HORS_DOMAINE"])]
    with_truth = pred[pred["p_true_future"].notna()]
    s = {
        "hours": int(len(df)), "hours_expected": len(hours),
        "states_observed": df["state"].value_counts().to_dict(),
        "states_match_expected": int((df["state"] == df["expected_state"]).sum()),
        "predictions": int(len(pred)),
        "q_out_equal_python": int((pred["q_out"] == pred["py_q_out_on_esp_features"]).sum()),
        "q_in_equal_python": int(pred["py_q_in_equal"].astype(bool).sum()),
        "sensor_chain_max_abs_err": {c: float(np.nanmax(np.abs(df[c] - df[f"exp_{c}"]))) if df[c].notna().any() else None
                                     for c in ("p_pa", "t_c", "rh_pct", "lux")},
        "p_pred_vs_python_applied_max_abs_pa": float(np.nanmax(np.abs(pred["p_pred_pa"] - pred["py_p_pred_on_applied_values"]))) if len(pred) else None,
    }
    if len(with_truth):
        s["mae_rmse_esp32_pa"] = mae_rmse(with_truth["p_pred_pa"], with_truth["p_true_future"])
        s["mae_rmse_persistence_pa"] = mae_rmse(with_truth["p_pa"], with_truth["p_true_future"])
        s["mae_rmse_python_applied_pa"] = mae_rmse(with_truth["py_p_pred_on_applied_values"], with_truth["p_true_future"])
    summary["scenarios"][name] = s
    print(f"{name:24s} états {s['states_match_expected']}/{s['hours_expected']} conformes ; "
          f"q_out = Python {s['q_out_equal_python']}/{s['predictions']}"
          + (f" ; MAE ESP32 {s['mae_rmse_esp32_pa'][0]:.1f} Pa (persistance {s['mae_rmse_persistence_pa'][0]:.1f})" if len(with_truth) else ""))
    if parsed["init"]:
        summary.setdefault("init", kv(parsed["init"]))
        summary.setdefault("bench", kv(parsed["bench"]))
        summary.setdefault("mem_runtime", kv(parsed["mem"]))

if not all_rows:
    raise SystemExit("Aucun journal à analyser : lancer d'abord src/firmware/run_scenarios.sh")
hourly = pd.concat(all_rows, ignore_index=True)
hourly.to_csv(RES / "wokwi_hourly.csv", index=False, float_format="%.4f")

# ---------------------------------------------------------------- 48 h TEST (deux parties)
h48 = hourly[hourly["scenario"].str.startswith("1") & hourly["state"].isin(["OK", "HORS_DOMAINE"])].copy()
h48["date"] = pd.to_datetime(h48["date"])
h48 = h48.sort_values("date").drop_duplicates("date")
if len(h48):
    summary["test_48h"] = {
        "n_predictions": int(len(h48)), "period": [str(h48["date"].min()), str(h48["date"].max())],
        "mae_rmse_esp32_pa": mae_rmse(h48["p_pred_pa"], h48["p_true_future"]),
        "mae_rmse_persistence_pa": mae_rmse(h48["p_pa"], h48["p_true_future"]),
        "mae_rmse_python_applied_pa": mae_rmse(h48["py_p_pred_on_applied_values"], h48["p_true_future"]),
        "q_out_equal_python": f"{int((h48['q_out'] == h48['py_q_out_on_esp_features']).sum())}/{len(h48)}",
    }
    t_tgt = h48["date"] + pd.Timedelta(hours=3)
    fig, axs = plt.subplots(2, 1, figsize=(12, 7), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
    axs[0].plot(t_tgt, h48["p_true_future"], "k-", lw=2, label="Réel P_true(t+3h)")
    axs[0].plot(t_tgt, h48["p_pa"], lw=1, label="Persistance (P mesurée par l'ESP32)")
    axs[0].plot(t_tgt, h48["py_p_pred_on_applied_values"], "--", lw=1, label="Python INT8 (valeurs appliquées)")
    axs[0].plot(t_tgt, h48["p_pred_pa"], lw=1.5, label="ESP32 Wokwi INT8")
    axs[0].set_ylabel("Pression absolue (Pa)")
    axs[0].legend(loc="lower left")
    axs[1].plot(t_tgt, h48["p_pred_pa"] - h48["p_true_future"], lw=1.5, label="ESP32")
    axs[1].plot(t_tgt, h48["p_pa"] - h48["p_true_future"], lw=1, label="Persistance")
    axs[1].axhline(0, color="k", lw=0.8)
    axs[1].set_ylabel("Erreur (Pa)")
    axs[1].set_xlabel("Instant visé t + 3 h (UTC)")
    axs[1].legend(loc="lower left")
    fig.suptitle("Simulation Wokwi (ESP32) : prévision à +3 h sur 48 h de TEST (2-3 mars 2025, forte baisse)")
    fig.tight_layout()
    fig.savefig(FIG / "wokwi_48h_prediction.png", dpi=120)
    plt.close(fig)

# ---------------------------------------------------------------- temps (simulateur)
tcols = {"acq_us": "Acquisition (somme sur l'heure)", "pre_us": "Prétraitement", "inf_us": "Inférence", "total_us": "Fin d'heure totale"}
trows = []
for c, lab in tcols.items():
    v = hourly[c].dropna()
    v = v[v > 0] if c != "acq_us" else v
    trows.append({"step": c, "label": lab, "n": int(len(v)), "median_us": float(v.median()), "p95_us": float(v.quantile(0.95)),
                  "min_us": float(v.min()), "max_us": float(v.max())})
timing = pd.DataFrame(trows)
timing["time_base"] = "simulateur Wokwi (horloge ESP32 simulée, 240 MHz) — pas une mesure sur carte"
timing.to_csv(RES / "wokwi_timing.csv", index=False, float_format="%.2f")
summary["timing"] = trows
reads = hourly["n_reads"].dropna()
summary["acquisition_per_read_us_median"] = float((hourly["acq_us"] / hourly["n_reads"]).median())

fig, ax = plt.subplots(figsize=(9, 4))
data = [hourly[c].dropna() / 1000.0 for c in tcols]
ax.boxplot(data, showfliers=True)
ax.set_xticks(range(1, len(tcols) + 1), list(tcols.values()), rotation=10)
ax.set_yscale("log")
ax.set_ylabel("Durée par heure du modèle (ms, échelle log)")
ax.set_title(f"Temps mesurés dans le simulateur Wokwi (ESP32 240 MHz, {len(hourly)} heures simulées)")
fig.tight_layout()
fig.savefig(FIG / "wokwi_temps_esp32.png", dpi=120)
plt.close(fig)

(RES / "wokwi_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
print("→ results/wokwi_hourly.csv, results/wokwi_summary.json, results/wokwi_timing.csv")
print("→ figures/wokwi_48h_prediction.png, figures/wokwi_temps_esp32.png")
if "test_48h" in summary:
    print("48 h TEST :", json.dumps(summary["test_48h"], ensure_ascii=False))
print(timing[["step", "n", "median_us", "p95_us"]].to_string(index=False))

# ---------------------------------------------------------------- bilan mémoire (compilation + mesure à l'exécution)
build = (LOGS / "build_esp32dev.txt").read_text(encoding="utf-8") if (LOGS / "build_esp32dev.txt").exists() else ""
m_ram = re.search(r"RAM:.*used (\d+) bytes from (\d+) bytes", build)
m_fl = re.search(r"Flash:.*used (\d+) bytes from (\d+) bytes", build)
mem_rt = summary.get("mem_runtime", {})
memory = {
    "source": "sortie de compilation PlatformIO (statique) + ligne MEM du firmware dans Wokwi (exécution)",
    "flash_firmware_bytes": int(m_fl.group(1)) if m_fl else None,
    "flash_partition_app_bytes": int(m_fl.group(2)) if m_fl else None,
    "flash_chip_bytes": 4 * 1024 * 1024,
    "model_int8_bytes_in_flash": int(mem_rt.get("model_bytes", 0)),
    "ram_static_bytes": int(m_ram.group(1)) if m_ram else None,
    "ram_static_available_bytes": int(m_ram.group(2)) if m_ram else None,
    "ram_static_includes": "données globales (DRAM) dont l'arène TFLM (4 096 o) et l'accumulateur horaire : ne pas les ajouter une 2e fois",
    "rtc_memory_note": "le buffer 4 h (RTC_DATA_ATTR) est en mémoire RTC lente (8 Ko), hors RAM statique DRAM",
    "tflm_arena_requested_bytes": int(mem_rt.get("arena_size", 0)),
    "tflm_arena_used_bytes": int(mem_rt.get("arena_used", 0)),
    "hour_buffer_bytes_rtc": int(mem_rt.get("hour_buffer_bytes", 0)),
    "hour_accumulator_bytes": int(mem_rt.get("accumulator_bytes", 0)),
    "heap_total_bytes_runtime": int(mem_rt.get("heap_total", 0)),
    "heap_free_bytes_runtime": int(mem_rt.get("heap_free", 0)),
    "heap_min_free_bytes_runtime": int(mem_rt.get("heap_min_free", 0)),
    "loop_stack_free_bytes": int(mem_rt.get("stack_free_bytes", 0)),
    "objectives": {"model_lt_10kB": int(mem_rt.get("model_bytes", 0)) < 10240,
                   "arena_lt_10kB": int(mem_rt.get("arena_used", 0)) < 10240},
}
(RES / "memory_esp32.json").write_text(json.dumps(memory, indent=2, ensure_ascii=False), encoding="utf-8")
print("→ results/memory_esp32.json")

# ---------------------------------------------------------------- captures d'écran agrandies (lisibles dans le rapport)
from PIL import Image

for p in sorted(FIG.glob("wokwi_oled_*.png")):
    if p.stem.endswith("_x4"):
        continue
    im = Image.open(p)
    im.resize((im.width * 4, im.height * 4), Image.NEAREST).save(FIG / f"{p.stem}_x4.png")
    print("→", f"figures/{p.stem}_x4.png")

# ---------------------------------------------------------------- vecteurs de test (mode -DMODE_TEST_VECTORS)
tvp = LOGS / "test_vectors.log"
if tvp.exists():
    txt = re.sub(r"(?<=[^\n])(TVHDR,|TV,|TEST_VECTORS,)", r"\n\1", tvp.read_text(encoding="utf-8", errors="replace"))
    tl = txt.splitlines()
    hdr = next(l for l in tl if l.startswith("TVHDR,")).split(",")[1:]
    tv = pd.DataFrame([l.split(",")[1:] for l in tl if l.startswith("TV,")], columns=hdr)
    tv["time_base"] = "simulateur Wokwi"
    tv.to_csv(RES / "test_vectors_esp32.csv", index=False)
    res_line = next((l for l in tl if l.startswith("TEST_VECTORS,RESULT")), "")
    (RES / "test_vectors_esp32_summary.json").write_text(json.dumps({
        "result": res_line, "tolerances": {"features_abs": 1e-3, "input_int8": "identique",
                                           "output_int8": "identique (±1 toléré)", "p_pred_pa": 2.0},
        "n_pass": int((tv["result"] == "PASS").sum()), "n": len(tv)}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("→ results/test_vectors_esp32.csv, results/test_vectors_esp32_summary.json :", res_line)
