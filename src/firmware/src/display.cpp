// Restitution sur écran OLED et LED. Une ancienne prédiction n'est jamais réaffichée :
// l'écran est entièrement redessiné à chaque heure à partir de l'état de CETTE heure.
#include "display.h"

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Arduino.h>
#include <Wire.h>

#include "config.h"

static Adafruit_SSD1306 oled(128, 64, &Wire, -1);
static bool oled_ok = false;

const char* state_name(PredState s) {
  switch (s) {
    case ST_WARMUP: return "DEMARRAGE";
    case ST_INVALID: return "INVALIDE";
    case ST_OK: return "OK";
    case ST_OUT_OF_DOMAIN: return "HORS_DOMAINE";
  }
  return "?";
}

const char* trend_name(double dp) {
  if (dp <= -TREND_THRESHOLD_PA) return "BAISSE";
  if (dp >= TREND_THRESHOLD_PA) return "HAUSSE";
  return "STABLE";
}

bool display_begin() {
  pinMode(PIN_LED_ALERT, OUTPUT);
  digitalWrite(PIN_LED_ALERT, LOW);
  oled_ok = oled.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR);
  if (oled_ok) {
    oled.clearDisplay();
    oled.setTextColor(SSD1306_WHITE);
    oled.display();
  }
  return oled_ok;
}

void display_message(const char* l1, const char* l2) {
  if (!oled_ok) return;
  oled.clearDisplay();
  oled.setTextSize(1);
  oled.setCursor(0, 0);
  oled.println(l1);
  oled.println(l2);
  oled.display();
}

void display_update(uint32_t hour, PredState s, bool has_p_now, double p_now, double p_pred, double dp) {
  const bool has_pred = (s == ST_OK || s == ST_OUT_OF_DOMAIN);
  digitalWrite(PIN_LED_ALERT, (has_pred && dp <= -TREND_THRESHOLD_PA) ? HIGH : LOW);
  if (!oled_ok) return;
  char line[32];
  oled.clearDisplay();
  oled.setTextSize(1);
  oled.setCursor(0, 0);
  snprintf(line, sizeof(line), "Station meteo  H%lu", (unsigned long)hour);
  oled.println(line);
  if (has_p_now) snprintf(line, sizeof(line), "P    %7.1f hPa", p_now / 100.0);
  else snprintf(line, sizeof(line), "P    ---- (invalide)");
  oled.println(line);
  oled.drawFastHLine(0, 19, 128, SSD1306_WHITE);
  oled.setCursor(0, 23);
  if (has_pred) {
    snprintf(line, sizeof(line), "+3h  %7.1f hPa", p_pred / 100.0);
    oled.println(line);
    snprintf(line, sizeof(line), "dP   %+6.1f hPa", dp / 100.0);
    oled.println(line);
    oled.setTextSize(2);
    oled.setCursor(0, 44);
    oled.println(trend_name(dp));
    if (s == ST_OUT_OF_DOMAIN) {
      oled.setTextSize(1);
      oled.setCursor(98, 48);
      oled.println("HD!");
    }
  } else if (s == ST_WARMUP) {
    oled.println("Pas encore de");
    oled.println("prediction :");
    oled.println("historique < 3 h");
  } else {
    oled.println("Pas de prediction :");
    oled.println("mesure invalide");
    oled.println("dans les 4 dern. h");
  }
  oled.display();
}
