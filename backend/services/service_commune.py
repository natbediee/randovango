"""
La commune des services sans adresse (poi.commune), pour leur bouton Google Maps.

POURQUOI
Un service sans adresse n'a que sa position : Google montre alors un simple point, sans nom, ni horaires, ni avis. Avec
le nom et la commune, il ouvre le lieu : « L'Hermine Bodilis ». La commune ne se devine pas dans la base : la ville de
l'application la plus proche n'était la bonne que 118 fois sur 261 (essai du 29 décembre 2026). On la demande donc à
l'État, à partir de la position (geo.api.gouv.fr, gratuit).

QUAND
Après chaque chargement d'une ville (services/etl_chains.py) et après chaque passage d'agent (agents/find_services.py).
Seuls les services dont le bouton s'en sert sont remplis (searches_by_commune) : une adresse, elle, passe toujours avant.
Quand la position d'un service change, sa commune est effacée (reset_commune) et redemandée au passage suivant.

DANS LA SUPERVISION
shown_communes dit la commune de chaque service affiché, même quand la base ne la connaît pas, sans rien y écrire.
"""
from concurrent.futures import ThreadPoolExecutor

import requests

from etl.load.load_pharmacies import SOURCE_NAME as PHARMACY_SOURCE
from etl.transform.transform_osm import DEFAULT_NAME_BY_TYPE, PUBLIC_FACILITY_TYPES
from utils.db_utils import MySQLUtils
from utils.geo_utils import address_town, commune_name_at
from utils.logger_util import LoggerUtil
from utils.service_utils import POI_FRONTEND_CATEGORY_MAP

logger = LoggerUtil.get_logger("service_commune")

# Les noms de secours d'OSM (etl/transform/transform_osm.py) : ils ne désignent aucun lieu en particulier.
GENERIC_NAMES = tuple(DEFAULT_NAME_BY_TYPE.values())
# Les onglets dont le bouton Google Maps ne cherche jamais « nom + commune » : l'eau et les toilettes ouvrent leur
# position, une station a son propre lien (services/station_selection_service.py).
TABS_WITHOUT_COMMUNE = ("eau", "toilettes", "gasoil")
# Les demandes envoyées en même temps à geo.api.gouv.fr. Une par une, elles prenaient 2,6 secondes chacune (29 décembre
# 2026) ; huit à la fois restent loin de sa limite de 50 par seconde.
GROUP_SIZE = 8
# Deux positions plus proches que cela (en degrés, une dizaine de mètres) sont la même. MySQL arrondit une position FLOAT
# quand on la lit : 48.53035 revient 48.5304. Une comparaison plus fine croirait que le service a bougé.
SAME_POSITION = 0.0001
# L'attente d'une réponse de geo.api.gouv.fr, en secondes : longue pendant un chargement, courte quand l'administratrice
# attend sa page.
LOADING_TIMEOUT = 10
PAGE_TIMEOUT = 2

# Les services d'une ville qui n'ont ni adresse, ni lien Google Maps saisi, ni commune. Les pharmacies de l'État sont
# écartées : leur position est réécrite à chaque passage, et leur bouton suit leur adresse. Une ville étrangère (Genève)
# n'est pas cherchée : l'État ne connaît que les communes de France. Un service trouvé aussi depuis une ville de France
# est cherché avec elle. Un pays encore inconnu est cherché, comme la France.
WAITING_SERVICES_QUERY = """
    SELECT DISTINCT p.id, p.name, p.latitude, p.longitude, s.category
    FROM histo_poi h
    JOIN cities c ON c.id = h.city_id
    JOIN poi p ON p.id = h.poi_id
    JOIN poi_service ps ON ps.poi_id = p.id
    JOIN services s ON s.id = ps.service_id
    LEFT JOIN sources src ON src.id = p.source_id
    WHERE h.city_id = %s AND (c.country IS NULL OR c.country = 'France') AND p.masque = 0 AND p.commune IS NULL AND p.address IS NULL AND p.maps_url IS NULL
    AND p.latitude IS NOT NULL AND p.longitude IS NOT NULL AND (src.name IS NULL OR src.name <> %s)
    ORDER BY p.id
"""


def is_generic_name(name: str | None) -> bool:
    """« Laverie », « Laverie Util », « Toilettes publiques » : un nom de secours, pas celui d'un lieu."""
    return (name or "").startswith(GENERIC_NAMES)


def searches_by_commune(name: str | None, category: str | None) -> bool:
    """
    Sans adresse, ce service se cherche-t-il par son nom et sa commune ? Non pour un nom courant, un point d'eau, des
    toilettes, une douche (« Sanitaires ») ou une station, ni pour un service qu'aucun onglet ne montre.
    """
    category = (category or "").lower()
    tab = POI_FRONTEND_CATEGORY_MAP.get(category)
    if tab is None or tab in TABS_WITHOUT_COMMUNE or category in PUBLIC_FACILITY_TYPES:
        return False
    return not is_generic_name(name)


def reset_commune(fields: dict) -> dict:
    """
    Les colonnes de poi à écrire, avec la commune effacée si la position change : l'ancienne décrirait l'ancien endroit.
    Le bouton revient à la position, et la commune est redemandée au prochain passage de la ville.
    """
    return {**fields, "commune": None} if "latitude" in fields else fields


def clear_moved_commune(cursor, poi_id: int, latitude: float, longitude: float) -> None:
    """
    Efface la commune d'un service qu'un agent va déplacer. À appeler avant d'écrire la nouvelle position. Un agent
    réécrit souvent la même position : la commune reste alors, sans être redemandée.
    """
    cursor.execute("UPDATE poi SET commune = NULL WHERE id = %s AND commune IS NOT NULL"
                   " AND (ABS(latitude - %s) >= %s OR ABS(longitude - %s) >= %s)",
                   (poi_id, latitude, SAME_POSITION, longitude, SAME_POSITION))


def waiting_services(city_id: int) -> dict:
    """Les services de la ville qui attendent leur commune : {numéro du service : (latitude, longitude)}."""
    with MySQLUtils.open_cursor(dictionary=True) as (connection, cursor):
        cursor.execute(WAITING_SERVICES_QUERY, (city_id, PHARMACY_SOURCE))
        rows = cursor.fetchall()
    return {row["id"]: (row["latitude"], row["longitude"]) for row in rows
            if searches_by_commune(row["name"], row["category"])}


def ask_group(group: list, timeout: int = LOADING_TIMEOUT) -> dict:
    """Les communes d'un petit groupe de services, demandées en même temps. Une panne de l'API remonte à l'appelant."""
    with ThreadPoolExecutor(max_workers=GROUP_SIZE) as threads:
        communes = list(threads.map(lambda service: commune_name_at(*service[1], timeout), group))
    return {poi_id: commune for (poi_id, _), commune in zip(group, communes) if commune}


def find_communes(services: dict, timeout: int = LOADING_TIMEOUT) -> dict:
    """
    La commune de chacun de ces services : {numéro du service : commune}. Un point hors de France n'y est pas.
    Si l'API ne répond plus, on s'arrête là : les communes déjà trouvées sont gardées, le passage suivant fera le reste.
    """
    waiting, found = list(services.items()), {}
    for start in range(0, len(waiting), GROUP_SIZE):
        try:
            found |= ask_group(waiting[start:start + GROUP_SIZE], timeout)
        except (requests.RequestException, ValueError) as error:
            logger.warning(f"[communes] geo.api.gouv.fr injoignable, arrêt après {len(found)} communes : {error}")
            break
    return found


def shown_communes(services: list) -> dict:
    """
    La commune à afficher pour chacun de ces services : {numéro du service : commune, ou None si elle est inconnue}.
    services : des lignes de poi (id, address, commune, latitude, longitude), avec searched_city, une ville dont la
    recherche a trouvé le service.
    Dans l'ordre : la commune de l'adresse, celle rangée en base, puis celle que l'État donne pour la position. La ville
    de la recherche ne sert que sans position : « Ancien vendangeoir », à Vosne-Romanée, a été trouvé depuis
    Morey-Saint-Denis, et la page affichait Morey-Saint-Denis.
    """
    communes, to_locate = {}, {}
    for service in services:
        commune = address_town(service["address"]) or service["commune"]
        if not commune and service["latitude"] is None:
            commune = service["searched_city"]
        elif not commune:
            to_locate[service["id"]] = (service["latitude"], service["longitude"])
        communes[service["id"]] = commune
    return communes | find_communes(to_locate, PAGE_TIMEOUT)


def save_communes(communes: dict, services: dict) -> None:
    """
    Écrit les communes trouvées, sous le verrou commun aux étapes de la file. La position est comparée à celle qui a
    servi à la demande (SAME_POSITION) : si le service a bougé entre-temps, sa commune reste à chercher.
    """
    def write() -> None:
        """Un essai : toutes les communes de la ville, puis l'enregistrement."""
        with MySQLUtils.open_cursor() as (connection, cursor):
            for poi_id, commune in communes.items():
                latitude, longitude = services[poi_id]
                cursor.execute("UPDATE poi SET commune = %s WHERE id = %s AND ABS(latitude - %s) < %s"
                               " AND ABS(longitude - %s) < %s",
                               (commune, poi_id, latitude, SAME_POSITION, longitude, SAME_POSITION))
            connection.commit()

    MySQLUtils.exclusive_write(write, "les communes des services sans adresse")


def fill_communes(city: dict) -> int:
    """
    Donne leur commune aux services sans adresse de la ville, et rend le nombre de communes trouvées. Ne lève jamais :
    le chargement est déjà enregistré, et sans commune le bouton garde simplement la position.
    """
    try:
        services = waiting_services(city["id"])
        communes = find_communes(services)
        if communes:
            save_communes(communes, services)
    except Exception as error:
        logger.error(f"[communes] {city['name']} ({city['id']}) : communes non remplies ({error})")
        return 0
    if services:
        logger.info(f"[communes] {city['name']} ({city['id']}) : {len(communes)} trouvées sur {len(services)} services")
    return len(communes)
