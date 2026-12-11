// Configuration du firmware (constantes écrites à la main : broches, cadence, plages capteurs).
// Les constantes du modèle (normalisation, quantification) sont dans model_constants.h (généré).
#pragma once

// ---------------------------------------------------------------- broches (ESP32 DevKit)
#define PIN_I2C_SDA   21   // BMP180 + écran SSD1306 (bus I2C partagé)
#define PIN_I2C_SCL   22
#define PIN_DHT       15   // DHT22 (donnée)
#define PIN_LDR       34   // photorésistance, sortie analogique AO (ADC1, entrée seule)
#define PIN_LED_ALERT 2    // LED rouge : baisse prévue >= 1 hPa en 3 h
#define OLED_ADDR     0x3C // SSD1306 128x64 (BMP180 : 0x77, pas de conflit)

// ---------------------------------------------------------------- base de temps
// Une « heure » du modèle dure HOUR_MS millisecondes.
//  - matériel réel : 3 600 000 ms (env esp32dev_real) ;
//  - simulation Wokwi : 6 000 ms, soit une compression du temps x600 (env esp32dev, par défaut).
// La compression ne change pas le traitement : seules les durées entre lectures sont réduites.
#ifndef HOUR_MS
#define HOUR_MS 6000UL
#endif
#define FAST_READS_PER_HOUR 12                              // BMP180 + LDR : 12 lectures par heure
#define DHT_READS_PER_HOUR  3                               // DHT22 : 3 lectures par heure
#define FAST_PERIOD_MS (HOUR_MS / FAST_READS_PER_HOUR)
#define DHT_PERIOD_MS  (HOUR_MS / DHT_READS_PER_HOUR)
#define DHT_MIN_INTERVAL_MS 2000UL                          // le DHT22 ne peut pas être lu plus d'une fois toutes les 2 s
static_assert(DHT_PERIOD_MS >= DHT_MIN_INTERVAL_MS, "DHT22 lu trop souvent : augmenter HOUR_MS");

// ---------------------------------------------------------------- plages de validité des lectures
// Une lecture hors de ces plages est INVALIDE (exclue de la moyenne horaire).
// Plages = limites du capteur, resserrées à ce qui est physiquement plausible pour le site (Agadir, 35 m).
#define P_VALID_MIN_PA   90000.0   // BMP180 : 30 000–110 000 Pa ; site : ~99 700–102 800 Pa sur 2022-2025
#define P_VALID_MAX_PA  106000.0
#define T_VALID_MIN_C     -10.0    // DHT22 : -40–80 °C ; site : 8–51 °C sur 2022-2025
#define T_VALID_MAX_C      60.0
#define RH_VALID_MIN_PCT    0.0    // DHT22 : 0–100 %
#define RH_VALID_MAX_PCT  100.0

// ---------------------------------------------------------------- photorésistance (module Wokwi)
// Module : LDR en série avec 10 kΩ, sortie AO entre les deux (documentation Wokwi).
// lux = (RL10 * 1e3 * 10^GAMMA / R)^(1/GAMMA), avec R = 10k * V / (VCC - V).
#define LDR_GAMMA      0.7     // attribut "gamma" du module (valeur par défaut Wokwi)
#define LDR_RL10_KOHM  50.0    // attribut "rl10" (kΩ à 10 lux, valeur par défaut Wokwi)
#define LDR_R_FIXED    10000.0
#define ADC_VCC        3.3     // module alimenté en 3,3 V
#define ADC_MAX        4095.0  // ADC 12 bits de l'ESP32

// ---------------------------------------------------------------- restitution
#define TREND_THRESHOLD_PA 100.0   // |ΔP| >= 1 hPa en 3 h : hausse / baisse (même seuil que le notebook)

// ---------------------------------------------------------------- TFLM
#define TENSOR_ARENA_SIZE 4096     // octets demandés ; l'usage réel est mesuré (arena_used_bytes)
#define BENCH_WARMUP 10            // inférences de chauffe au démarrage (non comptées)
#define BENCH_RUNS   200           // inférences chronométrées au démarrage
