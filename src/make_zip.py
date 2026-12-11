"""
Crée le ZIP de dépôt du projet TinyML n°39.

Contenu : le dossier du projet, placé dans un dossier racine <NOM>/ à l'intérieur du ZIP, où <NOM> est donné par
--name (format demandé : PROJET_NOM_PRENOM_APOGEE ; l'Apogée n'est jamais écrit dans le dépôt).
Exclus : environnements, caches, fichiers de compilation, tout fichier de jeton, les fichiers de départ fournis
par l'enseignant (README.md, generate_data.py) et le journal de travail personnel (TRAVAIL_REALISE.md).

Par défaut, la création est refusée tant que rapport.md contient des marqueurs [À COMPLÉTER] ou
[CAPTURE À PRENDRE], ou des liens cassés.

Usage (depuis le dossier du projet) :
  python src/make_zip.py --list                               # affiche les fichiers retenus, sans rien créer
  python src/make_zip.py --name PROJET_NOM_PRENOM_APOGEE      # crée ../PROJET_NOM_PRENOM_APOGEE.zip
  python src/make_zip.py --name TEST --out /tmp/x.zip --allow-markers   # ZIP de test, marqueurs tolérés
"""

import argparse
import fnmatch
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXCLUDED_DIRS = {".venv", ".pio", "__pycache__", ".ipynb_checkpoints", ".vscode", ".git", ".idea"}
EXCLUDED_DIR_PATTERNS = [".cache*"]
EXCLUDED_FILE_PATTERNS = [
    ".cache*", "*.pyc", "*token*", "*.tok", ".env", "*.env", ".wokwi*", "*.zip", ".DS_Store",
]
# Fichiers exclus à la racine du projet uniquement.
EXCLUDED_ROOT_FILES = {"README.md", "generate_data.py", "TRAVAIL_REALISE.md"}


def excluded(rel: Path) -> bool:
    if len(rel.parts) == 1 and rel.name in EXCLUDED_ROOT_FILES:
        return True
    for part in rel.parts[:-1]:
        if part in EXCLUDED_DIRS or any(fnmatch.fnmatch(part, p) for p in EXCLUDED_DIR_PATTERNS):
            return True
    name = rel.name
    return any(fnmatch.fnmatch(name.lower(), p.lower()) for p in EXCLUDED_FILE_PATTERNS)


def collect() -> list[Path]:
    files = []
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if path.is_file() and not path.is_symlink() and not excluded(rel):
            files.append(rel)
    return files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", help="nom du ZIP et de son dossier racine, ex. PROJET_NOM_PRENOM_APOGEE")
    ap.add_argument("--out", type=Path, help="chemin du ZIP (défaut : ../<name>.zip)")
    ap.add_argument("--list", action="store_true", help="lister les fichiers sans créer le ZIP")
    ap.add_argument("--allow-markers", action="store_true", help="ZIP de test : tolérer les marqueurs restants")
    args = ap.parse_args()

    files = collect()
    if args.list:
        for f in files:
            print(f)
        size = sum((ROOT / f).stat().st_size for f in files)
        print(f"{len(files)} fichiers, {size / 1e6:.1f} Mo avant compression")
        return 0

    if not args.name:
        ap.error("--name est obligatoire pour créer le ZIP (ex. PROJET_NOM_PRENOM_APOGEE)")
    out = args.out or ROOT.parent / f"{args.name}.zip"

    report = (ROOT / "rapport.md").read_text(encoding="utf-8")
    remaining = [m for m in ("[À COMPLÉTER]", "[CAPTURE À PRENDRE]") if m in report]
    if remaining and not args.allow_markers:
        print(f"Refus : marqueurs restants dans rapport.md : {', '.join(remaining)}")
        return 1
    check = subprocess.run([sys.executable, str(ROOT / "src" / "check_report_links.py"), str(ROOT / "rapport.md")])
    if check.returncode != 0:
        print("Refus : liens cassés dans rapport.md")
        return 1
    if out.exists():
        print(f"Refus d'écraser : {out}")
        return 1

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in files:
            z.write(ROOT / f, Path(args.name) / f)
    print(f"Créé : {out} ({len(files)} fichiers, {out.stat().st_size / 1e6:.1f} Mo)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
