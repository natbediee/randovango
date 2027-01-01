"""
Les pépites de Vany : 2 ou 3 idées autour de la journée planifiée, ce qu'un
habitant conseillerait à un ami de passage (un lieu à ne pas rater, un coucher de
soleil, un fest-noz ce soir-là...). Elles sont présentées à l'étape 5, après les
services ; l'utilisateur en ajoute autant qu'il veut à sa journée.

LE PRINCIPE : LE CODE DÉCIDE DE CE QUI EST POSSIBLE, L'IA DE CE QUI EST LE MIEUX
Quatre agents, chacun à sa place :
    - agents/discover_places.py : trouve les lieux en accès libre d'une ville, une fois
      pour toutes, à l'import par l'ETL (search_city_places) ou par le rattrapage
      (search_missing_places) ;
    - agents/find_pepites.py : trouve l'agenda (événements, marchés, sorties, lieux à
      horaires) au choix de la ville, pour les dates du séjour ;
    - agents/choose_pepites.py : choisit, parmi les idées possibles ce jour-là, les
      meilleures pour CETTE journée, avec une phrase pour chacune ;
    - agents/locate_pepites.py : retrouve la position exacte des lieux que le code n'a
      pas su recaler, en recopiant les coordonnées d'une page qu'il cite (relocate).
Les deux premiers décrivent chaque idée avec des champs précis (catégorie, lieu et
adresse, dates, jours d'ouverture, créneau, durée, en extérieur ou non). Ici, sans IA :
    1. on retrouve la vraie position de chaque idée (locate) ;
    2. on cherche en base les idées déjà trouvées autour du spot et de la rando ;
    3. on garde celles qui sont possibles CE jour-là (date, temps libre, météo, pas
       sur le parcours d'une rando du séjour), sans le petit patrimoine courant seul
       (une pompe, un lavoir : is_minor_heritage) ;
    4. on soumet les plus proches au choix de Vany (ou on les prend telles quelles
       s'il ne répond pas) ;
    5. on n'appelle les agents de recherche que s'il manque des idées et qu'une
       recherche récente manque pour cette zone (ou si le séjour a déjà utilisé les
       idées de la zone : recherche complémentaire, une fois par jour).
Les idées qui ne sont pas montrées restent en base pour les jours suivants : une idée
trouvée pour un voyageur sert aussi à tous ceux qui passent dans la zone.

« EN CHEMIN » : un lieu ou un point de vue à moins de 400 m du tracé GPX d'une rando
n'est pas une sortie de plus, on le voit en marchant. Il n'est donc jamais proposé
comme pépite ; il devient un conseil pour le jour de cette rando (fetch_trail_tips).
Une activité, un événement ou un marché sur le parcours (concert au bourg) reste une
pépite : on ne le fait pas en passant.

LES TABLES (créées par db_init/db_randovango.py)
    - pepites           : les idées trouvées par l'agent
    - pepite_recherches : les recherches déjà faites (type, zone, période, version
                          des consignes), pour ne pas rappeler l'agent quand il
                          n'a rien trouvé
    - trip_day_pepites  : les idées proposées pour un jour du séjour, avec leur
                          statut : 'proposee', 'choisie' (ajoutée à la journée, il
                          peut y en avoir plusieurs) ou 'retiree' (choisie, puis
                          devenue incompatible après une modification du jour),
                          la phrase de Vany et son coup de cœur

LES RECHERCHES DU PARCOURS SONT LANCÉES EN TÂCHE DE FOND :
    - dès que la VILLE du jour est choisie (étape 1) : l'agenda autour du centre-ville,
      et les lieux s'ils n'ont pas encore été cherchés (start_zone_search). Une
      recherche web prend souvent plusieurs minutes : elle tourne pendant que
      l'utilisateur choisit sa rando, son spot et ses services ;
    - quand le SPOT est choisi (étape 3), ou « autre hébergement » : préparation du jour
      avec ce qui est déjà en base, en quelques secondes (start_preparation) ; le voyageur
      n'attend pas l'agenda. Sans spot, Vany se base sur le centre de la commune ;
    - puis, sans bloquer personne, second temps (complete_day) : quand les recherches sont
      finies, les idées qu'elles apportent s'ajoutent, et la barre du bas le signale
      (day_news) si le voyageur a quitté l'étape 5.
La page de l'étape 5 interroge régulièrement l'API (get_day_state) pendant ce temps.

VANY EN PAUSE (issue #198)
Avant chaque recherche d'un voyage, on demande au budget si Vany peut encore chercher (budget_service.vany_block) :
le plafond du jour vaut pour tous les voyageurs ensemble. Si le budget est épuisé, la recherche n'est pas lancée ; si
l'agent ne répond pas (quota, délai, panne), rien n'est trouvé. Dans les deux cas, le jour est noté « en pause »
(_paused_days) et l'étape 5 dit au voyageur que Vany ne peut plus chercher aujourd'hui : ce qu'elle a déjà trouvé
reste affiché. Sans budget, le choix des idées par Vany est sauté aussi : le code prend les plus proches.
La note vit dans la mémoire de l'API : un redémarrage l'efface, et la page retombe alors sur « pas d'idée ».
"""
import json
import re
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta

from agents.llm_service import mesure_objet, mesure_passage, new_passage_id
from services import budget_service, passage_store
from services.map_service import fetch_hike_trace
from utils.db_utils import MySQLUtils, WriteLockTimeout
from utils.display_utils import (HIKE_START_H, pepite_news_text, pepite_section, pepite_day_texts, pepite_display, pepite_nothing_texts, pepite_reference_label, spot_name_label,
                                 trail_tip_display)
from utils.geo_utils import geocode_address_ban, get_bounding_box, haversine_distance_km
from utils.logger_util import LoggerUtil
from utils.meteo_utils import day_picto, sunset_time
from utils.paris_time import paris_today
from utils.text_rules import kept_address, kept_link, kept_links, kept_name, kept_text, refused

logger = LoggerUtil.get_logger("pepite_service")


# --- Réglages ----------------------------------------------------------------

# Nombre d'idées proposées pour un jour, par section (display_utils.pepite_section). Le
# même pour tous : que le voyageur attende l'agenda ou non, il finit avec les mêmes idées.
MAX_IDEAS = {"saison": 3, "sejour": 2}
POOL_SIZE = 8          # idées possibles, les plus proches, parmi lesquelles Vany choisit
RADIUS_KM = 10         # autour du spot OU du départ de la rando
# Un jour de pluie, on prend le van pour un musée ou un aquarium : une idée à l'abri peut être
# plus loin. Depuis Plougonvelin, le musée des Beaux-Arts de Brest est à 18 km, Océanopolis à 22 km.
# Les recherches de l'agent gardent RADIUS_KM : on lit seulement les pépites des villes voisines.
RAIN_RADIUS_KM = 25
NOTE_MIN = 7           # note minimale (sur 10) : "un bon conseil d'habitant"

# Une idée qui peut changer (activité, événement, marché, producteur) est
# revérifiée par une nouvelle recherche au-delà de ce délai. Un lieu permanent
# (monument, site naturel) ne l'est jamais.
FRESH_DAYS = 30
# Durée de validité d'une recherche : l'agenda change, les lieux beaucoup moins.
# Une recherche des lieux est refaite au bout d'un an, pour en trouver de nouveaux.
SEARCH_FRESH_DAYS = {"lieux": 365, "agenda": FRESH_DAYS}

# Journée type : départ de la rando à 9 h (display_utils.HIKE_START_H, affiché au
# voyageur). Une visite en journée doit tenir avant 18 h (fermeture des lieux), une
# idée accessible à toute heure avant 21 h.
DAY_START_H = HIKE_START_H
DAY_END_H = 18
EVENING_END_H = 21
# Une activité à heure fixe (départ d'un bateau, visite guidée) doit commencer au
# moins un quart d'heure après la fin de la rando, le temps de s'y rendre.
TRAVEL_MARGIN_H = 0.25

# Les prévisions météo ne sont fiables qu'à 7 jours.
FORECAST_DAYS = 7
# Pictos de utils/meteo_utils.py. Le crachin ("drizzle") n'en fait pas partie : les idées en
# extérieur restent possibles, et Vany sait qu'il bruine (agents/choose_pepites.py).
# Le verglas ("ice") en fait partie : avec de la glace au sol, les idées en extérieur sont écartées.
BAD_WEATHER = {"rain", "storm", "snow", "ice"}

# Classement : les idées les plus proches du spot ou de la rando d'abord. Un
# événement (il n'a lieu que ce jour-là) compte comme s'il était 3 km plus près.
EVENT_HEAD_START_KM = 3

# « En chemin » : à moins de 400 m du tracé d'une rando, un lieu ou un point de vue
# se voit en marchant (l'agent place les lieux de façon approchée, d'où la marge).
# On en montre 4 au plus, dans l'ordre de la marche.
TRAIL_KM = 0.4
TRAIL_CATEGORIES = ("lieu", "point_de_vue")
MAX_TRAIL_TIPS = 4

# Position d'une idée : l'agent l'estime de mémoire, souvent à plusieurs centaines
# de mètres près (un cinéma s'est retrouvé en mer). Le code cherche la vraie
# position du lieu dans la base ETL jusqu'à 5 km de cette estimation (voir locate).
LOCATE_KM = 5


# =============================================================================
# 2. LE CONTEXTE DE LA JOURNÉE
# =============================================================================

def load_day_context(cursor, plan_id: int, day_number: int) -> dict | None:
    """
    Tout ce qu'il faut savoir sur un jour pour lui choisir des idées : sa date, sa
    ville, son spot, sa rando (départ et durée), les randos du séjour et la météo.
    Le spot peut manquer (recherche lancée dès le choix de la ville) : "has_spot"
    le dit, et le centre-ville sert alors de point de référence.
    """
    cursor.execute("""
        SELECT td.id AS trip_day_id, td.trip_plan_id AS plan_id, td.day_number, tp.start_date, tp.duration_days,
               COALESCE(td.city_id, tp.city_id) AS city_id, c.name AS city_name,
               c.latitude AS city_latitude, c.longitude AS city_longitude,
               h.name AS hike_name, h.estimated_duration_h AS hike_duration_h, h.mongo_id AS hike_mongo_id,
               h.start_latitude AS hike_latitude, h.start_longitude AS hike_longitude,
               s.latitude AS spot_latitude, s.longitude AS spot_longitude,
               s.place_label, s.city_label, s.name AS spot_raw_name, s.type AS spot_type
        FROM trip_days td
        JOIN trip_plans tp ON tp.id = td.trip_plan_id
        LEFT JOIN cities c ON c.id = COALESCE(td.city_id, tp.city_id)
        LEFT JOIN hikes h ON h.id = td.hike_id
        LEFT JOIN spots s ON s.id = td.spot_id
        WHERE td.trip_plan_id = %s AND td.day_number = %s
    """, (plan_id, day_number))
    day = cursor.fetchone()
    if not day:
        return None

    day["day_date"] = day["start_date"] + timedelta(days=day_number - 1)
    # Dernier jour du séjour : l'agent cherche pour toute la période restante.
    day["trip_end"] = day["start_date"] + timedelta(days=max(day.pop("duration_days"), day_number) - 1)
    day["spot_name"] = spot_name_label(day.pop("place_label"), day.pop("city_label"),
                                       day.pop("spot_raw_name"), day.pop("spot_type"))
    day["hike_duration_h"] = day["hike_duration_h"] or 0
    day["has_spot"] = day["spot_latitude"] is not None

    # Points de référence : le spot, et le départ de la rando s'il y en a une ;
    # le centre-ville tant que le spot n'est pas choisi.
    if day["has_spot"]:
        day["points"] = [(day["spot_latitude"], day["spot_longitude"])]
        if day["hike_latitude"] is not None:
            day["points"].append((day["hike_latitude"], day["hike_longitude"]))
    else:
        day["points"] = [(day["city_latitude"], day["city_longitude"])]

    # Les randos de tout le séjour : leurs noms pour l'agent, leurs tracés pour ne pas
    # proposer comme pépite ce qu'on voit déjà en marchant.
    cursor.execute("""
        SELECT DISTINCT h.name, h.mongo_id FROM trip_days td JOIN hikes h ON h.id = td.hike_id
        WHERE td.trip_plan_id = %s
    """, (day["plan_id"],))
    hikes = cursor.fetchall()
    day["trip_hikes"] = [row["name"] for row in hikes]
    day["trip_traces"] = [hike_trace(row["mongo_id"]) for row in hikes]

    # Météo : seulement si la journée est dans les 7 prochains jours. Sinon
    # "weather_picto" reste None et les idées en extérieur seront à revérifier.
    # Le détail ("weather") sert au choix de Vany (choose_pepites).
    day["weather_picto"] = day["weather"] = None
    if 0 <= (day["day_date"] - paris_today()).days <= FORECAST_DAYS:
        cursor.execute(
            "SELECT weather_code, temp_min_c, temp_max_c, precipitation_mm, wind_max_kmh FROM weather"
            " WHERE city_id = %s AND date = %s ORDER BY id DESC LIMIT 1",
            (day["city_id"], day["day_date"]),
        )
        row = cursor.fetchone()
        if row:
            # Le crachin ("drizzle") ne compte pas comme de la pluie (utils/meteo_utils.day_picto).
            day["weather_picto"] = day_picto(row["weather_code"], row["precipitation_mm"])
            day["weather"] = row | {"picto": day["weather_picto"]}
    day["free_time_h"] = free_time_h(day["hike_duration_h"])
    day["sunset"] = sunset_time(day["day_date"], *day["points"][0])
    return day


def free_time_h(hike_duration_h: float, day_end_h: int = DAY_END_H) -> float:
    """Heures libres après la rando, avant `day_end_h` (jamais négatif)."""
    return max(0, day_end_h - DAY_START_H - hike_duration_h)


# =============================================================================
# 3. LES FILTRES ET LE SCORE (sans IA)
# =============================================================================

def is_valid_on(pepite: dict, day: date) -> bool:
    """L'idée existe-t-elle ce jour-là ? (dates d'un événement, jours d'un marché)"""
    if pepite.get("date_debut") and day < pepite["date_debut"]:
        return False
    if pepite.get("date_fin") and day > pepite["date_fin"]:
        return False
    weekdays = pepite.get("jours_semaine") or []   # 0 = lundi ... 6 = dimanche
    return not weekdays or day.weekday() in weekdays


def is_fresh(pepite: dict, now: datetime) -> bool:
    """Un lieu permanent est toujours valable ; le reste doit avoir été vu récemment."""
    return bool(pepite.get("permanent")) or pepite["verified_at"] >= now - timedelta(days=FRESH_DAYS)


def fits_time(pepite: dict, hike_duration_h: float) -> bool:
    """
    L'idée tient-elle dans la journée, avec la rando ?
      - une heure de début fixe (13.25 = 13 h 15) doit tomber après la rando partie à 9 h,
        ou laisser le temps de faire la rando après elle, avant 18 h ;
      - 'soiree'  : après 18 h (fest-noz, concert), la rando ne gêne pas ;
      - 'journee' : lieu à horaires d'ouverture, il faut finir avant 18 h ;
      - 'libre'   : accessible à toute heure (point de vue, plage), avant 21 h.
    """
    duration = pepite.get("duree_h") or 0
    start = pepite.get("heure_debut")
    if start is not None:
        after_the_hike = start >= DAY_START_H + hike_duration_h + TRAVEL_MARGIN_H
        hike_afterwards = start + duration + TRAVEL_MARGIN_H + hike_duration_h <= DAY_END_H
        if not (after_the_hike or hike_afterwards):
            return False
    if pepite["creneau"] == "soiree":
        return True
    day_end = DAY_END_H if pepite["creneau"] == "journee" else EVENING_END_H
    return duration <= free_time_h(hike_duration_h, day_end)


def is_rainy(day: dict) -> bool:
    """Fait-il mauvais ce jour-là (pluie, orage, neige, verglas) ? Le crachin ne compte pas."""
    return day.get("weather_picto") in BAD_WEATHER


def max_distance_km(pepite: dict, day: dict) -> float:
    """Distance maximale de l'idée : 10 km ; 25 km pour une idée à l'abri un jour de pluie."""
    return RAIN_RADIUS_KM if is_rainy(day) and not pepite.get("exterieur") else RADIUS_KM


def candidates_radius_km(day: dict) -> float:
    """Rayon de lecture des pépites en base pour une journée : plus large un jour de pluie."""
    return RAIN_RADIUS_KM if is_rainy(day) else RADIUS_KM


def fits_weather(pepite: dict, weather_picto: str | None) -> bool:
    """Une idée en extérieur est écartée s'il est prévu de la pluie, de l'orage, de la neige ou du verglas."""
    return not (pepite.get("exterieur") and weather_picto in BAD_WEATHER)


# Genre d'une idée, lu dans son nom : sous la pluie, une section n'en garde qu'un de chaque.
# Le 15 novembre 2026 à Plougonvelin, un dimanche de pluie, « À voir en toute saison » ne
# proposait que deux églises. Une idée dont le nom n'a aucun de ces mots est seule de son genre.
# Un mot peut être une expression (« maison des arts », Ti Arzoù au Conquet). Les genres sont lus
# dans cet ordre : « Musée des Beaux-Arts » est un musée.
KIND_WORDS = {
    "edifice_religieux": ["eglise", "chapelle", "cathedrale", "abbaye", "basilique", "calvaire", "oratoire"],
    "musee": ["musee", "ecomusee"],
    "exposition": ["exposition", "expo"],
    "atelier_galerie": ["atelier", "galerie", "maison des arts"],
    "cinema": ["cinema"],
    "piscine": ["piscine", "aquatique"],
}


def idea_kind(pepite: dict) -> str:
    """Le genre de l'idée d'après les mots de son nom (« Église Sainte-Croix » -> "edifice_religieux")."""
    name = f" {name_key(pepite['nom'])} "   # des espaces autour : « expo » ne se trouve pas dans « exposant »
    for kind, kind_words in KIND_WORDS.items():
        if any(f" {word} " in name for word in kind_words):
            return kind
    return f"idee_{pepite['id']}"   # genre inconnu : l'idée n'en écarte aucune autre


def one_per_kind(ideas: list, taken_kinds: set = frozenset()) -> list:
    """
    Garde la première idée de chaque genre, dans l'ordre reçu (les plus proches d'abord).
    `taken_kinds` : les genres déjà proposés dans la section, qu'on ne reprend pas.
    """
    seen, kept = set(taken_kinds), []
    for idea in ideas:
        kind = idea_kind(idea)
        if kind not in seen:
            seen.add(kind)
            kept.append(idea)
    return kept


# Petit patrimoine courant : ce que la recherche des lieux ne propose plus seul (agents/discover_places.py, version 11),
# mais que les recherches plus anciennes ont laissé en base. Au Conquet, Vany proposait la pompe de la rue Poncelin.
MINOR_HERITAGE = r"(?:pompes?|lavoirs?|cadrans? solaires?|bornes?|puits|croix)"
# Petits mots qui peuvent précéder : « Le lavoir en bois de Blangy », « Les trois lavoirs de Lauris ».
WORDS_BEFORE = r"(?:(?:le|la|les|l|son|sa|ses|anciens?|anciennes?|petite?s?|grande?s?|vieux|deux|trois|quatre) )*"
MINOR_HERITAGE_PART = re.compile(rf"{WORDS_BEFORE}{MINOR_HERITAGE}\b")
# Un morceau de nom qui ne fait que situer : « ..., sur le chemin de Saint-Jacques », « ... et du Moulin Neuf ».
LOCATION_PART = re.compile(r"(?:de|du|des|d|sur|en|pres|au|aux|a|dans|sous)\b")
# Ce qui porte un de ces mots sans être courant : la croix hosannière de Moëze est un monument à vingt colonnes, le Puits
# Salé de Lons-le-Saunier une source exploitée depuis les Romains (pilote de 100 lieux relu le 29 décembre 2026).
NOT_ORDINARY = re.compile(r"\b(?:croix hosannieres?|puits a neige|puits sale)\b")
# À partir de cette note, un lavoir ou une borne vaut le détour à lui seul (les Lavoirs de la Garenne, à Vannes).
REMARKABLE_NOTE = 8


def name_parts(name: str) -> list:
    """
    Les morceaux d'un nom, écrits comme name_key : « Vallon du Bilou : lavoir et corps de garde » donne
    ["vallon du bilou", "lavoir", "corps de garde"]. Ce qui est entre parenthèses ne compte pas.
    """
    without_brackets = re.sub(r"\(.*?\)", " ", name)
    keys = [name_key(part) for part in re.split(r"\s+et\s+|\s+-\s+|[,:;–]", without_brackets)]
    return [key for key in keys if key]


def names_only_minor_heritage(name: str) -> bool:
    """
    Le nom ne désigne-t-il QUE du petit patrimoine ? Il doit commencer par lui (« Lavoir de Prat ar C'halvez »), et
    ses autres morceaux n'être que du petit patrimoine ou une précision de lieu. Un nom qui cite autre chose (un
    vallon, un donjon, une église) n'en est pas : au moindre doute, le lieu reste proposé.
    """
    parts = name_parts(name)
    if not parts or not MINOR_HERITAGE_PART.match(parts[0]):
        return False
    return all(MINOR_HERITAGE_PART.match(part) or LOCATION_PART.match(part) for part in parts[1:])


def is_minor_heritage(pepite: dict) -> bool:
    """
    Est-ce un élément du petit patrimoine courant, que Vany ne propose pas seul ? Un point de vue n'en est pas un :
    on monte à la Croix du Nivolet pour le panorama. Le lieu reste en base, et sert aux conseils « En chemin ».
    """
    return (pepite["categorie"] == "lieu"
            and (pepite.get("note") or 0) < REMARKABLE_NOTE
            and names_only_minor_heritage(pepite["nom"])
            and not NOT_ORDINARY.search(name_key(pepite["nom"])))


def distance_km(pepite: dict, points: list) -> float:
    """Distance au point de référence le plus proche (spot ou départ de la rando)."""
    return min(haversine_distance_km(lat, lon, pepite["latitude"], pepite["longitude"]) for lat, lon in points)


_traces = {}   # mongo_id -> points (lat, lon) : un tracé GPX ne change pas, on le garde


def hike_trace(mongo_id: str | None) -> list:
    """Points (latitude, longitude) du tracé GPX d'une rando (MongoDB), gardés en mémoire."""
    if mongo_id not in _traces:
        points = [(lat, lon) for lon, lat in fetch_hike_trace(mongo_id)]
        if not points:      # pas de tracé, ou MongoDB injoignable : on réessaiera
            return []
        _traces[mongo_id] = points
    return _traces[mongo_id]


def trace_position(pepite: dict, trace: list) -> int | None:
    """
    Rang du point du tracé le plus proche de l'idée si elle est à moins de 400 m du
    tracé, None sinon. Seuls les points du carré de 400 m autour de l'idée sont mesurés.
    """
    lat, lon = pepite["latitude"], pepite["longitude"]
    min_lat, min_lon, max_lat, max_lon = get_bounding_box(lat, lon, TRAIL_KM)
    near = [(haversine_distance_km(lat, lon, p_lat, p_lon), rank) for rank, (p_lat, p_lon) in enumerate(trace)
            if min_lat <= p_lat <= max_lat and min_lon <= p_lon <= max_lon]
    distance, rank = min(near, default=(None, None))
    return rank if distance is not None and distance <= TRAIL_KM else None


def on_trip_hike(pepite: dict, traces: list) -> bool:
    """Est-ce un lieu ou un point de vue qu'on voit en marchant sur une rando du séjour ?"""
    return pepite["categorie"] in TRAIL_CATEGORIES and any(trace_position(pepite, t) is not None for t in traces)


def closeness(pepite: dict, distance: float) -> float:
    """Clé de classement (plus petit = montré d'abord) : la distance, moins 3 km pour un événement."""
    return distance - (EVENT_HEAD_START_KM if pepite["categorie"] == "evenement" else 0)


def evaluate(pepite: dict, day: dict, now: datetime = None) -> dict | None:
    """
    Renvoie l'idée complétée (distance, classement, météo à revérifier) si elle
    convient à cette journée, None sinon.
    """
    now = now or datetime.now()
    distance = distance_km(pepite, day["points"])
    if (distance > max_distance_km(pepite, day)
            or (pepite.get("note") or 0) < NOTE_MIN
            or not is_valid_on(pepite, day["day_date"])
            or not is_fresh(pepite, now)
            or not fits_time(pepite, day["hike_duration_h"])
            or not fits_weather(pepite, day["weather_picto"])
            or on_trip_hike(pepite, day.get("trip_traces", []))):
        return None
    return {
        **pepite,
        "distance_km": round(distance, 1),
        "closeness": closeness(pepite, distance),
        # Pas de prévision (journée à plus de 7 jours) : à revérifier la veille.
        "meteo_a_verifier": bool(pepite.get("exterieur")) and day["weather_picto"] is None,
    }


# =============================================================================
# 4. LECTURE ET ÉCRITURE EN BASE
# =============================================================================

def _read_pepite_row(row: dict) -> dict:
    """Les colonnes JSON arrivent en texte depuis MySQL : on les relit en listes."""
    for column in ("jours_semaine", "sources", "themes"):
        if isinstance(row.get(column), str):
            row[column] = json.loads(row[column])
    return row


def find_candidates(cursor, day: dict, radius_km: float = RADIUS_KM) -> list:
    """
    Idées déjà en base dans la zone (rectangle englobant le spot et la rando).
    `radius_km` : RADIUS_KM, ou plus pour les propositions d'un jour de pluie (candidates_radius_km).
    """
    boxes = [get_bounding_box(lat, lon, radius_km) for lat, lon in day["points"]]
    cursor.execute(
        "SELECT * FROM pepites WHERE latitude BETWEEN %s AND %s AND longitude BETWEEN %s AND %s",
        (min(b[0] for b in boxes), max(b[2] for b in boxes), min(b[1] for b in boxes), max(b[3] for b in boxes)),
    )
    return [_read_pepite_row(row) for row in cursor.fetchall()]


def day_links(cursor, trip_day_id: int) -> list:
    """Les idées liées à ce jour, avec leur statut ('proposee', 'choisie', 'retiree')."""
    cursor.execute("""
        SELECT p.*, tdp.statut, tdp.pourquoi, tdp.moment, tdp.coup_de_coeur, tdp.vue FROM trip_day_pepites tdp
        JOIN pepites p ON p.id = tdp.pepite_id
        WHERE tdp.trip_day_id = %s
    """, (trip_day_id,))
    return [_read_pepite_row(row) for row in cursor.fetchall()]


def ids_used_elsewhere(cursor, day: dict) -> set:
    """Idées déjà proposées les AUTRES jours du séjour : on ne repropose pas la même chose."""
    cursor.execute("""
        SELECT tdp.pepite_id FROM trip_day_pepites tdp
        JOIN trip_days td ON td.id = tdp.trip_day_id
        WHERE td.trip_plan_id = %s AND td.id <> %s
    """, (day["plan_id"], day["trip_day_id"]))
    return {row["pepite_id"] for row in cursor.fetchall()}


# Une idée à moins de 200 m d'une pépite ajoutée un autre jour est sur le même site :
# ce n'est pas une sortie de plus (la pointe Saint-Mathieu proposée le lundi, à 74 m du
# Mémorial des marins visité le dimanche soir).
SAME_SITE_KM = 0.2


def program_elsewhere(cursor, day: dict) -> list:
    """
    Les pépites AJOUTÉES les autres jours du séjour, avec leur date et leur distance au
    centre de la journée : le code écarte les idées sur le même site (same_site_as), et
    Vany voit le programme du séjour pour varier d'un jour à l'autre.
    """
    cursor.execute("""
        SELECT td.day_number, p.nom, p.latitude, p.longitude FROM trip_day_pepites tdp
        JOIN trip_days td ON td.id = tdp.trip_day_id
        JOIN pepites p ON p.id = tdp.pepite_id
        WHERE td.trip_plan_id = %s AND td.id <> %s AND tdp.statut = 'choisie'
        ORDER BY td.day_number
    """, (day["plan_id"], day["trip_day_id"]))
    center = day["points"][0]
    return [{"nom": row["nom"], "latitude": row["latitude"], "longitude": row["longitude"],
             "day_date": day["start_date"] + timedelta(days=row["day_number"] - 1),
             "distance_km": haversine_distance_km(*center, row["latitude"], row["longitude"])}
            for row in cursor.fetchall()]


def same_site_as(idea: dict, program: list) -> bool:
    """L'idée est-elle sur le site d'une pépite déjà au programme d'un autre jour ?"""
    return any(haversine_distance_km(idea["latitude"], idea["longitude"], p["latitude"], p["longitude"])
               < SAME_SITE_KM for p in program)


def recent_search_exists(cursor, day: dict, mode: str, prompt_version: int = 0) -> bool:
    """
    Une recherche récente de ce type ("lieux" ou "agenda") couvre-t-elle déjà cette
    zone (et, pour l'agenda, cette date) ? Une recherche faite avec des consignes
    plus anciennes que `prompt_version` ne compte pas.
    """
    lat, lon = day["points"][0]
    min_lat, min_lon, max_lat, max_lon = get_bounding_box(lat, lon, RADIUS_KM / 2)
    # Les lieux ne dépendent pas de la date : la période de la recherche ne compte pas.
    period = "AND jour <= %(day)s AND jour_fin >= %(day)s" if mode == "agenda" else ""
    cursor.execute(f"""
        SELECT 1 FROM pepite_recherches
        WHERE type = %(mode)s {period} AND searched_at >= %(since)s AND prompt_version >= %(version)s
          AND latitude BETWEEN %(min_lat)s AND %(max_lat)s AND longitude BETWEEN %(min_lon)s AND %(max_lon)s
        LIMIT 1
    """, {"mode": mode, "day": day.get("day_date"), "version": prompt_version,
          "since": datetime.now() - timedelta(days=SEARCH_FRESH_DAYS[mode]),
          "min_lat": min_lat, "max_lat": max_lat, "min_lon": min_lon, "max_lon": max_lon})
    return cursor.fetchone() is not None


def covering_version(mode: str) -> int:
    """
    Version des consignes à partir de laquelle une recherche de ce type couvre sa zone. Pour l'agenda, c'est la
    version actuelle. Pour les lieux, elle peut être plus ancienne (PLACES_COVERAGE_VERSION) : une consigne qui rend
    seulement l'agent plus exigeant ne justifie pas de chercher de nouveau toutes les zones.
    """
    # Import ici et non en haut du fichier : les agents importent eux-mêmes ce module.
    if mode == "lieux":
        from agents.discover_places import PLACES_COVERAGE_VERSION
        return PLACES_COVERAGE_VERSION
    from agents.find_pepites import AGENDA_PROMPT_VERSION
    return AGENDA_PROMPT_VERSION


def missing_searches(cursor, day: dict) -> list:
    """Les recherches à lancer pour cette zone : l'agenda d'abord (l'utilisateur l'attend)."""
    return [mode for mode in ("agenda", "lieux") if not recent_search_exists(cursor, day, mode, covering_version(mode))]


def complementary_search_done(cursor, trip_day_id: int) -> bool:
    """Une recherche complémentaire a-t-elle déjà été faite pour ce jour ?"""
    cursor.execute("SELECT 1 FROM pepite_recherches WHERE trip_day_id = %s AND searched_at >= %s LIMIT 1",
                   (trip_day_id, datetime.now() - timedelta(days=FRESH_DAYS)))
    return cursor.fetchone() is not None


def record_search(cursor, day: dict, mode: str, found: int, prompt_version: int, trip_day_id: int = None) -> None:
    """
    Enregistre une recherche. L'agenda couvre le jour préparé et les jours suivants
    du séjour ; les lieux, sans date, sont datés du jour de la recherche.
    `trip_day_id` n'est donné que pour une recherche complémentaire.
    """
    lat, lon = day["points"][0]
    first, last = (day["day_date"], day["trip_end"]) if mode == "agenda" else (paris_today(), paris_today())
    cursor.execute(
        "INSERT INTO pepite_recherches (latitude, longitude, jour, jour_fin, searched_at, nb_trouvees, type,"
        " prompt_version, trip_day_id) VALUES (%s, %s, %s, %s, NOW(), %s, %s, %s, %s)",
        (lat, lon, first, last, found, mode, prompt_version, trip_day_id),
    )


LIGATURES = str.maketrans({"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss"})
# Les deux apostrophes courbes (’ et ‘), remplacées par l'apostrophe droite du clavier.
CURLY_APOSTROPHES = str.maketrans({"’": "'", "‘": "'"})


def name_key(name: str) -> str:
    """
    Nom comparable : minuscules, sans accents ni ponctuation (« Cinéma Le Dauphin » -> "cinema le dauphin"). Les
    ligatures s'écrivent en deux lettres, comme au registre : « Bœuf » -> "boeuf" (8 novembre 2026, la lettre « œ » était
    effacée et « Au Bœuf Charolais » ne retrouvait plus « AU BOEUF CHAROLAIS »).
    L'apostrophe courbe compte comme la droite : « L’Atelier » et « L'Atelier » -> "l atelier". Sans cela, le passage en
    ASCII l'effaçait (« latelier »), et un service n'était pas reconnu sur la page qui écrit son nom (30 décembre 2026).
    """
    name = (name or "").translate(LIGATURES).translate(CURLY_APOSTROPHES)
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", ascii_name))


# Mots qui disent ce qu'est un lieu, pas lequel : la base ETL contient des POI nommés
# seulement « Lavoir » (27), « Point de vue » ou « Calvaire », qu'il ne faut pas
# prendre pour « Point de vue de la pointe de Kastell Ac'h ».
GENERIC_WORDS = set("""
allee couverte menhir menhirs dolmen calvaire chapelle eglise lavoir croix tumulus fontaine moulin
phare point vue plage pointe port ile anse crique cairn tour chateau ruines manoir musee fort
belvedere site archeologique table orientation parking
de du des la le les l d a au aux et en sur
""".split())


def is_generic(key: str) -> bool:
    """Le nom (déjà passé par name_key) n'a-t-il que des mots génériques ?"""
    return all(word in GENERIC_WORDS for word in key.split())


def match_poi(place: str, latitude: float, longitude: float, pois: list) -> dict | None:
    """
    Le POI de la base ETL qui porte le nom du lieu : nom identique d'abord, sinon
    l'un contenu dans l'autre (« Cinéma Le Dauphin » / « Le Dauphin »), le plus
    proche de l'estimation de l'agent. Un nom trop court (« Port ») ou fait seulement
    de mots génériques (« Point de vue ») ne suffit pas.
    """
    key = name_key(place)
    if is_generic(key):
        return None
    matches = []
    for poi in pois:
        poi_key = name_key(poi["name"])
        if is_generic(poi_key):
            continue
        if poi_key == key:
            rank = 0
        elif min(len(key), len(poi_key)) >= 8 and (poi_key in key or key in poi_key):
            rank = 1
        else:
            continue
        distance = haversine_distance_km(latitude, longitude, poi["latitude"], poi["longitude"])
        if distance <= LOCATE_KM:
            matches.append((rank, distance, poi))
    return min(matches, key=lambda m: m[:2])[2] if matches else None


def locate(cursor, idea: dict) -> None:
    """
    Remplace la position estimée par l'agent par celle du lieu, dans l'ordre :
      1. 'base'    : le POI de la base ETL qui porte le nom du lieu (plages, pointes,
                     monuments, cinémas...), à moins de LOCATE_KM ;
         'base_partiel' : un POI dont le nom est seulement contenu dans celui du lieu,
                     ou l'inverse. Souvent juste (« Le Dauphin » pour « Cinéma Le
                     Dauphin »), parfois un voisin (« Ménez-Hom », le sommet, pour la
                     « Chapelle Sainte-Marie du Ménez-Hom », à 2 km) : à revérifier ;
      2. 'adresse' : l'adresse postale géocodée par la Base Adresse Nationale ;
      3. 'agent'   : sinon on garde l'estimation, affichée comme approximative.
    Les positions 'base_partiel' et 'agent' sont ensuite revues par l'agent
    locate_pepites.py (relocate), qui les remplace par 'source'.
    À appeler hors du verrou d'écriture : le site des adresses peut être lent.
    """
    latitude, longitude = idea["latitude"], idea["longitude"]
    min_lat, min_lon, max_lat, max_lon = get_bounding_box(latitude, longitude, LOCATE_KM)
    cursor.execute("SELECT name, latitude, longitude FROM poi WHERE latitude BETWEEN %s AND %s"
                   " AND longitude BETWEEN %s AND %s", (min_lat, max_lat, min_lon, max_lon))
    pois = cursor.fetchall()
    # La lecture est finie : sa transaction se termine avant la demande au site des adresses (issue #296), et avant
    # l'enregistrement, qui doit lire les pépites écrites entre-temps par une autre recherche.
    MySQLUtils.end_transaction(cursor)
    names = [name for name in (idea.get("lieu"), idea["nom"]) if name]
    poi = next((p for p in (match_poi(name, latitude, longitude, pois) for name in names) if p), None)
    if poi:
        exact = name_key(poi["name"]) in {name_key(name) for name in names}
        idea.update(latitude=poi["latitude"], longitude=poi["longitude"],
                    position_source="base" if exact else "base_partiel")
        return
    found = geocode_address_ban(idea["adresse"], latitude, longitude) if idea.get("adresse") else None
    if found and haversine_distance_km(latitude, longitude, *found) <= RADIUS_KM:
        idea.update(latitude=found[0], longitude=found[1], position_source="adresse")
        return
    idea["position_source"] = "agent"


# Positions sûres : un POI de même nom, une adresse, une page citée par locate_pepites.
PRECISE_POSITIONS = ("base", "adresse", "source")
# Positions à faire revoir par l'agent locate_pepites.py.
TO_LOCATE_POSITIONS = ("agent", "base_partiel")


def places_to_locate(cursor, version: int, ids: list = None) -> list:
    """Les lieux à la position incertaine, pas encore essayés avec cette version des consignes."""
    sql = ("SELECT id, nom, lieu, adresse, commune, latitude, longitude FROM pepites"
           " WHERE position_source IN (%s, %s) AND (located_version IS NULL OR located_version < %s)")
    params = [*TO_LOCATE_POSITIONS, version]
    if ids is not None:
        if not ids:
            return []
        sql += f" AND id IN ({', '.join(['%s'] * len(ids))})"
        params += list(ids)
    cursor.execute(sql + " ORDER BY commune, id", params)
    return cursor.fetchall()


def relocate(cursor, places: list) -> int | None:
    """
    Fait retrouver par l'agent la position d'un lot de lieux et l'enregistre.
    Renvoie le nombre de positions retrouvées, ou None si l'agent n'a pas répondu.
    Un lieu essayé sans succès est noté (located_version) : il n'est retenté
    qu'avec une nouvelle version des consignes.
    """
    from agents.llm_service import LLMUnavailable
    from agents.locate_pepites import LOCATE_PROMPT_VERSION, locate_places
    try:
        # L'agent consulte des pages web pour tout le lot : la transaction se termine avant (issue #296).
        MySQLUtils.end_transaction(cursor)
        found = locate_places(places)
    except (LLMUnavailable, json.JSONDecodeError) as error:
        logger.warning(f"[pépites] positions : recalage échoué : {error}")
        return None
    # Les positions retrouvées s'écrivent en une transaction, sous le verrou commun aux étapes de la file (issue #361).
    MySQLUtils.exclusive_commit(cursor, lambda: _save_positions(cursor, places, found, LOCATE_PROMPT_VERSION), "les positions des pépites")
    return len(found)


def _save_positions(cursor, places: list, found: dict, version: int) -> None:
    """Écrit la position retrouvée de chaque lieu du lot, ou note qu'il a été essayé sans succès (relocate)."""
    for place in places:
        if place["id"] in found:
            latitude, longitude, url = found[place["id"]]
            # Le lien de la page qui donne la position vient de l'agent : contrôlé comme tout lien (issue #190).
            url = kept_link(url, "agent positions des pépites", "position_url", place["id"])
            cursor.execute("UPDATE pepites SET latitude = %s, longitude = %s, position_source = 'source',"
                           " position_url = %s, located_version = %s, located_at = NOW() WHERE id = %s",
                           (latitude, longitude, url, version, place["id"]))
            # Le journal des passages (#276) : la position de cette pépite vient de ce passage.
            passage_store.note_item(cursor, "pepite", place["id"], passage_store.CHANGED, "position")
        else:
            cursor.execute("UPDATE pepites SET located_version = %s, located_at = NOW() WHERE id = %s",
                           (version, place["id"]))


def relocate_zone(cursor, zone: dict) -> None:
    """Recale les lieux à la position incertaine d'une zone (après sa recherche des lieux)."""
    from agents.locate_pepites import BATCH_SIZE, LOCATE_PROMPT_VERSION
    places = places_to_locate(cursor, LOCATE_PROMPT_VERSION, [c["id"] for c in find_candidates(cursor, zone)])
    for start in range(0, len(places), BATCH_SIZE):
        if relocate(cursor, places[start:start + BATCH_SIZE]) is None:
            return


def relocate_missing(limit: int = None) -> None:
    """
    Rattrapage des positions : tous les lieux à la position incertaine, par lots.
    Interruptible et rejouable ; s'arrête après MAX_CONSECUTIVE_FAILURES échecs
    d'affilée (quota). `limit` borne le nombre de lots (pour un pilote).
    """
    from agents.locate_pepites import BATCH_SIZE, LOCATE_PROMPT_VERSION
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        places = places_to_locate(cursor, LOCATE_PROMPT_VERSION)
        batches = [places[i:i + BATCH_SIZE] for i in range(0, len(places), BATCH_SIZE)][:limit]
        logger.info(f"[pépites] positions : {len(places)} lieu(x) à recaler, {len(batches)} lot(s)")
        done = in_a_row = 0
        for number, batch in enumerate(batches, start=1):
            found = relocate(cursor, batch)
            connection.commit()
            if found is None:
                in_a_row += 1
                if in_a_row >= MAX_CONSECUTIVE_FAILURES:
                    logger.warning("[pépites] positions : rattrapage arrêté, l'agent ne répond plus (quota épuisé ?)")
                    break
                continue
            done, in_a_row = done + found, 0
            logger.info(f"[pépites] positions lot {number}/{len(batches)} : {found}/{len(batch)} retrouvée(s),"
                        f" {done} au total")
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


# Une idée déjà connue revient sous le même nom, à la ponctuation près, mais pas toujours
# au même endroit : la position estimée par l'agent varie de quelques kilomètres d'une
# recherche à l'autre (« Vallée du Queffleuth » trouvée deux fois, à 2,2 km d'écart).
# Un nom précis suffit à la reconnaître dans ce rayon ; un nom générique (« Lavoir »)
# peut désigner un autre lieu tout proche, on garde alors 300 m.
SAME_PLACE_KM = 3
SAME_GENERIC_PLACE_KM = 0.3


def same_name(idea: dict, known: dict) -> bool:
    """
    Les deux idées portent-elles le même nom ? Pour deux lieux, le même champ « lieu » suffit :
    l'agenda avait trouvé « Océanopolis et son pavillon tropical rénové », la recherche des lieux
    « Océanopolis » (Brest, 29 novembre 2026), tous deux au lieu « Océanopolis ». Pas pour un
    événement : dix séances au cinéma Le Dauphin ont le même lieu et sont dix idées différentes.
    """
    if name_key(known["nom"]) == name_key(idea["nom"]):
        return True
    place = name_key(idea.get("lieu"))
    both_places = idea.get("categorie") == "lieu" and known.get("categorie") == "lieu"
    return both_places and bool(place) and not is_generic(place) and place == name_key(known.get("lieu"))


def same_place(idea: dict, existing: list) -> dict | None:
    """L'idée déjà en base qui désigne le même lieu que `idea`, ou None."""
    max_km = SAME_GENERIC_PLACE_KM if is_generic(name_key(idea["nom"])) else SAME_PLACE_KM
    return next((c for c in existing if same_name(idea, c)
                 and haversine_distance_km(c["latitude"], c["longitude"], idea["latitude"], idea["longitude"]) < max_km),
                None)


# Le nom de l'agent dans le journal des textes refusés (utils/text_rules).
PEPITES_SOURCE = "agent pépites"


def checked_idea(idea: dict) -> dict | None:
    """
    Une idée de Vany, ses textes passés aux règles de utils/text_rules avant la base (issue #190) : la sortie de l'agent
    est traitée comme une saisie extérieure. Rend None si son nom ou sa description est refusé : l'idée n'est pas
    enregistrée. Un autre texte refusé est vidé, une source au lien refusé est retirée. Chaque refus est journalisé.
    """
    name = kept_name(idea.get("nom"), PEPITES_SOURCE, "nom")
    description = kept_text(idea.get("description"), PEPITES_SOURCE, "description", name)
    if refused(idea.get("nom"), name) or refused(idea.get("description"), description):
        return None
    return {**idea, "nom": name, "description": description,
            "lieu": kept_name(idea.get("lieu"), PEPITES_SOURCE, "lieu", name),
            "commune": kept_name(idea.get("commune"), PEPITES_SOURCE, "commune", name),
            "adresse": kept_address(idea.get("adresse"), PEPITES_SOURCE, "adresse", name),
            "horaires": kept_text(idea.get("horaires"), PEPITES_SOURCE, "horaires", name),
            "tarif": kept_text(idea.get("tarif"), PEPITES_SOURCE, "tarif", name),
            "sources": kept_links(idea.get("sources"), PEPITES_SOURCE, "sources", name)}


def save_pepite(cursor, idea: dict, existing: list, prompt_version: int, model: str, part: str = "lieux") -> None:
    """
    Enregistre une idée trouvée par l'agent. Si elle est déjà en base (same_place),
    on la met à jour : c'est ainsi qu'une idée ancienne est revérifiée (verified_at
    repart de maintenant).
    `part` : la recherche qui l'a trouvée (« lieux » ou « agenda »), notée dans le journal des passages (#276).
    Une idée dont le nom ou la description est refusé par les règles des textes n'est pas enregistrée (checked_idea).
    """
    idea = checked_idea(idea)
    if idea is None:
        return
    same = same_place(idea, existing)
    if same and same.get("position_source") in PRECISE_POSITIONS and idea.get("position_source") not in PRECISE_POSITIONS:
        # Retrouvée un an plus tard, l'idée revient avec une estimation : on garde la
        # position déjà recalée.
        idea.update(latitude=same["latitude"], longitude=same["longitude"], position_source=same["position_source"])
    values = (
        idea["nom"], idea["categorie"], idea["description"], idea.get("commune"),
        json.dumps(idea.get("themes") or []), idea.get("lieu"),
        idea.get("adresse"), idea["latitude"], idea["longitude"], idea.get("position_source"),
        idea.get("date_debut"), idea.get("date_fin"),
        json.dumps(idea.get("jours_semaine") or []), idea.get("horaires"), idea.get("heure_debut"), idea.get("tarif"),
        idea["creneau"],
        idea.get("duree_h"), idea["exterieur"], idea["permanent"], idea["note"],
        json.dumps(idea.get("sources") or [], ensure_ascii=False), prompt_version, model,
    )
    if same:
        cursor.execute("""
            UPDATE pepites SET nom = %s, categorie = %s, description = %s, commune = %s, themes = %s, lieu = %s,
                adresse = %s, latitude = %s, longitude = %s, position_source = %s,
                position_url = IF(position_source = 'source', position_url, NULL), date_debut = %s, date_fin = %s, jours_semaine = %s,
                horaires = %s, heure_debut = %s, tarif = %s, creneau = %s, duree_h = %s, exterieur = %s, permanent = %s, note = %s,
                sources = %s, prompt_version = %s, model = %s, verified_at = NOW()
            WHERE id = %s
        """, (*values, same["id"]))
        passage_store.note_item(cursor, "pepite", same["id"], passage_store.CHANGED, part)
    else:
        cursor.execute("""
            INSERT INTO pepites (nom, categorie, description, commune, themes, lieu, adresse, latitude, longitude,
                position_source, date_debut, date_fin, jours_semaine, horaires, heure_debut, tarif, creneau,
                duree_h, exterieur, permanent, note, sources, prompt_version, model, found_at, verified_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, NOW(), NOW())
        """, values)
        passage_store.note_item(cursor, "pepite", cursor.lastrowid, passage_store.ADDED, part)


# Heure indicative de chaque moment de la journée, pour ranger les pépites d'un jour.
MOMENT_HOURS = {"matin": 10, "midi": 12.5, "apres_midi": 15, "coucher_soleil": 18, "soiree": 21}


def day_order(pepite: dict) -> float:
    """
    Heure indicative d'une pépite dans la journée : le moment choisi par Vany, sinon
    son heure de début, sinon son créneau (une idée choisie avant que Vany ne donne
    le moment, ou classée par le code seul).
    """
    if pepite.get("moment") in MOMENT_HOURS:
        return MOMENT_HOURS[pepite["moment"]]
    if pepite.get("heure_debut") is not None:
        return pepite["heure_debut"]
    return MOMENT_HOURS["soiree"] if pepite.get("creneau") == "soiree" else MOMENT_HOURS["apres_midi"]


def fetch_chosen_pepites(cursor, trip_day_id: int) -> list:
    """Les idées ajoutées à un jour, dans l'ordre de la journée (tableau récap, carte, PDF)."""
    return sorted((c for c in day_links(cursor, trip_day_id) if c["statut"] == "choisie"), key=day_order)


def trail_tips(pepites: list, trace: list) -> list:
    """Les lieux et points de vue sur le parcours, dans l'ordre de la marche (4 au plus)."""
    on_trail = []
    for pepite in pepites:
        rank = trace_position(pepite, trace) if pepite["categorie"] in TRAIL_CATEGORIES else None
        if rank is not None and (pepite.get("note") or 0) >= NOTE_MIN:
            on_trail.append((rank, pepite))
    on_trail.sort(key=lambda item: item[0])
    return [pepite for _, pepite in on_trail[:MAX_TRAIL_TIPS]]


def fetch_trail_tips(cursor, hike_mongo_id: str | None) -> list:
    """
    Conseils « En chemin » d'un jour de rando (tableau récap, carte, PDF). Aucun appel
    à l'agent : on réutilise les idées déjà en base autour du tracé.
    """
    trace = hike_trace(hike_mongo_id) if hike_mongo_id else []
    if not trace:
        return []
    south, west, _, _ = get_bounding_box(min(p[0] for p in trace), min(p[1] for p in trace), TRAIL_KM)
    _, _, north, east = get_bounding_box(max(p[0] for p in trace), max(p[1] for p in trace), TRAIL_KM)
    cursor.execute("SELECT * FROM pepites WHERE latitude BETWEEN %s AND %s AND longitude BETWEEN %s AND %s",
                   (south, north, west, east))
    return trail_tips([_read_pepite_row(row) for row in cursor.fetchall()], trace)


def trail_tips_for_hikes(hike_ids: list) -> dict:
    """
    Recommandations « En chemin » de Vany pour des randos, dès leur choix (étape 2) :
    {id de la rando: [lieux dans l'ordre de la marche]}. Une rando sans lieu repéré
    n'apparaît pas.
    """
    if not hike_ids:
        return {}
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(f"SELECT id, mongo_id FROM hikes WHERE id IN ({', '.join(['%s'] * len(hike_ids))})",
                       list(hike_ids))
        tips = {}
        for hike in cursor.fetchall():
            found = fetch_trail_tips(cursor, hike["mongo_id"])
            if found:
                tips[hike["id"]] = [trail_tip_display(tip) for tip in found]
        return tips
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


# =============================================================================
# 5. CHERCHER (AGENT) ET PRÉPARER LES IDÉES D'UN JOUR
# =============================================================================

def known_names_for(mode: str, in_zone: list) -> list:
    """
    Les idées de la zone que l'agent ne doit pas reproposer : celles qu'on connaît déjà et qui
    sont à jour ; une idée trop ancienne peut être retrouvée, elle est alors mise à jour.
    La recherche des lieux ne reçoit que les lieux permanents : un musée trouvé par l'agenda
    (le musée Mémoires 39-45 de Plougonvelin) peut ainsi être retrouvé par elle et passer dans
    « À voir en toute saison » (permanent = 1).
    """
    now = datetime.now()
    return [c["nom"] for c in in_zone if is_fresh(c, now) and (mode == "agenda" or c.get("permanent"))]


def search_and_store(cursor, day: dict, mode: str, trip_day_id: int = None, raise_errors: bool = False) -> int | None:
    """
    Lance une recherche de l'agent ("lieux" ou "agenda") pour la zone et enregistre
    ce qu'il trouve. Renvoie le nombre d'idées, ou None si l'agent n'a pas répondu
    (quota épuisé, délai dépassé, réglage du .env incomplet...) : rien n'est alors enregistré, la recherche
    sera retentée à la prochaine occasion.
    `raise_errors` (chaîne « pepites », issue #276) : l'erreur de l'agent remonte au lieu
    d'être écrite dans le journal, pour que le passage la garde comme raison de son échec.
    """
    # Import ici et non en haut du fichier : les agents importent eux-mêmes ce module.
    from agents.discover_places import search_places
    from agents.find_pepites import search_agenda
    from agents.llm_config import LLMConfigError
    from agents.llm_service import LLMUnavailable

    # Cette lecture sert seulement à dire à Vany ce qu'il ne doit pas reproposer : elle aura vieilli de plusieurs
    # minutes à la fin de sa recherche, l'enregistrement relit donc la base (_save_ideas).
    known_names = known_names_for(mode, find_candidates(cursor, day))
    try:
        search = search_places if mode == "lieux" else search_agenda
        # La recherche dure plusieurs minutes : la transaction de nos lectures se termine avant (issue #296).
        MySQLUtils.end_transaction(cursor)
        ideas, model, version = search(day, known_names)
    except (LLMUnavailable, LLMConfigError, json.JSONDecodeError) as error:
        if raise_errors:
            raise
        logger.warning(f"[pépites] {mode} {day.get('spot_name') or day.get('city_name')} : recherche échouée : {error}")
        return None
    # La position de chaque idée est cherchée avant de prendre le verrou : le site des adresses peut être lent ou muet.
    for idea in ideas:
        locate(cursor, idea)
    # Les idées s'écrivent en une transaction, sous le verrou commun aux étapes de la file (issue #361).
    _save_even_if_busy(cursor, lambda: _save_ideas(cursor, day, mode, ideas, version, model, trip_day_id),
                       f"les pépites de {day.get('spot_name') or day.get('city_name')}")
    return len(ideas)


# Combien de secondes l'enregistrement des pépites attend le verrou commun, au lieu des 10 minutes des autres étapes : un
# voyageur attend ses idées. Une écriture qui n'interroge aucun site est courte : au plus 0,4 seconde pour les pharmacies
# d'une ville (mesuré sur une base d'essai).
PEPITES_LOCK_WAIT_S = 10


def _save_even_if_busy(cursor, save, label: str) -> None:
    """
    Lance save() puis termine la transaction, sous le verrou commun ; si une autre étape le garde plus de
    PEPITES_LOCK_WAIT_S secondes, enregistre quand même, sans lui. La recherche est déjà payée, et ses idées ne sont qu'en mémoire :
    le 30 décembre 2026, six idées du Conquet (0,89 $) ont été perdues après 10 minutes d'attente.
    Sans le verrou, MySQL protège toujours l'écriture, refaite en cas d'interblocage. Le seul risque est une pépite en
    double, si la recherche d'une ville voisine s'enregistre au même instant (choix de l'utilisatrice, 30 décembre 2026).
    """
    def save_and_commit():
        """Toute la transaction, jusqu'au commit."""
        save()
        MySQLUtils.end_transaction(cursor)

    try:
        with MySQLUtils.write_lock(label, PEPITES_LOCK_WAIT_S):
            MySQLUtils.retry_on_deadlock(save_and_commit, label)
    except WriteLockTimeout as error:
        logger.warning(f"[pépites] {error} ; enregistrement sans le verrou")
        MySQLUtils.retry_on_deadlock(save_and_commit, label)


def _save_ideas(cursor, day: dict, mode: str, ideas: list, version: int, model: str, trip_day_id: int | None) -> None:
    """
    Enregistre chaque idée trouvée par l'agent, déjà placée (locate), puis note la recherche (search_and_store).
    Les pépites de la zone sont relues avant chaque idée, sous le verrou d'écriture : les recherches de deux villes
    voisines, lancées pendant le même passage, enregistraient chacune la Tour de Moricq, car chacune comparait ses
    idées aux pépites lues avant sa recherche, avant que l'autre n'écrive (issue #417). Relire avant chaque idée
    reconnaît aussi un lieu donné deux fois dans la même réponse.
    """
    for idea in ideas:
        save_pepite(cursor, idea, find_candidates(cursor, day), version, model, part=mode)
    record_search(cursor, day, mode, len(ideas), version, trip_day_id)


# Les jours du voyage (trip_days.id) où Vany n'a pas pu chercher : budget épuisé ou agent sans réponse (issue #198).
_paused_days = set()


def trip_search(cursor, day: dict, mode: str, trip_day_id: int = None) -> None:
    """
    Une recherche de Vany pour un jour du voyage, seulement si le budget le permet (issue #198).
    Sans budget, ou si l'agent ne répond pas, le jour est noté « en pause » ; une recherche réussie retire la note.
    Les recherches des chaînes (lieux d'une ville) ne passent pas par ici : c'est la file des passages qui les retient.
    """
    reason = budget_service.vany_block()
    if reason:
        logger.info(f"[pépites] {mode} {day.get('spot_name') or day.get('city_name')} : pas de recherche, {reason}")
        found = None
    else:
        # Les appels sont notés au nom du voyage (llm_calls), lieux compris : sans cela, la recherche des lieux qu'un
        # voyage lance dans une zone nouvelle restait sans voyage ni ville, et le coût de ce voyage paraissait plus
        # bas qu'il n'est (issue #207, quatre appels de discover_places en novembre 2026).
        with mesure_objet("plan", day.get("plan_id")):
            found = search_and_store(cursor, day, mode, trip_day_id=trip_day_id)
    with _running_lock:
        if found is None:
            _paused_days.add(day["trip_day_id"])
        else:
            _paused_days.discard(day["trip_day_id"])


def is_paused(trip_day_id: int) -> bool:
    """Vany a-t-elle dû renoncer à une recherche de ce jour (budget épuisé, agent sans réponse) ?"""
    with _running_lock:
        return trip_day_id in _paused_days


def search_zone(plan_id: int, day_number: int) -> None:
    """
    Recherches autour de la ville du jour, lancées dès qu'elle est choisie (étape 1) :
    l'agenda aux dates du séjour, et les lieux si l'ETL ne les a pas encore cherchés.
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        day = load_day_context(cursor, plan_id, day_number)
        if day is None:
            return
        for mode in missing_searches(cursor, day):
            trip_search(cursor, day, mode)
            connection.commit()
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


def _city_context(cursor, city: dict) -> dict:
    """Une ville vue comme une zone de recherche des lieux : son centre et ses randos."""
    cursor.execute("SELECT name FROM hikes WHERE city_id = %s ORDER BY name", (city["id"],))
    return {"city_name": city["name"], "has_spot": False, "points": [(city["latitude"], city["longitude"])],
            "trip_hikes": [row["name"] for row in cursor.fetchall()]}


def _search_places(cursor, city: dict) -> str:
    """
    Cherche les lieux d'une ville, sauf si une recherche récente couvre déjà sa zone.
    Renvoie "couverte" (rien à faire), "faite" ou "echec" (l'agent n'a pas répondu).
    """
    if _places_covered(cursor, city):
        return "couverte"
    zone = _city_context(cursor, city)
    # Les appels de discover_places et locate_pepites sont mesurés au nom de cette commune (llm_calls).
    with mesure_objet("commune", city["id"]):
        if search_and_store(cursor, zone, "lieux") is None:
            return "echec"
        # Puis la position exacte des lieux trouvés que le code n'a pas su recaler.
        # Un échec ici n'empêche pas la ville d'être faite : relocate_missing reprendra.
        relocate_zone(cursor, zone)
    return "faite"


def _places_covered(cursor, city: dict) -> bool:
    """Une recherche récente des lieux couvre-t-elle déjà la zone de la ville ?"""
    return recent_search_exists(cursor, _city_context(cursor, city), "lieux", covering_version("lieux"))


def search_city_places(city_id: int) -> None:
    """
    Lieux incontournables autour de la ville `city_id` (cities.id), cherchés une fois pour toutes, lancés à la main
    (agents/discover_places.py) : la position des lieux trouvés est recalée sur les POI de la ville (locate).
    Le numéro, pas le nom : avec le nom, Beaumont (Puy-de-Dôme) aurait pris Beaumont (Haute-Savoie), la plus ancienne
    en base, sans rien dire (issue #443).
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT id, name, latitude, longitude FROM cities WHERE id = %s", (city_id,))
        city = cursor.fetchone()
        if city is None:
            logger.warning(f"[pépites] lieux : ville inconnue ({city_id})")
            return
        _search_places(cursor, city)
        connection.commit()
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


def search_city_for_chain(city_id: int) -> dict:
    """
    La partie « lieux » de la chaîne des pépites d'une ville (services/pepite_chain.py, issue #276) : les lieux
    incontournables autour de la ville, cherchés par Vany puis placés, comme à l'ajout de la ville. Renvoie le bilan
    {"pepites_trouvees": n}, ou {"pepites_trouvees": 0, "zones_deja_couvertes": 1} quand une recherche récente couvre
    déjà sa zone : rien n'est alors recherché, et cela ne coûte rien.
    L'erreur de Vany (quota, surcharge) remonte : le passage la garde comme raison de son échec.
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT id, name, latitude, longitude FROM cities WHERE id = %s", (city_id,))
        city = cursor.fetchone()
        if _places_covered(cursor, city):
            return {"pepites_trouvees": 0, "zones_deja_couvertes": 1}
        zone = _city_context(cursor, city)
        with mesure_objet("commune", city["id"]):
            found = search_and_store(cursor, zone, "lieux", raise_errors=True)
            # La position exacte des lieux que le code n'a pas su recaler ; un échec ici ne fait pas échouer la
            # partie : relocate_missing reprendra ces lieux.
            relocate_zone(cursor, zone)
        connection.commit()
        return {"pepites_trouvees": found}
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


# Après autant d'échecs d'affilée, l'agent ne répond plus (quota de l'abonnement
# épuisé le plus souvent) : le rattrapage s'arrête au lieu d'échouer ville après ville.
MAX_CONSECUTIVE_FAILURES = 3


def run_catch_up(cities: list, search_city, limit: int = None) -> dict:
    """
    Boucle du rattrapage : `search_city(city)` renvoie "couverte", "faite" ou "echec".
    S'arrête après `limit` recherches lancées, ou après MAX_CONSECUTIVE_FAILURES échecs
    d'affilée. Renvoie le bilan {"faites", "echecs", "arret"}.
    Le compteur « ville N/total » suit la liste reçue ; une ville peut y être passée
    parce qu'une voisine cherchée entre-temps couvre déjà sa zone : il en reste donc
    « au plus » total - N.
    """
    done = failed = in_a_row = 0
    total = len(cities)
    for position, city in enumerate(cities, start=1):
        if limit is not None and done + failed >= limit:
            break
        status = search_city(city)
        if status == "couverte":
            continue
        logger.info(f"[pépites] rattrapage ville {position}/{total} : {city['name']}"
                    f" {'faite' if status == 'faite' else 'en échec'}, reste au plus {total - position} ville(s)")
        if status == "faite":
            done, in_a_row = done + 1, 0
            continue
        failed, in_a_row = failed + 1, in_a_row + 1
        if in_a_row >= MAX_CONSECUTIVE_FAILURES:
            logger.warning(f"[pépites] rattrapage arrêté à {city['name']} : {in_a_row} échecs d'affilée,"
                           " l'agent ne répond plus (quota épuisé ?). Relancer plus tard : il reprendra"
                           " aux villes qui n'ont pas encore de lieux.")
            return {"faites": done, "echecs": failed, "arret": True}
    return {"faites": done, "echecs": failed, "arret": False}


def search_missing_places(limit: int = None) -> None:
    """
    Rattrapage : cherche les lieux de toutes les villes déjà en base qui n'en ont pas
    encore (2 à 3 min par ville). Interruptible et rejouable : une ville dont la zone
    est déjà couverte, par elle-même ou par une voisine à moins de 5 km, est passée ;
    une ville en échec n'est pas notée et sera retentée. `limit` borne le nombre de
    recherches (pour un pilote).
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("SELECT id, name, latitude, longitude FROM cities ORDER BY id")
        cities = cursor.fetchall()
        # Seules les villes encore sans lieux sont comptées : le compteur dit ce qui reste.
        todo = [city for city in cities if not _places_covered(cursor, city)]
        logger.info(f"[pépites] rattrapage : {len(todo)} ville(s) sans lieux sur {len(cities)}")

        def search_city(city):
            status = _search_places(cursor, city)
            connection.commit()
            return status

        report = run_catch_up(todo, search_city, limit)
        left = sum(1 for city in todo if not _places_covered(cursor, city))
        logger.info(f"[pépites] rattrapage {'interrompu' if report['arret'] or left else 'terminé'} :"
                    f" {report['faites']} recherche(s) faite(s), {report['echecs']} échec(s),"
                    f" {left} ville(s) encore sans lieux")
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


def _top_up(cursor, day: dict, proposed: set, section: str) -> int:
    """
    Complète une section des propositions du jour (`proposed`, mis à jour) jusqu'à
    MAX_IDEAS. Le code retient les idées possibles ce jour-là, les plus proches
    (POOL_SIZE) ; Vany y choisit les meilleures pour cette journée, avec une phrase pour
    chacune et son coup de cœur (agents/choose_pepites.py). S'il ne répond pas, le code
    prend les plus proches. Renvoie le nombre de places restant dans la section.
    """
    from agents.choose_pepites import choose_pepites

    links = day_links(cursor, day["trip_day_id"])
    in_section = [c for c in links if c["id"] in proposed and pepite_section(c) == section]
    slots = MAX_IDEAS[section] - len(in_section)
    if slots <= 0:
        return 0
    excluded = {c["id"] for c in links} | ids_used_elsewhere(cursor, day)
    program = program_elsewhere(cursor, day)
    ideas = [evaluate(c, day) for c in find_candidates(cursor, day, candidates_radius_km(day))
             if c["id"] not in excluded and pepite_section(c) == section and not same_site_as(c, program)
             and not is_minor_heritage(c)]
    pool = sorted((i for i in ideas if i), key=lambda i: i["closeness"])
    if is_rainy(day):
        # Sous la pluie, il reste surtout des idées à l'abri : on varie les genres (pas deux églises).
        pool = one_per_kind(pool, {idea_kind(c) for c in in_section})
    pool = pool[:POOL_SIZE]
    if not pool:
        return slots

    already = [c["nom"] for c in links if c["id"] in proposed]
    # Vany prend jusqu'à une minute pour choisir : la transaction se termine avant (issue #296).
    MySQLUtils.end_transaction(cursor)
    # Budget de Vany épuisé (issue #198) : pas d'appel pour choisir, le code prend les plus proches.
    choice = None if budget_service.vany_block() else choose_pepites(day, pool, slots, already, program)
    if choice is None:
        choice = {"ids": [i["id"] for i in pool[:slots]], "why": {}, "moment": {}, "favorite": None}
    # Un coup de cœur par section : celui d'un choix précédent est gardé.
    if any(c["coup_de_coeur"] for c in in_section):
        choice["favorite"] = None
    for pepite_id in choice["ids"]:
        cursor.execute("INSERT INTO trip_day_pepites (trip_day_id, pepite_id, pourquoi, moment, coup_de_coeur)"
                       " VALUES (%s, %s, %s, %s, %s)",
                       (day["trip_day_id"], pepite_id, choice["why"].get(pepite_id),
                        choice["moment"].get(pepite_id), pepite_id == choice["favorite"]))
        proposed.add(pepite_id)
    return slots - len(choice["ids"])


def _still_proposed(cursor, day: dict) -> set:
    """Les idées proposées ou ajoutées à ce jour, toujours compatibles avec lui."""
    return {link["id"] for link in day_links(cursor, day["trip_day_id"])
            if link["statut"] in ("proposee", "choisie") and evaluate(link, day) is not None}


def prepare_day(plan_id: int, day_number: int) -> None:
    """
    Premier temps, appelé à chaque choix de spot ou d'« autre hébergement », en quelques
    secondes : l'étape 5 n'attend pas l'agenda pour proposer ce qui est déjà en base.
    Sans spot, les idées sont choisies autour du centre de la commune (carte #231).
      1. retire les idées devenues incompatibles (le jour a pu être modifié) ;
         une idée CHOISIE passe en 'retiree' pour prévenir l'utilisateur ;
      2. complète chaque section avec les idées en base ;
      3. lance le second temps en tâche de fond (complete_day).
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        day = load_day_context(cursor, plan_id, day_number)
        if day is None:
            return

        still_proposed = _still_proposed(cursor, day)
        for link in day_links(cursor, day["trip_day_id"]):
            if link["id"] in still_proposed or link["statut"] == "retiree":
                continue
            if link["statut"] == "choisie":
                cursor.execute("UPDATE trip_day_pepites SET statut = 'retiree' WHERE trip_day_id = %s AND pepite_id = %s",
                               (day["trip_day_id"], link["id"]))
            else:
                cursor.execute("DELETE FROM trip_day_pepites WHERE trip_day_id = %s AND pepite_id = %s",
                               (day["trip_day_id"], link["id"]))
        connection.commit()

        for section in MAX_IDEAS:
            _top_up(cursor, day, still_proposed, section)
            connection.commit()
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)
    start_completion(plan_id, day_number)


def searches_to_run(missing: list, free: dict) -> list:
    """Parmi les recherches qui manquent, celles qui peuvent encore remplir une section."""
    section_of_search = {"lieux": "saison", "agenda": "sejour"}
    return [mode for mode in missing if free[section_of_search[mode]] > 0]


def search_spot_zone(cursor, connection, day: dict, free: dict) -> None:
    """
    Recherches de l'agent dans la zone du spot, s'il reste de la place dans une section :
      - les recherches qui manquent (agenda, lieux) ;
      - ou, si le séjour a déjà pris les lieux de la zone (long séjour au même endroit) :
        recherche complémentaire de lieux, une seule fois pour ce jour.
    """
    missing = missing_searches(cursor, day)
    for mode in searches_to_run(missing, free):
        trip_search(cursor, day, mode)
        connection.commit()
    if free["saison"] > 0 and "lieux" not in missing:
        in_zone = {c["id"] for c in find_candidates(cursor, day)}
        if in_zone & ids_used_elsewhere(cursor, day) and not complementary_search_done(cursor, day["trip_day_id"]):
            trip_search(cursor, day, "lieux", trip_day_id=day["trip_day_id"])
            connection.commit()


def complete_day(plan_id: int, day_number: int) -> None:
    """
    Second temps, en tâche de fond : le voyageur peut continuer sans attendre.
    Attend la recherche lancée au choix de la ville (_search_lock), propose ce qu'elle a
    trouvé, puis, avec un spot, lance les recherches de sa zone (search_spot_zone) et
    propose ce qu'elles ont trouvé (le rappel de la barre du bas, day_news).
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        day = load_day_context(cursor, plan_id, day_number)
        if day is None:
            return
        with _choice_lock(plan_id):
            still_proposed = _still_proposed(cursor, day)
            free = {section: _top_up(cursor, day, still_proposed, section) for section in MAX_IDEAS}
            connection.commit()

        # Sans spot, Vany se base sur le centre de la commune : la recherche lancée au
        # choix de la ville l'a déjà couvert. Aucun appel payant de plus (carte #231),
        # même si cette recherche a échoué : elle sera retentée au prochain choix de ville.
        if day["has_spot"]:
            search_spot_zone(cursor, connection, day, free)

        # Le spot a pu changer pendant la recherche : on repart de l'état du jour.
        day = load_day_context(cursor, plan_id, day_number)
        if day:
            with _choice_lock(plan_id):
                still_proposed = _still_proposed(cursor, day)
                for section in MAX_IDEAS:
                    _top_up(cursor, day, still_proposed, section)
                connection.commit()
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


# Tâches en cours, pour répondre "recherche" à la page récap pendant ce temps.
# Même principe que le rafraîchissement météo de api/routers/step1.py.
_searching = set()   # (plan_id, day_number) : recherches lancées au choix de la ville
_preparing = set()   # (plan_id, day_number) : préparations lancées au choix du spot
_completing = set()  # (plan_id, day_number) : second temps, recherches et idées qu'elles apportent
_running_lock = threading.Lock()
# Deux verrous par séjour. Les recherches passent l'une après l'autre, pour ne pas
# chercher deux fois la même chose ; la préparation d'un jour ne les attend pas. Les choix
# de Vany aussi passent l'un après l'autre : deux choix simultanés proposeraient la même idée.
_search_locks = {}
_choice_locks = {}


def _search_lock(plan_id: int) -> threading.Lock:
    with _running_lock:
        return _search_locks.setdefault(plan_id, threading.Lock())


def _choice_lock(plan_id: int) -> threading.Lock:
    with _running_lock:
        return _choice_locks.setdefault(plan_id, threading.Lock())


def _start_in_background(task, running: set, lock_of_plan, plan_id: int, day_number: int) -> None:
    """
    Lance task(plan_id, day_number) en tâche de fond, sauf si elle tourne déjà.
    Chaque action d'un voyageur (ville choisie, spot choisi, complément du jour) reçoit son identifiant de passage :
    tous ses appels à Vany le portent dans llm_calls, et on sait ce qu'a coûté la préparation d'un jour (issue #276).
    Pas de ligne dans la table passages : ce ne sont pas des chaînes qu'on relance depuis la supervision.
    """
    key = (plan_id, day_number)
    with _running_lock:
        if key in running:
            return
        running.add(key)

    def run():
        try:
            with lock_of_plan(plan_id), mesure_passage(new_passage_id()):
                task(plan_id, day_number)
        except Exception as error:   # une tâche de fond ne doit jamais planter l'API
            logger.error(f"[pépites] plan {plan_id} jour {day_number} : {task.__name__} a échoué : {error}")
        finally:
            with _running_lock:
                running.discard(key)

    threading.Thread(target=run, daemon=True).start()


def running_background_tasks() -> int:
    """Le nombre de recherches et de préparations de pépites qui tournent en ce moment dans cette API."""
    with _running_lock:
        return len(_searching) + len(_preparing) + len(_completing)


def wait_for_background_tasks(max_seconds: float, pause_seconds: float = 2.0) -> int:
    """
    Attend que les recherches et préparations de pépites en cours soient finies, au plus max_seconds secondes.
    Appelée à l'arrêt de l'API (main.py) : ces tâches tournent dans des fils « daemon », que l'arrêt du programme
    couperait net, et le voyageur perdrait les idées de sa journée (et les appels déjà payés). Renvoie le nombre de
    tâches encore en cours à la fin de l'attente : 0 si tout est fini.
    """
    waited = 0.0
    while running_background_tasks() > 0 and waited < max_seconds:
        time.sleep(pause_seconds)
        waited += pause_seconds
    return running_background_tasks()


def start_zone_search(plan_id: int, day_number: int) -> None:
    """Ville choisie (étape 1) : recherche autour de la ville, en tâche de fond."""
    _start_in_background(search_zone, _searching, _search_lock, plan_id, day_number)


def start_preparation(plan_id: int, day_number: int) -> None:
    """Spot choisi (étape 3) : préparation des idées du jour, en tâche de fond."""
    _start_in_background(prepare_day, _preparing, _choice_lock, plan_id, day_number)


def start_completion(plan_id: int, day_number: int) -> None:
    """Second temps de la préparation : recherches manquantes, après celle de la ville."""
    _start_in_background(complete_day, _completing, _search_lock, plan_id, day_number)


# =============================================================================
# 6. CE QUE L'API RENVOIE ET LES CHOIX DE L'UTILISATEUR
# =============================================================================

def reference_point(day: dict) -> dict:
    """
    Le point sur lequel Vany se base pour ce jour, que la page montre sur la carte et
    nomme dans son texte ("label") : le spot s'il est choisi, sinon le centre de la
    commune, comme l'étape 4 pour les services (carte #231 : une voyageuse hébergée
    chez des amis à Plougonvelin).
    """
    if day["has_spot"]:
        reference = {"is_spot": True, "name": day["spot_name"],
                     "latitude": day["spot_latitude"], "longitude": day["spot_longitude"]}
    else:
        reference = {"is_spot": False, "name": day["city_name"],
                     "latitude": day["city_latitude"], "longitude": day["city_longitude"]}
    # Le départ de la rando ne compte qu'avec un spot (voir load_day_context).
    with_hike = day["has_spot"] and day.get("hike_latitude") is not None
    return reference | {"label": pepite_reference_label(reference["is_spot"], reference["name"], with_hike)}


def get_day_state(plan_id: int, day_number: int) -> dict:
    """
    Contenu de l'étape « Les pépites de Vany » pour un jour :
      - 'recherche'    : la préparation tourne encore, ou aucune idée n'est prête ;
      - 'propositions' : les idées (champ "ideas", chacune avec sa "section" et "added"
                         si elle est ajoutée à la journée), éventuellement "removed", le
                         nom d'une idée ajoutée qui ne tient plus, "agenda_pending"
                         tant que les recherches peuvent encore apporter des idées (la
                         page continue de redemander), et "sejour_pending" si, en plus,
                         la section « Pendant ton séjour » a encore une place libre (la
                         page montre alors l'encadré « Vany cherche… ») ;
      - 'pause'        : aucune idée, et Vany n'a pas pu chercher (budget du jour épuisé, agent sans réponse,
                         issue #198) ; la page dit que Vany ne peut plus chercher aujourd'hui ;
      - 'rien'         : Vany a cherché pour ce jour mais n'a rien trouvé ;
      - 'vide'         : pas de recherche pour ce jour (ancien plan).
    Avec des idées, "vany_pause" dit aussi que Vany n'a pas pu chercher : la page garde les idées et remplace
    l'encadré « Vany cherche… » par le même message.
    "trail_tips" donne les lieux à voir en chemin sur la rando du jour et "reference"
    le point sur lequel Vany se base (le spot, ou le centre de la commune sans spot) :
    la page cadre sa carte dessus sans attendre la fin de la recherche.
    """
    with _running_lock:
        key = (plan_id, day_number)
        preparing = key in _preparing
        pending = key in _searching or key in _completing

    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        day = load_day_context(cursor, plan_id, day_number)
        if day is None:
            return {"state": "vide"}
        links = day_links(cursor, day["trip_day_id"])
        searched = any(recent_search_exists(cursor, day, mode) for mode in SEARCH_FRESH_DAYS)
        trail_tips = fetch_trail_tips(cursor, day["hike_mongo_id"])
        paused = is_paused(day["trip_day_id"])
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)

    context = {
        "trail_tips": [trail_tip_display(tip) for tip in trail_tips],
        "reference": reference_point(day),
    }
    if preparing:
        return {"state": "recherche"} | context
    removed = next((c["nom"] for c in links if c["statut"] == "retiree"), None)
    # evaluate() garde le statut de la ligne ; une idée devenue incompatible depuis
    # la préparation (ex : la date d'une expo est passée) n'est plus montrée.
    ideas = [i for i in (evaluate(c, day) for c in links if c["statut"] in ("proposee", "choisie")) if i]
    if not ideas and pending:
        return {"state": "recherche"} | context
    if not ideas and not removed and paused:
        return {"state": "pause"} | context
    if not ideas and not removed:
        state = pepite_nothing_texts(day["day_date"], context["reference"]["label"]) | {"state": "rien"} if searched else {"state": "vide"}
        return state | context
    texts = pepite_day_texts(day["day_date"], day["hike_duration_h"], free_time_h(day["hike_duration_h"]),
                             context["reference"]["label"])
    return texts | context | {"state": "propositions", "removed": removed, "agenda_pending": pending,
                              "sejour_pending": pending and not paused and sejour_has_room(ideas),
                              "vany_pause": paused and not pending,
                              "ideas": [pepite_display(i, top=top) for i, top in arrange_ideas(ideas)]}


def sejour_has_room(ideas: list) -> bool:
    """
    Vrai si la section « Pendant ton séjour » a encore une place libre (moins de
    MAX_IDEAS["sejour"] idées). Le second temps de la préparation ne complète que les
    places vides : une section pleine ne recevra plus rien, même si une recherche tourne
    encore. L'encadré « Vany cherche… » n'a alors plus lieu d'être (issue #421, cas réel
    du 29 novembre : deux idées affichées et l'encadré disait encore que Vany cherchait).
    """
    in_sejour = [i for i in ideas if pepite_section(i) == "sejour"]
    return len(in_sejour) < MAX_IDEAS["sejour"]


def arrange_ideas(ideas: list) -> list:
    """
    Ordre d'affichage : les intemporels, puis les idées du séjour ; dans chaque section,
    le coup de cœur en tête, puis les plus proches. Renvoie [(idée, coup de cœur ?)].
    Un coup de cœur par section, désigné par Vany. Si Vany n'a pas répondu, la mieux notée
    des intemporels prend le badge ; une idée du séjour ne l'a que s'il l'a désignée.
    """
    arranged = []
    for section in MAX_IDEAS:
        in_section = [i for i in ideas if pepite_section(i) == section]
        favorite = next((i for i in in_section if i.get("coup_de_coeur")), None)
        if favorite is None and section == "saison":
            favorite = max(in_section, key=lambda i: i.get("note") or 0, default=None)
        arranged += [(i, i is favorite) for i in sorted(in_section, key=lambda i: (i is not favorite, i["closeness"]))]
    return arranged


def day_news(plan_id: int) -> list:
    """
    Les idées du séjour arrivées depuis la dernière visite de l'étape 5, jour par jour,
    pour le rappel de la barre du bas : le voyageur a pu continuer sans attendre l'agenda.
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT td.day_number, td.city_id, td.hike_id, td.spot_id, tp.start_date,
                   COUNT(*) AS nb, MAX(tdp.coup_de_coeur) AS favorite
            FROM trip_day_pepites tdp
            JOIN trip_days td ON td.id = tdp.trip_day_id
            JOIN trip_plans tp ON tp.id = td.trip_plan_id
            JOIN pepites p ON p.id = tdp.pepite_id
            WHERE td.trip_plan_id = %s AND tdp.vue = 0 AND p.permanent = 0 AND tdp.statut = 'proposee'
            GROUP BY td.id ORDER BY td.day_number
        """, (plan_id,))
        return [{"day_number": row["day_number"], "city_id": row["city_id"], "hike_id": row["hike_id"],
                 "spot_id": row["spot_id"],
                 "text": pepite_news_text(row["nb"], row["start_date"] + timedelta(days=row["day_number"] - 1),
                                          row["favorite"])}
                for row in cursor.fetchall()]
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


def mark_seen(plan_id: int, day_number: int) -> None:
    """Le voyageur a vu les idées de ce jour à l'étape 5 : le rappel n'a plus lieu d'être."""
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            UPDATE trip_day_pepites tdp JOIN trip_days td ON td.id = tdp.trip_day_id
            SET tdp.vue = 1 WHERE td.trip_plan_id = %s AND td.day_number = %s
        """, (plan_id, day_number))
        connection.commit()
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


def _trip_day_id(cursor, plan_id: int, day_number: int) -> int | None:
    cursor.execute("SELECT id FROM trip_days WHERE trip_plan_id = %s AND day_number = %s", (plan_id, day_number))
    row = cursor.fetchone()
    return row["id"] if row else None


def set_added(plan_id: int, day_number: int, pepite_id: int, added: bool) -> None:
    """Ajoute une idée à la journée (added=True) ou l'en retire ; plusieurs idées peuvent être ajoutées."""
    connection = MySQLUtils.connect()
    cursor = connection.cursor(dictionary=True)
    try:
        trip_day_id = _trip_day_id(cursor, plan_id, day_number)
        if trip_day_id is None:
            return
        cursor.execute("UPDATE trip_day_pepites SET statut = %s WHERE trip_day_id = %s AND pepite_id = %s",
                       ("choisie" if added else "proposee", trip_day_id, pepite_id))
        if added:
            # L'utilisateur a fait un nouveau choix : l'ancienne idée "retiree" n'a plus à être signalée.
            cursor.execute("DELETE FROM trip_day_pepites WHERE trip_day_id = %s AND statut = 'retiree'", (trip_day_id,))
        connection.commit()
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)
