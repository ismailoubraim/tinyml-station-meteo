// Prétraitement : reproduit exactement src/station_meteo.ipynb (section 5) et la quantification (section 8).
#include "preprocess.h"

#include <math.h>

void compute_features(const HourBuffer& buf, double f[N_FEATURES]) {
  const HourRecord& h0 = buf.get(0);  // t
  const HourRecord& h1 = buf.get(1);  // t-1h
  const HourRecord& h2 = buf.get(2);  // t-2h
  const HourRecord& h3 = buf.get(3);  // t-3h
  f[FEAT_IDX_P_t] = h0.p_pa;
  f[FEAT_IDX_dP_1h] = h0.p_pa - h1.p_pa;
  f[FEAT_IDX_dP_3h] = h0.p_pa - h3.p_pa;
  f[FEAT_IDX_T_t] = h0.t_c;
  f[FEAT_IDX_dT_3h] = h0.t_c - h3.t_c;
  f[FEAT_IDX_RH_t] = h0.rh_pct;
  f[FEAT_IDX_dRH_3h] = h0.rh_pct - h3.rh_pct;
  f[FEAT_IDX_lux_t] = h0.lux;
  f[FEAT_IDX_lux_mean_3h] = (h2.lux + h1.lux + h0.lux) / 3.0;  // heures t-2h, t-1h, t
}

void normalize_features(const double f[N_FEATURES], float x[N_FEATURES]) {
  for (int i = 0; i < N_FEATURES; i++) x[i] = (float)((f[i] - FEATURE_MEAN[i]) / FEATURE_STD[i]);
}

int8_t quantize_value(float x, double scale, int32_t zero_point) {
  // nearbyint : arrondi au plus proche, cas .5 vers le pair (mode par défaut), comme np.round
  double q = nearbyint((double)x / scale) + (double)zero_point;
  if (q < -128.0) q = -128.0;  // écrêtage explicite : évite le débordement (enroulement modulo 256)
  if (q > 127.0) q = 127.0;
  return (int8_t)q;
}

void quantize_input(const float x[N_FEATURES], int8_t q[N_FEATURES]) {
  for (int i = 0; i < N_FEATURES; i++) q[i] = quantize_value(x[i], INPUT_SCALE, INPUT_ZERO_POINT);
}

double dequantize_output_dp(int8_t q) {
  const double y_norm = ((double)q - (double)OUTPUT_ZERO_POINT) * OUTPUT_SCALE;
  return y_norm * TARGET_STD + TARGET_MEAN;
}

bool features_in_domain(const double f[N_FEATURES], uint16_t& mask) {
  mask = 0;
  for (int i = 0; i < N_FEATURES; i++)
    if (f[i] < FEATURE_TRAIN_MIN[i] || f[i] > FEATURE_TRAIN_MAX[i]) mask |= (1u << i);
  return mask == 0;
}
