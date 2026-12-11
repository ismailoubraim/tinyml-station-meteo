// Acquisition des capteurs : BMP180 (I2C), DHT22 (1 fil), photorésistance (ADC).
// Règle commune : une lecture en échec (NaN, délai dépassé, capteur absent) ou hors plage plausible
// est INVALIDE et n'entre pas dans la moyenne horaire. Les deux cas sont traités de la même façon.
#include "acquisition.h"

#include <Adafruit_BMP085.h>
#include <Arduino.h>
#include <DHTesp.h>
#include <math.h>

#include "config.h"
#include "model_constants.h"

static Adafruit_BMP085 bmp;
static DHTesp dht;
static bool bmp_ok = false;
static uint32_t last_dht_ms = 0;
static bool dht_read_once = false;

void acc_reset(HourAccumulator& a) {
  a = HourAccumulator{};
}

bool acq_begin() {
  bmp_ok = bmp.begin(BMP085_STANDARD);
  dht.setup(PIN_DHT, DHTesp::DHT22);
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_LDR, ADC_11db);  // plage 0–3,3 V
  return bmp_ok;
}

double ldr_adc_to_lux(int raw) {
  // Tension aux bornes de la LDR (pont : VCC - 10 kΩ - AO - LDR - GND)
  const double v = (double)raw / ADC_MAX * ADC_VCC;
  if (v >= ADC_VCC - 1e-6) return 0.0;  // LDR infinie : obscurité totale
  if (v <= 1e-6) return LUX_MAX;        // LDR nulle : saturation
  const double r = LDR_R_FIXED * v / (ADC_VCC - v);
  double lux = pow(LDR_RL10_KOHM * 1e3 * pow(10.0, LDR_GAMMA) / r, 1.0 / LDR_GAMMA);
  if (lux < 0.0) lux = 0.0;
  if (lux > LUX_MAX) lux = LUX_MAX;     // même écrêtage que les données d'entraînement
  return lux;
}

void acq_read_fast(HourAccumulator& a) {
  const uint32_t t0 = micros();
  // --- BMP180 : pression absolue (Pa)
  if (!bmp_ok) bmp_ok = bmp.begin(BMP085_STANDARD);  // nouvel essai si le capteur était absent
  if (bmp_ok) {
    const double p = (double)bmp.readPressure();
    if (p >= P_VALID_MIN_PA && p <= P_VALID_MAX_PA) {
      a.sum_p += p;
      a.n_p++;
    } else {
      a.bad_p++;
    }
  } else {
    a.bad_p++;
  }
  // --- LDR : éclairement (lux)
  const int raw = analogRead(PIN_LDR);
  a.sum_lux += ldr_adc_to_lux(raw);
  a.n_lux++;
  a.acq_us += micros() - t0;
  a.n_reads++;
}

bool acq_read_dht(HourAccumulator& a) {
  const uint32_t now = millis();
  // La bibliothèque renverrait silencieusement l'ancienne valeur avant 2 s : on diffère la lecture.
  if (dht_read_once && (now - last_dht_ms) < DHT_MIN_INTERVAL_MS) return false;
  last_dht_ms = now;
  dht_read_once = true;
  const uint32_t t0 = micros();
  const TempAndHumidity th = dht.getTempAndHumidity();
  const bool failed = (dht.getStatus() != DHTesp::ERROR_NONE);  // délai dépassé, checksum...
  if (!failed && !isnan(th.temperature) && th.temperature >= T_VALID_MIN_C && th.temperature <= T_VALID_MAX_C) {
    a.sum_t += th.temperature;
    a.n_t++;
  } else {
    a.bad_t++;
  }
  if (!failed && !isnan(th.humidity) && th.humidity >= RH_VALID_MIN_PCT && th.humidity <= RH_VALID_MAX_PCT) {
    a.sum_rh += th.humidity;
    a.n_rh++;
  } else {
    a.bad_rh++;
  }
  a.acq_us += micros() - t0;
  a.n_reads++;
  return true;
}
