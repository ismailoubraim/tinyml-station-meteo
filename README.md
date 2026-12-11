# Station météo locale : prévision de la pression absolue à +180 min (TinyML)

- **Auteur** : OUBRAIM ISMAIL
- **Projet n°39** : station météo locale, régression de la pression absolue (Pa) à +180 min
- Master IAE, module TinyML, 2025–2026

**Nature des chiffres.** Chaque valeur est rangée dans l'une des quatre catégories suivantes :

- **mesuré (PC)** : obtenu dans le notebook sur ordinateur ;
- **mesuré (Wokwi)** : obtenu dans le simulateur ESP32, ce n'est pas une mesure sur carte ;
- **estimé** : calculé à partir de fiches techniques ;
- **hypothèse** : valeur choisie et justifiée.

Le tableau du §3.3 récapitule cette classification.

---

## 1. Problème

**Objectif.** Une petite station autonome, posée à Agadir, prévoit la pression absolue dans 3 heures. Elle
signale une baisse marquée, signe d'une dégradation du temps. Le calcul se fait entièrement sur un ESP32.

| Élément | Choix |
|---|---|
| Entrées (capteurs) | pression `P` en Pa (BMP180) ; température `T` en °C et humidité `RH` en % (DHT22) ; éclairement en lux (photorésistance, LDR) |
| Sortie | variation prédite `ΔP̂` (Pa), puis pression prédite `P̂(t+3h) = P_t + ΔP̂` |
| Horizon | **180 min**. Une prédiction par heure |
| Référence de la cible | pression « vraie » `P_true(t+3h)`, sans bruit capteur |

**Pourquoi 3 heures.**

- La tendance barométrique sur 3 h est la convention de l'OMM (code de tendance des messages SYNOP).
- Le seuil d'alerte habituel « baisse ≥ 1 hPa en 3 h » repose sur cette même durée.
- À un horizon plus court, la persistance (« rien ne change ») est presque imbattable : la pression varie peu en
  une heure. Le modèle n'apporterait alors rien.

---

## 2. Étapes 0 à 8

Tout le traitement Python se trouve dans un seul notebook : [src/station_meteo.ipynb](src/station_meteo.ipynb).
Dans les sections ci-dessous, « notebook §n » renvoie à la section n de ce notebook.

### Étape 0 : contraintes TinyML

| Élément | Choix |
|---|---|
| Moment de décision | une prédiction par heure. Le phénomène évolue à l'échelle de l'heure : prédire plus souvent coûterait de l'énergie sans rien apporter |
| Délai acceptable | plusieurs minutes. Le délai est dominé par les 3 h d'historique, pas par le calcul |
| Priorités | **énergie > mémoire > latence** (station sur batterie) |
| ESP32, valeurs annoncées | environ 520 Ko de SRAM, Flash de 4 Mo, 2 cœurs à 240 MHz, deep sleep d'environ 10 µA (puce seule) |
| ESP32, valeurs disponibles (**mesuré Wokwi** / compilation) | DRAM statique : 327 680 o ; partition application : 1 310 720 o ; tas total à l'exécution : 367 140 o |

**Objectifs mesurables**, fixés avant l'entraînement :

| Objectif | Résultat | Atteint ? |
|---|---|---|
| (1) Erreur absolue moyenne (MAE) du modèle INT8 sur TEST inférieure à celle de la persistance | 54,3 Pa contre 102,4 Pa (**mesuré PC**) | oui (−47 %) |
| (2) Modèle INT8 de moins de 10 Ko | 3 448 o (**mesuré**) | oui |
| (3) Arène TFLM de moins de 10 Ko | 1 004 o utilisés sur 4 096 o réservés (**mesuré Wokwi**) | oui |

**Apport par rapport à une règle simple.** La règle du baromètre classique prolonge la tendance des 3 dernières
heures. Elle ignore la **marée barométrique** journalière, d'environ 270 Pa crête à crête à Agadir. Le réseau
utilise les mêmes capteurs et coûte quelques centaines de multiplications par heure. La comparaison avec une
référence « marée moyenne », qui connaît l'heure, est discutée au §4.

### Étape 1 : variables et données

- **Source.**
  - API Open-Meteo Historical Weather, modèle **ERA5**.
  - Agadir, au point 30,4202 N ; −9,5982 E. La maille ERA5 utilisée est centrée en 30,5 ; −9,5, à 35 m d'altitude.
  - Données horaires en UTC du 1er janvier 2022 au 31 décembre 2025, soit **35 064 lignes**.
  - Aucun trou, aucun doublon, aucune valeur manquante (NaN).
  - Fichiers : [data/raw/agadir_2022_2025.csv](data/raw/agadir_2022_2025.csv) et
    [data/raw/manifest_raw.json](data/raw/manifest_raw.json). Script de téléchargement : [src/get_data.py](src/get_data.py).
- **Variables et conversions** (notebook §2, détails dans
  [data/processed/manifest_processed.json](data/processed/manifest_processed.json)) :

| Variable ERA5 | Entrée | Conversion | Capteur |
|---|---|---|---|
| `surface_pressure` (hPa) | `P` (Pa) | ×100. C'est la pression **absolue** à l'altitude de la maille, comme le mesure un BMP180 | BMP180 |
| `temperature_2m` (°C) | `T` | aucune | DHT22 |
| `relative_humidity_2m` (%) | `RH` | aucune | DHT22 |
| `shortwave_radiation` (W/m², moyenne sur l'heure écoulée) | lux | × `K_LUX` = 120 lux par W/m² (**hypothèse**), puis écrêtage à `LUX_MAX` = 100 000 lux | LDR |

- **Bruit capteur** (**hypothèse**, d'après les fiches techniques).
  - ERA5 ne contient pas de bruit de mesure. Un bruit gaussien est donc ajouté à toutes les données (graine 42),
    puis les valeurs sont arrondies à la résolution du capteur.
  - Écarts-types : σP = 12 Pa ; σT = 0,5 °C ; σRH = 2 % ; lux : 5 % relatif.
  - L'écart-type mesuré du bruit de pression est de 12,0 Pa, conforme à l'hypothèse
    ([results/data_checks.json](results/data_checks.json)).
- **Cible.** La pression sans bruit `P_true` sert **uniquement** de cible et de référence d'évaluation. Elle n'est
  jamais une entrée du modèle.
- **Écrêtage du lux.** 4,5 % des heures sont saturées à `LUX_MAX` après ajout du bruit. Cet écrêtage est assumé : un
  vrai capteur saturerait aussi.
- Données préparées : [data/processed/measurements.csv](data/processed/measurements.csv).

### Étape 2 : caractéristiques

- **Séparation chronologique par années** ([data/processed/split_manifest.json](data/processed/split_manifest.json)).
  - TRAIN = 2022–2023 (17 514 échantillons) ; VAL = 2024 (8 778) ; TEST = 2025 (8 754).
  - Chaque année est une session : elle couvre toutes les saisons et respecte l'ordre du temps.
- **Marges.** Les fenêtres sont formées *après* la séparation : `t−3h` et `t+3h` doivent appartenir au même
  ensemble. Les 3 premières et 3 dernières heures de chaque ensemble sont donc écartées (6 échantillons par
  ensemble).
- **9 caractéristiques**, uniquement passées ou présentes : `P_t, dP_1h, dP_3h, T_t, dT_3h, RH_t, dRH_3h, lux_t,
  lux_mean_3h`. Le lux est la moyenne de la LDR sur l'heure écoulée, comme `shortwave_radiation`.
- **Normalisation.** Moyenne et écart-type sont calculés **sur TRAIN seulement**, puis appliqués à VAL, à TEST et
  sur l'ESP32 ([artifacts/preprocessing.json](artifacts/preprocessing.json)).
- **Jeu minimal ou complet** ([results/feature_set_comparison.csv](results/feature_set_comparison.csv), sur VAL).
  - Règle fixée à l'avance : le jeu complet n'est retenu que s'il réduit le MAE de plus de 2 %.

| Jeu | n | MAE régression linéaire | MAE MLP fixe |
|---|---|---|---|
| minimal (`P_t, dP_3h, T_t, RH_t, lux_t`) | 5 | 85,6 Pa | 71,4 Pa |
| **complet (retenu)** | 9 | 65,2 Pa | **55,0 Pa** (−23 %) |

- **Coût sur ESP32.** Un buffer circulaire de 4 heures × 4 grandeurs, plus un accumulateur horaire. Aucun
  historique complet n'est conservé.

### Étape 3 : analyse des données

Contrôles ([results/data_checks.json](results/data_checks.json),
[results/distribution_by_set.csv](results/distribution_by_set.csv)) :

- aucune valeur hors des plages des capteurs ;
- aucun doublon ;
- lux nul pour 100 % des heures de nuit, ce qui confirme l'alignement horaire ;
- les températures proches de 50 °C (épisodes de chergui) sont conservées, car elles restent dans la plage du DHT22.

![Série temporelle de la pression](figures/01_pression_serie_temporelle.png)
*Pression absolue de 2022 à 2025, colorée par ensemble. Observation : la pression varie entre environ 100 000 et
102 800 Pa. Elle est plus haute et plus agitée en hiver. Chaque ensemble couvre toutes les saisons.*

![Histogramme de ΔP sur 3 h](figures/02_histogramme_dP3h.png)
*Distribution de ΔP sur 3 h par ensemble. Observation : elle est centrée sur 0, avec un écart-type d'environ
120 Pa (TRAIN 120, VAL 121, TEST 123 Pa). Les trois distributions se superposent presque : pas de dérive marquée
de la cible.*

![Cycle journalier](figures/03_cycle_journalier.png)
*Profils horaires moyens sur TRAIN. Observation : on voit la marée barométrique, avec deux maxima (vers 10 h et
22–23 h UTC) et environ 270 Pa crête à crête. T, RH et lux suivent un cycle très net et renseignent donc sur l'heure
de la journée.*

![Corrélations sur TRAIN](figures/04_correlations_train.png)
*Corrélations entre caractéristiques et cible sur TRAIN. Observation : ΔP futur est surtout lié à `dT_3h` (−0,55),
`dRH_3h` (+0,46) et `lux_t` (−0,42), qui indiquent l'heure de la journée. Il n'est presque pas lié à `dP_3h`
(+0,07) : prolonger la tendance passée est une mauvaise règle.*

![Distributions par ensemble](figures/05_distributions_par_ensemble.png)
*Distributions de P, T, RH et lux par ensemble. Observation : elles sont proches. 2025 (TEST) est un peu plus humide
(64 % contre 57 %) et plus frais : c'est une condition légèrement différente de l'apprentissage.*

![Variabilité mensuelle](figures/06_variabilite_mensuelle_dP3h.png)
*Écart-type mensuel de ΔP sur 3 h. Observation : il varie entre environ 110 et 133 Pa sans tendance commune, avec un
hiver un peu plus agité.*

### Étape 4 : cible et références

**Cible.** `ΔP = P_true(t+3h) − P_meas(t)`, normalisée sur TRAIN. Deux raisons :

- prédire directement environ 100 000 Pa gaspillerait les 256 niveaux de la sortie INT8 ; sur ΔP, le pas de sortie
  ne vaut que 1,9 Pa ;
- viser la pression vraie évite de faire prédire au modèle le bruit futur du capteur.

**Références.** Toutes sont évaluées contre `P_true(t+3h)` (notebook §6) :

- **persistance** : `P̂ = P_t` ;
- **tendance 3 h** : `P̂ = P_t + dP_3h` ;
- **régression linéaire** sur les 9 caractéristiques ;
- **persistance + marée moyenne** : `P̂ = P_t + ΔP_moy(h)`. La correction `ΔP_moy` est apprise sur TRAIN, par heure
  UTC (24 valeurs) ou par heure × mois (288 valeurs) ; la variante est choisie sur VAL. Cette référence utilise
  l'heure, qui **n'est pas** une entrée du réseau. Fichier : [results/tide_mean_train.csv](results/tide_mean_train.csv).

Résultats sur VAL ([results/baselines.csv](results/baselines.csv)) :

| Référence | MAE | RMSE |
|---|---|---|
| Persistance | 101,4 Pa | 121,7 Pa |
| Tendance 3 h | 142,1 Pa | 167,9 Pa |
| Régression linéaire | 65,2 Pa | 81,7 Pa |
| Marée par heure | 46,3 Pa | 58,7 Pa |
| Marée heure × mois (retenue sur VAL) | 42,0 Pa | 53,7 Pa |

![Marée moyenne apprise sur TRAIN](figures/10_maree_moyenne_train.png)
*ΔP moyen sur 3 h selon l'heure UTC, sur TRAIN : courbe toutes saisons (24 valeurs) et variantes heure × mois pour
janvier, avril, juillet et octobre. Observation : la valeur va d'environ −190 Pa (vers
11–12 h UTC) à environ +160 Pa (vers 19 h UTC). Une grande partie de ΔP est donc prévisible à partir de la seule
heure.*

**Conséquences des erreurs.**

- Une baisse manquée prive l'utilisateur d'un avertissement de vent ou de pluie (pêche, activités extérieures).
- Une fausse alerte fait perdre confiance dans la station.
- On suit donc, en plus du MAE :
  - le RMSE ;
  - l'erreur selon |ΔP réel| ;
  - la détection des baisses ≥ 1 hPa en 3 h. Ce seuil (`EVENT_DROP_PA = −100 Pa`) a été **fixé à l'avance** et
    n'a été ajusté ni sur VAL ni sur TEST.

### Étapes 5 et 6 : entraînement et modèle

**Protocole** (notebook §7). Les modèles sont comparés sur VAL ; TEST n'est consulté qu'une fois, à l'étape 7.

| Réglage | Valeur |
|---|---|
| Graine | 42, déterminisme TensorFlow sur CPU |
| Perte / métrique | MSE / MAE |
| Optimiseur et lot | Adam, lot de 64 |
| Arrêt anticipé | EarlyStopping sur la perte VAL : patience 20, au plus 300 époques, restauration des meilleurs poids |

**Grille** ([results/grid_search.csv](results/grid_search.csv)) :

- neurones {8, 16, 32} × couches cachées {1, 2} × taux d'apprentissage {1e-3, 3e-3}, soit **12 essais** ;
- même graine pour chaque essai ;
- règle fixée à l'avance : parmi les configurations à moins de 2 % du meilleur MAE VAL, garder la plus petite ;
- tous les essais donnent entre 52,9 et 55,4 Pa : la taille du réseau compte peu.

**Modèle retenu** : MLP 9 → 16 → 16 → 1 (ReLU), taux 1e-3, **449 paramètres**, MAE VAL **52,9 Pa**. La
configuration `u8_l2` (161 paramètres, 54,15 Pa) est juste au-dessus du seuil de 2 % (54,0 Pa) ; elle n'est donc pas
retenue.

**Version plus petite** ([results/small_model_comparison.csv](results/small_model_comparison.csv)) :

| Modèle | Paramètres | MAE VAL | Poids float32 | Poids INT8 (env.) | Plus grande paire d'activations INT8 |
|---|---|---|---|---|---|
| Retenu (16 × 2) | 449 | 52,9 Pa | 1 796 o | 548 o | 32 o |
| Petit (4 × 1) | 45 | 57,1 Pa | 180 o | 60 o | 13 o |

Le petit modèle perd environ 4 Pa. Dans les deux cas, la mémoire n'est pas limitante : on garde le modèle retenu.
Les poids sont stockés en Flash ; les résultats intermédiaires (activations) sont en RAM, dans l'arène TFLM.

![Courbes d'apprentissage](figures/07_courbes_apprentissage.png)
*Perte et MAE sur TRAIN et VAL au fil des époques, pour le modèle retenu. Observation : les deux courbes restent
proches (écart d'environ 2 Pa) : **pas de sur-apprentissage**. La meilleure époque est la 294e sur 300 : le modèle
est légèrement sous-entraîné, mais le gain restant est inférieur à 0,5 Pa.*

### Étape 7 : exports, quantification, évaluation sur TEST

**Exports** ([artifacts/](artifacts/), [artifacts/quantization_params.json](artifacts/quantization_params.json)) :

| Fichier | Contenu |
|---|---|
| `model_float32.tflite` | export float32, 3 572 o |
| `model_int8.tflite` | **INT8 complet** (poids, activations, entrée et sortie `int8`), 3 448 o |
| `model_int8.h` | tableau C du modèle INT8, pour le firmware |

Points de contrôle :

- calibration sur 300 échantillons TRAIN (graine 42) ;
- formes [1, 9] → [1, 1] ;
- un seul opérateur, `FULLY_CONNECTED`, disponible dans TFLM ;
- entrée : scale = 0,027728, zero_point = −7 ; sortie : scale = 0,015570, zero_point = 12 ;
- conversion d'entrée : `q = clip(round(x/scale) + zp, −128, 127)`. Sur VAL, seules 7 valeurs sur 79 002
  (0,009 %) seraient écrêtées ([results/quantization_val_check.json](results/quantization_val_check.json)) ;
- l'export float32 reproduit Keras à 10⁻⁴ Pa près.

**Évaluation unique sur TEST** (**mesuré PC**, [results/final_test.csv](results/final_test.csv)). Le tableau complet
de toutes les méthodes est au §3.1. Points clés :

- **perte de quantification : +0,15 Pa de MAE (+0,3 %)**. L'écart moyen entre INT8 et float32 est de 3,2 Pa, avec
  un maximum de 36,5 Pa ([results/quantization_loss_test.json](results/quantization_loss_test.json)) ;
- le fichier INT8 n'est que 3,5 % plus petit que le float32 : avec 449 paramètres, l'en-tête du format TFLite
  domine la taille ;
- temps PC : INT8 en 18,4 µs (médiane) et 58,8 µs (p95), démarrage en 105 µs. Ces chiffres ne sont **pas
  transposables** à l'ESP32. Protocole : 20 inférences de chauffe, puis 1 000 répétitions (200 pour Keras).

![Prévision pendant la plus forte perturbation de TEST](figures/08_test_prevision_perturbation.png)
*Prévisions autour de la plus forte baisse de 2025 (−427 Pa en 3 h, le 3 mars). Observation : toutes les méthodes
sont en retard sur la chute. L'erreur du MLP atteint environ 250 Pa, contre environ 420 Pa pour la persistance.
Hors de l'épisode, le MLP suit la marée journalière.*

![Erreur selon |ΔP réel|](figures/09_test_erreur_selon_dP.png)
*MAE par classe de |ΔP réel| sur TEST ([results/test_error_by_abs_dP.csv](results/test_error_by_abs_dP.csv)).
Observation : la persistance est imbattable quand la pression bouge peu (moins de 50 Pa). Au-delà, ce qui représente
74 % des cas, l'INT8 est meilleur. La marée heure × mois est meilleure que le réseau dans toutes les classes.*

### Étape 8 : déploiement sur ESP32 (PlatformIO + Wokwi)

Le code est dans [src/firmware/](src/firmware/) ; les détails sont dans
[src/firmware/README.md](src/firmware/README.md).

**Firmware** : PlatformIO, Arduino, `espressif32@6.9.0`, carte `esp32dev`
([platformio.ini](src/firmware/platformio.ini)).

| Module | Rôle |
|---|---|
| [acquisition.cpp](src/firmware/src/acquisition.cpp) | 12 lectures BMP180 + LDR et 3 lectures DHT22 par heure. Une lecture NaN, en échec ou hors plage plausible est **invalide** et exclue de la moyenne. Au moins 2 s entre deux lectures DHT22 |
| [hour_buffer.h](src/firmware/include/hour_buffer.h) | buffer circulaire de 4 heures, en mémoire RTC |
| [preprocess.cpp](src/firmware/src/preprocess.cpp) | mêmes calculs que Python : caractéristiques et normalisation en double précision, conversion en float32, arrondi au pair (`nearbyint`), écrêtage [−128, 127] |
| [inference.cpp](src/firmware/src/inference.cpp) | TFLM, interpréteur et tenseurs alloués **une seule fois**. Types, formes et paramètres de quantification contrôlés au démarrage |
| [display.cpp](src/firmware/src/display.cpp) | écran OLED SSD1306 : P actuelle, P à +3 h, ΔP, tendance, état. LED rouge si ΔP̂ ≤ −100 Pa |
| [main.cpp](src/firmware/src/main.cpp) | cadencement, fin d'heure, journal CSV sur le port série, chronométrage, mesures mémoire, mode vecteurs de test |

- **Constantes** (normalisation, quantification, plages TRAIN) : générées par
  [src/gen_firmware_headers.py](src/gen_firmware_headers.py) depuis `artifacts/`, jamais recopiées à la main.
  Plages : [results/train_feature_ranges.json](results/train_feature_ranges.json).
- **États** affichés et journalisés à chaque heure :

| État | Signification |
|---|---|
| `DEMARRAGE` | moins de 4 heures d'historique |
| `INVALIDE` | une des 4 heures n'a aucune lecture valide |
| `HORS_DOMAINE` | une caractéristique sort des plages TRAIN |
| `OK` | prédiction normale |

  Une ancienne prédiction n'est jamais réaffichée comme nouvelle.
- **Bibliothèque TFLM** : `sebastianregelmann/tflite-micro@1.26.49` (sources officielles de TFLM). La première
  bibliothèque essayée, `Chirale_TensorFLowLite@2.0.0`, ne gère pas la quantification des poids par canal produite
  par le convertisseur : elle donnait **0/10** vecteurs de test justes.

**Montage Wokwi** ([diagram.json](src/firmware/diagram.json)) :

- ESP32 DevKit C v4 ;
- BMP180 et écran SSD1306 sur le bus I2C (GPIO 21/22, adresses 0x77 et 0x3C) ;
- DHT22 sur GPIO 15 ;
- module photorésistance sur GPIO 34 ;
- LED + résistance de 220 Ω sur GPIO 2.

![Circuit complet en fonctionnement](figures/capture_circuit_fonctionnement.png)
*Capture du simulateur Wokwi dans VS Code pendant la simulation. Observation : BMP180, DHT22, module LDR, écran OLED et
LED sont câblés à l'ESP32. L'écran affiche une prédiction (P = 1 012,0 hPa, P+3h = 1 012,8 hPa, tendance « STABLE ») ;
la LED reste éteinte.*

**Compression du temps (hypothèse).** Dans la simulation, 1 heure du modèle dure 6 000 ms (facteur 600). Le DHT22
est alors lu exactement toutes les 2 s, sa cadence maximale. L'environnement `esp32dev_real` garde 1 h = 3 600 s
pour une carte réelle.

**Vecteurs de test** (mode `esp32dev_test`, [results/test_vectors_esp32.csv](results/test_vectors_esp32.csv)) :
**10/10 PASS** (**mesuré Wokwi**).

- Tolérances annoncées :
  - caractéristiques à 10⁻³ près ;
  - entrées int8 identiques ;
  - sortie int8 à ±1 près ;
  - pression prédite à 2 Pa près.
- Résultats : écart maximal sur les caractéristiques de 3,3·10⁻⁵ ; entrées et sorties int8 identiques ; écart sur
  la pression de 0,000 Pa.

![Écran : vecteurs de test](figures/wokwi_oled_vecteurs_test_x4.png)
*Capture automatique de l'écran (agrandie ×4) en fin de mode vecteurs de test. Observation : 10/10 exemples
conformes.*

![Moniteur série : vecteurs de test](figures/capture_vecteurs_test.png)
*Moniteur série du mode vecteurs de test. Observation : les lignes `TV,5` à `TV,9` se terminent par `PASS`
(sorties int8 identiques, écart de 0,000 Pa), puis la ligne finale `TEST_VECTORS,RESULT,PASS,10/10`.*

**Scénarios automatiques.**

- Générés par [src/make_scenarios.py](src/make_scenarios.py), dans [src/firmware/scenarios/](src/firmware/scenarios/).
- Lancés par [src/firmware/run_scenarios.sh](src/firmware/run_scenarios.sh), analysés par
  [src/analyse_logs.py](src/analyse_logs.py).
- Ils **agissent sur les capteurs** (`set-control` sur BMP180, DHT22 et LDR) avec des valeurs tirées de TEST.
- Ils vérifient l'état attendu de chaque heure sur le port série (`wait-serial`).
- Journaux bruts : [results/wokwi_logs/](results/wokwi_logs/).

| Scénario | But | États conformes | int8 = Python |
|---|---|---|---|
| `10` + `11` : TEST 48 h (2–3 mars 2025) | fonctionnement normal et forte baisse ; 2 exécutions à cause de la limite de 5 min par exécution | 54/54 | 48/48 |
| `20_demarrage` | 3 heures sans prédiction, puis prédiction | 5/5 | 2/2 |
| `21_bruit` | bruit à chaque lecture (P σ = 30 Pa, lux σ = 10 %, T σ = 0,5 °C, RH σ = 2 %) | 8/8 | 5/5 |
| `22_valeur_limite` | 104 500 Pa, hors domaine TRAIN ; 108 000 Pa, invalide | 16/16 (5 `HORS_DOMAINE`, 4 `INVALIDE`) | 9/9 |
| `23_defaut_dht22` | 1 lecture invalide sur 3, puis une heure entière invalide | 12/12 (4 `INVALIDE`) | 5/5 |
| `24_transition_rapide` | chute de 150 Pa/h | 10/10 | 7/7 |
| **Total** | | **105/105** | **76/76** |

**Défaut du DHT22.** Wokwi ne simule pas de lecture en échec. Le scénario injecte donc une valeur impossible
(70 °C) : c'est une **approximation** d'une vraie panne (NaN, délai dépassé). Le firmware traite les deux cas de la
même façon.

**Essais interactifs de robustesse.** En plus des scénarios automatiques, deux valeurs ont été réglées à la main sur
le BMP180 dans le simulateur. Ces essais ne sont pas comptés dans le total de 105 heures.

![BMP180 à 702,5 hPa : mesures invalides](figures/capture_bmp180_invalide.png)
*BMP180 réglé à 702,5 hPa (70 250 Pa), sous la plage plausible de 90 000 Pa du firmware. Observation : chaque
lecture de pression est rejetée ; le journal indique `P = nan` et les heures 4, 5 et 6 passent à l'état `INVALIDE`.
La ligne `PREVISION` affiche « pas de prediction (mesure invalide dans les 4 dernieres heures) » : aucune ancienne
prédiction n'est réaffichée.*

![BMP180 à 985 hPa : hors domaine](figures/capture_affichage_led_baisse.png)
*BMP180 réglé à 985 hPa (98 500 Pa) : la mesure est plausible, mais elle est sous le minimum vu sur TRAIN
(99 683 Pa). Observation : l'heure 27 passe à l'état `HORS_DOMAINE`. L'entrée `P_t` est écrêtée à −128 lors de la
quantification. La prédiction est calculée mais marquée `HORS_DOMAINE` dans la ligne `PREVISION`
(P+3h = 985,7 hPa, « STABLE ») ; la LED reste éteinte.*

![Prédiction sur 48 h dans Wokwi](figures/wokwi_48h_prediction.png)
*En haut : `P_true(t+3h)`, persistance, prédiction Python INT8 sur les valeurs appliquées et prédiction de l'ESP32
sur 48 h de TEST ; en bas : erreurs de l'ESP32 et de la persistance. Observation : les courbes ESP32 et Python se
superposent presque. Le MAE vaut 89,5 Pa pour l'ESP32 contre 143,0 Pa pour la
persistance (**mesuré Wokwi**). Il est plus élevé que le MAE TEST global, car cette période contient la plus forte
perturbation de 2025.*

![Écran : prédiction normale](figures/wokwi_oled_prediction_normale_x4.png)
*Écran en état `OK` : pression actuelle, prévision à +3 h, ΔP et tendance.*

![Écran : forte baisse](figures/wokwi_oled_forte_baisse_x4.png)
*Écran pendant la baisse du 3 mars 2025 : tendance « BAISSE ».*

![Écran : démarrage](figures/wokwi_oled_demarrage_x4.png)
*Écran en état `DEMARRAGE` : pas de prédiction tant que les 4 heures d'historique ne sont pas réunies.*

![Écran : capteur en défaut](figures/wokwi_oled_capteur_defaut_x4.png)
*Écran en état `INVALIDE` après une heure entière de lectures DHT22 invalides : aucune prédiction affichée.*

![Moniteur série en fonctionnement](figures/capture_moniteur_serie.png)
*Journal CSV sur le port série pendant la simulation interactive. Observation : à chaque heure, une ligne `LOG`
(moyennes, caractéristiques, entrées int8, sortie, temps), puis `ETAT,3,OK` / `ETAT,4,OK` et une ligne `PREVISION`
(P = 1 012,0 hPa, P+3h = 1 012,8 hPa, dP = +0,8 hPa, « STABLE »).*

![Exécution d'un scénario par la CLI](figures/capture_scenario_cli.png)
*Lancement du scénario `20_demarrage` par `./run_scenarios.sh`. Observation : « Scenario completed successfully »,
code de sortie 0, en 62 s ; les journaux vont dans `results/wokwi_logs/`.*

**Mémoire** ([results/memory_esp32.json](results/memory_esp32.json)). Source : sortie de compilation
([results/wokwi_logs/build_esp32dev.txt](results/wokwi_logs/build_esp32dev.txt)) et ligne `MEM` à l'exécution.

| Grandeur | Valeur | Disponible |
|---|---|---|
| Flash du firmware (dont modèle : 3 448 o) | 366 833 o | 1 310 720 o |
| RAM statique (dont arène de 4 096 o et accumulateur de 56 o) | 28 280 o | 327 680 o |
| Arène TFLM utilisée | **1 004 o** | 4 096 o réservés |
| Buffer de 4 h (mémoire RTC, hors DRAM) | 168 o | 8 Ko |
| Tas libre (minimum observé) | 339 892 o (334 284 o) | tas de 367 140 o |

L'arène et l'accumulateur sont déjà comptés dans la RAM statique : ils ne s'y ajoutent pas une deuxième fois.

![Sortie de compilation](figures/capture_compilation.png)
*Fin de la sortie de `pio run -e esp32dev`. Observation : RAM 8,6 % (28 280 o sur 327 680 o), Flash 28,0 %
(366 833 o sur 1 310 720 o), compilation `SUCCESS`.*

**Temps** (**mesuré Wokwi**, [results/wokwi_timing.csv](results/wokwi_timing.csv)).

- Base de temps : horloge ESP32 simulée à 240 MHz, compteur de cycles. Ce n'est **pas** une mesure sur carte.
- Cadence : une fin d'heure toutes les 6 s simulées.
- L'inférence est chronométrée en deux contextes : un banc d'essai au démarrage (10 chauffes, puis 200 répétitions)
  et chacune des 76 prédictions des scénarios.

| Étape | n | Médiane | p95 |
|---|---|---|---|
| Initialisation TFLM (une fois) | 1 | 6,56 ms | — |
| Inférence, banc au démarrage | 200 | 1,196 ms | 1,197 ms |
| Inférence, pendant les scénarios | 76 | 1,197 ms | 1,198 ms |
| Prétraitement | 76 | 1,40 ms | 1,43 ms |
| Fin d'heure totale, sans affichage | 105 | 2,91 ms | 2,94 ms |
| Acquisition sur une heure (12 BMP180, 12 LDR, 3 DHT22) | 105 | 221 ms | 221 ms |

L'acquisition domine (environ 14,7 ms par lecture). Le délai de décision reste fixé par les 3 h d'historique.

![Temps sur ESP32 simulé](figures/wokwi_temps_esp32.png)
*Boîtes à moustaches (échelle logarithmique) des durées par heure simulée : acquisition, prétraitement, inférence,
fin d'heure totale. Observation : l'acquisition (environ 221 ms) domine ; le calcul prend moins de 3 ms et
l'inférence est très stable. Les fins d'heure très courtes (environ 0,15 ms) sont les heures sans prédiction
(`DEMARRAGE`, `INVALIDE`).*

**Énergie** (**estimé**, [results/energy_estimate.json](results/energy_estimate.json),
[src/estimate_energy.py](src/estimate_energy.py)).

- Calcul à partir des fiches techniques (ESP32, BMP180, DHT22, SSD1306).
- Batterie supposée : 18650 de 2 600 mAh, dont 80 % utilisables (**hypothèse**).
- Wokwi ne mesure pas le courant.

| Configuration | Courant moyen | Charge par jour | Autonomie |
|---|---|---|---|
| Firmware actuel, toujours actif (écran allumé, carte DevKit) | 72,15 mA | 1 731,6 mAh | 1,2 jour |
| Deep sleep proposé (réveil toutes les 5 min, buffer en RTC, capteurs alimentés par GPIO, écran éteint) | 0,0819 mA | 1,97 mAh | 1 058 jours théoriques |

- En deep sleep, la stabilisation du DHT22 et les réveils dominent ; l'inférence ne représente que 0,05 % de la
  charge.
- En pratique, l'autodécharge de la batterie limiterait l'autonomie.
- Le deep sleep est **proposé, pas implémenté**.

---

## 3. Résultats

### 3.1 Récapitulatif TEST 2025 (mesuré PC)

| Méthode | MAE (Pa) | RMSE (Pa) | Taille | Baisses ≥ 1 hPa : rappel / précision |
|---|---|---|---|---|
| Persistance | 102,4 | 123,2 | — | 0 % / — |
| Tendance 3 h | 143,6 | 170,0 | — | 22 % / 22 % |
| Régression linéaire | 66,9 | 83,6 | 40 o | 48 % / 71 % |
| Persistance + marée (heure) | 47,8 | 61,1 | 96 o | 58 % / 82 % |
| **Persistance + marée (heure × mois)** | **43,6** | **55,9** | 1 152 o | **71 % / 79 %** |
| Keras | 54,1 | 69,3 | 30 995 o | 62 % / 77 % |
| TFLite float32 | 54,1 | 69,3 | 3 572 o | 62 % / 77 % |
| **TFLite INT8 (déployé)** | **54,3** | **69,4** | **3 448 o** | **60 % / 78 %** |

Le TEST contient 2 040 baisses réelles ≥ 1 hPa. Sources : [results/final_test.csv](results/final_test.csv) et
[results/recap.csv](results/recap.csv).

### 3.2 Mesures embarquées (mesuré Wokwi, sauf mention)

| Grandeur | Valeur |
|---|---|
| Vecteurs de test | 10/10 PASS |
| États conformes / sorties int8 = Python (7 scénarios) | 105/105 ; 76/76 |
| MAE sur 48 h : ESP32 / Python sur les mêmes valeurs / persistance | 89,5 / 88,0 / 143,0 Pa |
| Écart maximal ESP32 − Python sur les valeurs appliquées | 15 Pa |
| Écart de la chaîne capteurs (moyenne lue − valeur appliquée) | BMP180 ≤ 6 Pa ; DHT22 : 0 ; LDR jusqu'à environ 1 700 lux à fort éclairement |
| Flash / RAM statique / arène utilisée | 366 833 o / 28 280 o / 1 004 o |
| Inférence : médiane / p95 | 1,196 / 1,197 ms |
| Fin d'heure totale : médiane / p95 | 2,91 / 2,94 ms |
| Courant moyen : actuel / deep sleep (**estimé**) | 72,15 mA / 0,0819 mA |

Sources : [results/wokwi_summary.json](results/wokwi_summary.json),
[results/wokwi_hourly.csv](results/wokwi_hourly.csv),
[results/test_vectors_esp32_summary.json](results/test_vectors_esp32_summary.json).

### 3.3 Mesures, estimations et hypothèses

| Nature | Éléments |
|---|---|
| **Mesuré (PC)** | MAE et RMSE sur VAL et TEST, grille, perte de quantification, tailles des fichiers, temps PC (indicatifs) |
| **Mesuré (Wokwi)** | vecteurs de test, états, sorties int8, MAE des scénarios, temps sur ESP32 simulé, arène, tas, pile |
| **Mesuré (compilation)** | Flash du firmware, RAM statique |
| **Estimé** | courant moyen, consommation par jour, autonomie (fiches techniques + cycle d'activité) |
| **Hypothèse** | σ du bruit capteur (12 Pa, 0,5 °C, 2 %, 5 %) ; `K_LUX` = 120 lux par W/m² ; `LUX_MAX` = 100 000 lux ; compression du temps (1 h = 6 s) ; panne du DHT22 approchée par 70 °C ; batterie de 2 600 mAh à 80 % utilisables |

---

## 4. Interprétation

- **Le réseau remplit ses objectifs.**
  - Il réduit l'erreur de la persistance de 47 % sur TEST et bat la régression linéaire (54,3 contre 66,9 Pa).
  - Il tient en 3,4 Ko, et la quantification INT8 ne coûte que 0,15 Pa.
  - Sur l'ESP32 simulé, il donne exactement les mêmes sorties int8 que Python (76/76), en 1,2 ms, avec une arène de
    1 Ko.
- **Il apporte sa valeur quand la pression change vraiment** (|ΔP| > 50 Pa, 74 % des cas), donc quand une alerte
  est utile. Par pression stable, la persistance reste meilleure.
- **Conclusion sur la marée.**
  - La référence « persistance + marée heure × mois » fait **mieux que le réseau** (43,6 contre 54,3 Pa, soit
    +24 % d'erreur pour le réseau). Elle est meilleure dans toutes les classes de |ΔP|.
  - Le réseau a donc surtout appris la marée barométrique, mais **sans horloge**. Il déduit le moment de la journée
    des capteurs : lumière, tendances de température et d'humidité.
  - La nuit, le lux est nul pendant environ 10 h, alors que la marée prévue passe d'environ +160 Pa à −100 Pa. Le
    réseau situe mal l'heure, d'où une partie de son erreur.
  - **Station sans horloge fiable** (pas de RTC, redémarrages, pas de réseau) : le réseau est utile. Il gagne 47 %
    sur la persistance avec les seuls capteurs.
  - **Station avec horloge fiable** (NTP ou module RTC) : une simple table de 288 valeurs, sans inférence, fait
    mieux et consomme moins. Le réseau actuel n'est alors pas justifié.
  - **Perspective** : ajouter l'heure en entrée (sin/cos de l'heure, lue sur une RTC), ou faire prédire au réseau
    l'écart à la marée moyenne, puis réentraîner et refaire les choix sur VAL. Le réseau pourrait alors se
    concentrer sur la part météorologique (perturbations). Il faudrait aussi gérer la perte d'horloge sur la carte.
- **Chutes brutales.** Toutes les méthodes sont en retard. Avec des mesures locales seules, une perturbation
  rapide reste difficile à anticiper : erreur d'environ 250 Pa au pire de la baisse du 3 mars 2025.
- **Embarqué.** Le calcul (moins de 3 ms par heure) est négligeable devant l'acquisition et surtout devant le
  maintien en éveil. L'énergie dépend du mode de veille, pas du modèle.

---

## 5. Limites

| Limite | Conséquence |
|---|---|
| Réanalyse ERA5 (maille d'environ 25 km, lissée) au lieu d'une mesure de station | les variations locales rapides sont sous-représentées |
| Une seule ville (Agadir : climat côtier, marée barométrique marquée) | résultats à revalider ailleurs, surtout à haute latitude où la marée est faible |
| Bruit capteur simulé (gaussien, indépendant d'une heure à l'autre) | pas de dérive, d'hystérésis ni de vieillissement |
| Conversion W/m² → lux approximative, écrêtage à 100 000 lux | spectre, nébulosité, orientation et ombrage de la LDR non modélisés ; 4,5 % des heures saturées |
| Panne du DHT22 simulée par une valeur impossible | la branche « NaN / délai dépassé » n'est testable que sur matériel réel |
| Compression du temps dans Wokwi (1 h = 6 s) ; valeurs constantes sur l'heure, sauf scénarios « bruit » et « transition » | la variabilité réelle à l'intérieur d'une heure n'est que partiellement testée |
| Temps issus du simulateur | horloge non garantie fidèle au cycle près : à confirmer sur carte |
| Wokwi ne mesure pas le courant | l'énergie est **estimée** ; le deep sleep n'est pas implémenté |
| LDR avec une résistance fixe de 10 kΩ | faible résolution au-delà d'environ 50 000 lux (écart jusqu'à environ 1 700 lux) |
| Performance sur données synthétiques | elle ne prouve pas la performance d'une station réelle |

---

## 6. Reproduire les résultats

Depuis le dossier du projet, sous Linux.

| Outil | Version utilisée |
|---|---|
| Python | 3.11.18 (paquets figés dans [src/requirements.txt](src/requirements.txt)) |
| PlatformIO Core | 6.2.0 (plateforme `espressif32@6.9.0` et bibliothèques figées dans [platformio.ini](src/firmware/platformio.ini)) |
| wokwi-cli | 0.29.1 (script d'installation officiel : <https://wokwi.com/ci/install.sh>) |

```bash
# 1. Environnement
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r src/requirements.txt

# 2. Données. data/raw/ est fourni. src/get_data.py refuse d'écraser des fichiers existants :
#    ne le lancer que dans un dossier vide, pour vérifier la source.
#    python src/get_data.py     (paquets déjà installés par requirements.txt)

# 3. Notebook complet : données, modèle, exports, figures, results/ (environ 25 min sur CPU)
jupyter nbconvert --to notebook --execute --inplace src/station_meteo.ipynb

# 4. En-têtes du firmware et scénarios Wokwi (générés depuis artifacts/ et data/processed/)
python src/gen_firmware_headers.py
python src/make_scenarios.py

# 5. Compilation (PlatformIO Core)
cd src/firmware
pio run -e esp32dev          # firmware de simulation
pio run -e esp32dev_test     # mode vecteurs de test

# 6. Simulation Wokwi : wokwi-cli installé, jeton CI personnel.
#    Le jeton est passé par une variable d'environnement : ne jamais l'écrire dans un fichier du projet.
export WOKWI_CLI_TOKEN="$(cat ~/.wokwi_ci_token)"   # fichier personnel, hors projet (chmod 600)
./run_scenarios.sh            # vecteurs de test + 7 scénarios ; environ 13 min du quota gratuit (50 min/mois)
cd ../..

# 7. Analyse des journaux et estimation de l'énergie
python src/analyse_logs.py
python src/estimate_energy.py
```

**Simulation interactive.** Dans VS Code, ouvrir `src/firmware/diagram.json`, puis lancer la commande « Wokwi:
Start Simulator ». Utiliser `src/firmware/wokwi_test/diagram.json` pour le mode vecteurs de test.

**Vérification des liens** du rapport : `python src/check_report_links.py`.

---

## 7. Licences et sources

### Données

- **Open-Meteo** (Historical Weather API) : données sous licence **CC BY 4.0**.
  - Attribution demandée : *« Weather data by Open-Meteo.com »*, avec un lien vers <https://open-meteo.com/>.
  - Licence : <https://open-meteo.com/en/licence>.
  - Citation : Zippenfenig, P. (2023). *Open-Meteo.com Weather API* [Computer software]. Zenodo.
    <https://doi.org/10.5281/ZENODO.7970649>
- **ERA5** (Copernicus Climate Change Service, ECMWF) : licence **CC-BY** (CC-BY-4.0), d'après la page du jeu
  « ERA5 hourly data on single levels » sur le Climate Data Store.
  - Citation : Hersbach, H. et al. (2023). *ERA5 hourly data on single levels from 1940 to present* [Data set].
    ECMWF. <https://doi.org/10.24381/cds.adbb2d47>
  - Attribution Copernicus (formulation de la « Licence to Use Copernicus Products », clause 5.1, reprise par
    Open-Meteo) : *« Contains modified Copernicus Climate Change Service information 2026 »*. Les données ont été
    converties (Pa, lux) et bruitées. *Neither the European Commission nor ECMWF is responsible for any use that
    may be made of the Copernicus information or data it contains.*
- Les données du dossier `data/` en dérivent et restent soumises à ces licences. Elles ne contiennent aucune donnée
  personnelle.

### Bibliothèques

| Bibliothèque | Version | Licence |
|---|---|---|
| TensorFlow / Keras | 2.19.1 / 3.16.0 | Apache-2.0 |
| NumPy, pandas, scikit-learn | 2.1.3, 3.1.2, 1.9.1 | BSD-3-Clause |
| Matplotlib | 3.11.2 | Matplotlib License (de type PSF) |
| TFLite Micro (`sebastianregelmann/tflite-micro`) | 1.26.49 | Apache-2.0 |
| Adafruit BMP085, SSD1306, GFX | 1.2.4, 2.5.13, 2.0.0 | BSD |
| Adafruit BusIO | 1.17.4 | MIT |
| Adafruit Unified Sensor | 1.1.15 | Apache-2.0 |
| DHT sensor library for ESPx (beegee-tokyo) | 1.19 | GPL-3.0 |
| PlatformIO `espressif32` (Arduino-ESP32) | 6.9.0 | Apache-2.0 / LGPL selon les composants |

- Les bibliothèques ne sont pas redistribuées : `.pio/` est exclu du ZIP et PlatformIO les retélécharge.
- La bibliothèque DHT étant sous GPL-3.0, un binaire du firmware distribué devrait respecter cette licence.
- Wokwi (simulateur et CLI) est un service tiers utilisé avec un compte personnel ; il n'est pas redistribué.

### Documentation citée dans l'énoncé

- Capteurs Wokwi : <https://docs.wokwi.com/getting-started/supported-hardware>
- Scénarios d'automatisation : <https://docs.wokwi.com/wokwi-ci/automation-scenarios>
- Accès et quotas Wokwi CI : <https://docs.wokwi.com/wokwi-ci/getting-started>
- Quantification post-entraînement :
  <https://developers.google.com/edge/litert/conversion/tensorflow/quantization/post_training_integer_quant>
- QAT et élagage : <https://www.tensorflow.org/model_optimization/guide/combine/collaborative_optimization>
- Pièges du prétraitement et fuites de données : <https://scikit-learn.org/stable/common_pitfalls.html>
