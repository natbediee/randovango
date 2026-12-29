"""
La liste officielle des codes postaux de chaque commune de France, rangée dans le dépôt.

La table cities a le code INSEE d'une ville, pas son code postal. La recherche de ville de la supervision lit donc cette
liste (backend/utils/postcode_utils.py) : elle ne dépend ni d'Internet, ni des adresses des services, dont certaines
portent un code CEDEX ou celui d'une autre commune.

Ce que le script écrit : backend/assets/communes/codes_postaux.csv, une ligne par commune, « 35238;35000 35200 35700 ».
La source : geo.api.gouv.fr, le service de l'État, gratuit et sans compte.

Quand le lancer : une fois par an, après le 1er janvier, quand des communes ont fusionné. Depuis le dossier du projet :
    python3 scripts/update_postcodes.py
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.request import urlopen

COMMUNES_URL = "https://geo.api.gouv.fr/communes?fields=code,codesPostaux"
POSTCODES_FILE = Path(__file__).resolve().parents[1] / "backend" / "assets" / "communes" / "codes_postaux.csv"
# La France a environ 35 000 communes : une réponse bien plus courte est incomplète, et ne remplace pas la liste.
MIN_COMMUNES = 30_000


def postcode_lines(communes: list) -> list:
    """Les lignes du fichier, triées par code INSEE. Une commune sans code postal n'y figure pas."""
    return [f"{commune['code']};{' '.join(sorted(commune['codesPostaux']))}"
            for commune in sorted(communes, key=lambda commune: commune["code"]) if commune.get("codesPostaux")]


def main() -> None:
    """Demande la liste à l'État, puis remplace le fichier du dépôt."""
    with urlopen(COMMUNES_URL, timeout=60) as response:
        lines = postcode_lines(json.load(response))
    if len(lines) < MIN_COMMUNES:
        raise SystemExit(f"Réponse incomplète ({len(lines)} communes) : le fichier n'est pas remplacé.")
    POSTCODES_FILE.write_text("\n".join(["insee;codes_postaux", *lines]) + "\n", encoding="utf-8")
    print(f"{len(lines)} communes écrites dans {POSTCODES_FILE}")


if __name__ == "__main__":
    main()
