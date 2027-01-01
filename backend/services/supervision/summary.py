"""
Le bilan de la supervision : combien il reste à trancher, file par file, et ce qu'il y a dans la base. L'accueil le
montre pour toute la base, l'onglet Villes pour une ville.

Il compte aussi les notes données aux propositions des agents (count_ratings, carte #201), pour vérifier que la
notation sert au jeu d'évaluation (#114).

Les chiffres sont comptés avec les règles mêmes des pages Spots et Services
(spots_review.spot_status, services_review._pending) : le bilan ne peut pas
annoncer ce que ces pages ne montreraient pas. Un lieu présent dans deux files compte
une fois dans chacune, comme le filtre « Problème » de la page Services, dont « Tous » fait la somme.
"""
from collections import Counter
from datetime import date

from services import never_run_service, passage_store, service_store
from services.commerce_selection_service import LAUNDRY, OWN_TAB, PROVEN_ONLY_TABS, SUPERMARKET, keep_proven
from services.supervision import pepites_search, rating, services_edit, services_review, spots_edit, spots_review
from utils.db_utils import MySQLUtils
from utils.display_utils import HIDDEN_SPOT_TYPES, spot_category
from utils.geo_utils import address_town, city_label, communes_only, namesake_departments, town_key
from utils.paris_time import paris_today

# Les files des services (services_review.TAB_SIGNALS), avec le libellé et l'ordre du filtre
# « Problème » de la page Services (TABS dans supervision_services.js).
SERVICE_TABS = {
    "fermetures": "Doute sur le nom",
    "liens": "Liens",
    "saison": "Saisonnalité",
    "doublons": "Doublons",
    "confirmer": "À confirmer",
}

# Les catégories des notes : les spots, puis les onglets de l'étape 4 (services_review.step4_tab), avec les libellés
# du filtre « Catégorie » de la page Services (SERVICE_TABS dans supervision_common.js). « Non montrés au voyageur »
# range les types qu'aucun onglet ne propose (lavoir, église, fortification), pas les services masqués.
RATING_CATEGORIES = {
    "spot": "Spots", "eau": "Eau", "vidange": "Vidange", "gasoil": "Carburant", "supermarche": "Supermarché",
    "commerce": "Commerce", "restauration": "Restauration", "cafe": "Café, bar", "toilettes": "Toilettes",
    "hygiene": "Hygiène", "laverie": "Laverie", "culture": "Culture & Loisirs", "urgence": "Urgences",
    "hors_etape4": "Non montrés au voyageur",
}

# LES COMPTES DE L'ACCUEIL (issue #383) : l'accueil de la supervision, validé sur la maquette le 28 novembre 2026,
# montre une tuile par type de problème. La plupart viennent des files ci-dessus ; la file « fermetures » de la page
# Services y est coupée en deux : un doute sur le nom (renommé dans OSM) d'un côté, une absence ou une fermeture de l'autre.
# Ces comptes sont dans « a_decider ».

# Les signaux de la file « fermetures » qui disent un doute sur le nom ; tous les autres disent une absence ou une fermeture.
NAME_DOUBT_SIGNALS = ("renommage_osm",)


# LES SUPERMARCHÉS ET LES LAVERIES SANS PREUVE (issue #452, 6 décembre 2026) : l'étape 4 ne montre un supermarché ou
# une laverie d'OSM que si son agent l'a retenu (commerce_selection_service.keep_proven). Les autres sont déjà cachés
# au voyageur, et rien n'est à trancher à leur sujet : ils ne sont donc plus une tuile « À décider ». Le bilan les
# range en deux :
#   - « écartés par l'agent » : l'agent est passé dans leur commune sans les retenir ;
#   - « en attente d'un passage » : l'agent n'est pas encore passé dans leur commune ; l'accueil les montre avec ce
#     qui reste à faire tourner (« À relancer »).
# LES LIEUX HORS DES VILLES DE L'APPLI (issue #458, décision de l'utilisatrice du 15 décembre 2026) : un passage ne se
# lance que dans une ville de l'appli (table cities), et l'agent cherche une commune à la fois. Un lieu sans preuve
# d'une autre commune (Saint-Avé, à côté de Vannes) n'attend donc aucun passage : 348 lieux le 15 décembre, soit tous
# ceux qu'on disait « en attente ». La règle retenue : ils restent cachés au voyageur, sans recherche de plus, et le
# bilan les compte à part, « hors des villes de l'appli ». Les rattacher à la ville la plus proche coûterait environ
# 233 recherches de commune de plus (25 $), puis encore à chaque relance de ces villes.
# La commune d'un lieu est celle de son adresse, sinon celle de la ville de l'appli la plus proche (la règle de la page
# « Tous les services », services_edit.in_city) : 2 471 de ces lieux d'OSM n'ont pas de commune dans leur adresse.

# Les onglets de l'étape 4 qui ne montrent que les lieux prouvés : leur libellé, et la recherche de la chaîne des
# services (passage_service.SERVICE_LABELS) dont l'agent les prouve.
UNPROVEN_LABELS = {SUPERMARKET: "Supermarchés", LAUNDRY: "Laveries"}
UNPROVEN_PARTS = {SUPERMARKET: "supermarches", LAUNDRY: "laveries"}

# Les supermarchés ou les laveries affichables (pas masqués) qui n'ont pas la fiche de leur agent : l'étape 4 les
# cache (keep_proven). Un lieu masqué l'est pour une autre raison (une décision, un signal) : il n'est pas compté ici.
# Les marqueurs {services} sont remplis par unproven_services ; la ville est désignée par son identifiant.
UNPROVEN_SERVICES = """
    SELECT DISTINCT p.id, p.address, p.latitude, p.longitude FROM poi p
    JOIN poi_service ps ON ps.poi_id = p.id JOIN services s ON s.id = ps.service_id
    WHERE s.category IN ({services}) AND p.masque = 0
      AND NOT EXISTS (SELECT 1 FROM commerces c WHERE c.poi_id = p.id AND c.categorie = %s)
      AND (%s IS NULL OR EXISTS (SELECT 1 FROM histo_poi h WHERE h.poi_id = p.id AND h.city_id = %s))
"""

# Les villes où une recherche de la chaîne des services a fini (passage fini pour cette partie). Les recherches
# d'avant les passages se lisent dans leurs traces (never_run_service.traced_cities).
FINISHED_SEARCHES = """
    SELECT DISTINCT p.city_id FROM passages p JOIN passage_parts pp ON pp.passage_id = p.passage_id
    WHERE p.chain = 'services' AND pp.part = %s AND pp.status = %s
"""


def in_town(address: str | None, town: str | None) -> bool:
    """L'adresse est-elle dans la commune choisie ? Sans commune choisie, oui."""
    return not town or town_key(address_town(address)) == town_key(town)


def searched_towns(cursor, part: str, all_cities: list) -> set:
    """
    Les communes (town_key) où l'agent de cette recherche (« supermarches », « laveries ») est passé : par un passage
    fini, ou par une trace d'avant les passages. Une ville cherchée donne son nom et sa commune : Morgat vaut Crozon.
    all_cities : toutes les villes (service_store.load_cities), pour retrouver le nom d'une ville cherchée.
    """
    cursor.execute(FINISHED_SEARCHES, (part, passage_store.DONE))
    city_ids = {row["city_id"] for row in cursor.fetchall()}
    city_ids |= never_run_service.traced_cities("services", part, all_cities)
    return {town_key(name) for city in all_cities if city["id"] in city_ids
            for name in (city["name"], city.get("commune")) if name}


def place_town(row: dict, cities: list) -> str | None:
    """La commune d'un lieu : celle de son adresse, sinon celle de la ville de l'appli la plus proche."""
    town = address_town(row.get("address"))
    if town:
        return town
    nearest = services_edit.nearest_city(row.get("latitude"), row.get("longitude"), cities)
    return (nearest.get("commune") or nearest["name"]) if nearest else None


def app_towns(all_cities: list) -> set:
    """Les communes (town_key) où un passage peut être lancé : le nom et la commune de chaque ville de l'appli."""
    return {town_key(name) for city in all_cities for name in (city["name"], city.get("commune")) if name}


def unproven_group(town: str | None, searched: set, launchable: set) -> str:
    """
    Le groupe d'un lieu sans preuve, d'après sa commune : « ecartes_agent » si l'agent y est passé, « hors_villes » si
    aucun passage ne peut y être lancé, sinon « en_attente ». Un lieu dont on ne connaît pas la commune (ni adresse
    ni position) reste « en_attente » : rien ne dit qu'il est hors des villes de l'appli.
    """
    key = town_key(town)
    if key in searched:
        return "ecartes_agent"
    if key and key not in launchable:
        return "hors_villes"
    return "en_attente"


def split_unproven(rows: list, searched: set, launchable: set, cities: list) -> Counter:
    """
    Les lieux sans preuve comptés par groupe (unproven_group) : {"ecartes_agent": n, "en_attente": n, "hors_villes": n}.
    searched : les communes cherchées ; launchable : celles où un passage peut être lancé (app_towns), en town_key.
    Sans base : testable seul.
    """
    return Counter(unproven_group(place_town(row, cities), searched, launchable) for row in rows)


def unproven_services(cursor, city_id: int | None, town: str | None, cities: list, all_cities: list) -> dict:
    """
    Les supermarchés et les laveries sans preuve, dans la ville ou la commune choisie, rangés en trois :
    {"ecartes_agent": [{label, n}], "en_attente": [{label, n}], "hors_villes": [{label, n}]}, une ligne par onglet
    (Supermarchés, Laveries).
    cities : les villes de l'appli (pour la plus proche) ; all_cities : toutes les villes (pour les recherches faites
    et les communes où un passage peut être lancé).
    """
    groups = {"ecartes_agent": [], "en_attente": [], "hors_villes": []}
    launchable = app_towns(all_cities)
    for sheet, label in UNPROVEN_LABELS.items():
        services = OWN_TAB[sheet]
        query = UNPROVEN_SERVICES.format(services=", ".join(["%s"] * len(services)))
        cursor.execute(query, (*services, sheet, city_id, city_id))
        rows = [row for row in cursor.fetchall() if in_town(row["address"], town)]
        counts = split_unproven(rows, searched_towns(cursor, UNPROVEN_PARTS[sheet], all_cities), launchable, cities)
        for group, parts in groups.items():
            parts.append({"label": label, "n": counts[group]})
    return groups


def count_pepites(cursor, city: dict | None, town: str | None, cities: list, today: date) -> int:
    """
    Le nombre de pépites dans la ville ou la commune choisie, ou partout, sans les évènements déjà finis (today : le
    jour de Paris), que le voyageur ne voit plus. Les règles sont celles de l'onglet Pépites (pepites_search.is_over et
    pepites_in_place) : la liste qu'ouvre une ville a donc ce nombre de pépites.
    """
    cursor.execute("SELECT commune, date_fin, latitude, longitude FROM pepites")
    rows = [row for row in cursor.fetchall() if not pepites_search.is_over(row, today)]
    return len(pepites_search.pepites_in_place(rows, city, town, cities))


def count_hikes(cursor) -> int:
    """Le nombre de randonnées de toute la base, pour la carte « Randos » de l'accueil."""
    cursor.execute("SELECT COUNT(*) AS n FROM hikes")
    return cursor.fetchone()["n"]


def closure_counts(groups: dict) -> tuple:
    """
    (doutes sur le nom, absences ou fermetures) dans la file « fermetures ». Un lieu renommé dans OSM ET absent
    d'OSM compte une fois de chaque côté, comme un lieu présent dans deux files.
    """
    names = closures = 0
    for (tab, _), signals in groups.items():
        if tab != "fermetures":
            continue
        kinds = {signal["signal_type"] for signal in signals}
        names += bool(kinds & set(NAME_DOUBT_SIGNALS))
        closures += bool(kinds - set(NAME_DOUBT_SIGNALS))
    return names, closures


def tile(key: str, label: str, n: int, parts: list = ()) -> dict:
    """Une tuile de l'accueil : son code, son libellé, son nombre et, s'il y a lieu, le détail de ce nombre."""
    return {"key": key, "label": label, "n": n, "parts": list(parts)}


def home_tiles(data: dict, groups: dict) -> list:
    """
    Les tuiles « À décider » de l'accueil, dans l'ordre de la maquette, à partir du bilan déjà assemblé (summarize)
    et des comptes de l'accueil (testable seul). Les services sans preuve n'y sont plus (issue #452), ni les pépites
    à position approximative (issue #453) : « À confirmer » ne compte que les services.
    """
    files = {file["tab"]: file["n"] for file in data["services"]["files"]}
    names, closures = closure_counts(groups)
    return [
        tile("retrait", "Retrait proposé", data["spots"]["a_relire"]),
        tile("non_verifie", "Non vérifiés", data["spots"]["non_verifies"]),
        tile("confirmer", SERVICE_TABS["confirmer"], files["confirmer"]),
        tile("doublons", SERVICE_TABS["doublons"], files["doublons"]),
        tile("nom", "Doute sur le nom", names),
        tile("fermeture", "Fermeture ou absence", closures),
        tile("liens", SERVICE_TABS["liens"], files["liens"]),
        tile("saison", SERVICE_TABS["saison"], files["saison"]),
    ]


# Les décisions notées et encore valables, avec la catégorie de leur lieu : un spot, ou le service d'un lieu.
RATED_DECISIONS = """
    SELECT d.objet_type, d.pertinence, d.raison,
           (SELECT MIN(s.category) FROM poi_service ps JOIN services s ON s.id = ps.service_id
            WHERE d.objet_type = %s AND ps.poi_id = d.objet_id) AS service_category
    FROM decisions d
    WHERE d.pertinence IS NOT NULL AND d.annulee_at IS NULL AND d.objet_type IN (%s, %s)
"""


def count_spots(states: dict) -> dict:
    """{statut: nombre} pour les spots qui ont une vérification ou une décision."""
    statuses = Counter(spots_review.spot_status(verification, decision)
                       for verification, decision in states.values())
    return {"a_relire": statuses["propose"], "gardes": statuses["garde"], "retires": statuses["retire"]}


def ranked(counter: Counter) -> list:
    """[{label, n}], du plus chargé au moins chargé, puis par ordre alphabétique."""
    return [{"label": label, "n": n} for label, n in sorted(counter.items(), key=lambda item: (-item[1], item[0]))]


def rating_category(row: dict) -> str:
    """La catégorie d'une décision notée : « spot », ou l'onglet de l'étape 4 du lieu (« restauration »)."""
    if row["objet_type"] == spots_review.SPOT:
        return "spot"
    return services_review.step4_tab(row.get("service_category"))


def count_ratings(rows: list) -> list:
    """
    Les notes des propositions, par catégorie : [{label, n, pertinences: [{label, n}], raisons: [{label, n}]}].
    Les trois pertinences sont toujours là, dans l'ordre (0 si aucune), les raisons de la plus fréquente à la plus rare.
    Les catégories viennent dans l'ordre de RATING_CATEGORIES ; celles sans note n'apparaissent pas.
    """
    by_category = {}
    for row in rows:
        by_category.setdefault(rating_category(row), []).append(row)
    counts = []
    for category, label in RATING_CATEGORIES.items():
        rated = by_category.get(category)
        if not rated:
            continue
        pertinences = Counter(row["pertinence"] for row in rated)
        reasons = Counter(rating.RAISONS.get(row["raison"], row["raison"]) for row in rated if row["raison"])
        counts.append({
            "label": label,
            "n": len(rated),
            "pertinences": [{"label": name, "n": pertinences[value]} for value, name in rating.PERTINENCES.items()],
            "raisons": ranked(reasons),
        })
    return counts


def read_ratings(cursor) -> list:
    """Les notes des propositions, lues dans les décisions en vigueur et comptées par catégorie (count_ratings)."""
    # Le service n'est cherché que pour un lieu (poi) : un numéro de spot n'est pas un numéro de lieu.
    cursor.execute(RATED_DECISIONS, (services_review.POI, spots_review.SPOT, services_review.POI))
    return count_ratings(cursor.fetchall())


def get_ratings() -> list:
    """Les notes des propositions seules, pour l'onglet Agents, vue « Coûts » : le bilan entier met plus de deux secondes."""
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        ratings = read_ratings(cursor)
        cursor.close()
        return ratings
    finally:
        MySQLUtils.disconnect(connection)


def pending_spot_ids(states: dict, unverified: list) -> list:
    """Les spots à trancher : ceux dont l'agent propose le retrait, puis ceux proposés avec le badge « non vérifié »."""
    return [spot_id for spot_id, (verification, decision) in states.items()
            if spots_review.spot_status(verification, decision) == "propose"] + list(unverified)


def summarize(states: dict, groups: dict, openings: int, decisions: int, unverified: list = ()) -> dict:
    """
    Assemble le bilan à partir de ce que la base a donné (sans y toucher : testable seul).
    unverified : les spots proposés au voyageur avec le badge « non vérifié » (spots_review._unverified_ids), à
    confirmer comme les retraits proposés sont à relire (page Spots, problème « Non vérifié »).
    """
    spots = {**count_spots(states), "non_verifies": len(unverified)}
    files = Counter(tab for tab, _ in groups)
    services_pending = sum(files.values())
    return {
        "total": spots["a_relire"] + spots["non_verifies"] + services_pending,
        "decisions": decisions,
        "spots": {**spots, "ouvertures": openings},
        "services": {
            "a_relire": services_pending,
            "files": [{"tab": tab, "label": label, "n": files[tab]} for tab, label in SERVICE_TABS.items()],
        },
    }


# LE FILTRE DU BILAN (carte #186, 14 novembre 2026) : une ville de l'appli ou une commune, rien d'autre.
# Une ville filtre ce qui reste à trancher et ce qui a été tranché sur ses spots.
# Chaque page garde sa règle : un spot se range comme sur la page Spots (spots_review.spot_city), un service comme sur
# la page Services (la ville de l'étape 1 qui l'a trouvé, ou la commune de son adresse).


def spot_places(spot_labels: dict, cities: list) -> dict:
    """
    {numéro de spot : (identifiant de sa ville de l'appli ou None, nom de sa ville ou de sa commune)}. Le nom porte le
    département quand deux villes le partagent (geo_utils.city_label).
    """
    departments = namesake_departments(cities)
    names = {city["id"]: city_label(city, departments) for city in cities}
    places = {}
    for spot_id, spot in spot_labels.items():
        fields = spots_review._place_fields(spot, cities)
        places[spot_id] = (fields["ville_id"], names.get(fields["ville_id"]) or fields["commune"])
    return places


def spot_in_place(place: tuple, city: dict | None, town: str | None) -> bool:
    """Le spot est-il dans la ville ou la commune choisie ? Sans filtre, oui."""
    city_id, name = place
    if city:
        return city_id == city["id"]
    if town:
        return city_id is None and town_key(name) == town_key(town)
    return True


# LES VILLES QUI ONT TROUVÉ UN SERVICE À RELIRE (28 décembre 2026) : plusieurs villes voisines trouvent souvent le même
# service (un service de Quimper est aussi trouvé par Plomelin). La liste de l'onglet Villes le compte dans chacune
# (cities_overview.count_pending) : on lit donc dans histo_poi toutes les villes qui l'ont trouvé, comme le filtre
# « Ville » de la page Services.
FINDING_CITIES = """
    SELECT DISTINCT h.poi_id, h.city_id FROM poi_signals sg JOIN histo_poi h ON h.poi_id = sg.poi_id
    WHERE sg.statut = 'a_relire'
"""


def finding_cities(cursor) -> list:
    """Toutes les villes qui ont trouvé chaque service à relire : [{poi_id, city_id}], une ligne par ville."""
    cursor.execute(FINDING_CITIES)
    return cursor.fetchall()


# LE BILAN DE CE QU'IL Y A (14 novembre 2026) : le bilan dit aussi ce que la base a, pas seulement ce qui reste à
# trancher ; dans toute la base, ou dans la ville ou la commune choisie. Les spots et les services sont ceux que
# « Tous les spots » et « Tous les services » trouvent pour cette ville (spots_edit._search_rows,
# services_edit._search_rows) : la commune de l'adresse, sinon la ville la plus proche.
# Les catégories des spots proposés au voyageur. « Autres » n'y figure pas : depuis que les aires de pique-nique sont
# masquées (14 novembre 2026), tous les spots de cette catégorie sont des lieux où l'on ne dort pas, donc masqués.
SPOT_CATEGORY_LABELS = {"gratuit": "Gratuit", "payant": "Payant"}


# Pourquoi un spot n'est pas proposé au voyageur, dans l'ordre où l'étape 3 l'écarte (proposable_spots) : son type
# (on n'y dort pas : services d'appoint, aire de services sans stationnement, parking de jour, ou pas de type), la nuit
# interdite, puis une décision (retiré par un humain, ou dont l'agent propose le retrait, à relire). Un spot dont
# l'agent doute (« incertain ») reste proposé, avec le badge « non vérifié » : il compte dans les non vérifiés.
HIDDEN_SPOT_REASONS = {"sans_nuit": "On n'y dort pas (services, parking de jour, pique-nique)",
                       "nuit_interdite": "Nuit interdite", "decision": "Retirés ou à relire"}


def spot_hidden_reason(row: dict, hidden_ids: set) -> str | None:
    """La raison pour laquelle l'étape 3 ne propose pas ce spot (HIDDEN_SPOT_REASONS), None s'il est proposé."""
    if not row.get("type") or row["type"] in HIDDEN_SPOT_TYPES:
        return "sans_nuit"
    if row.get("nuit_interdite"):
        return "nuit_interdite"
    if row["id"] in hidden_ids:
        return "decision"
    return None


def proven_services(service_rows: list) -> list:
    """
    Les services que l'étape 4 garde une fois la règle des preuves passée (keep_proven, la même fonction) : un
    supermarché ou une laverie n'y reste qu'avec sa fiche d'agent, ou une page qui le prouve. La fiche d'un service
    se lit dans shop_categorie (services_edit._search_rows). Les autres services ne sont pas touchés.
    """
    for sheet in PROVEN_ONLY_TABS:
        def has_sheet(row: dict, sheet: str = sheet) -> bool:
            """Le service a sa fiche de cet onglet (supermarché ou laverie)."""
            return row.get("shop_categorie") == sheet

        service_rows = keep_proven(service_rows, OWN_TAB[sheet], has_sheet)
    return service_rows


def tab_counts(service_rows: list) -> list:
    """Ces services comptés par onglet de l'étape 4, du plus chargé au moins chargé : [{onglet, label, n}]."""
    tabs = Counter(services_review.step4_tab(row.get("service_category")) for row in service_rows)
    # onglet : le code de la catégorie, pour ouvrir « Tous les services » sur elle (?service=…).
    return [{"onglet": tab, "label": RATING_CATEGORIES.get(tab, tab), "n": n} for tab, n in
            sorted(tabs.items(), key=lambda item: (-item[1], RATING_CATEGORIES.get(item[0], item[0])))]


def step4_inventory(service_rows: list) -> dict:
    """
    Les services dont un onglet de l'étape 4 montre le type, pour l'accueil : leur total, ceux que le voyageur voit
    (affiches, leur détail par_type et les saisonniers parmi eux) et les autres (masques). Un lavoir ou une église
    n'ont pas d'onglet : l'accueil n'en parle pas, et le détail par type fait bien le nombre de services affichés.
    """
    rows = [row for row in service_rows if services_review.step4_tab(row.get("service_category")) != services_review.NO_TAB]
    shown = [row for row in proven_services(rows) if not row.get("masque")]
    return {"total": len(rows), "affiches": len(shown), "masques": len(rows) - len(shown), "par_type": tab_counts(shown),
            "saisonniers": sum(1 for row in shown if row.get("statut_saison"))}


def inventory(spot_rows: list, service_rows: list, place: str, hidden_ids: set) -> dict:
    """
    Ce qu'il y a dans la ville choisie (ou toute la base), compté à partir des lignes lues en base (testable seul).
    hidden_ids : les spots qu'une décision écarte aujourd'hui (spots_review.hidden_spot_ids). Les catégories et la
    vérification ne comptent que les spots proposés au voyageur ; les dates d'ouverture, qui dépendent de la nuit du
    voyage, ne sont pas comptées.
    """
    reasons = Counter(spot_hidden_reason(row, hidden_ids) for row in spot_rows)
    proposed = [row for row in spot_rows if spot_hidden_reason(row, hidden_ids) is None]
    categories = Counter(spot_category(row.get("type")) for row in proposed)
    verified = sum(1 for row in proposed if row.get("verifie"))
    # Un service masqué, rangé hors de l'étape 4 (lavoir, église, fortification : aucun onglet ne le montre), ou
    # supermarché et laverie sans preuve (environ 3 440 d'OSM le 6 décembre 2026, issue #459) n'est pas vu du
    # voyageur : tous comptent dans les masqués. Le total ne change pas.
    step4 = step4_inventory(service_rows)
    return {
        "lieu": place,
        "spots": {
            "total": len(spot_rows),
            "proposes": len(proposed),
            "par_categorie": [{"label": label, "n": categories[code]} for code, label in SPOT_CATEGORY_LABELS.items()],
            "verifies": verified,
            "non_verifies": len(proposed) - verified,
            "masques": len(spot_rows) - len(proposed),
            "masques_par_raison": [{"label": label, "n": reasons[code]} for code, label in HIDDEN_SPOT_REASONS.items()],
        },
        "services": {
            "total": len(service_rows),
            "affiches": step4["affiches"],
            "masques": len(service_rows) - step4["affiches"],
            "par_type": tab_counts(service_rows),
            "etape4": step4,
        },
    }


ALL_PLACES = "toute la base"


def city_inventory(cursor, city: dict | None, town: str | None, cities: list, hidden_ids: set) -> dict:
    """Ce qu'il y a dans la ville ou la commune choisie ; sans filtre, dans toute la base."""
    spot_rows = spots_edit._search_rows(cursor, city, "", cities)
    if not city and not town:
        return inventory(spot_rows, services_edit._search_rows(cursor, None, "", cities), ALL_PLACES, hidden_ids)
    if not city:
        # Une commune qui n'est pas une ville de l'appli : les spots dont c'est la commune.
        spot_rows = [row for row in spot_rows if town_key(spots_review.spot_town(row)) == town_key(town)]
    service_rows = services_edit._search_rows(cursor, city, "", cities, town)
    place = city_label(city, namesake_departments(cities)) if city else town
    return inventory(spot_rows, service_rows, place, hidden_ids)


def get_summary(city_id: int | None = None, town: str | None = None) -> dict:
    """
    Le bilan lu en base, pour l'accueil et pour une ville de l'onglet Villes : ce qui reste à trancher, file par file,
    les tuiles « À décider » (a_decider), ce qu'il y a (ville), et le nombre de pépites, de randonnées et de villes.
    city_id : une ville de l'appli ; town : une commune qui n'en est pas une. Une ville inconnue est refusée.
    Les randonnées, les villes et le total des décisions ne suivent pas ce choix : ils valent pour toute la base.
    """
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT id, name, commune, insee, department, country, latitude, longitude FROM cities"
                       f" WHERE {communes_only()} ORDER BY name")
        cities = cursor.fetchall()
        city = next((row for row in cities if row["id"] == city_id), None)
        if city_id is not None and not city:
            raise ValueError(f"Ville inconnue : {city_id}")
        all_states = spots_review._spot_states(cursor)
        all_unverified = spots_review._unverified_ids(cursor, all_states)
        places = spot_places(spots_review._spot_labels(cursor, list({*all_states, *all_unverified})), cities)

        def chosen(spot_id: int) -> bool:
            """Le spot est-il dans la ville ou la commune choisie ?"""
            return spot_in_place(places.get(spot_id, (None, None)), city, town)

        states = {spot_id: state for spot_id, state in all_states.items() if chosen(spot_id)}
        unverified = [spot_id for spot_id in all_unverified if chosen(spot_id)]
        groups, _ = services_review._pending(cursor, None, city["id"] if city else None, town=town)
        cursor.execute("SELECT objet_id FROM decisions WHERE objet_type = %s AND annulee_at IS NULL",
                       (spots_review.OPENING_OBJECT,))
        # Un spot compte une fois, même si son ouverture a été fixée puis refixée.
        openings = sum(1 for spot_id in {row["objet_id"] for row in cursor.fetchall()} if chosen(spot_id))
        cursor.execute("SELECT COUNT(*) AS n FROM decisions WHERE annulee_at IS NULL")
        decisions = cursor.fetchone()["n"]
        hidden_ids = spots_review.hidden_spot_ids(connection, cursor, paris_today())
        place = city_inventory(cursor, city, town, cities, hidden_ids)
        pepites = count_pepites(cursor, city, town, cities, paris_today())
        hikes = count_hikes(cursor)
        unproven = unproven_services(cursor, city["id"] if city else None, town, cities, service_store.load_cities())
        cursor.close()
        data = summarize(states, groups, openings, decisions, unverified)
        return {**data, "a_decider": home_tiles(data, groups), "sans_preuve": unproven, "ville": place,
                "pepites": pepites, "randos": hikes, "nombre_villes": len(cities)}
    finally:
        MySQLUtils.disconnect(connection)
