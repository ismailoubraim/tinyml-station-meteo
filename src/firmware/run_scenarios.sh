#!/usr/bin/env bash
# Lance la vérification des vecteurs de test puis les scénarios Wokwi, enregistre les journaux série dans
# results/wokwi_logs/ et copie les captures d'écran dans figures/.
#
# Prérequis : wokwi-cli installé ; firmware compilé (pio run -e esp32dev && pio run -e esp32dev_test) ;
# jeton CI Wokwi dans la variable WOKWI_CLI_TOKEN, ou dans le fichier ~/.wokwi_ci_token (lu au lancement,
# jamais affiché ni copié).
#
# Usage (depuis src/firmware/) :  ./run_scenarios.sh            # tout
#                                 ./run_scenarios.sh 20_demarrage  # un scénario
set -u
cd "$(dirname "$0")"
LOGS=../../results/wokwi_logs
FIGS=../../figures
mkdir -p "$LOGS" "$FIGS" scenarios/screenshots
WOKWI=${WOKWI_CLI:-wokwi-cli}
command -v "$WOKWI" >/dev/null 2>&1 || WOKWI="$HOME/bin/wokwi-cli"   # emplacement du script d'installation officiel
if [ -z "${WOKWI_CLI_TOKEN:-}" ]; then
  [ -r "$HOME/.wokwi_ci_token" ] || { echo "Jeton absent : définir WOKWI_CLI_TOKEN ou créer ~/.wokwi_ci_token"; exit 1; }
  WOKWI_CLI_TOKEN="$(cat "$HOME/.wokwi_ci_token")"
  export WOKWI_CLI_TOKEN
fi

summary="$LOGS/run_summary.csv"
[ -f "$summary" ] || echo "scenario,exit_code,wall_s,date_utc" > "$summary"

run() {  # $1 = dossier du projet Wokwi, $2 = scénario (relatif au dossier), $3 = nom, $4 = timeout (ms simulées)
  local t0=$(date +%s)
  "$WOKWI" "$1" --scenario "$2" --timeout "$4" --serial-log-file "$LOGS/$3.log" > "$LOGS/$3.cli.txt" 2>&1
  local rc=$?
  echo "$3,$rc,$(( $(date +%s) - t0 )),$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$summary"
  echo "$3 : code $rc ($(( $(date +%s) - t0 )) s) — $(grep -E 'Scenario completed|Timeout|Error|failed' "$LOGS/$3.cli.txt" | tail -1)"
}

only=${1:-}
if [ -z "$only" ] || [ "$only" = "test_vectors" ]; then
  run wokwi_test test_vectors.yaml test_vectors 30000
  [ -f wokwi_test/oled_vecteurs_test.png ] && cp wokwi_test/oled_vecteurs_test.png "$FIGS/wokwi_oled_vecteurs_test.png"
fi
for y in scenarios/*.yaml; do
  name=$(basename "$y" .yaml)
  [ "$name" = "00_sonde_capteurs" ] && continue
  [ -n "$only" ] && [ "$only" != "$name" ] && continue
  hours=$(python3 -c "import json;print(json.load(open('scenarios/$name.meta.json'))['n_hours'])")
  run . "$y" "$name" $(( (hours + 3) * 6000 + 10000 ))
done
for f in scenarios/screenshots/*.png; do
  [ -e "$f" ] && cp "$f" "$FIGS/wokwi_$(basename "$f")"
done
echo "Journaux : results/wokwi_logs/ ; captures : figures/wokwi_*.png"
