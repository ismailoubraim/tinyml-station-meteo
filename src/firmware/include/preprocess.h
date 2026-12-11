// Prétraitement : caractéristiques, normalisation, quantification INT8 — identique à Python.
#pragma once
#include <stdint.h>

#include "hour_buffer.h"
#include "model_constants.h"

// Calcule les 9 caractéristiques (ordre de preprocessing.json) à partir des 4 heures du buffer.
void compute_features(const HourBuffer& buf, double feats[N_FEATURES]);

// x_norm = (x - mean) / std, calcul en double puis conversion en float32 (comme numpy .astype(float32)).
void normalize_features(const double feats[N_FEATURES], float x_norm[N_FEATURES]);

// q = clip(round(x_norm / scale) + zero_point, -128, 127) ; arrondi « au pair le plus proche » comme np.round.
int8_t quantize_value(float x_norm, double scale, int32_t zero_point);
void quantize_input(const float x_norm[N_FEATURES], int8_t q[N_FEATURES]);

// Sortie int8 -> ΔP (Pa)
double dequantize_output_dp(int8_t q);

// true si toutes les caractéristiques sont dans les plages TRAIN ; sinon out_mask indique lesquelles.
bool features_in_domain(const double feats[N_FEATURES], uint16_t& out_mask);
