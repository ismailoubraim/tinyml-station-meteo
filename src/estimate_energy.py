"""Estimation (PAS une mesure) de la consommation de la station et de son autonomie.

Wokwi ne mesure pas le courant : tous les courants viennent des fiches techniques (valeurs typiques) et les durées
du cycle d'activité de la configuration réelle (HOUR_MS = 3 600 000 ms : 12 lectures BMP180/LDR et 3 lectures DHT22
par heure, une inférence par heure). Les temps d'inférence et de prétraitement mesurés dans Wokwi (~1 ms chacun)
sont négligeables devant les capteurs et le réveil.

Deux configurations :
  A. firmware actuel : ESP32 toujours actif (boucle + delay), écran allumé en permanence, carte DevKit ;
  B. version basse consommation proposée : deep sleep entre les lectures (réveil par minuterie RTC toutes les
     5 min), buffer 4 h + accumulateur horaire en mémoire RTC (RTC_DATA_ATTR, déjà utilisé pour le buffer),
     DHT22 et LDR alimentés par une broche GPIO seulement pendant la lecture, écran éteint (ou e-paper),
     module ESP32 nu avec régulateur à faible courant de repos (pas de DevKit).

Sortie : results/energy_estimate.json
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SRC = {
    "esp32": "Espressif, ESP32 Series Datasheet, tableau « Power Consumption by Power Modes » : "
             "modem-sleep 240 MHz 30–68 mA ; deep-sleep (minuterie RTC + mémoire RTC) 10 µA",
    "bmp180": "Bosch, BMP180 Data sheet BST-BMP180-DS000 : 5 µA à 1 échantillon/s (mode standard), "
              "650 µA crête pendant la conversion, 0,1 µA en veille, conversion standard 7,5 ms",
    "dht22": "Aosong, AM2302/DHT22 : 1–1,5 mA en mesure, 40–50 µA en veille, période d'échantillonnage >= 2 s",
    "ssd1306": "Module OLED SSD1306 0,96\" : ~10–20 mA selon la proportion de pixels allumés (valeur typique de modules)",
    "devkit": "Carte ESP32 DevKit : régulateur AMS1117 (~5 mA de repos) + LED d'alimentation (~2 mA) + convertisseur USB",
    "battery": "Hypothèse : batterie Li-ion 18650, 2 600 mAh nominaux, 80 % utilisables (vieillissement, coupure basse tension)",
}

H = {  # hypothèses (mA, s)
    "esp32_active_ma": 50.0,          # 240 MHz, radio coupée (milieu de la plage 30–68 mA)
    "esp32_deep_sleep_ma": 0.010,
    "wake_boot_s": 0.15,              # réveil de deep sleep + démarrage du programme (estimation)
    "fast_read_s": 0.010,             # BMP180 (7,5 ms) + ADC LDR
    "bmp_conv_ma": 0.65,
    "dht_power_up_s": 1.0,            # DHT22 alimenté par GPIO : stabilisation avant lecture (estimation prudente)
    "dht_read_s": 0.005,
    "dht_measure_ma": 1.5,
    "dht_standby_ma": 0.050,
    "ldr_divider_ma": 0.2,            # 3,3 V / (10 kΩ + R_LDR) le jour
    "oled_on_ma": 15.0,
    "devkit_overhead_ma": 7.0,
    "regulator_quiescent_ma": 0.002,  # régulateur LDO faible repos (ex. MCP1700, 1,6 µA)
    "inference_and_preproc_s": 0.003, # ~1 ms d'inférence + ~1,3 ms de prétraitement mesurés dans Wokwi, par heure
    "fast_reads_per_h": 12, "dht_reads_per_h": 3,
    "battery_mah": 2600.0, "battery_usable": 0.8,
}

# ---------------------------------------------------------------- A : firmware actuel, toujours actif
a_ma = (H["esp32_active_ma"] + H["oled_on_ma"] + H["devkit_overhead_ma"] + H["dht_standby_ma"] + H["ldr_divider_ma"] / 2
        + H["bmp_conv_ma"] * H["fast_reads_per_h"] * 0.0075 / 3600)
a_mah_per_day = a_ma * 24

# ---------------------------------------------------------------- B : deep sleep (charge par heure en mA·s)
wakes = H["fast_reads_per_h"]                                     # 12 réveils/h ; 3 d'entre eux lisent aussi le DHT22
q_wake = wakes * (H["wake_boot_s"] + H["fast_read_s"]) * H["esp32_active_ma"]
q_bmp = wakes * 0.0075 * H["bmp_conv_ma"]
q_ldr = wakes * H["fast_read_s"] * H["ldr_divider_ma"]
q_dht = H["dht_reads_per_h"] * (H["dht_power_up_s"] + H["dht_read_s"]) * (H["esp32_active_ma"] + H["dht_measure_ma"])
q_inf = H["inference_and_preproc_s"] * H["esp32_active_ma"]
active_s = wakes * (H["wake_boot_s"] + H["fast_read_s"]) + H["dht_reads_per_h"] * (H["dht_power_up_s"] + H["dht_read_s"]) + H["inference_and_preproc_s"]
q_sleep = (3600 - active_s) * (H["esp32_deep_sleep_ma"] + H["regulator_quiescent_ma"] + 0.0001)  # + BMP180 en veille
q_total = q_wake + q_bmp + q_ldr + q_dht + q_inf + q_sleep
b_mah_per_day = q_total / 3600 * 24

usable = H["battery_mah"] * H["battery_usable"]
res = {
    "type": "ESTIMATION à partir de fiches techniques — pas une mesure (Wokwi ne mesure pas le courant)",
    "sources": SRC, "hypotheses": H,
    "A_firmware_actuel_toujours_actif": {
        "courant_moyen_mA": round(a_ma, 2), "mAh_par_jour": round(a_mah_per_day, 1),
        "autonomie_jours": round(usable / a_mah_per_day, 2),
        "commentaire": "dominé par l'ESP32 actif, l'écran et la carte DevKit : inadapté à une alimentation sur batterie",
    },
    "B_deep_sleep_propose": {
        "temps_actif_par_heure_s": round(active_s, 2), "rapport_cyclique": round(active_s / 3600, 5),
        "charge_par_heure_mAs": {"reveils": round(q_wake, 1), "bmp180": round(q_bmp, 3), "ldr": round(q_ldr, 3),
                                  "dht22": round(q_dht, 1), "inference_pretraitement": round(q_inf, 3),
                                  "sommeil": round(q_sleep, 1), "total": round(q_total, 1)},
        "courant_moyen_mA": round(q_total / 3600, 4), "mAh_par_jour": round(b_mah_per_day, 2),
        "autonomie_jours": round(usable / b_mah_per_day, 0),
        "commentaire": "dominé par les réveils et la stabilisation du DHT22 ; l'inférence (une par heure) est négligeable. "
                       "L'autodécharge de la batterie (~2–3 %/mois) devient du même ordre et limite l'autonomie réelle.",
    },
    "facteur_gain_B_sur_A": round(a_mah_per_day / b_mah_per_day, 0),
    "part_inference_dans_B": round(q_inf / q_total, 5),
}
out = ROOT / "results/energy_estimate.json"
if out.exists():
    print("⚠ results/energy_estimate.json existe déjà : régénéré.")
out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
print(json.dumps({k: v for k, v in res.items() if k not in ("sources", "hypotheses")}, indent=2, ensure_ascii=False))
