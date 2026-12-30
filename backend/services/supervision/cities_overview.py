"""
La liste des villes de l'onglet Villes : ce qui demande un œil dans chacune, sans ouvrir les villes une à une.

Deux comptes par ville : ce qui y est à trancher, et les mises à jour en échec. Le premier suit les règles du bilan d'une
ville (summary.get_summary) : la pastille de la liste dit le même nombre que la ville ouverte. Les spots, les services et
les pépites de chaque ville ne sont pas comptés ici : pour toute la base, ce calcul prend plus de deux secondes.

Les mises à jour jamais lancées ont déjà leur route (GET /api/supervision/passages/never-run).
"""
from collections import Counter

from services.supervision import services_review, spots_review, summary
from utils.db_utils import MySQLUtils
from utils.geo_utils import communes_only

CITIES = f"""
    SELECT id, name, commune, insee, department, country, latitude, longitude FROM cities
    WHERE {communes_only()} ORDER BY name
"""

# Les mises à jour en échec de chaque ville. Une mise à jour (une partie d'une chaîne : les restaurants, OSM...) est en
# échec quand son dernier essai a échoué. Un essai plus récent, réussi ou non, remplace le précédent : un échec refait
# depuis ne compte plus, et deux échecs de suite n'en font qu'un.
# Un échec repris (resumed_from) ne compte pas non plus : c'est sa reprise qui dit où en est la ville. La date ne suffit
# pas à le voir : une reprise peut porter la même seconde que l'échec qu'elle refait (quatre villes le 29 décembre 2026).
FAILED_UPDATES = """
    SELECT p.city_id, COUNT(*) AS n FROM passages p JOIN passage_parts pp ON pp.passage_id = p.passage_id
    WHERE pp.status = 'echec' AND p.status IN ('fini', 'echec')
      AND NOT EXISTS (SELECT 1 FROM passages r WHERE r.resumed_from = p.passage_id)
      AND NOT EXISTS (SELECT 1 FROM passages later JOIN passage_parts redone ON redone.passage_id = later.passage_id
                      WHERE later.city_id = p.city_id AND later.chain = p.chain AND redone.part = pp.part
                        AND later.status IN ('fini', 'echec') AND redone.status IN ('fini', 'echec')
                        AND later.requested_at > p.requested_at)
    GROUP BY p.city_id
"""


def count_pending(spot_places: dict, groups: dict, found: list) -> Counter:
    """
    {identifiant de ville : nombre de lieux à trancher}, spots et services réunis (testable sans base).
    spot_places : {spot à trancher : (identifiant de sa ville ou None, son nom)} (summary.spot_places).
    groups : les services à relire, {(file, numéro du service) : signaux} : un service présent dans deux files compte deux fois.
    found : les villes qui ont trouvé chaque service (summary.finding_cities) : il compte dans chacune, comme quand on l'ouvre.
    """
    counts = Counter(city_id for city_id, _ in spot_places.values() if city_id is not None)
    files = Counter(poi_id for _, poi_id in groups)
    for row in found:
        counts[row["city_id"]] += files[row["poi_id"]]
    return counts


def read_pending(cursor) -> Counter:
    """Les mêmes nombres, lus en base."""
    cursor.execute(CITIES)
    cities = cursor.fetchall()
    states = spots_review._spot_states(cursor)
    spot_ids = summary.pending_spot_ids(states, spots_review._unverified_ids(cursor, states))
    places = summary.spot_places(spots_review._spot_labels(cursor, spot_ids), cities)
    groups, _ = services_review._pending(cursor, None, None)
    return count_pending(places, groups, summary.finding_cities(cursor))


def list_flags() -> list:
    """Les villes qui demandent un œil : [{id, a_trancher, echecs}]. Une ville absente n'a ni l'un ni l'autre."""
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        pending = read_pending(cursor)
        cursor.execute(FAILED_UPDATES)
        failed = {row["city_id"]: row["n"] for row in cursor.fetchall()}
        cursor.close()
    finally:
        MySQLUtils.disconnect(connection)
    flagged = sorted({city_id for city_id, n in pending.items() if n} | set(failed))
    return [{"id": city_id, "a_trancher": pending[city_id], "echecs": failed.get(city_id, 0)} for city_id in flagged]
