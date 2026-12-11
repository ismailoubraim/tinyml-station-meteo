// Buffer circulaire de taille fixe : les 4 dernières heures (t-3h, t-2h, t-1h, t).
#pragma once
#include <stdint.h>

#include "model_constants.h"

struct HourRecord {
  double p_pa, t_c, rh_pct, lux;  // moyennes horaires
  bool valid;                      // false si une grandeur n'a eu aucune lecture valide
  uint32_t hour_index;             // numéro d'heure depuis le démarrage
};

struct HourBuffer {
  HourRecord rec[BUFFER_HOURS];
  uint8_t head;      // position de la prochaine écriture
  uint8_t count;     // nombre d'heures enregistrées (<= BUFFER_HOURS)

  void reset() { head = 0; count = 0; }
  void push(const HourRecord& r) {
    rec[head] = r;
    head = (head + 1) % BUFFER_HOURS;
    if (count < BUFFER_HOURS) count++;
  }
  // ago = 0 : heure t ; ago = 3 : heure t-3h
  const HourRecord& get(uint8_t ago) const {
    return rec[(head + BUFFER_HOURS - 1 - ago) % BUFFER_HOURS];
  }
  bool full() const { return count == BUFFER_HOURS; }
  bool all_valid() const {
    for (uint8_t i = 0; i < count; i++)
      if (!rec[i].valid) return false;
    return full();
  }
};
