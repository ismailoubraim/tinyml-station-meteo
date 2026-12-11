# Firmware ESP32 — Station météo locale (TinyML, projet n°39)

Prévision de la pression absolue à **+180 min** sur ESP32, avec le modèle INT8 produit par
`src/station_meteo.ipynb` (MLP 9 → 16 → 16 → 1, opérateur `FULLY_CONNECTED` uniquement).
Simulation dans **Wokwi** (VS Code ou `wokwi-cli`), projet **PlatformIO** (framework Arduino).

## 1. Montage

| Composant (id Wokwi) | Broche composant | Broche ESP32 | Remarque |
|---|---|---|---|
| BMP180 (`bmp1`) | VCC / GND / SDA / SCL | 3V3 / GND / GPIO 21 / GPIO 22 | I2C, adresse 0x77, pression en Pa (30 000–110 000) |
| Écran SSD1306 128×64 (`oled1`) | VCC / GND / SDA / SCL | 3V3 / GND / GPIO 21 / GPIO 22 | I2C, adresse 0x3C (même bus, pas de conflit) |
| DHT22 (`dht1`) | VCC / GND / SDA (donnée) | 3V3 / GND / GPIO 15 | 1 fil ; pas plus d'une lecture toutes les 2 s |
| Photorésistance (`ldr1`) | VCC / GND / AO | 3V3 / GND / GPIO 34 | ADC1 12 bits ; module LDR + 10 kΩ, gamma 0,7, rl10 50 kΩ |
| LED rouge « baisse » (`led1`) + 220 Ω (`r1`) | A / C | GPIO 2 / GND | allumée si baisse prévue ≥ 1 hPa en 3 h |

Schéma : [diagram.json](diagram.json). Projet Wokwi : [wokwi.toml](wokwi.toml).

## 2. Organisation du code

| Fichier | Rôle |
|---|---|
| `include/config.h` | Broches, base de temps (`HOUR_MS`), cadences de lecture, plages de validité, constantes LDR, taille de l'arène |
| `include/model_constants.h` | **Généré** : ordre des 9 caractéristiques, moyennes/écarts-types TRAIN, quantification E/S, cible, plages TRAIN |
| `include/model_int8.h` | **Copie identique** de `artifacts/model_int8.h` (tableau C aligné du modèle INT8) |
| `include/test_vectors_data.h` | **Généré** depuis `artifacts/test_vectors.json` |
| `src/acquisition.cpp` | Lectures BMP180 / DHT22 / LDR, rejet des lectures invalides, accumulateur horaire |
| `include/hour_buffer.h` | Buffer circulaire de 4 heures (en mémoire RTC, conservé en deep sleep) |
| `src/preprocess.cpp` | Caractéristiques, normalisation, quantification int8 (arrondi au pair + écrêtage [−128, 127]) |
| `src/inference.cpp` | TFLM : interpréteur et tenseurs alloués une fois, contrôle des types, dimensions et quantification |
| `src/display.cpp` | Écran OLED + LED ; l'écran est redessiné à chaque heure (jamais d'ancienne prédiction réaffichée) |
| `src/main.cpp` | Cadencement, fin d'heure, journal CSV, chronométrage, mémoire, mode vecteurs de test |

Les en-têtes générés ne sont jamais modifiés à la main : `python src/gen_firmware_headers.py` (depuis `Projet/`).

**Bibliothèque TFLM** : `sebastianregelmann/tflite-micro@1.26.49` (sources officielles de TensorFlow Lite Micro
empaquetées pour PlatformIO). `Chirale_TensorFLowLite@2.0.0` a été testée puis écartée : son noyau
`FULLY_CONNECTED` ignore la **quantification par canal** des poids, que le convertisseur TF 2.19 utilise pour nos
couches denses (16 échelles par couche). Les vecteurs de test donnaient alors 0/10 ; avec la bibliothèque retenue,
10/10. Toutes les versions sont figées dans [platformio.ini](platformio.ini).

## 3. Comportement

- **Une heure du modèle** = `HOUR_MS` : 12 lectures BMP180 + LDR et 3 lectures DHT22, moyennées.
  La LDR est moyennée sur l'heure écoulée, comme `shortwave_radiation` d'Open-Meteo (contrainte de déploiement).
- **Lecture invalide** (NaN ou échec du DHT22, BMP180 absent, valeur hors plage plausible) : exclue de la moyenne.
  Une grandeur sans aucune lecture valide rend l'heure **invalide**.
- **États** affichés et journalisés pour chaque heure :

| État | Condition | Affichage |
|---|---|---|
| `DEMARRAGE` | moins de 4 heures d'historique (3 premières heures) | « pas encore de prédiction » |
| `INVALIDE` | une des 4 heures nécessaires est invalide | « pas de prédiction : mesure invalide » |
| `OK` | prédiction normale | P actuelle, P à +3 h, ΔP, tendance HAUSSE / STABLE / BAISSE |
| `HORS_DOMAINE` | une caractéristique sort des plages TRAIN | prédiction affichée avec « HD! » |

- **Compression du temps** (hypothèse de simulation) : `HOUR_MS = 6 000 ms` dans Wokwi, soit **1 h = 6 s**
  (×600). Le DHT22 est alors lu exactement toutes les 2 s, sa cadence maximale. Sur matériel réel :
  `pio run -e esp32dev_real` (`HOUR_MS = 3 600 000 ms`). La compression ne change ni les calculs ni le modèle.

## 4. Compilation

Depuis `src/firmware/` :

```bash
python ../gen_firmware_headers.py        # (depuis Projet/ : python src/gen_firmware_headers.py)
pio run -e esp32dev                       # firmware de simulation (1 h = 6 s)
pio run -e esp32dev_test                  # mode vecteurs de test (-DMODE_TEST_VECTORS)
pio run -e esp32dev_real                  # matériel réel (1 h = 3 600 s)
```

## 5. Simulation

**Dans VS Code** : ouvrir `src/firmware/diagram.json`, puis « Wokwi: Start Simulator » (extension Wokwi).
Les curseurs des capteurs permettent de changer les valeurs à la main.

**Automatique (`wokwi-cli`)** :

1. Installer la CLI : `curl -L https://wokwi.com/ci/install.sh | sh`.
2. Créer un jeton CI sur https://wokwi.com/dashboard/ci et le placer dans `~/.wokwi_ci_token` (`chmod 600`),
   ou dans la variable `WOKWI_CLI_TOKEN`. Le jeton n'est jamais écrit dans le projet.
3. Lancer, depuis `src/firmware/` :

```bash
./run_scenarios.sh                    # vecteurs de test + tous les scénarios (~12 min de temps simulé)
./run_scenarios.sh test_vectors       # vecteurs de test seuls
./run_scenarios.sh 23_defaut_dht22    # un scénario
```

Commande unitaire équivalente : `wokwi-cli . --scenario scenarios/20_demarrage.yaml --timeout 60000 --serial-log-file ../../results/wokwi_logs/20_demarrage.log`.

**Quotas (compte gratuit)** : 50 min de temps simulé par mois, 5 min maximum par exécution. Le scénario de 48 h est
donc découpé en deux exécutions de 27 h (3 h de démarrage + 24 h). Une exécution complète de `run_scenarios.sh`
consomme ~12 min de quota. Le fichier ELF n'est pas envoyé (12 Mo, facultatif) : le démarrage passe de ~3 min à ~6 s.

### Scénarios (`scenarios/`, générés par `python src/make_scenarios.py`)

Les scénarios agissent **sur les capteurs** (`set-control`) et vérifient sur le port série l'état attendu de
chaque heure (`wait-serial: 'ETAT,<heure>,<état>'`). Ils n'injectent jamais les entrées du modèle.

| Scénario | Contenu |
|---|---|
| `10_test_48h_partie1` / `11_test_48h_partie2` | 48 h de données TEST (2–3 mars 2025) incluant la plus forte baisse de 2025 |
| `20_demarrage` | 3 premières heures sans prédiction, puis première prédiction |
| `21_bruit` | bruit supplémentaire à chaque lecture (P σ = 30 Pa, lux σ = 10 %, T σ = 0,5 °C, HR σ = 2 %) |
| `22_valeur_limite` | pression hors domaine TRAIN (104 500 Pa) puis hors plage plausible (108 000 Pa) |
| `23_defaut_dht22` | DHT22 en défaut : 1 lecture sur 3 invalide, puis une heure entière invalide |
| `24_transition_rapide` | chute continue de 150 Pa/h pendant 4 h, appliquée lecture par lecture |

**Panne du DHT22** : Wokwi ne permet pas de simuler une lecture en échec (NaN, délai dépassé). Le scénario injecte à
la place une valeur physiquement impossible pour le site (70 °C), rejetée par le contrôle de plage. C'est une
**approximation** d'une panne réelle : le firmware traite les deux cas de la même façon (lecture invalide, exclue
de la moyenne), mais la branche « NaN / délai dépassé » n'est testable que sur matériel réel.

## 6. Résultats

Analyse : `python src/analyse_logs.py` (depuis `Projet/`). Journaux bruts : `results/wokwi_logs/`.
Toutes les valeurs ci-dessous sont **mesurées dans le simulateur Wokwi** (pas sur une carte réelle), sauf mention
« estimé ».

### Vecteurs de test — `results/test_vectors_esp32.csv`

**10/10 PASS** : caractéristiques à 3,3·10⁻⁵ près, entrées int8 identiques, sorties int8 identiques, pression
prédite identique à Python (écart 0,000 Pa). Capture : `figures/wokwi_oled_vecteurs_test_x4.png`.

### Scénarios — `results/wokwi_summary.json`, `results/wokwi_hourly.csv`

| Scénario | États conformes | Sortie int8 = Python | MAE ESP32 / persistance (Pa) |
|---|---|---|---|
| 48 h TEST (2 parties, 2–3 mars 2025) | 54/54 | 48/48 | **89,5 / 143,0** (RMSE 113,1 / 173,0) |
| Démarrage | 5/5 | 2/2 | 9,6 / 146,7 (2 prédictions) |
| Bruit | 8/8 | 5/5 | 28,3 / 120,3 (5 prédictions) |
| Valeurs limites | 16/16 (5 `HORS_DOMAINE`, 4 `INVALIDE`) | 9/9 | — (pression modifiée) |
| Défaut DHT22 | 12/12 (4 `INVALIDE`, heure à 2 lectures sur 3 valide) | 5/5 | 12,6 / 83,9 (5 prédictions) |
| Transition rapide | 10/10 | 7/7 | — (pression modifiée) |

- **Chaîne capteurs** : la moyenne horaire lue par l'ESP32 diffère de la valeur appliquée d'au plus 6 Pa (calcul
  de compensation entier du BMP180), d'environ 0 pour le DHT22, et jusqu'à ~1 700 lux à fort éclairement (ADC
  12 bits proche de 0 V : quelques dizaines de niveaux seulement au-delà de 50 000 lux).
- **Effet sur la prédiction** : ESP32 contre Python sur les valeurs appliquées, au plus 15 Pa d'écart ; MAE sur 48 h
  89,5 Pa (ESP32) contre 88,0 Pa (Python). Le MAE de cette période est plus élevé que le MAE TEST global (54 Pa) :
  elle contient la plus forte perturbation de 2025.

### Mémoire — `results/memory_esp32.json`

| Grandeur | Valeur | Disponible |
|---|---|---|
| Flash du firmware (dont modèle 3 448 o) | 366 833 o | 1 310 720 o (partition application ; Flash 4 Mo) |
| RAM statique (DRAM, dont arène 4 096 o) | 28 280 o | 327 680 o |
| Arène TFLM demandée / **utilisée** | 4 096 / **1 004 o** | objectif < 10 Ko atteint |
| Buffer 4 h (mémoire RTC) / accumulateur | 168 / 56 o | RTC lente : 8 Ko |
| Tas libre à l'exécution (min) | 339 892 o (334 284 o) | tas total 367 140 o |

L'arène et les buffers sont déjà inclus dans la RAM statique : ils ne s'y ajoutent pas.

### Temps — `results/wokwi_timing.csv`, `figures/wokwi_temps_esp32.png`

Simulateur Wokwi, ESP32 à 240 MHz, chronométrage au cycle près (`ESP.getCycleCount`), 105 heures simulées.

| Étape | Médiane | p95 | Nombre |
|---|---|---|---|
| Initialisation TFLM (une fois) | 6,6 ms | — | 1 par démarrage |
| Inférence (banc : 10 chauffes + 200 répétitions) | 1,196 ms | 1,197 ms | 200 |
| Inférence (en service) | 1,197 ms | 1,198 ms | 76 |
| Prétraitement (caractéristiques + normalisation + quantification, en double) | 1,40 ms | 1,43 ms | 76 |
| Fin d'heure totale (moyenne + buffer + prétraitement + inférence, sans affichage) | 2,91 ms | 2,94 ms | 105 |
| Acquisition (somme sur une heure : 12 BMP180 + 12 LDR + 3 DHT22) | 221 ms | 221 ms | 105 |

L'acquisition domine (~14,7 ms par lecture, surtout les temps de conversion du BMP180). Une prédiction par heure
laisse donc une marge énorme : le calcul n'est pas le facteur limitant, la cadence est dictée par le phénomène et
l'énergie.

### Énergie — `results/energy_estimate.json` (**estimation**, pas une mesure)

| Configuration | Courant moyen | Autonomie (18650, 2 600 mAh, 80 % utilisables) |
|---|---|---|
| A. Firmware actuel (toujours actif, écran allumé, DevKit) | ~72 mA | ~1,2 jour |
| B. Deep sleep proposé (réveil toutes les 5 min, buffer en RTC, DHT22/LDR alimentés par GPIO, écran éteint, module nu) | ~0,08 mA | ~1 000 jours théoriques, limités en pratique par l'autodécharge |

Dans B, la consommation est dominée par la stabilisation du DHT22 (~53 %) et les réveils (~33 %) ; l'inférence
représente 0,05 %. Le buffer est déjà déclaré `RTC_DATA_ATTR` ; il resterait à placer l'accumulateur horaire en
mémoire RTC et à remplacer la boucle par `esp_deep_sleep_start()` (non implémenté : la simulation reste en boucle).

### Captures automatiques (scénarios, `take-screenshot`)

`figures/wokwi_oled_demarrage_x4.png`, `wokwi_oled_prediction_normale_x4.png`, `wokwi_oled_capteur_defaut_x4.png`,
`wokwi_oled_forte_baisse_x4.png`, `wokwi_oled_vecteurs_test_x4.png` (les originaux 128×64 sont aussi dans `figures/`).
La CLI ne capture que l'image d'un écran, pas le circuit entier.

## 7. Limites

- Les temps viennent du simulateur : l'horloge simulée n'est pas garantie fidèle au cycle près ; à confirmer sur carte.
- La panne du DHT22 est approchée par une valeur impossible (Wokwi ne simule pas de lecture en échec).
- LDR : avec la résistance de 10 kΩ du module, la résolution est faible au-delà de ~50 000 lux ; sur un vrai ESP32,
  la zone morte de l'ADC près de 0 V aggraverait ce point (prévoir un pont adapté ou un capteur numérique).
- L'énergie est estimée à partir de fiches techniques ; le mode deep sleep est proposé, pas implémenté.
- Les scénarios utilisent des moyennes horaires constantes sur l'heure : la variabilité intra-horaire réelle n'est
  représentée que dans les scénarios « bruit » et « transition rapide ».
