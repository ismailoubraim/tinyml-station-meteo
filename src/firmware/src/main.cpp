// Station météo locale — prévision de la pression absolue à +180 min (TinyML, projet n°39).
// Boucle : lectures capteurs -> moyenne horaire -> buffer 4 h -> caractéristiques -> INT8 -> TFLM -> affichage.
//
// Journal série (CSV, une ligne LOG par heure) analysé par src/analyse_logs.py :
//   INIT,...  MEM,...  BENCH,...  LOGHDR,...  LOG,...  ETAT,<heure>,<état>
// Mode -DMODE_TEST_VECTORS : rejoue artifacts/test_vectors.json sans capteurs (lignes TV,... et TEST_VECTORS,RESULT,...).
#include <Arduino.h>
#include <Wire.h>
#include <esp_sleep.h>
#include <math.h>

#include "acquisition.h"
#include "config.h"
#include "display.h"
#include "hour_buffer.h"
#include "inference.h"
#include "model_constants.h"
#include "preprocess.h"

#ifdef MODE_TEST_VECTORS
#include "test_vectors_data.h"
#endif

// Buffer des 4 dernières heures en mémoire RTC : conservé pendant un deep sleep (prêt pour une version basse
// consommation) ; remis à zéro à chaque démarrage à froid.
RTC_DATA_ATTR static HourBuffer hbuf;
static HourAccumulator acc;
static TflmInfo tinfo;
static uint32_t hour_index = 0;
static uint32_t hour_start_ms = 0, next_fast_ms = 0, next_dht_ms = 0;

// Chronométrage au cycle près (CPU à 240 MHz)
static inline uint32_t cycles() { return ESP.getCycleCount(); }
static inline double cyc_to_us(uint32_t c) { return (double)c / (double)ESP.getCpuFreqMHz(); }

static void sort_d(double* v, int n) {
  for (int i = 1; i < n; i++) {
    double x = v[i];
    int j = i - 1;
    while (j >= 0 && v[j] > x) { v[j + 1] = v[j]; j--; }
    v[j + 1] = x;
  }
}

// Inférences de chauffe puis BENCH_RUNS inférences chronométrées (médiane, p95) — sans affichage.
static void benchmark_inference() {
  static double t[BENCH_RUNS];
  int8_t in[N_FEATURES], out;
  for (int i = 0; i < N_FEATURES; i++) in[i] = (int8_t)INPUT_ZERO_POINT;  // entrée = moyennes TRAIN
  for (int i = 0; i < BENCH_WARMUP; i++) tflm_invoke(in, out);
  for (int i = 0; i < BENCH_RUNS; i++) {
    const uint32_t c0 = cycles();
    tflm_invoke(in, out);
    t[i] = cyc_to_us(cycles() - c0);
  }
  sort_d(t, BENCH_RUNS);
  Serial.printf("BENCH,invoke_us,warmup=%d,runs=%d,median=%.2f,p95=%.2f,min=%.2f,max=%.2f,cpu_mhz=%u\n", BENCH_WARMUP,
                BENCH_RUNS, t[BENCH_RUNS / 2], t[(int)(0.95 * BENCH_RUNS)], t[0], t[BENCH_RUNS - 1], ESP.getCpuFreqMHz());
}

static void print_memory() {
  Serial.printf("MEM,heap_total=%u,heap_free=%u,heap_min_free=%u,heap_max_alloc=%u,sketch_bytes=%u,sketch_free=%u,"
                "arena_size=%u,arena_used=%u,model_bytes=%u,hour_buffer_bytes=%u,accumulator_bytes=%u,stack_free_bytes=%u\n",
                ESP.getHeapSize(), ESP.getFreeHeap(), ESP.getMinFreeHeap(), ESP.getMaxAllocHeap(), ESP.getSketchSize(),
                ESP.getFreeSketchSpace(), (unsigned)tinfo.arena_size, (unsigned)tinfo.arena_used,
                (unsigned)tinfo.model_bytes, (unsigned)sizeof(HourBuffer), (unsigned)sizeof(HourAccumulator),
                (unsigned)uxTaskGetStackHighWaterMark(NULL));
}

#ifdef MODE_TEST_VECTORS
// ------------------------------------------------------------------ mode vérification (sans capteurs)
// Tolérances : caractéristiques 1e-3 (valeurs Python arrondies à 1e-4, écarts de calcul flottant ~1e-9) ;
// entrée int8 identique ; sortie int8 identique (±1 toléré : arrondi d'un accumulateur différent) ;
// pression prédite à 2 Pa près (1 pas de sortie = OUTPUT_SCALE * TARGET_STD ≈ 1,87 Pa).
static void run_test_vectors() {
  int n_pass = 0;
  Serial.println("TVHDR,idx,date,feat_max_abs_err,norm_max_abs_err,qin_equal,qout,qout_expected,p_pred,p_expected,p_abs_err,pre_us,inf_us,result");
  for (int v = 0; v < N_TEST_VECTORS; v++) {
    const TestVector& tv = TEST_VECTORS[v];
    HourBuffer b;
    b.reset();
    for (int k = 0; k < 4; k++)  // ordre : t-3h, t-2h, t-1h, t
      b.push({tv.pressure_pa[k], tv.temperature_c[k], tv.humidity_pct[k], tv.lux[k], true, (uint32_t)k});
    double f[N_FEATURES];
    float x[N_FEATURES];
    int8_t q[N_FEATURES], qout = 0;
    const uint32_t c0 = cycles();
    compute_features(b, f);
    normalize_features(f, x);
    quantize_input(x, q);
    const uint32_t c1 = cycles();
    const bool inv_ok = tflm_invoke(q, qout);
    const uint32_t c2 = cycles();
    double ferr = 0, nerr = 0;
    bool qin_eq = true;
    for (int i = 0; i < N_FEATURES; i++) {
      ferr = fmax(ferr, fabs(f[i] - tv.features[i]));
      nerr = fmax(nerr, fabs((double)x[i] - tv.features_normalized[i]));
      qin_eq &= (q[i] == tv.input_int8[i]);
    }
    const double p_pred = f[FEAT_IDX_P_t] + dequantize_output_dp(qout);
    const double perr = fabs(p_pred - tv.p_pred_pa);
    const bool pass = inv_ok && ferr <= 1e-3 && qin_eq && abs((int)qout - (int)tv.output_int8) <= 1 && perr <= 2.0;
    n_pass += pass;
    Serial.printf("TV,%d,%s,%.3g,%.3g,%d,%d,%d,%.2f,%.2f,%.3f,%.2f,%.2f,%s\n", v, tv.date_utc, ferr, nerr, qin_eq,
                  (int)qout, (int)tv.output_int8, p_pred, tv.p_pred_pa, perr, cyc_to_us(c1 - c0), cyc_to_us(c2 - c1),
                  pass ? "PASS" : "FAIL");
  }
  Serial.printf("TEST_VECTORS,RESULT,%s,%d/%d\n", n_pass == N_TEST_VECTORS ? "PASS" : "FAIL", n_pass, N_TEST_VECTORS);
  display_message("Vecteurs de test", n_pass == N_TEST_VECTORS ? "PASS" : "FAIL");
}
#endif

// ------------------------------------------------------------------ fin d'heure : moyenne, buffer, prédiction
static void end_of_hour() {
  const uint32_t c_start = cycles();
  HourRecord r{};
  r.hour_index = hour_index;
  r.valid = acc.n_p > 0 && acc.n_t > 0 && acc.n_rh > 0 && acc.n_lux > 0;  // heure invalide si une grandeur sans lecture valide
  r.p_pa = acc.n_p ? acc.sum_p / acc.n_p : NAN;
  r.t_c = acc.n_t ? acc.sum_t / acc.n_t : NAN;
  r.rh_pct = acc.n_rh ? acc.sum_rh / acc.n_rh : NAN;
  r.lux = acc.n_lux ? acc.sum_lux / acc.n_lux : NAN;
  hbuf.push(r);

  PredState st;
  double f[N_FEATURES];
  float x[N_FEATURES];
  int8_t q[N_FEATURES] = {0}, qout = 0;
  double dp = NAN, p_pred = NAN, pre_us = NAN, inf_us = NAN;
  uint16_t dmask = 0;
  if (!hbuf.full()) {
    st = ST_WARMUP;                    // moins de 4 heures d'historique
  } else if (!hbuf.all_valid()) {
    st = ST_INVALID;                   // une des 4 heures nécessaires est invalide : pas de prédiction
  } else {
    const uint32_t c0 = cycles();
    compute_features(hbuf, f);
    normalize_features(f, x);
    quantize_input(x, q);
    const uint32_t c1 = cycles();
    const bool ok = tflm_invoke(q, qout);
    const uint32_t c2 = cycles();
    pre_us = cyc_to_us(c1 - c0);
    inf_us = cyc_to_us(c2 - c1);
    if (!ok) {
      st = ST_INVALID;
    } else {
      dp = dequantize_output_dp(qout);
      p_pred = f[FEAT_IDX_P_t] + dp;
      st = features_in_domain(f, dmask) ? ST_OK : ST_OUT_OF_DOMAIN;
    }
  }
  const double total_us = cyc_to_us(cycles() - c_start);  // moyenne + buffer + prétraitement + inférence (sans affichage)

  // ---- journal CSV (hors chronométrage)
  const bool has_pred = (st == ST_OK || st == ST_OUT_OF_DOMAIN);
  Serial.printf("LOG,%lu,%lu,%s,%.2f,%.3f,%.3f,%.1f,%u,%u,%u,%u,%u,%u,%u,%u", (unsigned long)hour_index,
                (unsigned long)millis(), state_name(st), r.p_pa, r.t_c, r.rh_pct, r.lux, acc.n_p, acc.n_t, acc.n_rh,
                acc.n_lux, acc.bad_p, acc.bad_t, acc.bad_rh, acc.bad_lux);
  for (int i = 0; i < N_FEATURES; i++) {
    if (has_pred) Serial.printf(",%.4f", f[i]);
    else Serial.print(",");
  }
  for (int i = 0; i < N_FEATURES; i++) {
    if (has_pred) Serial.printf(",%d", (int)q[i]);
    else Serial.print(",");
  }
  if (has_pred) Serial.printf(",%d,%.2f,%.2f,%s,%u", (int)qout, dp, p_pred, trend_name(dp), dmask);
  else Serial.print(",,,,,");
  Serial.printf(",%lu,%u,%.2f,%.2f,%.2f\n", (unsigned long)acc.acq_us, acc.n_reads, pre_us, inf_us, total_us);
  Serial.printf("ETAT,%lu,%s\n", (unsigned long)hour_index, state_name(st));

  // ---- restitution (hors chronométrage)
  if (has_pred)
    Serial.printf("PREVISION,%lu,P=%.1f hPa,P+3h=%.1f hPa,dP=%+.1f hPa,%s%s\n", (unsigned long)hour_index,
                  r.p_pa / 100.0, p_pred / 100.0, dp / 100.0, trend_name(dp), st == ST_OUT_OF_DOMAIN ? ",HORS_DOMAINE" : "");
  else if (st == ST_WARMUP)
    Serial.printf("PREVISION,%lu,pas encore de prediction (historique incomplet)\n", (unsigned long)hour_index);
  else
    Serial.printf("PREVISION,%lu,pas de prediction (mesure invalide dans les 4 dernieres heures)\n", (unsigned long)hour_index);
  display_update(hour_index, st, acc.n_p > 0, r.p_pa, p_pred, dp);
}

void setup() {
  Serial.begin(115200);
  delay(50);
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  display_begin();
  display_message("Station meteo", "initialisation...");
  if (esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_UNDEFINED) hbuf.reset();  // démarrage à froid

  tinfo = tflm_init();
  Serial.printf("INIT,tflm_ok=%d,init_us=%lu,arena_size=%u,arena_used=%u,model_bytes=%u,hour_ms=%lu,error=%s\n", tinfo.ok,
                (unsigned long)tinfo.init_us, (unsigned)tinfo.arena_size, (unsigned)tinfo.arena_used,
                (unsigned)tinfo.model_bytes, (unsigned long)HOUR_MS, tinfo.error);
  if (!tinfo.ok) {
    display_message("ERREUR TFLM", tinfo.error);
    while (true) delay(1000);
  }
  benchmark_inference();
  print_memory();

#ifdef MODE_TEST_VECTORS
  run_test_vectors();
  return;
#else
  const bool bmp_ok = acq_begin();
  Serial.printf("CAPTEURS,bmp180=%d\n", bmp_ok);
  Serial.print("LOGHDR,hour,t_ms,state,p_pa,t_c,rh_pct,lux,n_p,n_t,n_rh,n_lux,bad_p,bad_t,bad_rh,bad_lux");
  for (int i = 0; i < N_FEATURES; i++) Serial.printf(",f_%s", FEATURE_NAMES[i]);
  for (int i = 0; i < N_FEATURES; i++) Serial.printf(",q_%s", FEATURE_NAMES[i]);
  Serial.println(",q_out,dp_pa,p_pred_pa,trend,domain_mask,acq_us,n_reads,pre_us,inf_us,total_us");
  acc_reset(acc);
  hour_start_ms = millis();
  next_fast_ms = hour_start_ms + FAST_PERIOD_MS / 2;  // lectures centrées dans leur intervalle
  next_dht_ms = hour_start_ms + DHT_PERIOD_MS / 2;
  Serial.println("PRET");
  display_update(0, ST_WARMUP, false, NAN, NAN, NAN);
#endif
}

void loop() {
#ifdef MODE_TEST_VECTORS
  delay(1000);
#else
  const uint32_t now = millis();
  if ((int32_t)(now - next_fast_ms) >= 0) {
    acq_read_fast(acc);
    next_fast_ms += FAST_PERIOD_MS;
  }
  if ((int32_t)(now - next_dht_ms) >= 0) {
    if (acq_read_dht(acc)) next_dht_ms += DHT_PERIOD_MS;  // sinon : nouvel essai au tour suivant (>= 2 s)
  }
  if ((int32_t)(now - (hour_start_ms + HOUR_MS)) >= 0) {
    end_of_hour();
    hour_index++;
    hour_start_ms += HOUR_MS;
    acc_reset(acc);
  }
  delay(1);
#endif
}
