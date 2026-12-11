// Acquisition : lecture des capteurs et moyenne horaire des lectures valides.
#pragma once
#include <stdint.h>

// Accumulateur d'une heure : somme et nombre de lectures valides / invalides par grandeur.
struct HourAccumulator {
  double sum_p, sum_t, sum_rh, sum_lux;
  uint16_t n_p, n_t, n_rh, n_lux;          // lectures valides
  uint16_t bad_p, bad_t, bad_rh, bad_lux;  // lectures invalides (NaN, échec, hors plage)
  uint32_t acq_us;                          // temps total passé à lire les capteurs pendant l'heure
  uint16_t n_reads;                         // nombre d'appels de lecture
};

void acc_reset(HourAccumulator& a);

// Initialise les capteurs ; renvoie false si le BMP180 ne répond pas (nouvel essai à chaque lecture).
bool acq_begin();

// Lecture « rapide » : BMP180 (pression) + LDR (lux).
void acq_read_fast(HourAccumulator& a);

// Lecture DHT22 (température + humidité). Renvoie false si la lecture a été différée (< 2 s depuis la précédente).
bool acq_read_dht(HourAccumulator& a);

// Conversion ADC -> lux (formule du module photorésistance Wokwi), écrêtée à [0, LUX_MAX].
double ldr_adc_to_lux(int raw);
