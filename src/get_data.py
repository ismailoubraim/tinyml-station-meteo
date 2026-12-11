"""
Téléchargement des données météo horaires (Open-Meteo, Historical Weather API / ERA5)
Projet TinyML n°39 — Station météo locale (régression de la pression à +180 min)

Sorties :
  data/raw/agadir_2022_2025.csv   : données brutes, unités d'origine (°C, %, hPa, W/m²)
  data/raw/manifest_raw.json      : source, paramètres, altitude, contrôles qualité

Usage (depuis le dossier du projet, dans l'environnement virtuel ; les chemins data/raw/ sont relatifs au
dossier courant) :
  pip install -r src/requirements.txt
  python src/get_data.py
Le script refuse d'écraser data/raw/agadir_2022_2025.csv ou data/raw/manifest_raw.json s'ils existent.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import openmeteo_requests
import pandas as pd
import requests_cache
from retry_requests import retry

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
OUT_DIR = Path("data/raw")
CSV_PATH = OUT_DIR / "agadir_2022_2025.csv"
MANIFEST_PATH = OUT_DIR / "manifest_raw.json"

URL = "https://archive-api.open-meteo.com/v1/archive"
VARIABLES = [
    "temperature_2m",        # °C   -> DHT22
    "relative_humidity_2m",  # %    -> DHT22
    "surface_pressure",      # hPa  -> BMP180 (pression absolue, pas niveau mer)
    "shortwave_radiation",   # W/m² -> LDR (GHI, moyenne sur l'heure écoulée)
]
PARAMS = {
    "latitude": 30.4202,
    "longitude": -9.5982,
    "start_date": "2022-01-01",
    "end_date": "2025-12-31",
    "hourly": VARIABLES,
    "models": "era5",        # série homogène (réanalyse ERA5) — vérifier le nom dans la doc
    "timezone": "GMT",       # pas de changement d'heure
}

# Plages plausibles pour Agadir (contrôle, pas filtrage)
PLAUSIBLE = {
    "temperature_2m": (-5.0, 50.0),
    "relative_humidity_2m": (0.0, 100.0),
    "surface_pressure": (980.0, 1040.0),
    "shortwave_radiation": (0.0, 1200.0),
}


def download() -> tuple[pd.DataFrame, dict]:
    """Interroge l'API et renvoie le DataFrame horaire + les métadonnées de réponse."""
    cache_session = requests_cache.CachedSession(".cache", expire_after=-1)
    retry_session = retry(cache_session, retries=5, backoff_factor=0.2)
    client = openmeteo_requests.Client(session=retry_session)

    response = client.weather_api(URL, params=PARAMS)[0]

    meta = {
        "latitude_grid": float(response.Latitude()),
        "longitude_grid": float(response.Longitude()),
        "elevation_m": float(response.Elevation()),
        "utc_offset_s": int(response.UtcOffsetSeconds()),
    }

    hourly = response.Hourly()
    data = {
        "date": pd.date_range(
            start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
            end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
            freq=pd.Timedelta(seconds=hourly.Interval()),
            inclusive="left",
        )
    }
    # L'ordre des variables doit être celui de la requête
    for i, name in enumerate(VARIABLES):
        data[name] = hourly.Variables(i).ValuesAsNumpy()

    return pd.DataFrame(data), meta


def quality_checks(df: pd.DataFrame) -> dict:
    """Contrôles de base : effectif, continuité horaire, NaN, doublons, plages."""
    start = pd.Timestamp(PARAMS["start_date"], tz="UTC")
    end = pd.Timestamp(PARAMS["end_date"], tz="UTC") + pd.Timedelta(hours=23)
    expected_index = pd.date_range(start, end, freq="h")

    checks = {
        "n_rows": int(len(df)),
        "n_rows_expected": int(len(expected_index)),
        "n_duplicated_dates": int(df["date"].duplicated().sum()),
        "n_missing_hours": int(len(expected_index.difference(df["date"]))),
        "nan_per_column": {c: int(df[c].isna().sum()) for c in VARIABLES},
        "out_of_range_per_column": {},
        "stats": {},
    }
    for c, (lo, hi) in PLAUSIBLE.items():
        s = df[c]
        checks["out_of_range_per_column"][c] = int(((s < lo) | (s > hi)).sum())
        checks["stats"][c] = {
            "min": float(s.min()),
            "max": float(s.max()),
            "mean": float(s.mean()),
        }
    # Rayonnement nocturne : doit être ~0 une bonne partie du temps
    checks["share_radiation_zero"] = float((df["shortwave_radiation"] <= 0.5).mean())
    return checks


def main() -> int:
    if CSV_PATH.exists() or MANIFEST_PATH.exists():
        print(f"Refus d'écraser : {CSV_PATH} ou {MANIFEST_PATH} existe déjà.")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    df, meta = download()
    checks = quality_checks(df)

    # CSV brut : aucune conversion d'unité ici
    df.to_csv(CSV_PATH, index=False, date_format="%Y-%m-%dT%H:%M:%SZ")

    manifest = {
        "source": "Open-Meteo Historical Weather API",
        "url": URL,
        "params": PARAMS,
        "response": meta,
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "licence": "Données Open-Meteo — CC BY 4.0 (à vérifier sur la page Licence) ; "
                   "attribution ERA5 / Copernicus à citer",
        "units": {
            "date": "UTC, début de l'heure",
            "temperature_2m": "°C",
            "relative_humidity_2m": "%",
            "surface_pressure": "hPa (à convertir en Pa : x100)",
            "shortwave_radiation": "W/m², moyenne sur l'heure précédente "
                                   "(à convertir en lux : hypothèse documentée)",
        },
        "notes": [
            "Réanalyse ERA5 (grille ~25 km) : pas une mesure de station, pas de bruit capteur.",
            "Altitude = altitude de la maille du modèle, pas celle de la station.",
            "Aucune conversion ni nettoyage dans ce fichier : données brutes.",
        ],
        "quality_checks": checks,
    }
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    # Résumé console
    print(f"Grille : {meta['latitude_grid']:.4f}°N {abs(meta['longitude_grid']):.4f}°W, "
          f"altitude {meta['elevation_m']:.0f} m")
    print(f"Lignes : {checks['n_rows']} (attendu {checks['n_rows_expected']}), "
          f"heures manquantes : {checks['n_missing_hours']}, "
          f"doublons : {checks['n_duplicated_dates']}")
    print("NaN :", checks["nan_per_column"])
    print("Hors plage :", checks["out_of_range_per_column"])
    for c, s in checks["stats"].items():
        print(f"  {c:22s} min={s['min']:9.2f}  max={s['max']:9.2f}  moy={s['mean']:9.2f}")
    print(f"Part des heures à rayonnement ~0 : {checks['share_radiation_zero']:.1%}")
    print(f"\nÉcrit : {CSV_PATH}\nÉcrit : {MANIFEST_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())