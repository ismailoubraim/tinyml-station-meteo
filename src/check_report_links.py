"""
Vérifie les liens relatifs de rapport.md (projet TinyML n°39).

- Chaque lien relatif Markdown, `[texte](chemin)` ou `![image](chemin)`, doit pointer vers un fichier ou un
  dossier existant. Le chemin est résolu depuis le dossier du rapport ; l'ancre `#...` est ignorée.
- Un lien manquant situé sur une ligne marquée [CAPTURE À PRENDRE] est signalé comme capture attendue,
  pas comme erreur.
- Les marqueurs [À COMPLÉTER] et [CAPTURE À PRENDRE] restants sont listés.

Usage (depuis le dossier du projet) :  python src/check_report_links.py [chemin/vers/rapport.md]
(sans argument : rapport.md s'il existe, sinon README.md)
Code de sortie : 0 si aucun lien cassé, 1 sinon.
"""

import re
import sys
from pathlib import Path
from urllib.parse import unquote

LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
MARKERS = ("[À COMPLÉTER]", "[CAPTURE À PRENDRE]")


def main() -> int:
    default = "rapport.md" if Path("rapport.md").is_file() else "README.md"  # README.md sur le dépôt GitHub
    report = Path(sys.argv[1] if len(sys.argv) > 1 else default).resolve()
    if not report.is_file():
        print(f"Rapport introuvable : {report}")
        return 1
    base = report.parent
    lines = report.read_text(encoding="utf-8").splitlines()

    n_links, broken, pending = 0, [], []
    markers = {m: [] for m in MARKERS}
    in_code = False
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        for m in MARKERS:
            if m in line:
                markers[m].append(i)
        for target in LINK_RE.findall(line):
            if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                continue  # URL externe ou ancre interne
            n_links += 1
            path = unquote(target.split("#", 1)[0])
            if (base / path).exists():
                continue
            # Capture marquée : le marqueur est sur la ligne du lien ou la suivante.
            nearby = line + (lines[i] if i < len(lines) else "")
            (pending if "[CAPTURE À PRENDRE]" in nearby else broken).append((i, path))

    print(f"Rapport : {report.name} — {n_links} liens relatifs vérifiés")
    print(f"Liens cassés : {len(broken)}")
    for i, p in broken:
        print(f"  ligne {i} : {p}")
    print(f"Captures attendues (fichier encore absent) : {len(pending)}")
    for i, p in pending:
        print(f"  ligne {i} : {p}")
    for m, where in markers.items():
        print(f"Marqueurs {m} : {len(where)}" + (f" (lignes {', '.join(map(str, where))})" if where else ""))
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
