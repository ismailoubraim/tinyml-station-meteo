// Restitution : écran OLED SSD1306 128x64 + LED d'alerte « baisse ».
#pragma once
#include <stdint.h>

enum PredState : uint8_t { ST_WARMUP, ST_INVALID, ST_OK, ST_OUT_OF_DOMAIN };

const char* state_name(PredState s);   // nom utilisé dans le journal série (DEMARRAGE, INVALIDE, OK, HORS_DOMAINE)
const char* trend_name(double dp_pa);  // HAUSSE / STABLE / BAISSE (seuil 1 hPa en 3 h)

bool display_begin();
void display_message(const char* l1, const char* l2);
// Affiche l'état de l'heure. p_now / p_pred / dp ne sont utilisés que si une prédiction existe pour CETTE heure.
void display_update(uint32_t hour, PredState s, bool has_p_now, double p_now_pa, double p_pred_pa, double dp_pa);
