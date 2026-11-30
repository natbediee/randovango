"""
Les mises à jour jamais lancées dans une ville, pour l'accueil de la supervision (« À relancer ») et l'onglet Villes.

CE QU'EST UNE MISE À JOUR
Une partie d'une chaîne de services/passage_service.py (CHAINS) : la recherche des supermarchés de la chaîne des
services, la lecture de la source des spots, les lieux d'OpenStreetMap... C'est ce que l'admin lance avec
POST /passages, en envoyant la chaîne et la partie (« categories »).

JAMAIS LANCÉE, C'EST QUOI
Une partie est jamais lancée dans une ville quand elle n'y apparaît dans aucun passage (quel que soit son état : un
passage en file ou en échec se voit déjà dans « villes_en_attente » de GET /passages), ni dans past_runs, ET qu'aucune
trace en base ne montre qu'elle y a tourné. Les traces comptent parce que beaucoup de villes ont été chargées avant les
passages (octobre et novembre 2026) : leur OSM a bien tourné, sans passage pour le dire.

PAST_RUNS : L'ANCIEN QUI N'A RIEN LAISSÉ
Avant les passages, la base ne notait que les nouveautés : une recherche qui ne trouvait rien de nouveau ne laissait
aucune trace. La table past_runs garde ces mises à jour, relevées une fois dans les fichiers des agents des services
(Tréouergat : aucun restaurant, le 6 novembre 2026 ; Brélès : un restaurant, déjà connu d'OSM). Un passage, lui, garde
son bilan même vide : past_runs ne grandit plus.

LES TRACES, PARTIE PAR PARTIE
    OSM, FINESS, carburants    des lieux de cette source rattachés à la ville (histo_poi)
                               pour les carburants, aussi la date de lecture des stations (cities.osm_stations_read_at)
    services (4 recherches)    un appel de l'agent de recherche sur la commune (llm_calls), ou un lieu trouvé par
                               cet agent et rattaché à la ville (histo_poi)
    source des spots           des spots lus pour la ville (histo_scrap)
    agents des spots           ce que l'agent écrit sur un des spots de la ville (histo_scrap) : la date
                               d'harmonisation, le texte des ouvertures lu, une vérification (spot_verifications)
    pépites                    une recherche des lieux faite près de la ville (pepite_recherches), la même règle
                               que la chaîne des pépites : une ville déjà couverte par sa voisine ne relance rien
Les appels d'agents (llm_calls) ne sont gardés que depuis la mi-novembre 2026 : on lit plutôt ce que chaque agent
laisse en base, qui remonte à son premier passage. Plougonvelin, harmonisée en octobre, n'a aucun appel gardé.
Une trace manque quand la partie a tourné sans rien trouver avant les passages (une ville sans spot dans la source) :
la partie est alors dite jamais lancée, et la relancer ne coûte presque rien. Mieux vaut cela que de cacher une
partie qui n'a vraiment jamais tourné.

RIEN À FAIRE N'EST PAS « À LANCER »
Un agent des spots ne regarde que certains spots : une description à harmoniser, une période d'ouverture à lire, un
spot marqué à vérifier. Une ville qui n'en a aucun n'a rien à lui donner : l'agent n'est pas proposé. Landéda et
Penmarch n'ont qu'un spot, sans description ni période d'ouverture : sans cette règle, l'accueil y proposait trois
agents qui n'auraient rien fait.

LA CHAÎNE DES SERVICES CHERCHE UNE COMMUNE
Morgat se cherche comme Crozon (Chain.searches_commune) : une recherche faite depuis l'une des villes de la commune
vaut pour toutes. Une recherche jamais lancée n'est donnée qu'une fois par commune, sur la ville qui porte son nom
(service_store.one_city_per_commune) : sinon Lochrist et Le Conquet montreraient deux fois la même recherche à faire.
"""
from services import passage_service, service_store, spot_chain
from services.pepite_service import RADIUS_KM
from utils.db_utils import MySQLUtils
from utils.geo_utils import get_bounding_box

# Ce que chaque agent des spots écrit sur un spot : une requête qui rend les spots qu'il a traités.
SPOT_AGENT_TRACES = {
    "harmonisation": "SELECT id FROM spots WHERE harmonized_at IS NOT NULL",
    "ouvertures": "SELECT id FROM spots WHERE ouverture_lue IS NOT NULL",
    "verification": "SELECT spot_id FROM spot_verifications",
}

# Les spots que chaque agent des spots regarde : la condition SQL sur la table spots. Une ville sans aucun de ces spots
# n'a rien à donner à l'agent (sa propre sélection est plus fine : celle-ci dit seulement s'il y a de quoi faire).
SPOT_AGENT_WORK = {
    "harmonisation": """(description IS NOT NULL AND description <> '')
                         OR EXISTS (SELECT 1 FROM spot_reviews r WHERE r.spot_id = spots.id)""",
    "ouvertures": "opening_period IS NOT NULL AND opening_period <> ''",
    "verification": "a_verifier = 1",
}


# --- Les lectures en base : chacune rend l'ensemble des identifiants de villes trouvés ---

def read_city_ids(sql: str, params: tuple = ()) -> set:
    """Lance une requête dont la première colonne est un identifiant de ville, et rend ces identifiants."""
    with MySQLUtils.open_cursor() as (connection, cursor):
        cursor.execute(sql, params)
        return {row[0] for row in cursor.fetchall() if row[0] is not None}


def launched_parts() -> dict:
    """{(chaîne, partie) : les villes où elle a été demandée dans un passage}, quel que soit l'état du passage."""
    launched = {}
    with MySQLUtils.open_cursor() as (connection, cursor):
        cursor.execute("""SELECT DISTINCT p.chain, pp.part, p.city_id
                          FROM passages p JOIN passage_parts pp ON pp.passage_id = p.passage_id""")
        for chain, part, city_id in cursor.fetchall():
            launched.setdefault((chain, part), set()).add(city_id)
    return launched


def past_runs() -> dict:
    """{(chaîne, partie) : les villes où elle a tourné avant les passages}, lues dans past_runs."""
    runs = {}
    with MySQLUtils.open_cursor() as (connection, cursor):
        cursor.execute("SELECT DISTINCT chain, part, city_id FROM past_runs")
        for chain, part, city_id in cursor.fetchall():
            runs.setdefault((chain, part), set()).add(city_id)
    return runs


def cities_with_source(source_name: str) -> set:
    """Les villes auxquelles un lieu de cette source (osm, finess, agent_restaurants...) a été rattaché."""
    return read_city_ids("""SELECT DISTINCT h.city_id FROM histo_poi h
                            JOIN poi p ON p.id = h.poi_id JOIN sources s ON s.id = p.source_id
                            WHERE s.name = %s""", (source_name,))


def cities_with_stations_read() -> set:
    """Les villes dont les stations-service ont déjà été lues (la chaîne des carburants note la date)."""
    return read_city_ids("SELECT id FROM cities WHERE osm_stations_read_at IS NOT NULL")


def cities_with_city_calls(agent: str) -> set:
    """Les villes sur lesquelles cet agent a été appelé (llm_calls, objet « commune » : l'id est celui de la ville)."""
    return read_city_ids("""SELECT DISTINCT objet_id FROM llm_calls
                            WHERE agent = %s AND objet_type = 'commune'""", (agent,))


def cities_with_spot_trace(part: str) -> set:
    """Les villes dont au moins un spot porte la trace de cet agent des spots (voir SPOT_AGENT_TRACES)."""
    return read_city_ids(f"SELECT DISTINCT city_id FROM histo_scrap WHERE spot_id IN ({SPOT_AGENT_TRACES[part]})")


def cities_with_spot_work(part: str) -> set:
    """Les villes qui ont au moins un spot que cet agent des spots regarde (voir SPOT_AGENT_WORK)."""
    return read_city_ids(f"""SELECT DISTINCT h.city_id FROM histo_scrap h JOIN spots ON spots.id = h.spot_id
                             WHERE {SPOT_AGENT_WORK[part]}""")


def cities_with_spots_read() -> set:
    """Les villes dont des spots ont été lus dans la source des spots (histo_scrap)."""
    return read_city_ids("SELECT DISTINCT city_id FROM histo_scrap")


def places_searches() -> list:
    """La position de chaque recherche des lieux de Vany déjà faite (pepite_recherches), en (latitude, longitude)."""
    with MySQLUtils.open_cursor() as (connection, cursor):
        cursor.execute("SELECT latitude, longitude FROM pepite_recherches WHERE type = 'lieux'")
        return cursor.fetchall()


def covered_by_search(city: dict, searches: list) -> bool:
    """
    Une recherche des lieux a-t-elle été faite dans la zone de la ville ? La zone est celle que regarde la chaîne des
    pépites avant de chercher (pepite_service.recent_search_exists) : un carré de RADIUS_KM / 2 autour de la ville.
    """
    min_lat, min_lon, max_lat, max_lon = get_bounding_box(city["latitude"], city["longitude"], RADIUS_KM / 2)
    return any(min_lat <= lat <= max_lat and min_lon <= lon <= max_lon for lat, lon in searches)


def cities_with_places_search(cities: list) -> set:
    """Les villes dont la zone a déjà eu sa recherche des lieux de Vany."""
    searches = places_searches()
    return {city["id"] for city in cities if covered_by_search(city, searches)}


def traced_cities(chain_key: str, part: str, cities: list) -> set:
    """
    Les villes où une trace en base montre que cette partie a tourné, même sans passage (voir le tableau en tête du
    fichier). `cities` : toutes les villes, pour les pépites, cherchées par zone. Une chaîne sans trace connue
    (ajoutée plus tard) ne compte que sur ses passages.
    """
    if chain_key == "osm":
        return cities_with_source("osm")
    if chain_key == "finess":
        return cities_with_source("finess")
    if chain_key == "carburants":
        return cities_with_source("prix-carburants") | cities_with_stations_read()
    if chain_key == "services":
        # Les agents de recherche s'appellent find_restaurants, find_commerces... ; leur source, agent_restaurants...
        return cities_with_city_calls(f"find_{part}") | cities_with_source(f"agent_{part}")
    if chain_key == "spots" and part in spot_chain.FREE_PARTS:
        return cities_with_spots_read()
    if chain_key == "spots":
        return cities_with_spot_trace(part)
    if chain_key == "pepites":
        return cities_with_places_search(cities)
    return set()


def idle_cities(chain_key: str, part: str, cities: list) -> set:
    """
    Les villes où cette partie n'aurait rien à faire : pour un agent des spots, celles sans aucun spot qu'il regarde
    (voir « Rien à faire n'est pas à lancer » en tête du fichier). Les autres parties ont toujours de quoi faire.
    """
    if chain_key == "spots" and part in SPOT_AGENT_WORK:
        return {city["id"] for city in cities} - cities_with_spot_work(part)
    return set()


# --- Le calcul, sans base : les tests le font tourner sur des villes et des ensembles écrits à la main ---

def same_commune(cities: list) -> dict:
    """{id de ville : les id de toutes les villes de sa commune, elle comprise}."""
    by_commune = {}
    for city in cities:
        by_commune.setdefault(service_store.commune_key(city), set()).add(city["id"])
    return {city["id"]: by_commune[service_store.commune_key(city)] for city in cities}


def update_of(chain: passage_service.Chain, part: str) -> dict:
    """Une mise à jour telle que l'API la donne : de quoi l'afficher, et de quoi la lancer avec POST /passages."""
    return {"chaine": chain.key, "libelle_chaine": chain.label, "cle": part, "libelle": chain.parts[part],
            "payant": passage_service.part_is_paid(chain, part)}


def never_run(cities: list, done: dict, idle: dict) -> list:
    """
    Pour chaque ville qui en a, ses mises à jour jamais lancées, dans l'ordre des chaînes et de leurs parties.
    `done` : {(chaîne, partie) : les villes où elle a tourné, par un passage ou par une trace en base}.
    `idle` : {(chaîne, partie) : les villes où elle n'aurait rien à faire} ; elle n'y est pas proposée.
    Une ville sans rien à lancer n'est pas dans la liste.
    """
    communes = same_commune(cities)
    # Les villes qui portent la recherche des services de leur commune (une par commune).
    commune_heads = {city["id"] for city in service_store.one_city_per_commune(cities)}
    result = []
    for city in cities:
        updates = []
        for chain in passage_service.CHAINS.values():
            if chain.searches_commune and city["id"] not in commune_heads:
                continue
            # Les villes à regarder : toute la commune pour les services, la ville seule pour les autres chaînes.
            looked_at = communes[city["id"]] if chain.searches_commune else {city["id"]}
            for part in chain.parts:
                ran = looked_at & done.get((chain.key, part), set())
                if not ran and city["id"] not in idle.get((chain.key, part), set()):
                    updates.append(update_of(chain, part))
        if updates:
            result.append({"ville": {"id": city["id"], "nom": city["name"], "commune": city.get("commune")},
                           "mises_a_jour": updates})
    return result


def list_never_run() -> list:
    """
    Ce que lit GET /passages/jamais-lancees : pour chaque ville qui en a, les mises à jour qui n'y ont jamais tourné.
    Les passages, les mises à jour d'avant les passages, les traces et les villes sans rien à faire sont lus une fois,
    puis croisés ville par ville.
    """
    cities = service_store.load_cities()
    launched = launched_parts()
    before = past_runs()
    done, idle = {}, {}
    for chain in passage_service.CHAINS.values():
        for part in chain.parts:
            key = (chain.key, part)
            done[key] = launched.get(key, set()) | before.get(key, set()) | traced_cities(chain.key, part, cities)
            idle[key] = idle_cities(chain.key, part, cities)
    return never_run(cities, done, idle)
