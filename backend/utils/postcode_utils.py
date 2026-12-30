"""
Les codes postaux des villes proposées par la recherche de ville de la supervision (Accueil, Villes, Spots, Services, Pépites).

Ils viennent de la liste officielle des communes, rangée dans le dépôt et retrouvée par le code INSEE de la ville. Avant,
ils venaient des adresses des services : Pont-Aven, sans service à relire, n'avait pas de code, et Vannes montrait des
codes CEDEX. La liste se met à jour avec scripts/update_postcodes.py.
"""
import csv
from functools import lru_cache
from pathlib import Path

POSTCODES_FILE = Path(__file__).resolve().parents[1] / "assets" / "communes" / "codes_postaux.csv"


# La liste ne change pas pendant que l'application tourne : lue une fois (35 000 lignes), puis gardée en mémoire.
@lru_cache(maxsize=1)
def official_postcodes() -> dict:
    """{code INSEE : [codes postaux]} de toutes les communes de France : « 35238 » donne 35000, 35200 et 35700."""
    with POSTCODES_FILE.open(encoding="utf-8", newline="") as file:
        return {row["insee"]: row["codes_postaux"].split() for row in csv.DictReader(file, delimiter=";")}


def city_choice(city: dict, departments: dict, address_codes: list = ()) -> dict:
    """
    Une ville telle que la recherche de ville la propose (supervision_ville.js).
    departments : ce que rend geo_utils.namesake_departments, le département des seules villes au nom partagé.
    address_codes : les codes lus dans les adresses, pour une ville absente de la liste officielle (hors de France).
    pays : montré à la place du code quand la ville n'en a aucun (« Genève Suisse »).
    """
    codes = official_postcodes().get(city.get("insee")) or sorted(address_codes)
    return {"id": city["id"], "name": city["name"], "departement": departments.get(city["id"], ""),
            "codes": codes, "pays": city.get("country") or ""}
