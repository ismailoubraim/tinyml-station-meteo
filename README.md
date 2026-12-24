# Station météo TinyML : prévision de la pression à +3 h sur ESP32

Une petite station (BMP180, DHT22, photorésistance) prévoit la pression absolue dans 3 heures avec un réseau de
neurones INT8 de 3,4 Ko, exécuté sur ESP32 avec TensorFlow Lite Micro et testé dans le simulateur Wokwi.

Projet n°39 du module TinyML (Master IAE, 2025–2026). Rapport complet : **[rapport.md](rapport.md)**.

![Circuit Wokwi en fonctionnement](figures/capture_circuit_fonctionnement.png)

*Montage simulé dans Wokwi : ESP32, BMP180, DHT22, photorésistance, écran OLED et LED d'alerte. L'écran affiche la
pression actuelle, la prévision à +3 h et la tendance.*

## Chiffres clés

Données ERA5 d'Agadir. Le modèle est appris sur 2022–2023, réglé sur 2024 et évalué une seule fois sur 2025.

| Résultat | Valeur | Source |
|---|---|---|
| Erreur absolue moyenne (MAE) du modèle INT8 sur TEST 2025 | **54,3 Pa**, contre 102,4 Pa pour la persistance (−47 %) | [final_test.csv](results/final_test.csv) |
| Référence « persistance + marée moyenne » (utilise l'heure) | 43,6 Pa, meilleure que le réseau : voir le §4 du rapport | [final_test.csv](results/final_test.csv) |
| Perte due à la quantification INT8 | +0,15 Pa de MAE | [quantization_loss_test.json](results/quantization_loss_test.json) |
| Taille du modèle INT8 | 3 448 octets (449 paramètres) | [quantization_params.json](artifacts/quantization_params.json) |
| Vecteurs de test sur ESP32 (Wokwi) | 10/10 identiques à Python | [test_vectors_esp32_summary.json](results/test_vectors_esp32_summary.json) |
| Scénarios automatiques Wokwi | 105/105 états conformes ; 76/76 sorties int8 identiques à Python | [wokwi_summary.json](results/wokwi_summary.json) |
| Inférence sur ESP32 simulé à 240 MHz | médiane 1,20 ms (p95 1,20 ms) | [wokwi_timing.csv](results/wokwi_timing.csv) |
| Mémoire | arène TFLM : 1 004 o utilisés ; Flash : 366 833 o ; RAM statique : 28 280 o | [memory_esp32.json](results/memory_esp32.json) |
| Courant moyen, **estimé** | 72 mA en fonctionnement continu ; environ 0,08 mA avec le deep sleep proposé (non implémenté) | [energy_estimate.json](results/energy_estimate.json) |

Les temps viennent du simulateur Wokwi, pas d'une carte réelle. L'énergie est estimée à partir des fiches techniques.

## Structure du dépôt

```text
.
├── README.md                 ce fichier
├── rapport.md                rapport détaillé (étapes 0 à 8, résultats, limites)
├── LICENSE                   licence MIT (code)
├── data/
│   ├── raw/                  données Open-Meteo / ERA5 brutes + manifeste
│   └── processed/            mesures simulées (bruit capteur) + séparation TRAIN/VAL/TEST
├── artifacts/                modèle Keras, exports TFLite float32 / INT8, model_int8.h, prétraitement, vecteurs de test
├── results/                  métriques, grille, mesures mémoire et temps, journaux Wokwi bruts (wokwi_logs/)
├── figures/                  figures d'analyse, captures Wokwi
└── src/
    ├── station_meteo.ipynb   notebook : données → caractéristiques → modèle → INT8
    ├── get_data.py           téléchargement des données Open-Meteo
    ├── gen_firmware_headers.py, make_scenarios.py, analyse_logs.py, estimate_energy.py
    ├── check_report_links.py, make_zip.py
    ├── requirements.txt      dépendances Python figées
    └── firmware/             projet PlatformIO (ESP32) + diagram.json, scénarios Wokwi
```

## Reproduire les résultats

Sous Linux, avec Python 3.11, PlatformIO Core 6.2 et `wokwi-cli` 0.29.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r src/requirements.txt

# Notebook complet : données → modèle INT8, figures et results/ (environ 25 min sur CPU)
jupyter nbconvert --to notebook --execute --inplace src/station_meteo.ipynb

# En-têtes du firmware et scénarios Wokwi
python src/gen_firmware_headers.py
python src/make_scenarios.py

# Compilation
cd src/firmware
pio run -e esp32dev && pio run -e esp32dev_test

# Simulation Wokwi : jeton CI personnel, passé par variable d'environnement (ne jamais l'écrire dans un fichier)
export WOKWI_CLI_TOKEN="$(cat ~/.wokwi_ci_token)"
./run_scenarios.sh
cd ../..

# Analyse des journaux et estimation de l'énergie
python src/analyse_logs.py
python src/estimate_energy.py
```

Pour une simulation interactive, ouvrez `src/firmware/diagram.json` dans VS Code, avec l'extension Wokwi, puis
lancez la commande « Wokwi: Start Simulator ». Les données brutes sont fournies dans `data/raw/`. `src/get_data.py`
ne sert qu'à vérifier la source et refuse d'écraser des fichiers existants. Détails : §6 de [rapport.md](rapport.md)
et [src/firmware/README.md](src/firmware/README.md).

## Licences et attribution

- **Code** (dossier `src/`) : licence MIT, voir [LICENSE](LICENSE).
- **Données météo** : [Weather data by Open-Meteo.com](https://open-meteo.com/), sous licence
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  Citation : Zippenfenig, P. (2023). *Open-Meteo.com Weather API*. Zenodo.
  <https://doi.org/10.5281/ZENODO.7970649>
- **ERA5 / Copernicus** : Hersbach, H. et al. (2023). *ERA5 hourly data on single levels from 1940 to present*.
  ECMWF. <https://doi.org/10.24381/cds.adbb2d47>, licence CC-BY.
  *Contains modified Copernicus Climate Change Service information 2026.* Les données ont été converties (Pa, lux) et
  bruitées. Neither the European Commission nor ECMWF is responsible for any use that may be made of the Copernicus
  information or data it contains.
- Les fichiers de `data/` en dérivent et restent soumis à ces licences, pas à la licence MIT.
- Les bibliothèques du firmware ne sont pas incluses : PlatformIO les télécharge. La bibliothèque DHT22 est sous
  GPL-3.0. Liste complète : §7 de [rapport.md](rapport.md).
