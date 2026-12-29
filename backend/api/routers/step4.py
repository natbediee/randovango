import re
import unicodedata
from collections import Counter
from datetime import date

from fastapi import APIRouter, Query, Depends, HTTPException
from services.commerce_selection_service import (COMMERCE_SERVICES, OWN_TAB, PROVEN_ONLY_TABS, SHOP_CATEGORY_LABELS,
                                                 SHOPS_SHOWN, keep_proven)
from api.dependencies import get_current_traveller, require_plan_owner
from api.models.fuel_choices import FuelChoice
from api.models.trip_days import DayChoice
from api.trip_limits import DEFAULT_RADIUS_KM, check_day_in_trip, check_radius
from services.fuel_choice_service import ALLOWED_FUELS, get_fuel_choice, save_fuel_choice
from services.city_services_store import find_city, find_city_services
from services.plan_service import insert_or_update_plan
from services.service_commune import is_generic_name, searches_by_commune
from services.station_selection_service import (closure_label, is_closed_for_good, is_motorway, price_badges,
                                                prices_summary, station_maps_url)
from services.restaurant_selection_service import (TABLE_CATEGORY_LABELS, TABLES_SHOWN, is_new, is_out_of_season, maps_url,
                                                   season_label)
from etl.load.load_carburants import FUEL_SERVICE, SOURCE_NAME as FUEL_SOURCE
from etl.load.load_pharmacies import PHARMACY_SERVICE, SOURCE_NAME as PHARMACY_SOURCE
from etl.transform.transform_osm import PUBLIC_FACILITY_TYPES
from utils.db_utils import MySQLUtils
from utils import display_utils
from utils.display_utils import enrich_poi, poi_subtitle, proved_by_its_link
from utils.geo_utils import address_town, city_commune, haversine_distance_km
from utils.service_utils import POI_FRONTEND_CATEGORY_MAP
from utils.paris_time import paris_today

router = APIRouter()

MAX_POI_PER_CATEGORY = 10
RESTAURANT_SERVICE = "restaurant"
RESTAURATION_CATEGORY = "restauration"
COMMERCE_CATEGORY = "commerce"
CAFE_CATEGORY = "cafe"
SUPERMARKET_CATEGORY = "supermarche"
LAUNDRY_CATEGORY = "laverie"
# Les onglets dont un agent écrit des fiches, et combien de fiches de la commune y sont montrées.
SHEETS_SHOWN = {RESTAURATION_CATEGORY: TABLES_SHOWN, COMMERCE_CATEGORY: SHOPS_SHOWN, CAFE_CATEGORY: SHOPS_SHOWN,
                SUPERMARKET_CATEGORY: SHOPS_SHOWN, LAUNDRY_CATEGORY: SHOPS_SHOWN}
# Toutes les cartes de services ont le bouton Google Maps (7 novembre 2026). Celui d'une station se construit à part,
# avec la marque, pour tomber sur la station et non sur le supermarché voisin (services/station_selection_service.py).
FUEL_CATEGORY = "gasoil"
# Les onglets des points d'eau et des toilettes : leur lien Google part toujours de la position, même quand OSM leur donne
# un nom (« Lavoir », « Toilettes »). Chercher ce nom pourrait ouvrir le lavoir d'une autre commune.
POSITION_TABS = {"eau", "toilettes"}
# Toilettes et douches d'OSM (issue #193) : l'étiquette access dit à qui elles sont ouvertes.
# Réservées aux clients (camping, médiathèque, restaurant), privées ou fermées : jamais montrées.
CLOSED_ACCESS = {"customers", "private", "no"}
# Seul access=yes dit « ouvert à tous ». Sans étiquette, ou permissive (le propriétaire tolère le passage et peut le
# retirer, décision de l'utilisatrice du 15 novembre 2026) : montrées « non vérifié ».
PUBLIC_ACCESS = "yes"


def postcode_of(address: str | None) -> str | None:
    match = re.search(r"\b(\d{5})\b", address or "")
    return match.group(1) if match else None


def keep_checked(poi_list: list, services: tuple, has_sheet, keep_proved_links: bool = True) -> list:
    """
    Là où l'agent d'une chaîne est passé (une de ses fiches a ce code postal), ses services sans fiche ne sont plus
    montrés, sauf ceux que leur lien prouve (proved_by_its_link). has_sheet dit si un lieu a une fiche de cette chaîne :
    les cafés ne comptent que les fiches de café, sinon une commune passée par la version 1 des commerces, sans cafés,
    perdrait ses cafés d'OSM. keep_proved_links est False pour les pharmacies : FINESS seul fait foi (keep_state_pharmacies).
    """
    treated = {postcode_of(poi.get("address")) for poi in poi_list if has_sheet(poi)}
    if not treated:
        return poi_list
    return [poi for poi in poi_list if poi["service_category"] not in services or has_sheet(poi)
            or (keep_proved_links and proved_by_its_link(poi))
            or postcode_of(poi.get("address")) not in treated | {None}]


def keep_state_stations(poi_list: list) -> list:
    """
    Les stations-service : l'État est la référence (etl/etl_carburants.py). Seules les stations de prix-carburants.gouv.fr
    sont montrées ; elles portent déjà le nom et la position d'OSM. Une station d'OSM ou d'une autre source, sans
    données de l'État, ne l'est jamais : ni doublon, ni station qui ne déclare pas ses prix (Total de Portsall).
    """
    return [poi for poi in poi_list if poi["service_category"] != FUEL_SERVICE or poi.get("source_name") == FUEL_SOURCE]


def is_state_pharmacy(poi: dict) -> bool:
    """Une pharmacie du registre FINESS de l'État (etl/etl_pharmacies.py)."""
    return poi.get("source_name") == PHARMACY_SOURCE


def keep_state_pharmacies(poi_list: list) -> list:
    """
    Les pharmacies : FINESS est la référence (carte #194). Là où il est passé (une de ses pharmacies a ce code postal),
    les pharmacies d'OSM ne sont plus montrées : celles qui existent sont déjà là par FINESS, les autres ont fermé
    (la Pharmacie de Kérinou à Brest). Ailleurs, elles restent montrées tant que FINESS n'y est pas passé : une
    pharmacie, c'est l'urgence du voyageur, un onglet vide serait pire qu'une adresse un peu ancienne.
    """
    return keep_checked(poi_list, (PHARMACY_SERVICE,), is_state_pharmacy, keep_proved_links=False)


def station_fields(poi: dict) -> dict:
    """
    Ce que la carte d'une station ajoute aux autres cartes : ses pastilles de prix, la phrase des dates, l'automate,
    l'étiquette Autoroute (réseau autoroutier, carte #180) et une fermeture temporaire. Les prix sont ceux d'aujourd'hui, pas du jour du voyage : l'ancienneté se compte donc
    depuis aujourd'hui.
    """
    today = paris_today()
    badges = price_badges(poi.get("station_prix"), today)
    return {"prix": badges, "prix_resume": prices_summary(badges, poi.get("station_lu_le")),
            "automate_24_24": poi.get("station_automate") == 1, "autoroute": is_motorway(poi.get("station_route")),
            "fermeture_label": closure_label(poi.get("station_fermeture_type"), poi.get("station_fermeture_debut"),
                                             poi.get("station_fermeture_fin"), today)}


def keep_checked_commerces(poi_list: list) -> list:
    """
    La règle des restaurants pour les fiches de la table commerces : boulangeries, épiceries, marchés et producteurs
    d'OSM disparaissent là où l'agent des commerces a écrit des fiches. Les cafés, qui ont leur onglet
    (commerce_selection_service.OWN_TAB), suivent la même règle avec leurs seules fiches : une commune où les commerces
    sont passés sans les cafés garde ses cafés d'OSM.
    Les supermarchés et les laveries (PROVEN_ONLY_TABS) : seuls ceux qui ont leur fiche sont montrés, partout (keep_proven).
    """
    poi_list = keep_checked(poi_list, COMMERCE_SERVICES,
                            lambda poi: bool(poi.get("commerce_genre")) and poi.get("commerce_categorie") not in OWN_TAB)
    for sheet, services in OWN_TAB.items():
        def has_sheet(poi: dict, sheet: str = sheet) -> bool:
            """Le lieu a sa fiche de cet onglet (café, supermarché ou laverie)."""
            return poi.get("commerce_categorie") == sheet

        if sheet in PROVEN_ONLY_TABS:
            poi_list = keep_proven(poi_list, services, has_sheet)
        else:
            poi_list = keep_checked(poi_list, services, has_sheet)
    return poi_list


def keep_checked_restaurants(poi_list: list) -> list:
    """
    Là où l'agent find_restaurants.py est passé, seuls les restaurants qui ont une fiche sont montrés.
    Ailleurs, on garde ceux d'OSM tant que la commune n'est pas traitée : le code postal le dit, car une zone de 5 km
    déborde sur la voisine (les fiches de Plougonvelin faisaient disparaître les restaurants de Locmaria-Plouzané).
    Un restaurant sans adresse lisible n'est gardé que s'il n'y a aucune fiche autour. Les autres services ne changent pas.
    Un restaurant sans fiche que son lien prouve reste montré (proved_by_its_link, Akira à Quimper).
    """
    treated = {postcode_of(poi.get("address")) for poi in poi_list if poi["genre"]}
    if not treated:
        return poi_list
    return [poi for poi in poi_list if poi["service_category"] != RESTAURANT_SERVICE or poi["genre"]
            or proved_by_its_link(poi) or postcode_of(poi.get("address")) not in treated | {None}]


def town_key(address: str | None) -> str | None:
    """
    La commune d'une adresse, ce qui suit le code postal, sans majuscules, accents ni tirets : « 29810 Lampaul-Plouarzel »
    donne « lampaul plouarzel », et « 5 route de Trézien, 29810 Plouarzel » donne « plouarzel ».
    """
    match = re.search(r"\b\d{5}\s+([^,]+?)\s*$", address or "")
    if not match:
        return None
    plain = unicodedata.normalize("NFKD", match.group(1)).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[-'’]", " ", plain).lower().split())


def is_own_table(poi: dict, city_name: str) -> bool:
    """Une fiche de la commune : celle de son adresse, pas un nom de rue (route de Trézien) ni une voisine (Lampaul-Plouarzel)."""
    return bool(poi.get("genre")) and town_key(poi.get("address")) == town_key(f"00000 {city_name}")


def display_rank(poi: dict, city_name: str) -> tuple:
    """Les fiches de la commune d'abord, puis le plus proche : un café voisin ne prend pas la place d'une table de la commune."""
    return (not is_own_table(poi, city_name), poi["distance_km"])


def order_category(pois: list, category: str, city_name: str) -> list:
    """
    Les MAX_POI_PER_CATEGORY plus proches. Pour la restauration, les TABLES_SHOWN tables de la commune les plus proches du
    spot : la limite de 10 cachait Les Boucaniers et La Balise, et sans limite Brest, cherchée zone par zone, en montrerait
    une centaine. Le tri par distance suffit à donner celles de la zone du spot. Les autres lieux complètent jusqu'à 10.
    Les commerces suivent la même règle, avec SHOPS_SHOWN.
    """
    pois = sorted(pois, key=lambda poi: display_rank(poi, city_name))
    if category not in SHEETS_SHOWN:
        return pois[:MAX_POI_PER_CATEGORY]
    tables = [poi for poi in pois if is_own_table(poi, city_name)][:SHEETS_SHOWN[category]]
    others = [poi for poi in pois if not is_own_table(poi, city_name)]
    return tables + others[:max(0, MAX_POI_PER_CATEGORY - len(tables))]


CATEGORY_LABELS = {**TABLE_CATEGORY_LABELS, **SHOP_CATEGORY_LABELS}
SHEET_FIELDS = ("genre", "pourquoi", "categorie", "registre_depuis")
# Les onglets dont la fiche vient de la table commerces (agents des commerces, des supermarchés et des laveries).
SHOP_TABS = {COMMERCE_CATEGORY, CAFE_CATEGORY, SUPERMARKET_CATEGORY, LAUNDRY_CATEGORY}


def sheet_of(poi: dict, tab: str | None = None) -> dict:
    """
    La fiche du lieu, celle de l'agent restaurants ou celle de l'agent commerces (colonnes commerce_*).
    Un lieu mixte a les deux : La Maison du Phare (Plougonvelin) est une boulangerie qui fait snack, et apparaît dans
    deux onglets. Chaque onglet montre la fiche qui le concerne : la fiche commerce dans les onglets des commerces,
    la fiche restaurant ailleurs.
    """
    shop = bool(poi.get("commerce_genre")) and (not poi.get("genre") or tab in SHOP_TABS)
    if not shop:
        return {field: poi.get(field) for field in SHEET_FIELDS}
    return {field: poi.get(f"commerce_{field}") for field in SHEET_FIELDS}


def is_public_facility(poi: dict) -> bool:
    """Une toilette ou une douche : les services d'OSM dont l'étiquette access compte."""
    return (poi.get("service_category") or "").lower() in PUBLIC_FACILITY_TYPES


def is_closed_to_public(poi: dict) -> bool:
    """Une toilette ou une douche réservée aux clients, privée ou fermée : l'étape 4 ne la montre pas."""
    return is_public_facility(poi) and poi.get("acces_osm") in CLOSED_ACCESS


def shown_verified(poi: dict, frontend_category: str, sheet: dict) -> int:
    """
    Dans les onglets dont un agent écrit les fiches, « Vérifié » suit la preuve (service_store.set_verified) :
    un lieu d'OSM sans fiche n'a été contrôlé par personne, même si load_poi.py l'a chargé avec verifie = 1.
    Une toilette ou une douche n'est « Vérifié » que si OSM la dit ouverte à tous (access=yes) : sans étiquette,
    personne ne l'a dit (134 toilettes sur 221 le 13 novembre 2026).
    Les autres onglets (eau, vidange...) gardent la valeur de la base.
    Sauf un lieu sans fiche que son lien prouve (issue #310) : il garde le badge de la base, posé par la validation du lien.
    Partout, un service dont un doute attend une relecture s'affiche « non vérifié » (display_utils.shown_verified).
    """
    if frontend_category in SHEETS_SHOWN and not sheet["genre"] and not poi.get("lien_prouve"):
        return 0
    if is_public_facility(poi) and poi.get("acces_osm") != PUBLIC_ACCESS:
        return 0
    return int(display_utils.shown_verified(poi["verifie"], poi.get("doute")))


def _build_subtitles(categorized_poi: dict) -> dict:
    """Phrases "X services disponibles pour cette journée" par catégorie,
    prêtes à afficher (le frontend n'a plus qu'à piocher selon l'onglet actif).
    La clé "tout" totalise l'ensemble des catégories."""
    counts = {cat: len(pois) for cat, pois in categorized_poi.items()}
    counts["tout"] = sum(counts.values())
    return {cat: poi_subtitle(cat, count) for cat, count in counts.items()}

# Les onglets de l'étape 4, dans l'ordre où l'API les rend. Une nouvelle catégorie de services s'ajoute ici et dans
# utils/service_utils.POI_FRONTEND_CATEGORY_MAP, qui dit dans quel onglet va chaque service.
TABS = ("eau", "vidange", "gasoil", "supermarche", "commerce", "restauration", "cafe", "toilettes", "hygiene", "laverie",
        "culture", "urgence")


def empty_tabs() -> dict:
    """Un onglet vide pour chaque nom de TABS : la forme de la réponse, même pour une ville inconnue."""
    return {tab: [] for tab in TABS}


def with_subtitles(tabs: dict) -> dict:
    """
    Ajoute aux onglets leurs phrases d'en-tête (_build_subtitles). Elles se calculent sur les onglets déjà coupés
    (sort_tabs), pour compter les services réellement affichés.
    """
    tabs["subtitles"] = _build_subtitles(tabs)
    return tabs


def keep_shown(poi_list: list) -> list:
    """
    Les règles de masquage, l'une après l'autre : les restaurants et les commerces que leur agent n'a pas retenus,
    les stations sans données de l'État et les pharmacies d'OSM là où FINESS est passé.
    """
    poi_list = keep_checked_restaurants(poi_list)
    poi_list = keep_checked_commerces(poi_list)
    poi_list = keep_state_stations(poi_list)
    return keep_state_pharmacies(poi_list)


def trip_day(day_date) -> date:
    """
    Le jour du voyage, sinon aujourd'hui. Appelée directement (tests), la valeur par défaut de la route est l'objet
    Query de FastAPI, pas None : d'où le test isinstance.
    """
    return day_date if isinstance(day_date, date) else paris_today()


def same_name_counts(poi_list: list) -> Counter:
    """
    Combien de lieux différents portent chaque nom autour de la ville (sans majuscules ni espaces en trop). Un nom porté
    par plusieurs lieux garde l'adresse entière dans son lien Google Maps (maps_link). Un lieu à plusieurs services
    revient sur plusieurs lignes : on ne le compte qu'une fois, par son id.
    """
    places = {poi["id"]: poi for poi in poi_list}.values()
    return Counter(" ".join((poi["name"] or "").lower().split()) for poi in places)


def is_hidden(poi: dict, tab: str, day: date) -> bool:
    """
    Un service que l'étape 4 ne montre pas dans cet onglet :
    - sans position, il ne peut être ni mesuré ni placé sur la carte : un lieu « position introuvable » validé dans
      /supervision en est un (Biscuiterie de la Pointe Saint-Mathieu, 7 novembre 2026) ;
    - fermé en cette saison le jour du voyage ;
    - une toilette ou une douche fermée au public ;
    - une station que l'État dit fermée pour de bon.
    """
    if poi.get("latitude") is None or poi.get("longitude") is None:
        return True
    if is_out_of_season(poi.get("statut_saison"), poi.get("mois_ouverture"), day):
        return True
    if is_closed_to_public(poi):
        return True
    return tab == FUEL_CATEGORY and is_closed_for_good(poi.get("station_fermeture_type"))


def has_full_address(poi: dict) -> bool:
    """L'adresse finit par un code postal et une commune : « 12 rue Hoche » seule se trouve dans des dizaines de villes."""
    return address_town(poi["address"]) is not None


def is_addressed_laundry(poi: dict, tab: str) -> bool:
    """
    Une laverie au nom courant (« Laverie », « Laverie du Port ») dont l'adresse est complète. Elle s'ouvre par son nom
    et son adresse entière : la bonne laverie 10 fois sur 15 (essai du 29 décembre 2026), là où la position ne montrait
    qu'un point.
    """
    return tab == LAUNDRY_CATEGORY and is_generic_name(poi["name"]) and has_full_address(poi)


def searched_place(poi: dict) -> str | None:
    """
    Où Google doit chercher le nom du service : son adresse, sinon sa commune (« L'Hermine Bodilis »). None quand il n'a
    ni l'une ni l'autre, ou que son nom ne s'y prête pas (searches_by_commune) : le lien ouvre alors sa position.
    """
    if poi["address"]:
        return poi["address"]
    return poi.get("commune") if searches_by_commune(poi["name"], poi.get("service_category")) else None


def maps_link(poi: dict, tab: str, names: Counter) -> str:
    """
    Le lien Google Maps de la carte. Celui saisi par un admin dans /supervision passe avant celui que le code fabrique.
    Un point d'eau ou des toilettes ouvrent leur position (POSITION_TABS).
    Une station a le sien, construit avec la marque (station_maps_url). Les autres services cherchent leur nom, avec
    l'adresse entière si ce nom est porté par plusieurs lieux, ou leur commune s'ils n'ont pas d'adresse
    (searched_place). Une pharmacie de FINESS garde toujours son adresse
    entière : avec le nom seul, « Pharmacie Kerros 29200 Brest » donnait une liste, avec la rue la bonne pharmacie
    (essai du 14 novembre 2026). Une laverie au nom courant garde elle aussi son adresse entière (is_addressed_laundry).
    """
    if poi.get("maps_saisi"):
        return poi["maps_saisi"]
    if tab in POSITION_TABS:
        return maps_url(poi["name"], None, poi["latitude"], poi["longitude"])
    if tab == FUEL_CATEGORY:
        return station_maps_url(poi.get("station_marque"), poi["address"], poi.get("station_code_postal"),
                                poi.get("station_ville"), poi["latitude"], poi["longitude"])
    name_key = " ".join((poi["name"] or "").lower().split())
    addressed_laundry = is_addressed_laundry(poi, tab)
    return maps_url(poi["name"], searched_place(poi), poi["latitude"], poi["longitude"],
                    generic=is_generic_name(poi["name"]) and not addressed_laundry,
                    several=is_state_pharmacy(poi) or addressed_laundry or names[name_key] > 1)


def service_card(poi: dict, tab: str, reference: tuple, from_spot: bool, names: Counter) -> dict:
    """
    La carte d'un service telle que la page de l'étape 4 l'affiche. reference est le point (latitude, longitude) d'où
    se mesure la distance : le spot choisi, sinon le centre-ville. Une station ajoute ses prix (station_fields).
    """
    sheet = sheet_of(poi, tab)
    distance_km = haversine_distance_km(reference[0], reference[1], poi["latitude"], poi["longitude"])
    return enrich_poi({
        "id": poi["id"],
        "name": poi["name"],
        # La phrase de l'agent restaurants ou commerces : OSM n'a aucune description pour ces lieux.
        "description": poi["description"] or sheet["pourquoi"],
        "latitude": poi["latitude"],
        "longitude": poi["longitude"],
        "verifie": shown_verified(poi, tab, sheet),
        "image_url": poi["image_url"],
        "url": poi["url"],
        "address": poi["address"],
        "service_type": CATEGORY_LABELS.get(sheet["categorie"], poi["service_name"]),
        "distance_km": round(distance_km, 2),
        "from_spot": from_spot,
        "genre": sheet["genre"],
        "pourquoi": sheet["pourquoi"],
        "budget": poi["budget"],
        "jours_fermeture": poi["jours_fermeture"],
        "distinction": poi["distinction"],
        "categorie": sheet["categorie"],
        # Le jour d'un marché (l'analyste des commerces, agents/find_commerces.py), lu sur une page acceptée.
        "jours": poi.get("jours"),
        "nouveau": is_new(sheet["registre_depuis"]),
        "maps_url": maps_link(poi, tab, names),
        "statut_saison": poi["statut_saison"],
        "saison_label": season_label(poi["statut_saison"], poi["mois_ouverture"]),
        "mois_ouverture": poi["mois_ouverture"],
        # L'étiquette fee d'OSM des toilettes et douches : le badge « Payant » affiché sur le service.
        "payant": poi.get("payant") == 1,
        **(station_fields(poi) if tab == FUEL_CATEGORY else {})
    })


def group_by_tab(poi_list: list, reference: tuple, from_spot: bool, day: date) -> dict:
    """
    Range chaque service dans son onglet (POI_FRONTEND_CATEGORY_MAP), sous forme de carte. Un service sans onglet
    est laissé de côté ; un lieu lu deux fois dans un même onglet (deux services de l'onglet) n'y a qu'une carte.
    """
    tabs = empty_tabs()
    seen_ids = {tab: set() for tab in TABS}
    names = same_name_counts(poi_list)
    for poi in poi_list:
        tab = POI_FRONTEND_CATEGORY_MAP.get(poi.get("service_category", "").lower())
        if not tab or is_hidden(poi, tab, day) or poi["id"] in seen_ids[tab]:
            continue
        seen_ids[tab].add(poi["id"])
        tabs[tab].append(service_card(poi, tab, reference, from_spot, names))
    return tabs


def sort_tabs(tabs: dict, city: dict) -> dict:
    """Trie chaque onglet et n'en garde que les premiers services (order_category)."""
    return {tab: order_category(pois, tab, city_commune(city)) for tab, pois in tabs.items()}


@router.get("/poi", summary="Les services d'une ville, rangés par catégorie.")
def get_poi(
    city_id: int = Query(..., description="ID de la ville"),
    distance_km: float = Query(DEFAULT_RADIUS_KM, description="Rayon de recherche en km autour de la ville (25 au plus)"),
    spot_lat: float = Query(None, description="Latitude du spot choisi, utilisée comme point de référence"),
    spot_lon: float = Query(None, description="Longitude du spot choisi, utilisée comme point de référence"),
    day_date: date = Query(None, description="Date du jour du voyage (AAAA-MM-JJ) : un lieu fermé en cette saison n'est pas montré")
):
    """
    Les services d'une ville, rangés par onglet (eau, vidange, carburant, commerces, restaurants, culture…), avec la
    phrase d'en-tête de chaque onglet (`subtitles`). Les services sont rendus vérifiés ou non, avec ou sans compte ;
    ceux qui sont masqués, fermés au public ou fermés en cette saison ne le sont pas.

    Chaque onglet est limité aux services les plus proches du spot choisi (ou du centre-ville sans spot), pour éviter
    une liste trop longue dans les grandes villes.
    """
    check_radius(distance_km)   # avant toute lecture en base (issue #263)
    # « with » : la connexion se ferme à la sortie du bloc, même si une requête échoue (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        city = find_city(cursor, city_id)
        if not city:
            return with_subtitles(empty_tabs())
        poi_list = keep_shown(find_city_services(cursor, city, distance_km))

    # Le point d'où se mesurent les distances : le spot choisi s'il est donné, sinon le centre-ville.
    from_spot = spot_lat is not None
    reference = (spot_lat, spot_lon) if from_spot else (city["latitude"], city["longitude"])
    tabs = group_by_tab(poi_list, reference, from_spot, trip_day(day_date))
    return with_subtitles(sort_tabs(tabs, city))

@router.put("/update_plan/{plan_id}", summary="Choisit les services d'un jour du voyage.",
            dependencies=[Depends(require_plan_owner)])
def update_plan(plan_id: int, body: DayChoice):
    """
    Enregistre les services choisis pour un jour du voyage : `{"day_number": 2, "services": [8, 9]}`. La liste envoyée
    remplace celle d'avant ; une liste vide les retire tous. Un champ absent ne change rien. Un jour hors du voyage est
    refusé (422).
    """
    # Seuls les champs envoyés passent au service : un champ absent laisse la colonne telle quelle (issue #190).
    data = body.model_dump(exclude_unset=True)
    # Un jour hors du séjour est refusé : insert_or_update_plan en créerait la ligne (issue #263).
    check_day_in_trip(plan_id, body.day_number)
    plan_id = insert_or_update_plan(plan_id, data)
    return {"status": "updated", "plan_id": plan_id, "recap": data}


@router.get("/fuel_choice", summary="Le dernier carburant choisi par le voyageur dans l'onglet Carburant.")
def read_fuel_choice(traveller: dict = Depends(get_current_traveller)):
    """
    Le carburant sur lequel rouvrir l'onglet : sa clé, ou null pour « Tout », y compris sans choix enregistré.
    Le voyageur est lu dans le jeton : chacun ne lit que son propre choix.
    """
    return {"fuel": get_fuel_choice(traveller)}


@router.put("/fuel_choice", summary="Retient le carburant choisi par le voyageur dans l'onglet Carburant.")
def update_fuel_choice(choice: FuelChoice, traveller: dict = Depends(get_current_traveller)):
    """
    Retient le carburant choisi (ou « Tout », envoyé comme null) pour le voyageur du jeton : Gazole, E10, SP95, SP98,
    E85 ou GPLc. Un carburant inconnu est refusé (422).
    """
    if choice.fuel is not None and choice.fuel not in ALLOWED_FUELS:
        raise HTTPException(status_code=422, detail=f"Carburant inconnu : {choice.fuel}")
    save_fuel_choice(traveller, choice.fuel)
    return {"fuel": choice.fuel}
