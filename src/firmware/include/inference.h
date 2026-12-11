// Inférence TFLM : interpréteur et tenseurs alloués une seule fois au démarrage.
#pragma once
#include <stddef.h>
#include <stdint.h>

#include "model_constants.h"

struct TflmInfo {
  bool ok;
  const char* error;      // message si ok == false
  uint32_t init_us;       // durée de l'initialisation (GetModel + résolveur + AllocateTensors)
  size_t arena_size;      // octets demandés
  size_t arena_used;      // octets réellement utilisés (arena_used_bytes)
  size_t model_bytes;
};

// Initialise TFLM et vérifie types, dimensions et paramètres de quantification des tenseurs.
TflmInfo tflm_init();

// Copie l'entrée int8, exécute le modèle, renvoie la sortie int8. Renvoie false en cas d'échec.
bool tflm_invoke(const int8_t in[N_FEATURES], int8_t& out);
