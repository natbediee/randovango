"""
L'onglet Agents de la supervision, vue « Passages des services » (issue #260) : ce dont la page a besoin en plus des
routes des passages (api/routers/supervision_passages.py), qui lancent et reprennent déjà les passages.

« En cours » et « À venir » montrent toutes les chaînes (spots, OSM, FINESS, services…) : l'administratrice voit tout
ce que font les agents en ce moment (issue #504). Les derniers passages aussi, depuis l'issue #546 : le 17 décembre
2026, cinq passages de pépites et 24 passages « ouvertures » des spots avaient tourné sans laisser de trace dans la
page, qui ne lisait que la chaîne des services. Un filtre (chain) les réduit à une seule chaîne.

Le formulaire « Lancer un passage » propose toutes les villes : la route publique de l'étape 1 les donne avec leurs
chiffres et leur météo (près de 4 Mo), bien trop pour un menu. On ne lit ici que l'identifiant, le nom et la date
d'intégration de chaque ville, la dernière intégrée d'abord.
"""
from services import passage_service, passage_store
from utils.db_utils import MySQLUtils
from utils.paris_time import to_paris

# Les derniers passages finis ou en échec, toutes chaînes confondues. Ceux d'origine « ancien » (relevés après coup,
# d'avant les passages) n'ont ni durée ni appels à montrer : ils restent à l'écart, comme à l'accueil.
LAST_PASSAGES = """
    SELECT passage_id FROM passages
    WHERE status IN ('fini', 'echec') AND origin <> 'ancien'
    ORDER BY requested_at DESC LIMIT %s
"""

# Les mêmes, pour une seule chaîne (le filtre de la page).
LAST_PASSAGES_OF_CHAIN = """
    SELECT passage_id FROM passages
    WHERE chain = %s AND status IN ('fini', 'echec') AND origin <> 'ancien'
    ORDER BY requested_at DESC LIMIT %s
"""

# La date d'intégration d'une ville : son premier passage de la chaîne des spots, celui qui a lu son fichier. Une ville
# d'avant les passages n'en a pas : elle vient après les autres, par ordre alphabétique.
CITIES = """
    SELECT c.id, c.name, MIN(p.requested_at) AS integree_le
    FROM cities c
    LEFT JOIN passages p ON p.city_id = c.id AND p.chain = 'spots'
    GROUP BY c.id, c.name
    ORDER BY integree_le IS NULL, integree_le DESC, c.name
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


def queued_in_order(limit: int) -> list:
    """
    Les `limit` premiers passages en file, toutes chaînes confondues, dans l'ordre où ils partiront : celui que lit la
    file elle-même (demandes de l'administratrice d'abord, puis envois de l'intégration, du plus ancien au plus récent).
    La liste générale des passages, elle, les range du plus récent au plus ancien.
    """
    queued_ids = [row["passage_id"] for row in passage_store.queued_next_parts()]
    return read_passages(queued_ids[:limit])


def last_passage_ids(limit: int, chain: str | None) -> list:
    """
    Les identifiants des `limit` derniers passages finis ou en échec, du plus récent au plus ancien : toutes chaînes,
    ou une seule. Lève ValueError pour une chaîne inconnue, plutôt que de rendre une liste vide trompeuse.
    """
    if chain is None:
        return [row["passage_id"] for row in read_rows(LAST_PASSAGES, (limit,))]
    if chain not in passage_service.CHAINS:
        raise ValueError(f"Chaîne inconnue : {chain} (attendu : {', '.join(passage_service.CHAINS)})")
    return [row["passage_id"] for row in read_rows(LAST_PASSAGES_OF_CHAIN, (chain, limit))]


def list_service_passages(limit: int = 20, chain: str | None = None) -> dict:
    """
    Ce que montre la vue « Passages » : en_cours (tous les passages qui tournent, toutes chaînes), en_file (les passages
    en attente de départ, toutes chaînes, dans l'ordre de départ), et derniers (les `limit` derniers passages finis ou
    en échec, toutes chaînes ou la seule `chain`, du plus récent au plus ancien). Les villes à relancer, toutes chaînes
    confondues, se lisent dans GET /api/supervision/passages.
    Le nom de la fonction date du temps où la vue ne montrait que les services ; il est gardé, d'autres fichiers
    l'appellent.
    """
    running = passage_service.list_passages(limit)["en_cours"]
    last = read_passages(last_passage_ids(limit, chain))
    return {"en_cours": running, "en_file": queued_in_order(limit), "derniers": last}


def city_rows(rows: list) -> list:
    """Les villes lues en base, au format de la page : {id, nom, integree_le} à l'heure de Paris."""
    return [{"id": row["id"], "nom": row["name"], "integree_le": to_paris(row["integree_le"])} for row in rows]


def list_cities() -> list:
    """Toutes les villes, la dernière intégrée d'abord, pour choisir où lancer un passage."""
    return city_rows(read_rows(CITIES))
