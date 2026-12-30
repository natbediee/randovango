"""
L'onglet Agents de la supervision, vue « Passages des services » (issue #260) : ce dont la page a besoin en plus des
routes des passages (api/routers/supervision_passages.py), qui lancent et reprennent déjà les passages.

« En cours » et « À venir » montrent toutes les chaînes (spots, OSM, FINESS, services…) : l'administratrice voit tout
ce que font les agents en ce moment (issue #504). Les derniers passages aussi, depuis l'issue #546 : le 17 décembre
2026, cinq passages de pépites et 24 passages « ouvertures » des spots avaient tourné sans laisser de trace dans la
page, qui ne lisait que la chaîne des services. Un filtre (chain) les réduit à une seule chaîne.

L'onglet Villes lit les mêmes listes, réduites aux passages d'une seule ville (city_id) : « Ce qui a tourné ».
"""
from services import passage_service, passage_store
from utils.db_utils import MySQLUtils

# Les derniers passages finis ou en échec, du plus récent au plus ancien ; last_passage_ids écrit les conditions.
LAST_PASSAGES = """
    SELECT passage_id FROM passages
    WHERE {conditions}
    ORDER BY requested_at DESC LIMIT %s
"""

def read_rows(sql: str, params: tuple = ()) -> list:
    """Lit des lignes en base, en dictionnaires."""
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(sql, params)
        return cursor.fetchall()
    finally:
        MySQLUtils.disconnect(connection)


def read_passages(passage_ids: list) -> list:
    """Les passages lus un par un, sans leurs détails ; un identifiant disparu entre-temps est sauté."""
    passages = [passage_service.read_passage(passage_id, details=False) for passage_id in passage_ids]
    return [passage for passage in passages if passage]


def running_passages(limit: int, city_id: int | None = None) -> list:
    """
    Les passages qui tournent, toutes chaînes confondues, dans toutes les villes ou dans une seule. L'état est relu sur
    le passage lui-même : le lire suffit à marquer « en échec » un passage coupé par un redémarrage du serveur.
    """
    passages = read_passages(passage_store.passage_ids(passage_store.RUNNING, limit))
    return [passage for passage in passages if passage["etat"] == passage_store.RUNNING
            and (city_id is None or passage["ville"]["id"] == city_id)]


def queued_in_order(limit: int, city_id: int | None = None) -> list:
    """
    Les `limit` premiers passages en file, toutes chaînes confondues, dans l'ordre où ils partiront : celui que lit la
    file elle-même (demandes de l'administratrice d'abord, puis envois de l'intégration, du plus ancien au plus récent).
    La liste générale des passages, elle, les range du plus récent au plus ancien. city_id : une seule ville.
    """
    queued_ids = [row["passage_id"] for row in passage_store.queued_next_parts()
                  if city_id is None or row["city_id"] == city_id]
    return read_passages(queued_ids[:limit])


def last_passage_ids(limit: int, chain: str | None, city_id: int | None = None) -> list:
    """
    Les identifiants des `limit` derniers passages finis ou en échec, du plus récent au plus ancien : toutes chaînes ou
    une seule, toutes les villes ou une seule. Lève ValueError pour une chaîne inconnue, plutôt que de rendre une liste
    vide trompeuse.
    Les passages d'origine « ancien » (relevés après coup, d'avant les passages) n'ont ni durée ni appels à montrer :
    ils restent à l'écart, comme à l'accueil. Sauf pour une ville : on y lit quand chaque recherche a tourné, et pour
    beaucoup de villes la recherche des services n'a que cette trace.
    """
    conditions, params = ["status IN ('fini', 'echec')"], []
    if chain is not None:
        if chain not in passage_service.CHAINS:
            raise ValueError(f"Chaîne inconnue : {chain} (attendu : {', '.join(passage_service.CHAINS)})")
        conditions.append("chain = %s")
        params.append(chain)
    if city_id is None:
        conditions.append("origin <> 'ancien'")
    else:
        conditions.append("city_id = %s")
        params.append(city_id)
    query = LAST_PASSAGES.format(conditions=" AND ".join(conditions))
    return [row["passage_id"] for row in read_rows(query, (*params, limit))]


def list_service_passages(limit: int = 20, chain: str | None = None, city_id: int | None = None) -> dict:
    """
    Ce que montre la vue « Passages » : en_cours (tous les passages qui tournent, toutes chaînes), en_file (les passages
    en attente de départ, toutes chaînes, dans l'ordre de départ), et derniers (les `limit` derniers passages finis ou
    en échec, toutes chaînes ou la seule `chain`, du plus récent au plus ancien). Les villes à relancer, toutes chaînes
    confondues, se lisent dans GET /api/supervision/passages.
    city_id : les trois listes ne gardent que les passages de cette ville (onglet Villes). Une ville inconnue est
    refusée (ValueError) ; une ville où rien n'a encore tourné rend trois listes vides.
    Le nom de la fonction date du temps où la vue ne montrait que les services ; il est gardé, d'autres fichiers
    l'appellent.
    """
    if city_id is not None and passage_service.find_city(city_id) is None:
        raise ValueError(f"Ville inconnue : {city_id}")
    last = read_passages(last_passage_ids(limit, chain, city_id))
    return {"en_cours": running_passages(limit, city_id), "en_file": queued_in_order(limit, city_id), "derniers": last}
