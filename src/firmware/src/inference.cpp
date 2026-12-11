// Inférence TFLM (bibliothèque sebastianregelmann/tflite-micro 1.26.49 = sources officielles TFLM).
// Chirale_TensorFLowLite 2.0.0 a été écartée : son noyau FULLY_CONNECTED ignore la quantification par canal
// des poids (16 échelles par couche dans notre modèle), ce qui donnait des sorties fausses (vecteurs de test 0/10).
// Le modèle n'utilise que FULLY_CONNECTED (ReLU fusionnée) en INT8 : un résolveur à 1 opérateur suffit.
#include "inference.h"

#include <Arduino.h>
#include <math.h>

#include "config.h"
#include "model_int8.h"  // g_model_int8[], g_model_int8_len (copie de artifacts/model_int8.h)
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/schema/schema_generated.h"

alignas(16) static uint8_t tensor_arena[TENSOR_ARENA_SIZE];
static tflite::MicroInterpreter* interpreter = nullptr;
static TfLiteTensor* input = nullptr;
static TfLiteTensor* output = nullptr;

static bool close_rel(double a, double b) { return fabs(a - b) <= 1e-6 * fabs(b); }

TflmInfo tflm_init() {
  TflmInfo info{};
  info.arena_size = TENSOR_ARENA_SIZE;
  info.model_bytes = g_model_int8_len;
  const uint32_t t0 = micros();

  const tflite::Model* model = tflite::GetModel(g_model_int8);
  if (model->version() != TFLITE_SCHEMA_VERSION) {
    info.error = "version de schema TFLite incompatible";
    return info;
  }
  static tflite::MicroMutableOpResolver<1> resolver;
  if (resolver.AddFullyConnected() != kTfLiteOk) {
    info.error = "ajout FULLY_CONNECTED impossible";
    return info;
  }
  static tflite::MicroInterpreter static_interpreter(model, resolver, tensor_arena, TENSOR_ARENA_SIZE);
  interpreter = &static_interpreter;
  if (interpreter->AllocateTensors() != kTfLiteOk) {
    info.error = "AllocateTensors a echoue (arene trop petite ?)";
    return info;
  }
  input = interpreter->input(0);
  output = interpreter->output(0);
  info.init_us = micros() - t0;
  info.arena_used = interpreter->arena_used_bytes();

  // Vérifications : types, dimensions, paramètres de quantification identiques à preprocessing.json
  if (input->type != kTfLiteInt8 || output->type != kTfLiteInt8) {
    info.error = "types des tenseurs differents de int8";
    return info;
  }
  if (input->dims->size != 2 || input->dims->data[0] != 1 || input->dims->data[1] != N_FEATURES ||
      output->dims->size != 2 || output->dims->data[0] != 1 || output->dims->data[1] != 1) {
    info.error = "dimensions des tenseurs inattendues";
    return info;
  }
  if (!close_rel(input->params.scale, INPUT_SCALE) || input->params.zero_point != INPUT_ZERO_POINT ||
      !close_rel(output->params.scale, OUTPUT_SCALE) || output->params.zero_point != OUTPUT_ZERO_POINT) {
    info.error = "parametres de quantification differents de preprocessing.json";
    return info;
  }
  info.ok = true;
  info.error = "";
  return info;
}

bool tflm_invoke(const int8_t in[N_FEATURES], int8_t& out) {
  if (interpreter == nullptr) return false;
  for (int i = 0; i < N_FEATURES; i++) input->data.int8[i] = in[i];  // buffer d'entrée réutilisé
  if (interpreter->Invoke() != kTfLiteOk) return false;
  out = output->data.int8[0];
  return true;
}
