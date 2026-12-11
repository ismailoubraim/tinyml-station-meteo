// Généré par src/gen_firmware_headers.py — NE PAS MODIFIER À LA MAIN.

// Source : artifacts/preprocessing.json + plages TRAIN (results/train_feature_ranges.json)
#pragma once
#include <stdint.h>

#define N_FEATURES 9
#define HORIZON_MIN 180
#define STEP_MIN 60
#define BUFFER_HOURS 4

// Indice de chaque caractéristique dans le vecteur d'entrée (ordre exact de preprocessing.json)
#define FEAT_IDX_P_t 0
#define FEAT_IDX_dP_1h 1
#define FEAT_IDX_dP_3h 2
#define FEAT_IDX_T_t 3
#define FEAT_IDX_dT_3h 4
#define FEAT_IDX_RH_t 5
#define FEAT_IDX_dRH_3h 6
#define FEAT_IDX_lux_t 7
#define FEAT_IDX_lux_mean_3h 8

static const char* const FEATURE_NAMES[N_FEATURES] = {"P_t", "dP_1h", "dP_3h", "T_t", "dT_3h", "RH_t", "dRH_3h", "lux_t", "lux_mean_3h"};
// Normalisation : x_norm = (x - mean) / std (statistiques TRAIN)
static const double FEATURE_MEAN[N_FEATURES] = {101193.6430284344, -0.023638232271325797, -0.08084960602946215, 23.649257736667806, 0.000468196871074565, 57.48416695215257, -0.001701495946100247, 28427.16364051616, 28427.163640516155};
static const double FEATURE_STD[N_FEATURES] = {437.1565172942845, 50.887486368602325, 120.85865796850105, 6.411009996926257, 3.3907483852912197, 23.636517063163758, 13.873314909593866, 36474.326818691625, 35145.798422164335};
// Domaine connu : plages TRAIN de chaque caractéristique
static const double FEATURE_TRAIN_MIN[N_FEATURES] = {99683.0, -205.0, -493.0, 8.4, -10.700000000000003, 2.3, -51.7, 0.0, 0.0};
static const double FEATURE_TRAIN_MAX[N_FEATURES] = {102687.0, 196.0, 415.0, 51.3, 13.299999999999997, 100.0, 40.699999999999996, 100000.0, 100000.0};

// Quantification INT8 : q = clip(round(x_norm / scale) + zero_point, -128, 127)
static const double INPUT_SCALE = 0.027728362008929253;
static const int32_t INPUT_ZERO_POINT = -7;
static const double OUTPUT_SCALE = 0.015570378862321377;
static const int32_t OUTPUT_ZERO_POINT = 12;

// Cible : dP = y_norm * TARGET_STD + TARGET_MEAN ; P_pred(t+3h) = P_t + dP
static const double TARGET_MEAN = -0.002718225419571417;
static const double TARGET_STD = 120.23567806502645;

// Conversion lumière (hypothèses du notebook)
static const double K_LUX = 120.0;
static const double LUX_MAX = 100000.0;
