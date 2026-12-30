import re
import time
import unicodedata
from collections import Counter
from functools import lru_cache
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderServiceError
import logging
from math import radians, cos, sin, asin, sqrt

import requests

from utils.db_utils import MySQLUtils
from utils.paris_time import paris_today

logger = logging.getLogger(__name__)

def haversine_distance_km(lat1, lon1, lat2, lon2):
    """
    Calcule la distance en km entre deux points (latitude, longitude) via la formule de Haversine.
    """
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    earth_radius_km = 6371
    return 2 * earth_radius_km * asin(sqrt(a))

def distance_to_trace_km(latitude, longitude, trace):
    """
    Distance en km d'un point au tracé d'une rando (liste de points (latitude,
    longitude)) : celle du point du tracé le plus proche. None sans tracé.
    """
    if not trace:
        return None
    return min(haversine_distance_km(latitude, longitude, lat, lon) for lat, lon in trace)


def get_admin_info_from_coordinates(latitude, longitude, language='fr', timeout=10, max_retries=3):
    """
    Retourne (department, region, country) à partir de coordonnées GPS via Nominatim.
    Timeout et retry custom.
    """
    from time import sleep
    for attempt in range(max_retries):
        try:
            geolocator = Nominatim(user_agent="randovango-geocoder-v1", timeout=timeout)
            location = geolocator.reverse(f"{latitude}, {longitude}", language=language)
            if location and location.raw.get('address'):
                address = location.raw['address']
                department = address.get('state_district') or address.get('county')
                region = address.get('state')
                country = address.get('country')
                return department, region, country
            else:
                logger.warning(f"Aucun résultat admin pour les coordonnées ({latitude}, {longitude})")
                return None, None, None
        except (GeocoderTimedOut, GeocoderServiceError) as e:
            logger.error(f"Erreur admin geocoding pour ({latitude}, {longitude}) (tentative {attempt+1}/{max_retries}): {e}")
            sleep(2)
    return None, None, None

def get_bounding_box(latitude, longitude, distance_km):
    """
    Calcule une bounding box autour d'un point (latitude, longitude) pour une distance donnée (en km).
    Retourne (min_lat, min_lon, max_lat, max_lon)
    """
    # Rayon de la Terre en km
    lat = radians(latitude)
    # Latitude min/max
    min_lat = latitude - (distance_km / 111.32)
    max_lat = latitude + (distance_km / 111.32)
    # Longitude min/max (corrigé par la latitude)
    delta_lon = distance_km / (111.32 * cos(lat))
    min_lon = longitude - delta_lon
    max_lon = longitude + delta_lon
    return min_lat, min_lon, max_lat, max_lon

def get_city(city_id):
    """
    La ville de numéro `city_id` dans la table `cities` : {"id", "name", "latitude", "longitude"}, ou None si elle
    n'existe pas. Les passages d'une ville la retrouvent par son numéro, jamais par son nom : deux communes peuvent
    porter le même (Beaumont, Puy-de-Dôme et Haute-Savoie ; Saint-Aignan, Gironde et Morbihan).
    """
    # « with » : la connexion se ferme à la sortie du bloc, même en cas d'erreur (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (conn, cursor):
        cursor.execute("SELECT id, name, latitude, longitude FROM cities WHERE id = %s", (city_id,))
        return cursor.fetchone()


def get_all_cities():
    """Toutes les villes de la table `cities`, {"id", "name", "latitude", "longitude"}, par numéro."""
    with MySQLUtils.open_cursor(dictionary=True) as (conn, cursor):
        cursor.execute("SELECT id, name, latitude, longitude FROM cities ORDER BY id")
        return cursor.fetchall()


def cities_named(names: list) -> list:
    """
    Les villes qui portent l'un de ces noms, pour un lancement à la main (« --ville Plougonvelin »). Un nom porté par
    deux communes (Beaumont) donne les deux villes : chacune a son passage, à sa position.
    """
    return [city for city in get_all_cities() if city["name"] in names]


def get_address_from_coordinates(latitude, longitude, language='fr', timeout=10, max_retries=3):
    """
    Géocodage inversé: compose une adresse lisible ("12 Rue de la Mairie, 29880
    Plouguerneau") à partir de coordonnées GPS via Nominatim.
    Timeout et retry custom.
    """
    from time import sleep
    for attempt in range(max_retries):
        try:
            geolocator = Nominatim(user_agent="randovango-geocoder-v1", timeout=timeout)
            location = geolocator.reverse(f"{latitude}, {longitude}", language=language)

            if location and location.raw.get('address'):
                address = location.raw['address']
                road = address.get('road') or address.get('pedestrian')
                house_number = address.get('house_number')
                postcode = address.get('postcode')
                city = (address.get('city') or
                        address.get('town') or
                        address.get('village') or
                        address.get('municipality') or
                        address.get('hamlet'))

                if not road:
                    logger.warning(f"Pas de rue dans l'adresse pour ({latitude}, {longitude})")
                    return None

                street_part = f"{house_number} {road}" if house_number else road
                locality_part = f"{postcode} {city}" if postcode and city else (postcode or city or '')
                return f"{street_part}, {locality_part}" if locality_part else street_part
            else:
                logger.warning(f"Aucun résultat d'adresse pour les coordonnées ({latitude}, {longitude})")
                return None
        except (GeocoderTimedOut, GeocoderServiceError) as e:
            logger.error(f"Erreur de géocodage d'adresse pour ({latitude}, {longitude}) (tentative {attempt+1}/{max_retries}): {e}")
            sleep(2)
    return None


def get_city_from_coordinates(latitude, longitude, language='fr', timeout=10, max_retries=3):
    """
    Géocodage inversé: obtient le nom de la ville à partir de coordonnées GPS.
    Timeout et retry custom.
    """
    from time import sleep
    for attempt in range(max_retries):
        try:
            geolocator = Nominatim(user_agent="randovango-geocoder-v1", timeout=timeout)
            location = geolocator.reverse(f"{latitude}, {longitude}", language=language)
            
            if location and location.raw.get('address'):
                address = location.raw['address']
                # Essayer différents niveaux de localité (du plus spécifique au plus général)
                city = (address.get('city') or 
                       address.get('town') or 
                       address.get('village') or 
                       address.get('municipality') or
                       address.get('hamlet'))
                
                if city:
                    logger.info(f"Ville trouvée pour ({latitude}, {longitude}): {city}")
                    return city
                else:
                    logger.warning(f"Aucune ville trouvée dans l'adresse pour ({latitude}, {longitude})")
                    return None
            else:
                logger.warning(f"Aucun résultat pour les coordonnées ({latitude}, {longitude})")
                return None
        except (GeocoderTimedOut, GeocoderServiceError) as e:
            logger.error(f"Erreur de géocodage inversé pour ({latitude}, {longitude}) (tentative {attempt+1}/{max_retries}): {e}")
            sleep(2)
    return None

COMMUNE_URL = "https://geo.api.gouv.fr/communes"

# LES ESSAIS (issue #318) : le 23 novembre 2026, 70 villes sont arrivées d'un coup, et geo.api.gouv.fr n'a pas répondu
# à temps pour La Jonchère. Sans nouvel essai, la ville est restée sans commune. Trois essais, une pause qui s'allonge.
GEO_API_ATTEMPTS = 3
GEO_API_PAUSE_SECONDS = 2


def get_geo_api(url, params, timeout):
    """
    Une demande à geo.api.gouv.fr, réessayée GEO_API_ATTEMPTS fois si l'API ne répond pas ou répond une erreur
    (trop d'appels à la fois, serveur occupé). Renvoie la réponse lue (JSON), ou lève la dernière erreur.
    """
    for attempt in range(1, GEO_API_ATTEMPTS + 1):
        try:
            response = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": "randovango"})
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            if attempt == GEO_API_ATTEMPTS:
                raise
            logger.warning(f"geo.api.gouv.fr, essai {attempt}/{GEO_API_ATTEMPTS} sans réponse : {e}")
            time.sleep(GEO_API_PAUSE_SECONDS * attempt)


def get_commune_at(latitude, longitude, timeout=10) -> dict | None:
    """
    La commune officielle qui contient ce point, d'après le découpage de l'État (geo.api.gouv.fr, gratuit), avec ce
    qu'il faut pour créer sa ville : {"name", "insee", "department", "region"}. None si le point n'est dans aucune
    commune française, ou si l'API ne répond pas, même après ses essais : on ne bloque jamais l'appelant.
    Le département et la région viennent dans la même réponse (issue #328) : une ville nouvelle d'un envoi n'a plus
    besoin d'une seconde demande à l'État, et un envoi de 240 randos fait 240 demandes au lieu de 400.
    """
    params = {"lat": latitude, "lon": longitude, "fields": "nom,code,departement,region"}
    try:
        rows = get_geo_api(COMMUNE_URL, params, timeout)
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"geo.api.gouv.fr injoignable pour ({latitude}, {longitude}) : {e}")
        return None
    if not rows:
        logger.warning(f"Aucune commune française pour ({latitude}, {longitude})")
        return None
    row = rows[0]
    # Une commune d'outre-mer ou une réponse partielle peut venir sans département ni région : on garde la commune.
    return {"name": row["nom"], "insee": row["code"],
            "department": (row.get("departement") or {}).get("nom"), "region": (row.get("region") or {}).get("nom")}


def commune_name_at(latitude, longitude, timeout=10) -> str | None:
    """
    Le nom de la commune qui contient ce point, ou None s'il n'est dans aucune commune française (Suisse, en mer).
    Au contraire de get_commune_at, une panne de l'API remonte à l'appelant : il sait ainsi que la réponse manque,
    et peut s'arrêter au lieu d'attendre une API muette pour chaque service d'une ville.
    """
    rows = get_geo_api(COMMUNE_URL, {"lat": latitude, "lon": longitude, "fields": "nom"}, timeout)
    return rows[0]["nom"] if rows else None


def get_commune_from_coordinates(latitude, longitude, timeout=10):
    """
    La commune officielle qui contient ce point (get_commune_at), en (nom, code INSEE). Nominatim donne le lieu le plus
    proche, parfois un village : Trézien pour la pointe de Corsen, qui est en Plouarzel. (None, None) si l'API ne
    répond pas ou si le point n'est dans aucune commune.
    """
    commune = get_commune_at(latitude, longitude, timeout)
    if commune is None:
        return None, None
    return commune["name"], commune["insee"]


def get_commune_details(insee: str, timeout=10) -> dict | None:
    """
    Ce qu'il faut pour créer la ligne d'une commune dans cities, d'après geo.api.gouv.fr : son nom officiel, la position
    de son centre, son département et sa région. Plouguerneau, que l'appli ne connaissait que par ses lieux-dits Lilia
    et Tremenac'h (issue #184). Renvoie None si l'API ne répond pas, même après ses essais.
    """
    try:
        row = get_geo_api(f"{COMMUNE_URL}/{insee}", {"fields": "nom,code,centre,departement,region"}, timeout)
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"geo.api.gouv.fr injoignable pour la commune {insee} : {e}")
        return None
    # GeoJSON écrit la longitude d'abord : [-4.5104, 48.6046].
    longitude, latitude = row["centre"]["coordinates"]
    return {"name": row["nom"], "insee": row["code"], "latitude": latitude, "longitude": longitude,
            "department": row["departement"]["nom"], "region": row["region"]["nom"]}


# LA COMMUNE D'UN NOM TAPÉ À L'ÉTAPE 1. geo.api.gouv.fr ne reconnaît pas un nom mal écrit (« coulioure » ne donne rien),
# et il a mis 91 secondes à répondre une erreur le 29 décembre 2026. Le géocodage de l'État (Géoplateforme de l'IGN,
# gratuit, sans clé) trouve Collioure pour « coulioure », en 0,3 seconde.
GEOCODING_URL = "https://data.geopf.fr/geocodage/search"
# Un voyageur attend devant la page : un seul essai, et 3 secondes au plus sans réponse.
GEOCODING_TIMEOUT_SECONDS = 3
# Le service note chaque réponse de 0 à 1. Essais du 29 décembre 2026 : « coulioure » donne Collioure à 0,52, mais
# « bruxelles » donne Bouelles (Seine-Maritime) à 0,32. En dessous de 0,5, ce n'est pas la commune demandée.
GEOCODING_MIN_SCORE = 0.5


def find_commune_by_name(name: str) -> dict | None:
    """
    La commune de France qui ressemble le plus au nom tapé, au besoin mal écrit, avec la position de son centre :
    {"name", "department", "latitude", "longitude"}. Seul ce nom part vers le service de l'État. None si aucune
    commune ne lui ressemble assez, ou si le service ne répond pas : la page garde alors son message habituel.
    """
    params = {"q": name, "type": "municipality", "limit": 1}
    try:
        response = requests.get(GEOCODING_URL, params=params, timeout=GEOCODING_TIMEOUT_SECONDS,
                                headers={"User-Agent": "randovango"})
        response.raise_for_status()
        communes = response.json()["features"]
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"Géocodage de l'État sans réponse pour le nom {name!r} : {e}")
        return None
    if not communes or communes[0]["properties"]["score"] < GEOCODING_MIN_SCORE:
        return None
    commune = communes[0]["properties"]
    # GeoJSON écrit la longitude d'abord : [3.0759, 42.5186].
    longitude, latitude = communes[0]["geometry"]["coordinates"]
    # « context » dit « 66, Pyrénées-Orientales, Occitanie » : le département est au milieu. Outre-mer, il n'y a que
    # « 973, Guyane » : le nom qui suit le numéro convient aussi.
    department = commune["context"].split(", ")[1]
    return {"name": commune["name"], "department": department, "latitude": latitude, "longitude": longitude}


# LA COMMUNE D'UNE ADRESSE (supervision, 8 et 12 novembre 2026) : ce qui suit le code postal, « 29730 Guilvinec ».
# Un service se range par la commune de son adresse, même quand ce n'est pas une ville de l'appli (le Carrefour de
# Guilvinec) : c'est aussi ce qu'un voyageur donnera en signalant un service.
ADDRESS_TOWN = re.compile(r"\b(\d{5})\s+([^,]+?)\s*$")


def address_town(address: str | None) -> str | None:
    """La commune d'une adresse « Quai Neuf, 29680 Roscoff » : ce qui suit le code postal."""
    match = ADDRESS_TOWN.search(address or "")
    return match.group(2) if match else None


# Le résultat est gardé en mémoire (lru_cache) : ranger les spots compare les mêmes noms de communes des millions de fois.
@lru_cache(maxsize=20_000)
def town_key(town: str | None) -> str:
    """« Île-de-Batz », « ile de batz » et « ILE-DE-BATZ » sont la même commune."""
    plain = unicodedata.normalize("NFKD", town or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[-'’]", " ", plain).lower().split())


def town_choices(addresses: list, cities: list) -> tuple:
    """
    Ce que la recherche de ville de la supervision propose, tiré des adresses :
        ({city["id"]: [codes postaux]} des villes de l'appli (cities : id, name, commune facultative),
         [{"nom": « Guilvinec », "codes": ["29730"]}] des communes qui ne sont pas des villes de l'appli, triées).
    Les codes postaux permettent de chercher « 29730 ». Deux villes du même nom reçoivent chacune les leurs
    (namesake_of_postcode) ; il faut pour cela leur code INSEE (cities : insee, facultatif).
    """
    cities_of = {}
    for city in cities:
        for key in {town_key(city["name"]), town_key(city_commune(city))}:
            cities_of.setdefault(key, []).append(city)
    city_codes, towns = {}, {}
    for address in addresses:
        match = ADDRESS_TOWN.search(address or "")
        if not match:
            continue
        code, town = match.groups()
        key = town_key(town)
        if key in cities_of:
            city = namesake_of_postcode(cities_of[key], code)
            if city:
                city_codes.setdefault(city["id"], set()).add(code)
        else:
            towns.setdefault(key, {"nom": town, "codes": set()})["codes"].add(code)
    return ({city_id: sorted(codes) for city_id, codes in city_codes.items()},
            [{"nom": town["nom"], "codes": sorted(town["codes"])} for _, town in sorted(towns.items())])


# DEUX VILLES DU MÊME NOM (28 décembre 2026) : la base a deux Beaumont (Haute-Savoie, Puy-de-Dôme), deux Saillans (Drôme,
# Gironde) et deux Saint-Aignan (Gironde, Morbihan). Un nom ne suffit donc pas à désigner une ville : la supervision la
# désigne par son identifiant, et montre son département quand une autre porte le même nom.


def namesake_of_postcode(cities: list, postcode: str) -> dict | None:
    """
    Parmi des villes du même nom, celle de ce code postal : 56480 va au Saint-Aignan du Morbihan (INSEE 56203), car les
    deux codes commencent par le département. Une ville seule à porter son nom est rendue sans autre question ; None
    quand aucune des villes n'est dans ce département.
    """
    if len(cities) == 1:
        return cities[0]
    return next((city for city in cities if (city.get("insee") or "")[:2] == postcode[:2]), None)


def namesake_departments(cities: list) -> dict:
    """{identifiant : département} des villes qui partagent leur nom avec une autre ; les autres villes n'y sont pas."""
    counts = Counter(town_key(city["name"]) for city in cities)
    return {city["id"]: city.get("department") or "" for city in cities if counts[town_key(city["name"])] > 1}


def city_label(city: dict, departments: dict) -> str:
    """
    Le nom d'une ville dans la supervision : « Saint-Aignan (Gironde) » quand une autre porte le même nom, sinon
    « Quimper ». departments : ce que rend namesake_departments. La page fait de même (cityLabel, supervision_ville.js).
    """
    department = departments.get(city["id"])
    return f"{city['name']} ({department})" if department else city["name"]


def namesakes(city: dict, cities: list) -> list:
    """Les autres communes qui portent le nom de la commune de cette ville : même nom, autre code INSEE."""
    key = town_key(city_commune(city))
    return [other for other in cities
            if other.get("insee") != city.get("insee") and town_key(city_commune(other)) == key]


def city_commune(city: dict) -> str:
    """La commune d'une ville de la table cities, sinon son nom tant que la commune n'est pas connue."""
    return city.get("commune") or city["name"]


def communes_only(alias: str = "") -> str:
    """
    Le filtre SQL qui ne garde que les communes de la table cities, pas les lieux-dits (issue #184, décision du
    15 novembre 2026). Une ville vient du départ d'une rando : parfois un lieu-dit (Lochrist, au Conquet ; Lilia et
    Tremenac'h, en Plouguerneau). Une commune est une ligne dont le nom est celui de sa commune ; celles qui
    manquaient ont été ajoutées en novembre 2026. Les lieux-dits restent en base pour les anciens voyages.
    MySQL compare sans tenir compte de la casse ni des accents : « Plounéour-Brignogan-plages » est bien sa commune.
    Une ville dont la commune n'est pas encore connue reste gardée : on ne sait pas si c'est un lieu-dit.
    alias : la lettre de la table cities dans une jointure (« c »), pour ne pas confondre avec un autre « name ».
    """
    prefix = f"{alias}." if alias else ""
    return f"({prefix}commune IS NULL OR {prefix}name = {prefix}commune)"


# Les randos rangées dans une ville de la même commune (même code INSEE, donné en paramètre %s) : la rando d'un lieu-dit
# reste proposée depuis sa commune, même quand elle part loin de son centre (Locuon et Ploërdut, issue #184).
# Une commune encore inconnue (insee vide) ne retrouve rien par ce chemin : « insee = NULL » n'est jamais vrai en SQL.
SAME_COMMUNE_HIKES = "city_id IN (SELECT id FROM cities WHERE insee = %s)"


# LE LIEU-DIT DEVIENT SA COMMUNE (issue #184, étape 2). Une adresse venue d'un agent, d'OSM ou de la source des spots
# finit parfois par un lieu-dit : « 29810 Trézien » au lieu de « 29810 Plouarzel ». Tout le code lit la commune après
# le code postal (address_town) : la supervision rangeait alors le service sous « Trézien », et l'étape 4 ne le voyait
# pas depuis Plouarzel. L'adresse est réécrite à la façon de La Poste, le lieu-dit sur sa propre ligne :
# « rue, Trézien, 29810 Plouarzel ». Seul l'État sait quelles communes porte un code postal : geo.api.gouv.fr.
POSTCODE_COMMUNES = {}      # {code postal : [noms officiels de ses communes]}, gardé pour ne demander qu'une fois


def communes_of_postcode(postcode: str, timeout=10) -> list:
    """
    Les noms officiels des communes d'un code postal (29810 : Brélès, Lampaul-Plouarzel, Plouarzel, Ploumoguer).
    Liste vide si l'API ne répond pas ; seule une réponse est gardée, pour réessayer la fois suivante.
    """
    if postcode in POSTCODE_COMMUNES:
        return POSTCODE_COMMUNES[postcode]
    try:
        response = requests.get(COMMUNE_URL, params={"codePostal": postcode, "fields": "nom,code"},
                                timeout=timeout, headers={"User-Agent": "randovango"})
        response.raise_for_status()
        names = [row["nom"] for row in response.json()]
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"geo.api.gouv.fr injoignable pour le code postal {postcode} : {e}")
        return []
    POSTCODE_COMMUNES[postcode] = names
    return names


TOWN_IS_COMMUNE = {}        # {clé d'un nom : est-ce une commune de France ?}, gardé pour ne demander qu'une fois
COMMUNES_READ_ON = None     # le jour où load_communes a lu la liste entière des communes


def load_communes(timeout=10) -> bool:
    """
    Lit en une seule demande toutes les communes de France, avec leurs codes postaux, et les garde en mémoire :
    communes_of_postcode et is_commune_name y trouvent ensuite presque toutes leurs réponses sans réseau. Avant,
    le rafraîchissement des prix faisait plus de 900 demandes, une par code postal ou par nom.
    Rend True si la liste a été lue aujourd'hui (elle n'est alors pas redemandée), False si geo.api.gouv.fr ne répond
    pas. Un seul essai : l'appelant garde alors ses adresses, et la liste sera redemandée au passage suivant.
    """
    global COMMUNES_READ_ON
    if COMMUNES_READ_ON == paris_today():
        return True
    try:
        response = requests.get(COMMUNE_URL, params={"fields": "nom,codesPostaux"}, timeout=timeout,
                                headers={"User-Agent": "randovango"})
        response.raise_for_status()
        communes = response.json()
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"geo.api.gouv.fr injoignable pour la liste des communes : {e}")
        return False
    by_postcode = {}
    for commune in communes:
        TOWN_IS_COMMUNE[spelling_key(commune["nom"])] = True
        for postcode in commune.get("codesPostaux", []):
            by_postcode.setdefault(postcode, []).append(commune["nom"])
    POSTCODE_COMMUNES.update(by_postcode)
    COMMUNES_READ_ON = paris_today()
    return True


def spelling_key(town: str | None) -> str:
    """La clé d'un nom sans casse, accents, traits d'union, apostrophes ni espaces : « Penmarc'h » donne « penmarch »."""
    return town_key(town).replace(" ", "")


def same_spelling(town: str, commune: str) -> bool:
    """« Penmarc'h » et « Penmarch », « PLOUDALMEZEAU » et « Ploudalmézeau » : le même nom autrement écrit."""
    return spelling_key(town) == spelling_key(commune)


LOCALITY_COMMUNES = None    # {clé d'un lieu-dit de la table cities : sa commune}, lu une fois dans la base


def known_locality_commune(town: str) -> str | None:
    """
    La commune d'un lieu-dit que la table cities connaît déjà (Trézien : Plouarzel ; Lochrist : Le Conquet). C'est
    la réponse sûre pour les points que l'État ne place dans aucune commune : un sentier côtier, une cale, posés un peu
    en mer (la reprise du 15 novembre 2026 en laissait 66, tous sur l'un de ces lieux-dits, dont 10 à Trézien).
    """
    global LOCALITY_COMMUNES
    if LOCALITY_COMMUNES is None:
        with MySQLUtils.open_cursor() as (connection, cursor):
            cursor.execute("SELECT name, commune FROM cities WHERE commune IS NOT NULL AND name <> commune")
            LOCALITY_COMMUNES = {spelling_key(name): commune for name, commune in cursor.fetchall()}
    return LOCALITY_COMMUNES.get(spelling_key(town))


def is_commune_name(town: str, timeout=10) -> bool | None:
    """
    Ce nom est-il celui d'une commune de France, au besoin autrement écrit ? Séné l'est, Trézien non. None si l'API
    ne répond pas : on ne sait pas.
    """
    key = spelling_key(town)
    if key in TOWN_IS_COMMUNE:
        return TOWN_IS_COMMUNE[key]
    try:
        response = requests.get(COMMUNE_URL, params={"nom": town, "fields": "nom", "limit": 5},
                                timeout=timeout, headers={"User-Agent": "randovango"})
        response.raise_for_status()
        names = [row["nom"] for row in response.json()]
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"geo.api.gouv.fr injoignable pour le nom {town} : {e}")
        return None
    TOWN_IS_COMMUNE[key] = any(same_spelling(town, name) for name in names)
    return TOWN_IS_COMMUNE[key]


def commune_of_town(postcode: str, town: str, latitude=None, longitude=None) -> str | None:
    """
    Le nom officiel de la commune où se trouve `town`, écrit après le code postal d'une adresse :
        - `town` lui-même, s'il est une commune de ce code postal (au besoin, autrement écrit) ;
        - sinon la commune connue de ce lieu-dit dans la table cities (Trézien : Plouarzel), si elle porte ce code ;
        - sinon la seule commune du code postal (29160 Morgat : Crozon et Lanvéoc, il faut la position) ;
        - sinon celle des communes du code postal qui contient la position du lieu.
    None si on ne sait pas : l'adresse est alors laissée telle quelle. C'est aussi le cas d'une vraie commune écrite
    avec le code postal d'une autre : « 56000 Séné » n'est pas un lieu-dit de Vannes, c'est le code qui est faux
    (essai de la reprise, 15 novembre 2026 : Séné, Vannes, La Feuillée, Fouesnant).
    """
    communes = communes_of_postcode(postcode)
    if not communes:
        return None
    official = next((commune for commune in communes if same_spelling(town, commune)), None)
    if official:
        return official
    # Le lieu-dit connu passe avant la vérification du nom : Argenton, lieu-dit de Landunvez (29840), est aussi le nom
    # d'une commune du Lot-et-Garonne, et ses 9 services restaient sinon à « 29840 Argenton ».
    known = known_locality_commune(town)
    if known in communes:
        return known
    if is_commune_name(town) is not False:
        return None
    if len(communes) == 1:
        return communes[0]
    if latitude is None or longitude is None:
        return None
    commune, _ = get_commune_from_coordinates(latitude, longitude)
    return commune if commune in communes else None


def written_with_commune(address: str, commune: str) -> str:
    """
    L'adresse réécrite avec cette commune après le code postal, et l'ancien nom sur sa propre ligne s'il désigne un autre
    lieu : « 553 Korejoù, 29880 Tremenac'h » et Plouguerneau donnent « 553 Korejoù, Tremenac'h, 29880 Plouguerneau ».
    Aucune demande au réseau. Une adresse sans code postal, ou déjà écrite ainsi, est rendue telle quelle.
    """
    match = ADDRESS_TOWN.search(address)
    if not match or match.group(2) == commune:
        return address
    postcode, town = match.groups()
    street = address[:match.start()].rstrip(" ,")
    locality = "" if same_spelling(town, commune) else f"{town}, "
    return f"{street}, {locality}{postcode} {commune}" if street else f"{locality}{postcode} {commune}"


def address_with_commune(address: str | None, latitude=None, longitude=None) -> str | None:
    """
    L'adresse avec la commune après le code postal : « 553 Korejoù, 29880 Tremenac'h » devient « 553 Korejoù,
    Tremenac'h, 29880 Plouguerneau ». Une commune autrement écrite prend son nom officiel (« 29760 Penmarch »).
    Une adresse sans code postal, déjà juste, ou dont la commune reste inconnue, est rendue telle quelle.
    """
    match = ADDRESS_TOWN.search(address or "")
    if not match:
        return address
    postcode, town = match.groups()
    commune = commune_of_town(postcode, town, latitude, longitude)
    return written_with_commune(address, commune) if commune else address


BAN_URL = "https://api-adresse.data.gouv.fr/search/"
BAN_MIN_SCORE = 0.5


def geocode_address_ban(address, latitude=None, longitude=None, timeout=5, min_score=BAN_MIN_SCORE):
    """
    Géocodage d'une adresse postale française par la Base Adresse Nationale
    (api-adresse.data.gouv.fr, publique et gratuite), précise au numéro de rue.
    Le point (latitude, longitude), s'il est donné, départage les rues homonymes.
    Renvoie (latitude, longitude), ou None si l'adresse n'est pas reconnue au
    moins à la rue ou si l'API ne répond pas (on ne bloque jamais l'appelant).
    """
    params = {"q": address, "limit": 1}
    if latitude is not None and longitude is not None:
        params |= {"lat": latitude, "lon": longitude}
    try:
        response = requests.get(BAN_URL, params=params, timeout=timeout)
        response.raise_for_status()
        features = response.json().get("features") or []
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"BAN injoignable pour « {address} » : {e}")
        return None
    if not features:
        return None
    properties = features[0]["properties"]
    if properties.get("type") not in ("housenumber", "street") or properties.get("score", 0) < min_score:
        return None
    found_longitude, found_latitude = features[0]["geometry"]["coordinates"]
    return found_latitude, found_longitude


if __name__ == "__main__":
    # Exemple : Brest, 10 km
    # lat, lon, dist = 48.3904, -4.4861, 10
    lat, lon, dist = 43.2747, 5.44028, 10
    bbox = get_bounding_box(lat, lon, dist)
    print(f"BBOX pour ({lat}, {lon}) sur {dist} km : {bbox}")

LOCALITY_MIN_SCORE = 0.9


def geocode_locality_ban(address, latitude=None, longitude=None, timeout=5):
    """
    Le lieu-dit d'une adresse de campagne (« Lieu-dit Le Lannou, 29217 Plougonvelin ») par la Base Adresse Nationale :
    le centre du hameau, assez précis pour une ferme ou une crêperie isolée. À part de geocode_address_ban, qui reste
    précise à la rue pour les spots : seuls les lieux des agents s'en servent, et seulement en second essai (7 novembre
    2026 : la Biscuiterie de la Pointe Saint-Mathieu et le Potager de Saint-Mathieu restaient « position introuvable »).
    Renvoie (latitude, longitude), ou None si la BAN ne trouve pas un lieu-dit avec un score d'au moins 0,9.
    """
    # « Lieu-dit Le Lannou » fait chuter le score de la BAN : le mot n'appartient pas au nom du lieu-dit.
    query = re.sub(r"^\s*(lieu[- ]?dit|ld)\s+", "", address, flags=re.I)
    params = {"q": query, "limit": 1, "type": "locality"}
    if latitude is not None and longitude is not None:
        params |= {"lat": latitude, "lon": longitude}
    try:
        response = requests.get(BAN_URL, params=params, timeout=timeout)
        response.raise_for_status()
        features = response.json().get("features") or []
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"BAN injoignable pour « {address} » : {e}")
        return None
    if not features or features[0]["properties"].get("score", 0) < LOCALITY_MIN_SCORE:
        return None
    found_longitude, found_latitude = features[0]["geometry"]["coordinates"]
    return found_latitude, found_longitude


SURE_SCORE = 0.8
WAY_WORDS = ("rue", "avenue", "boulevard", "route", "chemin", "impasse", "allee", "allée", "place", "quai", "square")


def geocode_sure_address_ban(address, latitude=None, longitude=None, timeout=5):
    """
    La même recherche que geocode_address_ban, mais gardée seulement si la Base Adresse est sûre d'elle (score d'au moins
    0,8). Pour un deuxième essai sur une adresse raccourcie : entre 0,5 et 0,6, elle rend une autre rue (« Halles
    Saint-Martin » -> « rue des Halles Saint-Louis », « Front de mer » -> « rue de Coat-Mez », essai du 11 novembre 2026).
    """
    return geocode_address_ban(address, latitude, longitude, timeout, min_score=SURE_SCORE)


def geocode_way_ban(address, latitude=None, longitude=None, timeout=5):
    """
    Une rue que la Base Adresse range parmi les lieux-dits : « 6 rue Jacques Rueff, 56000 Vannes » revient en « locality »
    nommée « Rue Jacques Rueff », score 0,83, et était refusée (Les Gaillards et Tablapizza, restés « position
    introuvable », 11 novembre 2026). Acceptée seulement si l'adresse commence par un numéro, si le lieu-dit rendu porte un
    nom de rue, et si le score atteint SURE_SCORE.
    """
    if not re.match(r"\s*\d", address or ""):
        return None
    params = {"q": address, "limit": 1}
    if latitude is not None and longitude is not None:
        params |= {"lat": latitude, "lon": longitude}
    try:
        response = requests.get(BAN_URL, params=params, timeout=timeout)
        response.raise_for_status()
        features = response.json().get("features") or []
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"BAN injoignable pour « {address} » : {e}")
        return None
    if not features:
        return None
    properties = features[0]["properties"]
    name = (properties.get("name") or "").strip().lower()
    if properties.get("type") != "locality" or properties.get("score", 0) < SURE_SCORE or not name.startswith(WAY_WORDS):
        return None
    found_longitude, found_latitude = features[0]["geometry"]["coordinates"]
    return found_latitude, found_longitude
