from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from api.dependencies import get_current_traveller, require_plan_owner
from api.rate_limit import (COMMUNE_SEARCH_LIMIT, COMMUNE_SEARCH_MESSAGE, CREATE_PLAN_LIMIT, CREATE_PLAN_MESSAGE,
                            DAY_CHOICE_MESSAGE, DAY_CITY_LIMIT,
                            METEO_REFRESH_LIMIT, METEO_REFRESH_MESSAGE, limiter)
from api.trip_limits import (DEFAULT_RADIUS_KM, check_day_in_trip, check_meteo_window, check_radius,
                              check_trip_duration)
from utils.logger_util import LoggerUtil
from utils.db_utils import MySQLUtils
from etl.etl_meteo import run_meteo_etl
from etl.etl_carburants import refresh_prices
from etl.load.load_carburants import prices_read_at
from etl.etl_pharmacies import refresh_pharmacies
from etl.load.load_pharmacies import pharmacies_read_at
from api.models.cities import CityList, Commune
from api.models.trip_days import DayCity
from utils.meteo_utils import meteo_code_to_picto
from utils.service_utils import POI_FRONTEND_CATEGORY_MAP
from utils.display_utils import enrich_meteo_forecasts, city_stats_labels
from utils.geo_utils import communes_only, find_commune_by_name
from services.pepite_service import start_zone_search
from services.plan_service import owner_columns, set_day_city
from services.trip_meteo_service import trip_meteo
from typing import List
from datetime import datetime, timedelta, date
import time
import threading
from utils.paris_time import paris_today

router = APIRouter()
logger = LoggerUtil.get_logger("router")

# Verrou pour empêcher plusieurs rafraîchissements météo globaux en parallèle
meteo_refresh_lock = threading.Lock()
meteo_refresh_in_progress = False


# L'ORDRE DU TOUR MÉTÉO (issue #367)
# Le tour de toutes les villes dure environ une demi-heure (782 villes, 2 secondes entre deux appels). Les villes que
# les voyageurs ont choisies passent donc en premier : d'abord celles des voyages pas encore finis, puis les plus
# choisies, puis toutes les autres, dans l'ordre de la table.
# Un voyage passe par sa ville de départ (trip_plans.city_id) et par la ville de chacun de ses jours (trip_days.city_id).
# UNION, et non UNION ALL, retire les doublons : une ville vue à plusieurs jours d'un même voyage compte une seule fois.
TRIP_CITIES_QUERY = """
    SELECT tp.id AS plan_id, tp.city_id, tp.start_date, tp.duration_days FROM trip_plans tp
    UNION
    SELECT tp.id, td.city_id, tp.start_date, tp.duration_days
    FROM trip_days td JOIN trip_plans tp ON tp.id = td.trip_plan_id
    WHERE td.city_id IS NOT NULL
"""


def trip_last_day(start_date, duration_days) -> date:
    """Le dernier jour d'un voyage : un voyage de 3 jours qui part le 1er finit le 3."""
    return start_date + timedelta(days=duration_days - 1)


def order_cities_for_meteo(cities, trip_cities, today) -> list:
    """
    Range les villes pour le tour météo : celles des voyages pas encore finis d'abord, puis les plus choisies
    (le nombre de voyages qui passent par elles), puis les autres. À égalité, l'ordre de la table est gardé.
    """
    upcoming, choices = set(), {}
    for row in trip_cities:
        choices[row["city_id"]] = choices.get(row["city_id"], 0) + 1
        if trip_last_day(row["start_date"], row["duration_days"]) >= today:
            upcoming.add(row["city_id"])
    # sorted garde l'ordre d'origine à égalité ; False (ville d'un voyage à venir) passe avant True.
    return sorted(cities, key=lambda city: (city["id"] not in upcoming, -choices.get(city["id"], 0)))


def refresh_all_cities_meteo_background():
    """Rafraîchit la météo de toutes les villes en arrière-plan (thread séparé, non bloquant), celles des voyageurs d'abord."""
    global meteo_refresh_in_progress
    try:
        # « with » : la connexion se ferme à la sortie du bloc, même si la requête échoue (issue #206).
        # Elle est rendue avant la boucle météo, qui dure plusieurs minutes.
        with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
            cursor.execute("SELECT id, name, latitude, longitude FROM cities")
            cities = cursor.fetchall()
            cursor.execute(TRIP_CITIES_QUERY)
            trip_cities = cursor.fetchall()
        cities = order_cities_for_meteo(cities, trip_cities, paris_today())

        logger.info(f"[METEO-BG] Début du rafraîchissement météo en arrière-plan pour {len(cities)} villes")
        for idx, city in enumerate(cities):
            try:
                logger.info(f"[METEO-BG] Lancement ETL météo pour la ville : {city['name']} ({idx + 1}/{len(cities)})")
                run_meteo_etl(city)
                if idx < len(cities) - 1:
                    time.sleep(2)
            except Exception as e:
                logger.error(f"[METEO-BG] Erreur ETL météo pour {city['name']}: {e}")
        logger.info("[METEO-BG] Rafraîchissement météo en arrière-plan terminé")
    finally:
        with meteo_refresh_lock:
            meteo_refresh_in_progress = False

# LES PRIX DES CARBURANTS DU JOUR (décision du 11 novembre 2026)
# Au début d'un voyage, comme la météo : si les prix de toutes les stations n'ont pas encore été relus aujourd'hui,
# refresh_prices relit le fichier national de l'État dans un fil à part (gratuit, quelques secondes, sans Overpass).
# Les stations apparues dans ce fichier près d'une ville de l'application sont ajoutées au même moment.
# La page ne l'attend pas, et un échec la laisse intacte : les anciens prix restent affichés, avec leur date.
# La date vient de sources.lu_le, pas des stations : une station absente du fichier garde sa date ancienne, et une
# commune chargée le matin a des stations du jour sans que les autres soient relues.
# Après un échec, on attend FUEL_RETRY_MINUTES avant de réessayer, pour ne pas relancer le téléchargement à chaque page.
FUEL_RETRY_MINUTES = 60
fuel_refresh_lock = threading.Lock()
fuel_refresh_in_progress = False
fuel_refresh_failed_at = None


def fuel_prices_are_fresh(read_at, today: date) -> bool:
    """Vrai si le dernier rafraîchissement national des prix date d'aujourd'hui (même horloge que l'écriture)."""
    return read_at is not None and read_at.date() == today


def refresh_fuel_prices_background():
    """Rafraîchit les prix de toutes les stations en arrière-plan. Un échec est noté, jamais remonté."""
    global fuel_refresh_in_progress, fuel_refresh_failed_at
    failed = False
    try:
        logger.info("[CARBURANTS-BG] Début du rafraîchissement des prix")
        loaded = refresh_prices()
        if loaded is None:
            failed = True
            logger.error("[CARBURANTS-BG] Fichier de l'État illisible : les anciens prix restent")
        else:
            logger.info(f"[CARBURANTS-BG] Prix rafraîchis pour {loaded} stations")
    except Exception as e:
        failed = True
        logger.error(f"[CARBURANTS-BG] Échec du rafraîchissement des prix, les anciens restent : {e}")
    finally:
        with fuel_refresh_lock:
            fuel_refresh_in_progress = False
            fuel_refresh_failed_at = datetime.now() if failed else None


def start_fuel_prices_refresh() -> bool:
    """Lance le rafraîchissement des prix s'il le faut. Vrai s'il est lancé. Ne lève jamais d'erreur."""
    global fuel_refresh_in_progress
    now = datetime.now()
    try:
        if fuel_prices_are_fresh(prices_read_at(), now.date()):
            return False
    except Exception as e:
        logger.error(f"[CARBURANTS-BG] Date du dernier rafraîchissement illisible, rien n'est lancé : {e}")
        return False
    with fuel_refresh_lock:
        if fuel_refresh_in_progress:
            return False
        if fuel_refresh_failed_at and now - fuel_refresh_failed_at < timedelta(minutes=FUEL_RETRY_MINUTES):
            return False
        fuel_refresh_in_progress = True
    threading.Thread(target=refresh_fuel_prices_background, daemon=True).start()
    return True


# LES PHARMACIES DU JOUR (carte #241)
# Même règle que les prix des carburants : au début d'un voyage, si FINESS n'a pas encore été relu aujourd'hui,
# refresh_pharmacies le relit dans un fil à part (gratuit, 52 Mo, quelques secondes) et repasse toutes les villes.
# Une pharmacie fermée dans FINESS est ainsi masquée au plus tard un jour après sa fermeture, une pharmacie qui ouvre
# est ajoutée. La page ne l'attend pas, et un échec la laisse intacte : les pharmacies déjà en base restent montrées.
# La date vient de sources.lu_le de la source finess. Après un échec, on attend PHARMACY_RETRY_MINUTES.
PHARMACY_RETRY_MINUTES = 60
pharmacy_refresh_lock = threading.Lock()
pharmacy_refresh_in_progress = False
pharmacy_refresh_failed_at = None


def pharmacies_are_fresh(read_at, today: date) -> bool:
    """Vrai si FINESS a déjà été relu en entier aujourd'hui."""
    return read_at is not None and read_at.date() == today


def refresh_pharmacies_background():
    """Relit FINESS et repasse toutes les villes, en arrière-plan. Un échec est noté, jamais remonté."""
    global pharmacy_refresh_in_progress, pharmacy_refresh_failed_at
    failed = False
    try:
        logger.info("[PHARMACIES-BG] Début de la relecture de FINESS")
        loaded = refresh_pharmacies()
        if loaded is None:
            failed = True
            logger.error("[PHARMACIES-BG] Fichier FINESS illisible : les pharmacies déjà en base restent")
        else:
            logger.info(f"[PHARMACIES-BG] FINESS relu : {loaded} pharmacies repassées")
    except Exception as e:
        failed = True
        logger.error(f"[PHARMACIES-BG] Échec de la relecture de FINESS, les pharmacies déjà en base restent : {e}")
    finally:
        with pharmacy_refresh_lock:
            pharmacy_refresh_in_progress = False
            pharmacy_refresh_failed_at = datetime.now() if failed else None


def start_pharmacies_refresh() -> bool:
    """Lance la relecture de FINESS s'il le faut. Vrai si elle est lancée. Ne lève jamais d'erreur."""
    global pharmacy_refresh_in_progress
    now = datetime.now()
    try:
        if pharmacies_are_fresh(pharmacies_read_at(), now.date()):
            return False
    except Exception as e:
        logger.error(f"[PHARMACIES-BG] Date de la dernière relecture illisible, rien n'est lancé : {e}")
        return False
    with pharmacy_refresh_lock:
        if pharmacy_refresh_in_progress:
            return False
        if pharmacy_refresh_failed_at and now - pharmacy_refresh_failed_at < timedelta(minutes=PHARMACY_RETRY_MINUTES):
            return False
        pharmacy_refresh_in_progress = True
    threading.Thread(target=refresh_pharmacies_background, daemon=True).start()
    return True


# COMPTER VITE AUTOUR DE CHAQUE VILLE (issue #598)
# Le 29 décembre 2026, les trois comptages prenaient 3,8 secondes pour 1 310 villes. Trois causes, trois remèdes :
#   - un OR empêchait MySQL de se servir de l'index des positions des randos : il comparait chaque ville à toutes les
#     randos. Deux recherches séparées, réunies par UNION, ont chacune leur index ;
#   - les bords du carré (un cosinus) étaient recalculés pour chaque service comparé, près de deux millions de fois.
#     CITY_ZONES les calcule une fois par ville ;
#   - MySQL lisait la ligne entière de chaque service pour savoir s'il est montré, avant de savoir s'il est près
#     d'une ville. La requête cherche d'abord ce qui est près, puis garde ce qui est montré.
# NO_MERGE est une consigne donnée à MySQL : « fais cette étape à part ». Sans elle, il fond les étapes en une seule
# requête et refait les calculs à chaque ligne. Elle change la vitesse, jamais le résultat.

# Le carré autour de chaque ville. Paramètre : 4 fois la distance, en degrés de latitude. Celle en longitude dépend de
# la latitude de la ville (le cosinus) : plus on va vers le nord, plus les degrés de longitude sont serrés.
CITY_ZONES = """
    zones AS (
        SELECT id AS city_id,
               latitude - %s AS lat_min, latitude + %s AS lat_max,
               longitude - (%s / COS(RADIANS(latitude))) AS lon_min,
               longitude + (%s / COS(RADIANS(latitude))) AS lon_max
        FROM cities
    )
"""

# Les randos comptées sont celles que l'étape 2 proposera (step2.get_hikes) : près de la ville, ou rangées dans une
# ville de la même commune (la rando de Locuon, à 6 km du centre de Ploërdut, issue #184).
# Ne pas réunir les deux recherches par un OR, même si c'est plus court : la requête passerait de 0,02 à 1,75 seconde.
# UNION, et non UNION ALL, retire les doublons : une rando à la fois proche et de la même commune compte une seule fois.
HIKES_BY_CITY_QUERY = f"""
    WITH {CITY_ZONES}
    SELECT city_id, COUNT(*) AS cnt
    FROM (
        SELECT /*+ NO_MERGE(z) */ z.city_id, h.id
        FROM zones z
        JOIN hikes h ON h.start_latitude BETWEEN z.lat_min AND z.lat_max
                    AND h.start_longitude BETWEEN z.lon_min AND z.lon_max
        UNION
        SELECT c.id, h.id
        FROM cities c
        JOIN cities same_commune ON same_commune.insee = c.insee
        JOIN hikes h ON h.city_id = same_commune.id
    ) AS city_hikes
    GROUP BY city_id
"""

SPOTS_BY_CITY_QUERY = f"""
    WITH {CITY_ZONES}
    SELECT /*+ NO_MERGE(z) */ z.city_id, COUNT(*) AS cnt
    FROM zones z
    JOIN spots s ON s.latitude BETWEEN z.lat_min AND z.lat_max
                AND s.longitude BETWEEN z.lon_min AND z.lon_max
    GROUP BY z.city_id
"""

# Services : seulement ceux que l'étape 4 montre, c'est-à-dire non masqués et d'une catégorie affichée
# (même règle que POI_FRONTEND_CATEGORY_MAP). DISTINCT : un service rangé dans deux catégories compte une seule fois.
SHOWN_CATEGORIES = tuple(POI_FRONTEND_CATEGORY_MAP)
POI_BY_CITY_QUERY = f"""
    WITH {CITY_ZONES},
    near_poi AS (
        SELECT /*+ NO_MERGE(z) */ z.city_id, p.id AS poi_id
        FROM zones z
        JOIN poi p ON p.latitude BETWEEN z.lat_min AND z.lat_max
                  AND p.longitude BETWEEN z.lon_min AND z.lon_max
    ),
    shown_poi AS (
        SELECT DISTINCT p.id AS poi_id
        FROM poi p
        JOIN poi_service ps ON ps.poi_id = p.id
        JOIN services s ON s.id = ps.service_id
        WHERE p.masque = 0 AND s.category IN ({", ".join(["%s"] * len(SHOWN_CATEGORIES))})
    )
    SELECT /*+ NO_MERGE(near_poi) NO_MERGE(shown_poi) */ near_poi.city_id, COUNT(*) AS cnt
    FROM near_poi
    JOIN shown_poi ON shown_poi.poi_id = near_poi.poi_id
    GROUP BY near_poi.city_id
"""


def get_all_city_stats(cursor, cities, distance_km=5):
    """
    Compte les randos, les spots et les services autour de TOUTES les villes, en trois requêtes (une par sorte) :
    leur nombre ne dépend pas du nombre de villes. Rien n'est gardé en mémoire, les chiffres sont ceux de la base.
    Retourne un dict {city_id: {"hikes", "spots", "poi"}}.
    """
    stats = {city["id"]: {"hikes": 0, "spots": 0, "poi": 0} for city in cities}
    if not stats:
        return stats

    # Un degré de latitude fait 111,32 km partout.
    zone_params = (distance_km / 111.32,) * 4
    counts = [("hikes", HIKES_BY_CITY_QUERY, zone_params),
              ("spots", SPOTS_BY_CITY_QUERY, zone_params),
              ("poi", POI_BY_CITY_QUERY, zone_params + SHOWN_CATEGORIES)]
    for kind, query, params in counts:
        cursor.execute(query, params)
        for row in cursor.fetchall():
            # Les requêtes comptent aussi autour des lieux-dits, que la liste ne propose pas.
            if row["city_id"] in stats:
                stats[row["city_id"]][kind] = row["cnt"]
    return stats


@router.get("/cities/bounds", summary="Le rectangle qui englobe toutes les villes disponibles.")
def get_cities_bounds():
    """
    Les latitudes et longitudes les plus petites et les plus grandes de toutes les villes en base. La page s'en sert
    pour limiter la carte à la zone couverte. Le rectangle est calculé à chaque appel : il suit l'ajout de villes.
    """
    # « with » : la connexion se ferme à la sortie du bloc, même si la requête échoue (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        cursor.execute("""
            SELECT MIN(latitude) AS min_lat, MAX(latitude) AS max_lat,
                   MIN(longitude) AS min_lon, MAX(longitude) AS max_lon
            FROM cities
        """)
        return cursor.fetchone()


@router.get("/commune", response_model=Commune | None, summary="Où se trouve une commune, même absente de l'application.")
# Chaque appel interroge un service de l'État : plafonné par voyageur (docs/plafonds.md).
@limiter.limit(COMMUNE_SEARCH_LIMIT, error_message=COMMUNE_SEARCH_MESSAGE)
def get_commune(
    request: Request,
    name: str = Query(..., min_length=3, max_length=100, description="Nom de la commune, même un peu mal écrit"),
):
    """
    La commune de France qui porte ce nom, avec son département et la position de son centre. La page l'appelle quand
    la ville tapée n'est pas dans sa liste, pour proposer les villes disponibles autour (Collioure : Argelès-sur-Mer).

    `null` si aucune commune ne ressemble à ce nom, ou si le service de l'État ne répond pas en 3 secondes.
    Au-delà de 60 demandes par heure pour un voyageur : 429.
    """
    # Une route « def », et non « async def » : elle attend le service de l'État sans bloquer les autres pages.
    return find_commune_by_name(name)


# LES COMMUNES SEULEMENT (issue #184, décision du 15 novembre 2026). Ranger les services et les spots sous le nom d'un
# lieu-dit en perdait : la station Carrefour de Plouguerneau était introuvable, Plouguerneau n'existant que sous Lilia
# et Tremenac'h. « Où pars-tu » ne propose donc plus que les communes (geo_utils.communes_only). Les randos d'un
# lieu-dit sortent depuis sa commune : l'étape 2 cherche les randos autour du point de départ, pas par ville.


def load_communes(cursor) -> list:
    """Les villes que « Où pars-tu » propose : les communes, sans les lieux-dits, par ordre alphabétique."""
    cursor.execute(f"""
        SELECT id, name, department, region, country, latitude, longitude FROM cities
        WHERE {communes_only()} ORDER BY name ASC
    """)
    return cursor.fetchall()


@router.get("/cities", response_model=List[CityList], summary="La liste des villes, avec leurs chiffres et leur météo.")
def get_ville_list(
    request: Request,
    distance_km: float = Query(DEFAULT_RADIUS_KM, description="Rayon de recherche en km (25 au plus)")
):
    """
    Les villes de « Où pars-tu » : les communes, sans les lieux-dits, par ordre alphabétique. Chacune vient avec le
    nombre de randos, de spots et de services autour d'elle (`stats`) et sa météo à partir d'aujourd'hui.

    Si la météo, les prix des carburants ou les pharmacies ne sont plus à jour, leur mise à jour part à côté : la
    réponse ne l'attend pas et donne ce qui est déjà en base.
    """
    # Une route « def », et non « async def » (issue #342, même piège que les issues #328 et #367) : elle lit MySQL avec
    # une bibliothèque qui ne rend pas la main pendant la lecture (1,2 seconde mesurée le 27 novembre 2026). En
    # « async def », tout le serveur attendait avec elle : deux voyageurs qui ouvraient la page s'attendaient, et les
    # autres pages aussi. Une route « def », FastAPI la fait tourner à part, et les autres requêtes sont servies.
    check_radius(distance_km)   # avant toute lecture en base (issue #263)
    # « with » : la connexion se ferme à la sortie du bloc, même si une requête échoue (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        # Vérification si les données météo J+6 existent (7 jours de prévisions : J+0 à J+6)
        date_j6 = paris_today() + timedelta(days=6)
        cursor.execute("SELECT COUNT(*) as count FROM weather WHERE date >= %s", (date_j6,))
        result = cursor.fetchone()
        meteo_j7_exists = result['count'] > 0

        # Si les données J+6 n'existent pas, lancer l'ETL météo pour toutes les villes en arrière-plan
        # (non bloquant : la requête répond avec les données déjà en base pendant que le rafraîchissement se fait)
        if not meteo_j7_exists:
            global meteo_refresh_in_progress
            with meteo_refresh_lock:
                already_running = meteo_refresh_in_progress
                if not already_running:
                    meteo_refresh_in_progress = True
            if not already_running:
                logger.info("Lancement de l'ETL météo en arrière-plan pour toutes les villes...")
                threading.Thread(target=refresh_all_cities_meteo_background, daemon=True).start()
            else:
                logger.info("Rafraîchissement météo déjà en cours en arrière-plan.")

        # Les prix des carburants du jour, en arrière-plan aussi (voir start_fuel_prices_refresh).
        start_fuel_prices_refresh()
        # Les pharmacies du jour (fermetures et ouvertures de FINESS), en arrière-plan aussi (voir start_pharmacies_refresh).
        start_pharmacies_refresh()

        cities = load_communes(cursor)

        # Stats de toutes les villes en une poignée de requêtes agrégées (voir get_all_city_stats)
        # au lieu d'une boucle de 6 requêtes par ville.
        all_stats = get_all_city_stats(cursor, cities, distance_km)

        # Météo de toutes les villes en une seule requête, regroupée ensuite par ville en Python.
        city_ids = [c["id"] for c in cities]
        meteo_by_city = {cid: [] for cid in city_ids}
        if city_ids:
            placeholders = ",".join(["%s"] * len(city_ids))
            cursor.execute(
                f"SELECT * FROM weather WHERE city_id IN ({placeholders}) AND DATE >= %s ORDER BY city_id, date ASC",
                (*city_ids, paris_today())
            )
            for m in cursor.fetchall():
                meteo_by_city[m["city_id"]].append({
                    "date": m["date"],
                    "temp_max": m["temp_max_c"],
                    "temp_min": m["temp_min_c"],
                    "weather_code": m["weather_code"],
                    "picto": meteo_code_to_picto(m["weather_code"]),
                    "precipitation_sum": m.get("precipitation_mm", 0.0),
                    "wind_speed_max": m.get("wind_max_kmh", 0.0)
                })

        # Champs prêts à afficher (libellés des stats, entêtes et conseils météo)
        # calculés en Python : le frontend n'a plus qu'à les insérer dans la page.
        for row in cities:
            row["stats"] = all_stats[row["id"]]
            row["stats_labels"] = city_stats_labels(all_stats[row["id"]])
            row["meteo"] = enrich_meteo_forecasts(meteo_by_city[row["id"]], paris_today())

    return cities


# Le message d'une création de voyage qui plante (issue #377) : le texte de l'erreur reste dans le journal du serveur.
CREATE_PLAN_FAILED_MESSAGE = "Ton voyage n'a pas pu être créé. Réessaie dans quelques instants."


@router.post("/create_plan", summary="Crée un voyage aux jours vides (le propriétaire est lu dans le jeton).")
# La ville choisie lance les recherches de Vany (carte #21).
@limiter.limit(CREATE_PLAN_LIMIT, error_message=CREATE_PLAN_MESSAGE)
def create_plan(
    request: Request,
    city_id: int = Body(...),
    duration_days: int = Body(...),
    start_date: date = Body(None),
    traveller: dict = Depends(get_current_traveller),
):
    """
    Crée un voyage au départ d'une ville, avec un jour vide par jour de voyage, et rend son numéro (`plan_id`). Il
    appartient au voyageur du jeton, compte ou invité. Sans `start_date`, il part aujourd'hui. Vany commence aussitôt
    à chercher ses pépites autour de la ville, sans faire attendre la réponse.

    Un voyage dure de 1 à 7 jours : une durée plus courte est refusée (400), comme une ville inconnue ; au-delà de 7 jours,
    422. Un voyageur crée un voyage par jour ; au-delà, 429.
    """
    # Le propriétaire du plan vient du jeton du cookie, jamais du corps de la requête (carte #104) :
    # avant, le navigateur envoyait lui-même user_id ou user_token, et pouvait créer un plan au nom
    # d'un autre. Un compte possède le plan par son user_id, un invité par son identifiant invité.
    user_id_to_insert, user_token_to_insert = owner_columns(traveller)
    # Garde-fous : une durée valide et une ville qui existe réellement. Sans ces
    # contrôles, une ville absente déclenche une violation de contrainte FK que
    # l'on renvoyait en 500 opaque au frontend (« Erreur lors de la création du
    # plan : 500 »). On préfère un 400 explicite et actionnable.
    if duration_days is None or duration_days < 1:
        raise HTTPException(status_code=400, detail="La durée du séjour doit être d'au moins 1 jour.")
    # Et 7 jours au plus, ceux de l'offre gratuite : sinon une seule requête écrirait des milliers de jours (issue #263).
    check_trip_duration(duration_days)
    try:
        # « with » : la connexion se ferme à la sortie du bloc, même si une requête échoue (issue #206).
        with MySQLUtils.open_cursor() as (cnx, cursor):
            cursor.execute("SELECT 1 FROM cities WHERE id = %s", (city_id,))
            if cursor.fetchone() is None:
                raise HTTPException(status_code=400, detail=f"Ville introuvable (id={city_id}). Choisis une ville dans la liste.")
            try:
                plan_id = insert_plan_with_days(cursor, start_date or paris_today(), duration_days, city_id,
                                                user_token_to_insert, user_id_to_insert)
                cnx.commit()
            except Exception:
                # Une écriture a échoué : on annule le plan à moitié écrit, avant que le with ferme la connexion.
                cnx.rollback()
                raise
        # La ville est choisie : Vany commence à chercher ses pépites
        # pendant que l'utilisateur choisit sa rando et son spot.
        start_zone_search(plan_id, 1)
        return {"plan_id": plan_id, "message": "Plan créé avec succès."}
    except HTTPException:
        # Erreur client déjà formée (ville introuvable, etc.) : la laisser passer
        # telle quelle plutôt que de la ré-emballer en 500.
        raise
    except Exception as e:
        # Le texte de l'erreur peut montrer la base, une requête ou un chemin : il part dans le journal du serveur,
        # et le voyageur reçoit un message simple (issue #377, comme les routes GPX et météo).
        logger.error(f"Échec de la création d'un voyage (ville {city_id}, {duration_days} jours) : {e}")
        raise HTTPException(status_code=500, detail=CREATE_PLAN_FAILED_MESSAGE)


def insert_plan_with_days(cursor, plan_start_date, duration_days, city_id, user_token, user_id) -> int:
    """Écrit le plan (trip_plans) et ses jours vides (trip_days), tous dans la ville de départ ; rend l'id du plan."""
    insert_plan = """
        INSERT INTO trip_plans (start_date, duration_days, city_id, user_token, user_id, created_at)
        VALUES (%s, %s, %s, %s, %s, NOW())
    """
    cursor.execute(insert_plan, (plan_start_date, duration_days, city_id, user_token, user_id))
    plan_id = cursor.lastrowid
    insert_day = """
        INSERT INTO trip_days (trip_plan_id, day_number, hike_id, spot_id, city_id)
        VALUES (%s, %s, NULL, NULL, %s)
    """
    for day_num in range(1, duration_days + 1):
        cursor.execute(insert_day, (plan_id, day_num, city_id))
    return plan_id


@router.put("/update_day_city/{plan_id}", summary="Choisit (ou change) la ville d'un jour du voyage.",
            dependencies=[Depends(require_plan_owner)])
# Chaque ville choisie lance les recherches de Vany (carte #21).
@limiter.limit(DAY_CITY_LIMIT, error_message=DAY_CHOICE_MESSAGE)
def update_day_city(request: Request, plan_id: int, body: DayCity):
    """
    Enregistre la ville d'un jour du voyage : `{"day_number": 2, "city_id": 5}`. Vany cherche ensuite ses pépites
    autour de cette ville, sans faire attendre la réponse.

    Un champ manquant ou un jour hors du voyage est refusé (422). Au-delà de 15 changements par heure pour un
    voyageur : 429.
    """
    day_number, city_id = body.day_number, body.city_id
    # Un jour hors du séjour est refusé avant d'écrire et avant de lancer Vany (issue #263).
    check_day_in_trip(plan_id, day_number)
    set_day_city(plan_id, day_number, city_id)
    start_zone_search(plan_id, day_number)   # voir create_plan
    return {"status": "updated", "plan_id": plan_id, "day_number": day_number, "city_id": city_id}


# Le message d'une demande de météo qui plante (issue #213) : le texte de l'erreur reste dans le journal du serveur.
METEO_REFRESH_FAILED_MESSAGE = "La météo de cette ville n'a pas pu être lue. Réessaie plus tard."


@router.get("/trip-meteo/{city_id}", summary="La météo d'une ville pour les jours du voyage.")
# Chaque appel peut faire appeler Open-Meteo : plafonné par voyageur (issue #213, docs/plafonds.md).
@limiter.limit(METEO_REFRESH_LIMIT, error_message=METEO_REFRESH_MESSAGE)
def get_trip_meteo(
    request: Request,
    city_id: int,
    start_date: date = Query(..., description="Premier jour du voyage pour cette ville"),
    end_date: date = Query(..., description="Dernier jour du voyage"),
):
    """
    La météo d'une ville pour les jours du voyage, du premier au dernier, sans les jours déjà passés. Chaque jour dit
    sa sorte (`kind`) : la prévision jusqu'à 6 jours après aujourd'hui, la tendance de 7 à 15 jours, le temps habituel
    à cette période au-delà. La page l'appelle quand la météo de la liste des villes ne couvre pas tout le voyage.

    7 jours au plus, sinon 422. Une ville inconnue répond 404. Au-delà de 30 demandes par heure pour un voyageur : 429.
    """
    # Une route « def », et non « async def » (issue #367, même piège que l'issue #328) : elle attend Open-Meteo et
    # la base sans rendre la main. En « async def », tout le serveur attendait avec elle, environ 1 seconde, jusqu'à
    # 10 si Open-Meteo ne répond pas. Une route « def », FastAPI la fait tourner à part, et les autres pages répondent.
    check_meteo_window(start_date, end_date)   # avant toute lecture en base et tout appel à Open-Meteo
    try:
        # « with » : la connexion se ferme à la sortie du bloc, même si la requête échoue (issue #206).
        # Elle est rendue avant les appels à Open-Meteo, qui peuvent durer plusieurs secondes.
        with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
            cursor.execute("SELECT id, name, latitude, longitude FROM cities WHERE id = %s", (city_id,))
            city = cursor.fetchone()
        if not city:
            raise HTTPException(status_code=404, detail="Ville non trouvée")

        today = paris_today()
        return {
            "city_id": city_id,
            "city_name": city["name"],
            "meteo": enrich_meteo_forecasts(trip_meteo(city, start_date, end_date, today), today),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Erreur lors de la météo du voyage pour city_id {city_id}: {e}")
        # Le texte de l'erreur part dans le journal ci-dessus, jamais au navigateur (issue #213).
        raise HTTPException(status_code=500, detail=METEO_REFRESH_FAILED_MESSAGE)


