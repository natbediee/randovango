import re
import unicodedata
from collections import Counter
from datetime import date

from fastapi import APIRouter, Query, Body
from services.commerce_selection_service import (COMMERCE_SERVICES, OWN_TAB, PROVEN_ONLY_TABS, SHOP_CATEGORY_LABELS,
                                                 SHOPS_SHOWN)
from fastapi import APIRouter, Query, Body, Depends, HTTPException
from api.dependencies import get_current_traveller, require_plan_owner
from api.models.fuel_choices import FuelChoice
from api.trip_limits import DEFAULT_RADIUS_KM, check_day_in_trip, check_radius
from services.fuel_choice_service import ALLOWED_FUELS, get_fuel_choice, save_fuel_choice
from services.commerce_selection_service import COMMERCE_SERVICES, OWN_TAB, SHOP_CATEGORY_LABELS, SHOPS_SHOWN
from services.plan_service import insert_or_update_plan
from services.station_selection_service import (closure_label, is_closed_for_good, is_motorway, price_badges,
                                                prices_summary, station_maps_url)
from services.restaurant_selection_service import (TABLE_CATEGORY_LABELS, TABLES_SHOWN, is_new, is_out_of_season, maps_url,
                                                   season_label)
from etl.load.load_carburants import FUEL_SERVICE, SOURCE_NAME as FUEL_SOURCE
from etl.load.load_pharmacies import PHARMACY_SERVICE, SOURCE_NAME as PHARMACY_SOURCE
from etl.transform.transform_osm import DEFAULT_NAME_BY_TYPE, PUBLIC_FACILITY_TYPES
from utils.db_utils import MySQLUtils
from utils import display_utils
from utils.display_utils import PENDING_DOUBT_SQL, PROVED_LINK_SQL, enrich_poi, poi_subtitle
from utils.geo_utils import city_commune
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
# Les noms de secours d'OSM (etl/transform/transform_osm.py) : le lien Google part alors de la position.
GENERIC_NAMES = set(DEFAULT_NAME_BY_TYPE.values())
# Toilettes et douches d'OSM (issue #193) : l'étiquette access dit à qui elles sont ouvertes.
# Réservées aux clients (camping, médiathèque, restaurant), privées ou fermées : jamais montrées.
CLOSED_ACCESS = {"customers", "private", "no"}
# Seul access=yes dit « ouvert à tous ». Sans étiquette, ou permissive (le propriétaire tolère le passage et peut le
# retirer, décision de l'utilisatrice du 15 novembre 2026) : montrées « non vérifié ».
PUBLIC_ACCESS = "yes"


def postcode_of(address: str | None) -> str | None:
    match = re.search(r"\b(\d{5})\b", address or "")
    return match.group(1) if match else None


def proved_by_its_link(poi: dict) -> bool:
    """
    Un service sans fiche que son lien prouve (display_utils.PROVED_LINK_SQL, issue #310) : il reste montré là où l'agent
    de sa catégorie est passé sans le décrire (Akira à Quimper). Pas tant qu'un doute attend une relecture (un doublon,
    une fermeture) : dans le doute, on n'affiche pas.
    """
    return bool(poi.get("lien_prouve")) and not poi.get("doute")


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


def keep_proven(poi_list: list, services: tuple, has_sheet) -> list:
    """
    Ces services ne sont montrés qu'avec leur fiche, où qu'ils soient : un lieu d'OSM sans preuve n'est jamais montré.
    Une page qui le prouve vaut une fiche (proved_by_its_link).
    """
    return [poi for poi in poi_list if poi["service_category"] not in services or has_sheet(poi) or proved_by_its_link(poi)]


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


def is_generic_name(name: str | None) -> bool:
    """« Laverie », « Laverie Util », « Toilettes publiques » : un nom de secours, pas celui d'un lieu."""
    return any((name or "").startswith(generic) for generic in GENERIC_NAMES)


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

@router.get("/poi", summary="Returns the POI (points of interest/services) categorized by service type.")
def get_poi(
    city_id: int = Query(..., description="ID de la ville"),
    distance_km: float = Query(DEFAULT_RADIUS_KM, description="Rayon de recherche en km autour de la ville (25 au plus)"),
    spot_lat: float = Query(None, description="Latitude du spot choisi, utilisée comme point de référence"),
    spot_lon: float = Query(None, description="Longitude du spot choisi, utilisée comme point de référence"),
    day_date: date = Query(None, description="Date du jour du voyage (AAAA-MM-JJ) : un lieu fermé en cette saison n'est pas montré")
):
    """
    Retourne les POI (Points d'Intérêt / Services) pour une ville donnée,
    catégorisés par type de service (eau, vidange, gasoil, supermarche,
    commerce, restauration, toilettes, hygiene, culture, urgence).

    Tous les POI sont retournés (vérifiés + non vérifiés), quel que soit
    le statut de connexion de l'utilisateur.

    Les résultats de chaque catégorie sont limités aux MAX_POI_PER_CATEGORY
    POI les plus proches du spot choisi (ou du centre-ville à défaut), afin
    d'éviter une liste trop longue dans les grandes villes.
    """
    check_radius(distance_km)   # avant toute lecture en base (issue #263)
    # « with » : la connexion se ferme à la sortie du bloc, même si une requête échoue (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        # Récupérer les coordonnées de la ville
        cursor.execute(
            "SELECT name, commune, latitude, longitude FROM cities WHERE id = %s",
            (city_id,)
        )
        city = cursor.fetchone()

        if not city:
            empty = {
                "eau": [], "vidange": [], "gasoil": [], "supermarche": [], "commerce": [],
                "restauration": [], "cafe": [],
                "toilettes": [],
                "hygiene": [], "laverie": [],
                "culture": [],
                "urgence": []
            }
            empty["subtitles"] = _build_subtitles(empty)
            return empty

        # Calculer la bounding box autour de la ville
        from utils.geo_utils import get_bounding_box, haversine_distance_km
        min_lat, min_lon, max_lat, max_lon = get_bounding_box(
            city['latitude'],
            city['longitude'],
            distance_km
        )

        # Point de référence pour trier par proximité : le spot choisi si fourni, sinon le centre-ville
        ref_lat = spot_lat if spot_lat is not None else city['latitude']
        ref_lon = spot_lon if spot_lon is not None else city['longitude']

        # Tous les POI (vérifiés et non vérifiés)
        query = f"""
            SELECT
                p.id,
                p.name,
                p.description,
                p.latitude,
                p.longitude,
                p.verifie,
                {PENDING_DOUBT_SQL} AS doute,
                {PROVED_LINK_SQL} AS lien_prouve,
                p.image_url,
                p.url,
                p.address,
                p.maps_url AS maps_saisi,
                p.acces_osm,
                p.payant,
                --
                s.category as service_category,
                s.name as service_name,
                r.genre,
                r.pourquoi,
                r.budget,
                r.jours_fermeture,
                r.distinction,
                r.categorie,
                r.registre_depuis,
                c.genre AS commerce_genre,
                c.pourquoi AS commerce_pourquoi,
                c.categorie AS commerce_categorie,
                c.registre_depuis AS commerce_registre_depuis,
                c.jours,
                p.statut_saison,
                p.mois_ouverture,
                src.name AS source_name,
                sc.marque AS station_marque,
                sc.code_postal AS station_code_postal,
                sc.ville_etat AS station_ville,
                sc.automate_24_24 AS station_automate,
                sc.route AS station_route,
                sc.fermeture_type AS station_fermeture_type,
                sc.fermeture_debut AS station_fermeture_debut,
                sc.fermeture_fin AS station_fermeture_fin,
                sc.lu_le AS station_lu_le,
                -- Les prix de la station en une colonne JSON : pas de deuxième requête, pas de ligne en double.
                (SELECT JSON_ARRAYAGG(JSON_OBJECT('carburant', pc.carburant, 'prix', pc.prix, 'releve_le', pc.releve_le,
                                                  'rupture_type', pc.rupture_type))
                 FROM prix_carburants pc WHERE pc.poi_id = sc.poi_id) AS station_prix
            FROM poi p
            JOIN poi_service ps ON p.id = ps.poi_id
            JOIN services s ON ps.service_id = s.id
            LEFT JOIN sources src ON src.id = p.source_id
            LEFT JOIN stations_carburant sc ON sc.poi_id = p.id
            LEFT JOIN restaurants r ON r.poi_id = p.id
            LEFT JOIN commerces c ON c.poi_id = p.id
            WHERE p.masque = 0
            AND (
                (p.latitude BETWEEN %s AND %s AND p.longitude BETWEEN %s AND %s)
                -- Une commune déborde de la zone : la Pointe Saint-Mathieu est à 5,2 km du centre de Plougonvelin.
                OR ((r.poi_id IS NOT NULL OR c.poi_id IS NOT NULL) AND p.address LIKE %s)
            )
            ORDER BY s.category, p.name ASC
        """

        # Une adresse finit par la commune (« 29810 Plouarzel »), jamais par le lieu-dit (Trézien).
        cursor.execute(query, (min_lat, max_lat, min_lon, max_lon, f"%{city_commune(city)}"))
        poi_list = keep_state_pharmacies(
            keep_state_stations(keep_checked_commerces(keep_checked_restaurants(cursor.fetchall()))))

    category_mapping = POI_FRONTEND_CATEGORY_MAP

    # Grouper les POI par catégorie
    categorized_poi = {
        "eau": [], "vidange": [], "gasoil": [], "supermarche": [], "commerce": [],
        "restauration": [], "cafe": [],
        "toilettes": [],
        "hygiene": [], "laverie": [],
        "culture": [],
        "urgence": []
    }
    seen_ids = {cat: set() for cat in categorized_poi}

    # Les noms portés par plusieurs lieux autour de la ville : leur lien Google Maps garde l'adresse entière (maps_url).
    names = Counter(" ".join((poi["name"] or "").lower().split()) for poi in {poi["id"]: poi for poi in poi_list}.values())

    # Appelée directement (tests), la valeur par défaut est l'objet Query de FastAPI, pas None.
    day = day_date if isinstance(day_date, date) else paris_today()
    for poi in poi_list:
        # Un lieu sans position ne peut être ni mesuré ni placé sur la carte : un lieu « position introuvable »
        # validé dans /supervision en est un (Biscuiterie de la Pointe Saint-Mathieu, 7 novembre 2026).
        if poi.get('latitude') is None or poi.get('longitude') is None:
            continue
        if is_out_of_season(poi.get('statut_saison'), poi.get('mois_ouverture'), day):
            continue
        if is_closed_to_public(poi):
            continue
        service_cat = poi.get('service_category', '').lower()
        frontend_category = category_mapping.get(service_cat)
        if not frontend_category:
            continue
        # Une station que l'État dit fermée pour de bon n'a pas de carte.
        if frontend_category == FUEL_CATEGORY and is_closed_for_good(poi.get('station_fermeture_type')):
            continue

        poi_id = poi['id']
        if poi_id in seen_ids[frontend_category]:
            continue
        seen_ids[frontend_category].add(poi_id)

        distance_km = haversine_distance_km(ref_lat, ref_lon, poi['latitude'], poi['longitude'])
        sheet = sheet_of(poi, frontend_category)

        categorized_poi[frontend_category].append(enrich_poi({
            "id": poi_id,
            "name": poi['name'],
            # La phrase de l'agent restaurants ou commerces : OSM n'a aucune description pour ces lieux.
            "description": poi['description'] or sheet['pourquoi'],
            "latitude": poi['latitude'],
            "longitude": poi['longitude'],
            "verifie": shown_verified(poi, frontend_category, sheet),
            "image_url": poi['image_url'],
            "url": poi['url'],
            "address": poi['address'],
            "service_type": CATEGORY_LABELS.get(sheet['categorie'], poi['service_name']),
            "distance_km": round(distance_km, 2),
            "from_spot": spot_lat is not None,
            "genre": sheet['genre'],
            "pourquoi": sheet['pourquoi'],
            "budget": poi['budget'],
            "jours_fermeture": poi['jours_fermeture'],
            "distinction": poi['distinction'],
            "categorie": sheet['categorie'],
            # Le jour d'un marché (l'analyste des commerces, agents/find_commerces.py), lu sur une page acceptée.
            "jours": poi.get('jours'),
            "nouveau": is_new(sheet['registre_depuis']),
            # Le lien Google Maps saisi par un admin dans /supervision passe avant celui que le code fabrique.
            "maps_url": poi.get('maps_saisi') or (
                station_maps_url(poi.get('station_marque'), poi['address'], poi.get('station_code_postal'),
                                 poi.get('station_ville'), poi['latitude'], poi['longitude'])
                if frontend_category == FUEL_CATEGORY else maps_url(
                    poi['name'], poi['address'], poi['latitude'], poi['longitude'], generic=is_generic_name(poi['name']),
                    # Une pharmacie de FINESS garde toujours son adresse entière : avec le nom seul, « Pharmacie
                    # Kerros 29200 Brest » donnait une liste, avec la rue la bonne pharmacie (essai du 14 novembre 2026).
                    several=is_state_pharmacy(poi) or names[" ".join((poi['name'] or "").lower().split())] > 1)),
            "statut_saison": poi['statut_saison'],
            "saison_label": season_label(poi['statut_saison'], poi['mois_ouverture']),
            "mois_ouverture": poi['mois_ouverture'],
            # L'étiquette fee d'OSM des toilettes et douches : le badge « Payant » affiché sur le service.
            "payant": poi.get('payant') == 1,
            **(station_fields(poi) if frontend_category == FUEL_CATEGORY else {})
        }))

    # Ne garder que les premiers POI de chaque catégorie
    for category, pois in categorized_poi.items():
        categorized_poi[category] = order_category(pois, category, city_commune(city))

    # Phrases de sous-titre par catégorie, calculées APRÈS la troncature,
    # pour correspondre au nombre réellement affiché.
    categorized_poi["subtitles"] = _build_subtitles(categorized_poi)

    return categorized_poi

@router.put("/update_plan/{plan_id}", summary="Update an existing trip plan with new data.",
            dependencies=[Depends(require_plan_owner)])
def update_plan(plan_id: int, data: dict = Body(...)):
    # Un jour hors du séjour est refusé : insert_or_update_plan en créerait la ligne (issue #263).
    check_day_in_trip(plan_id, data.get("day_number", 1))
    plan_id = insert_or_update_plan(plan_id, data)
    return {"status": "updated", "plan_id": plan_id, "recap": data}


@router.get("/fuel_choice", summary="Le dernier carburant choisi par le voyageur dans l'onglet Carburant.")
def read_fuel_choice(traveller: dict = Depends(get_current_traveller)):
    """
    Le carburant sur lequel rouvrir l'onglet (carte #188) : sa clé, ou None pour « Tout », y compris sans choix enregistré.
    Le voyageur est lu dans le jeton : chacun ne lit que son propre choix.
    """
    return {"fuel": get_fuel_choice(traveller)}


@router.put("/fuel_choice", summary="Retient le carburant choisi par le voyageur dans l'onglet Carburant.")
def update_fuel_choice(choice: FuelChoice, traveller: dict = Depends(get_current_traveller)):
    """
    Retient le carburant choisi (ou « Tout », envoyé comme null) pour le voyageur du jeton (carte #188).
    Un carburant inconnu est refusé (422) : la colonne ne garde que les clés des pastilles de prix.
    """
    if choice.fuel is not None and choice.fuel not in ALLOWED_FUELS:
        raise HTTPException(status_code=422, detail=f"Carburant inconnu : {choice.fuel}")
    save_fuel_choice(traveller, choice.fuel)
    return {"fuel": choice.fuel}
