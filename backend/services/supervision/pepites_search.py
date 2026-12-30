"""
Supervision, onglet « Pépites » : parcourir les pépites que Vany a trouvées, en lecture seule.

LE MÊME NOMBRE QUE L'ONGLET VILLES : la règle qui range une pépite dans une ville (pepites_in_place) et celle qui dit
qu'elle est terminée (is_over) sont écrites ici une seule fois. L'onglet Villes compte avec elles
(summary.count_pepites) : la carte « Pépites » d'une ville et la liste qu'elle ouvre ne peuvent pas se contredire.

LES PÉPITES TERMINÉES sont rangées à part : la liste s'ouvre sur celles qui ne le sont pas, et le menu « À montrer »
donne les autres. LES PÉPITES À REVÉRIFIER restent dans la liste, avec une étiquette : un marché vérifié il y a plus de
30 jours n'est plus proposé au voyageur tant que Vany ne l'a pas revu (pepite_service.is_fresh).
"""
import json
from collections import Counter
from datetime import date, datetime

from services.pepite_service import PRECISE_POSITIONS, is_fresh
from services.supervision import services_edit
from utils.db_utils import MySQLUtils
from utils.display_utils import FR_WEEKDAYS, PEPITE_CATEGORY_LABELS, source_label
from utils.geo_utils import city_commune, communes_only, namesake_departments, namesakes, town_key
from utils.paris_time import paris_date_text, paris_today
from utils.postcode_utils import city_choice

# Les deux choix du menu « À montrer ».
ONGOING, FINISHED = "en_cours", "terminees"
STATES = {ONGOING: "Pas terminées", FINISHED: "Terminées"}

CITIES = f"""
    SELECT id, name, commune, insee, department, country, latitude, longitude FROM cities
    WHERE {communes_only()} ORDER BY name
"""

# Ce qu'il faut pour filtrer et compter, sans les textes : toutes les pépites sont lues, les dernières trouvées d'abord.
# La comparaison de MySQL ignore la casse et les accents : « chateau » trouve « Château de Cosquies ».
CANDIDATES = """
    SELECT id, categorie, commune, date_fin, latitude, longitude FROM pepites
    WHERE nom LIKE %s ORDER BY found_at DESC, id DESC
"""


# --- La ville et la fin d'une pépite : les règles communes avec l'onglet Villes ---


def is_over(pepite: dict, today: date) -> bool:
    """La pépite est-elle terminée ? Oui quand sa date de fin est passée (today : le jour de Paris)."""
    return bool(pepite["date_fin"] and pepite["date_fin"] < today)


def pepites_in_place(rows: list, city: dict | None, town: str | None, cities: list) -> list:
    """
    Les pépites de la ville (city) ou de la commune (town) choisie ; toutes, sans choix.
    Une pépite se range dans une ville comme un spot ou un service : par sa commune, sinon par la ville la plus proche
    (services_edit.in_city). Entre deux villes du même nom (les deux Saillans), elle va à la plus proche.
    """
    if town:
        return [row for row in rows if town_key(row["commune"]) == town_key(town)]
    if not city:
        return rows
    others = namesakes(city, cities)
    return [row for row in rows
            if services_edit.in_city(row["commune"], row["latitude"], row["longitude"], city, cities)
            and services_edit.nearer_than_namesakes(row, city, others)]


# --- Les filtres et leurs nombres ---


def filter_pepites(rows: list, category: str | None, state: str, today: date) -> tuple:
    """
    (les pépites de la catégorie et de l'état choisis, {catégorie : nombre}, {état : nombre}).
    Chaque menu compte ce que donnerait chacun de ses choix, l'autre menu restant comme il est.
    """
    def state_of(row: dict) -> str:
        return FINISHED if is_over(row, today) else ONGOING

    category_counts = Counter(row["categorie"] for row in rows if state_of(row) == state)
    state_counts = Counter(state_of(row) for row in rows if not category or row["categorie"] == category)
    chosen = [row for row in rows if state_of(row) == state and (not category or row["categorie"] == category)]
    return chosen, category_counts, state_counts


def menu(labels: dict, counts: Counter) -> list:
    """Les choix d'un menu, toujours tous et dans l'ordre : [{cle, label, n}]."""
    return [{"cle": key, "label": label, "n": counts[key]} for key, label in labels.items()]


def town_choices(communes: list, service_towns: list, cities: list) -> list:
    """
    Les communes des pépites qui ne sont pas des villes de l'appli (Honfleur), pour la recherche de ville :
    [{nom, codes}], triées. Une pépite n'a pas de code postal : il vient des adresses des services de la même commune
    (service_towns, services_edit.address_towns), quand il y en a.
    """
    app_keys = {town_key(name) for city in cities for name in (city["name"], city_commune(city))}
    codes = {town_key(town["nom"]): town["codes"] for town in service_towns}
    towns = {town_key(commune): commune for commune in communes if commune and town_key(commune) not in app_keys}
    return [{"nom": name, "codes": codes.get(key, [])} for key, name in sorted(towns.items())]


# --- Une pépite, telle que la page la montre ---


def _json_list(value) -> list:
    """Une colonne JSON en liste : MySQL la rend en texte, ou vide."""
    return (json.loads(value) if isinstance(value, str) else value) or []


def source_links(urls: list) -> list:
    """
    Les sources d'une pépite : [{url, site}]. Le site est son nom court (« ferrygogo.fr »). Vany cite souvent plusieurs
    pages d'un même site : elles sont alors numérotées, « iroise-bretagne.bzh (p.1) » puis « (p.2) », pour ne pas
    passer pour des doublons.
    """
    sites = [source_label(url) for url in urls]
    links = []
    for index, (url, site) in enumerate(zip(urls, sites)):
        page_number = sites[:index + 1].count(site)
        links.append({"url": url, "site": f"{site} (p.{page_number})" if sites.count(site) > 1 else site})
    return links


def dates_text(row: dict) -> str:
    """
    Quand a lieu la pépite : « Le 15/12/2026 », « Du 31/10/2026 au 15/12/2026 (mardi, mercredi) », « Chaque mardi » ;
    vide pour un lieu sans date. Les jours sont notés de 0 (lundi) à 6 (dimanche).
    """
    start, end = row["date_debut"], row["date_fin"]
    if start and start == end:
        return f"Le {start:%d/%m/%Y}"
    days = ", ".join(FR_WEEKDAYS[day].lower() for day in _json_list(row["jours_semaine"]))
    if start and end:
        period = f"Du {start:%d/%m/%Y} au {end:%d/%m/%Y}"
    elif end:
        period = f"Jusqu'au {end:%d/%m/%Y}"
    elif start:
        period = f"À partir du {start:%d/%m/%Y}"
    else:
        return f"Chaque {days}" if days else ""
    return f"{period} ({days})" if days else period


def pepite_card(row: dict, today: date, now: datetime) -> dict:
    """Une pépite de la liste, avec tout ce que montre la pépite ouverte. now : l'heure de la base (UTC)."""
    over = is_over(row, today)
    return {
        "id": row["id"], "nom": row["nom"], "commune": row["commune"] or "",
        "categorie": PEPITE_CATEGORY_LABELS.get(row["categorie"], row["categorie"]),
        "description": row["description"] or "",
        "dates": dates_text(row), "horaires": row["horaires"] or "", "tarif": row["tarif"] or "",
        "terminee_le": f"{row['date_fin']:%d/%m/%Y}" if over else None,
        "a_reverifier": not over and not is_fresh(row, now),
        "lieu": row["adresse"] or row["lieu"] or "",
        "position": [row["latitude"], row["longitude"]], "position_precise": row["position_source"] in PRECISE_POSITIONS,
        "sources": source_links(_json_list(row["sources"])),
        "verifiee_le": paris_date_text(row["verified_at"]),
    }


def _read_cards(cursor, ids: list, today: date) -> list:
    """Les pépites d'une page de la liste, lues en entier, dans l'ordre des identifiants donnés."""
    if not ids:
        return []
    cursor.execute(f"SELECT * FROM pepites WHERE id IN ({', '.join(['%s'] * len(ids))})", tuple(ids))
    rows = {row["id"]: row for row in cursor.fetchall()}
    now = datetime.now()
    # Une pépite supprimée entre les deux lectures n'est plus là : on la passe.
    return [pepite_card(rows[pepite_id], today, now) for pepite_id in ids if pepite_id in rows]


def search(city_id: int | None = None, town: str | None = None, category: str | None = None, state: str = ONGOING,
           name: str | None = None, page: int = 1) -> dict:
    """
    Les pépites qui répondent aux filtres, par pages de 50 (services_edit.page_of), les dernières trouvées d'abord.
    city_id : une ville de l'appli ; town : une commune qui n'en est pas une ; sans l'une ni l'autre, toutes les pépites.
    Une ville, une catégorie ou un état inconnus sont refusés (ValueError).
    """
    if category and category not in PEPITE_CATEGORY_LABELS:
        raise ValueError(f"Catégorie inconnue : {category}")
    if state not in STATES:
        raise ValueError(f"État inconnu : {state}")
    today = paris_today()
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(CITIES)
        all_cities = cursor.fetchall()
        city = next((row for row in all_cities if row["id"] == city_id), None)
        if city_id is not None and not city:
            raise ValueError(f"Ville inconnue : {city_id}")
        city_codes, service_towns = services_edit.address_towns(cursor, all_cities)
        cursor.execute("SELECT DISTINCT commune FROM pepites")
        towns = town_choices([row["commune"] for row in cursor.fetchall()], service_towns, all_cities)

        cursor.execute(CANDIDATES, (f"%{' '.join((name or '').split())}%",))
        rows = pepites_in_place(cursor.fetchall(), city, town, all_cities)
        chosen, category_counts, state_counts = filter_pepites(rows, category, state, today)
        shown, page, pages = services_edit.page_of(chosen, page)
        cards = _read_cards(cursor, [row["id"] for row in shown], today)
        cursor.close()
    finally:
        MySQLUtils.disconnect(connection)
    departments = namesake_departments(all_cities)
    return {"cities": [city_choice(row, departments, city_codes.get(row["id"], [])) for row in all_cities],
            "towns": towns, "cards": cards, "total": len(chosen), "page": page, "pages": pages,
            "categories": menu(PEPITE_CATEGORY_LABELS, category_counts), "etats": menu(STATES, state_counts)}
