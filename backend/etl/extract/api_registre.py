"""
Ce que les registres officiels disent des restaurants d'une commune : SIRENE, puis le BODACC.
Les commerces (agents/find_commerces.py) lisent le même registre avec leurs propres codes d'activité.

UN INDICE POUR LES AGENTS, JAMAIS UNE PREUVE
Test du 3 novembre 2026 sur Plougonvelin et Le Conquet, même prompt, 3 recherches avec et 3 sans : NOUS, Riboul et
La Maison du Phare ne sortent qu'avec le registre. Mais il ne sait pas tout : La Balise et Bistrot 1954 n'y figurent pas
sous ces noms, « actif » ne prouve pas qu'un lieu soit ouvert, et une société fermée n'est pas toujours un lieu fermé
(CHADI R a fermé, la table La Corniche continue). L'absence d'un lieu ne prouve donc rien.

SIRENE GARDE DES ÉTABLISSEMENTS ACTIFS À TORT
Le 18 rue Saint-Yves y reste actif, alors que le BODACC publie sa radiation en 2023. On lit donc la dernière annonce
de chaque société encore active, hors dépôts des comptes : Breizh Crépier a une radiation en 2022 et une création en 2024.

LE FILTRE « ACTIF » EST FAIT ICI, ÉTABLISSEMENT PAR ÉTABLISSEMENT
Celui de l'API porte sur l'entreprise : une entreprise active peut avoir un établissement fermé.

UNE SOCIÉTÉ À PLUSIEURS ÉTABLISSEMENTS EST REDEMANDÉE À SON NOM
Sans nom cherché, l'API ne rend d'une grande société qu'une partie de ses établissements de la commune : à Saint-Renan,
l'ancien Lidl fermé, pas le nouveau (13 novembre 2026). Chaque société qui a plusieurs établissements est donc
redemandée à son nom (firm_establishments) : une question de plus par société, pour tous les services.

PARIS, LYON ET MARSEILLE SE LISENT AUTOUR DE LEURS ZONES
Le registre range chaque établissement sous le code de son arrondissement, jamais sous celui de la commune. Lu avec
13055, le registre de Marseille était vide (12 novembre 2026) : la ville, prise pour une petite commune, a été cherchée
sans zones, et n'a reçu que 34 restaurants. Le 1er arrondissement seul (13201) en compte 1 150 au registre.
Le lire en entier ne sert à rien : Marseille compte 20 900 sociétés aux codes des restaurants, et seuls les abords des
spots sont cherchés. Le registre y est donc lu autour de chaque zone (près de 450 sociétés pour une zone du 8e), puis réuni.
Au centre, une zone de 1,5 km en compte encore 7 100, alors que l'agent n'en lit que les 40 lignes les plus proches du
spot : le rayon de lecture y est réduit de moitié tant qu'il reste plus de NEAR_CAP sociétés (near_radius). Un lieu
trouvé plus loin dans la zone n'a alors pas sa ligne du registre : sa preuve est cherchée sur le web.

LES AUTRES GRANDES VILLES AUSSI, DÈS LA PREMIÈRE QUESTION (is_crowded)
Avant, une ville n'était jugée grande qu'après la lecture de tout son registre. Nice (29 novembre 2026) : 4 901 sociétés
actives aux codes des restaurants, une annonce du BODACC demandée pour chacune, 1 h 30 avant le premier appel d'un agent,
et toute la file des services en attente. Une seule question au registre donne ce nombre (active_firms) : au-delà de ce
qu'une recherche peut prendre, la ville est lue autour de ses zones, comme Paris, Lyon et Marseille. Chaque zone est
lue juste avant d'être cherchée (load_zone_register) : les recherches commencent après quelques minutes. Pour juger ses
lieux, une zone voit le registre des zones déjà lues ; un lieu inscrit dans une zone pas encore lue n'a pas sa ligne,
et sa preuve est cherchée sur le web.

UNE SOCIÉTÉ N'EST DEMANDÉE QU'UNE FOIS AU BODACC
Une société a souvent plusieurs établissements dans la commune, ou dans deux zones voisines : sa dernière annonce est
gardée pendant toute la lecture de la commune (notices), et jamais redemandée. Si le BODACC ne la donne pas, la
société reste dans le registre sans annonce : seule cette annonce manque (known_notice).

UN APPEL QUI ÉCHOUE EST REPRIS
Le registre d'une grande ville, ce sont des milliers d'appels (une annonce du BODACC par société) : un seul échec
faisait abandonner tout le registre. Un appel sans réponse, ou refusé pour le moment (429, 5xx), est repris après une
attente de plus en plus longue (RETRY_PAUSES).

LES ANNONCES DU BODACC, POUR UNE ACTIVITÉ QUE LE CODE NE DIT PAS (load_notices)
Le code d'activité d'une société ne dit pas tout ce qu'elle fait. Pour une catégorie qui le demande (les laveries, carte
#195), on lit aussi les annonces de création, d'immatriculation et de vente de la commune dont l'activité déclarée
contient un mot de la catégorie (« laverie »). Essai du 14 novembre 2026 : à Douarnenez, CIRCEA déclare
« l'exploitation de laveries automatiques » (repreneur de Laver'Ys, 2025) ; à Crozon, une « Laverie libre-service »
est créée en septembre 2026. Ces lignes sont un indice de plus pour l'agent, jamais une preuve : une société peut
annoncer une laverie et ne jamais l'ouvrir. La recherche du BODACC est large (« laverie » ramène aussi « Lavergne » ou
« Lavage du Cap ») : c'est le code qui garde seulement les activités où le mot est écrit en entier.

Le nom d'un entrepreneur individuel n'est jamais gardé : c'est celui d'une personne.
Si un registre ne répond toujours pas, une petite commune est cherchée sans lui ; une grande ville ne l'est pas
(service_chain.must_have_register).
"""
import json
import re
import time

import requests

from utils.geo_utils import haversine_distance_km
from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("agent_restaurants")

COMMUNE_URL = "https://geo.api.gouv.fr/communes"
SIRENE_URL = "https://recherche-entreprises.api.gouv.fr/search"
NEAR_URL = "https://recherche-entreprises.api.gouv.fr/near_point"      # les mêmes réponses, autour d'un point
BODACC_URL = "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/annonces-commerciales/records"

ACTIVITIES = ("56.10A", "56.10B", "56.10C", "56.21Z", "56.29A", "56.29B", "56.30Z", "55.10Z")
INDIVIDUAL_FORM = "1000"        # nature juridique d'un entrepreneur individuel
CLOSED_YEARS_KEPT = 5           # une enseigne fermée depuis plus longtemps n'aide plus personne
TIMEOUT_SECONDS = 30
PAUSE_SECONDS = 0.2             # l'API limite à 7 requêtes par seconde
RETRY_PAUSES = (2, 10, 30)      # les attentes avant de reprendre un appel qui a échoué
NEAR_CAP = 500                  # autour d'une zone, le rayon de lecture est réduit tant qu'il reste plus de sociétés
MIN_RADIUS_KM = 0.2             # en dessous, on ne réduit plus : il faut encore de quoi lire les lignes proches du spot
COLLECTIVE_NOTICES = "Procédures collectives"
SALE_NOTICES = "Ventes et cessions"
STRIKE_OFF_NOTICES = "Radiations"
# Les annonces qui disent qu'un établissement s'ouvre ou change de mains, avec son activité et son adresse (load_notices).
OPENING_NOTICES = ("Créations", "Immatriculations", SALE_NOTICES)
NOTICES = "annonces"            # la liste du registre où ces lignes sont rangées, à côté des « actifs »
NOTICES_READ = 100              # les annonces les plus récentes lues par mot : une commune n'en a que quelques-unes
NOTICE_ACTIVITY_SHOWN = 150     # l'activité déclarée est souvent longue : l'agent n'en lit que le début
# Les trois communes à arrondissements : {code de la commune : codes de ses arrondissements}.
BOROUGHS = {"75056": tuple(f"751{number:02d}" for number in range(1, 21)),
            "69123": tuple(f"6938{number}" for number in range(1, 10)),
            "13055": tuple(f"132{number:02d}" for number in range(1, 17))}


def _get(url: str, params: dict) -> dict:
    """Un appel à un registre, repris s'il reste sans réponse ou s'il est refusé pour le moment. Lève à la dernière reprise."""
    for pause in (PAUSE_SECONDS, *RETRY_PAUSES):
        time.sleep(pause)
        try:
            response = requests.get(url, params=params, timeout=TIMEOUT_SECONDS, headers={"User-Agent": "randovango"})
        except (requests.ConnectionError, requests.Timeout) as error:
            failure = error
            continue
        if response.status_code == 429 or response.status_code >= 500:
            failure = requests.HTTPError(f"{response.status_code} pour {url}", response=response)
            continue
        response.raise_for_status()
        return response.json()
    raise failure


def commune_code(latitude: float, longitude: float) -> str | None:
    """Le code INSEE de la commune qui contient ce point, pour une ville dont cities ne le garde pas encore."""
    rows = _get(COMMUNE_URL, {"lat": latitude, "lon": longitude, "fields": "code"})
    return rows[0]["code"] if rows else None


def last_notice(siren: str) -> dict:
    """La dernière annonce qui dit quelque chose d'une société : (famille, date, nature du jugement)."""
    rows = _get(BODACC_URL, {"where": f'registre like "{siren}" AND familleavis_lib != "Dépôts des comptes"',
                             "limit": 1, "order_by": "dateparution desc",
                             "select": "dateparution,familleavis_lib,jugement"})["results"]
    if not rows:
        return {}
    judgment = json.loads(rows[0]["jugement"]).get("nature") if rows[0].get("jugement") else None
    return {"famille": rows[0]["familleavis_lib"], "date": rows[0]["dateparution"], "jugement": judgment}


def place_name(establishment: dict, firm: dict) -> str | None:
    """L'enseigne, sinon le nom commercial, sinon le nom de la société. Jamais le nom d'une personne."""
    signs = establishment.get("liste_enseignes") or []
    name = (signs[0] if signs else None) or establishment.get("nom_commercial")
    if name or str(firm.get("nature_juridique")) == INDIVIDUAL_FORM:
        return name
    return firm.get("nom_raison_sociale") or firm.get("nom_complet")


def add_establishment(register: dict, establishment: dict, firm: dict, notice: dict, oldest_closure: str) -> None:
    """Range un établissement : actif avec son signal, radié, enseigne fermée récente, ou rien."""
    line = {"nom": place_name(establishment, firm), "adresse": establishment.get("adresse"),
            "activite": establishment.get("activite_principale")}
    # La position découpe une grande ville en zones (find_restaurants.py) ; l'agent ne la lit pas. Un établissement
    # non diffusible donne « [NON-DIFFUSIBLE] » à la place : sa ligne reste, sans position (Brest, 6 novembre 2026).
    position = establishment.get("latitude"), establishment.get("longitude")
    if all(re.fullmatch(r"-?\d+(\.\d+)?", str(value or "")) for value in position):
        line["position"] = [float(value) for value in position]
    if establishment.get("etat_administratif") != "A":
        closed_on = establishment.get("date_fermeture") or ""
        if line["nom"] and closed_on >= oldest_closure:
            register["enseignes_fermees"].append({**line, "ferme_le": closed_on})
        return
    if notice.get("famille") == STRIKE_OFF_NOTICES:
        register["radies"].append({**line, "radie_le": notice["date"]})
        return
    if notice.get("famille") in (COLLECTIVE_NOTICES, SALE_NOTICES):
        line["derniere_annonce"] = f"{notice['jugement'] or notice['famille']} ({notice['date']})"
    register["actifs"].append({**line, "actif_depuis": establishment.get("date_creation")})


def read_register(code: str, activities: tuple = ACTIVITIES, near: tuple | None = None, notices: dict | None = None) -> dict:
    """
    Le registre d'une commune pour ces codes d'activité (ceux des restaurants par défaut).
    `near` : (latitude, longitude, rayon en km), pour ne lire que les établissements de la commune autour de ce point.
    `notices` : les dernières annonces déjà lues, par SIREN ; load_register le passe d'une zone à l'autre.
    """
    register = {"actifs": [], "enseignes_fermees": [], "radies": []}
    oldest_closure = str(time.gmtime().tm_year - CLOSED_YEARS_KEPT)
    notices = {} if notices is None else notices
    for firm, establishment in commune_establishments(code, activities, near):
        notice = {}
        if establishment.get("etat_administratif") == "A":
            notice = known_notice(notices, firm["siren"])
        add_establishment(register, establishment, firm, notice, oldest_closure)
    return register


def known_notice(notices: dict, siren: str) -> dict:
    """
    La dernière annonce de la société, demandée au BODACC la première fois seulement, puis gardée dans `notices`.
    Piège : notices.setdefault(siren, last_notice(siren)) appelait le BODACC à chaque fois, même pour une réponse déjà
    gardée, car Python calcule la valeur avant de regarder si la clé existe.
    Si le BODACC refuse la demande ou ne répond pas, même après ses reprises, la société reste sans annonce : le reste
    du registre est gardé. Nuit du 29 au 30 novembre 2026 : un seul refus faisait perdre tout le registre de la commune,
    et ses services sans page acceptée étaient écartés (58 villes).
    """
    if siren not in notices:
        try:
            notices[siren] = last_notice(siren)
        except (requests.RequestException, ValueError, KeyError) as error:
            logger.warning(f"[registre] annonce du BODACC illisible pour la société {siren} ({error}) : gardée sans annonce")
            notices[siren] = {}
    return notices[siren]


def _search(url: str, params: dict) -> list:
    """Toutes les sociétés que rend une recherche du registre, page après page, avec leurs établissements."""
    firms, page = [], 1
    while True:
        data = _get(url, {**params, "per_page": 25, "page": page, "limite_matching_etablissements": 100,
                          "minimal": "true", "include": "matching_etablissements"})
        firms += data["results"]
        if page >= data.get("total_pages", 1):
            return firms
        page += 1


def commune_establishments(code: str, activities: tuple, near: tuple | None = None) -> list:
    """
    [(société, établissement)] de la commune pour ces codes d'activité, chaque établissement une seule fois.
    Une société qui a plusieurs établissements est redemandée à son nom (firm_establishments) : la première réponse
    peut avoir oublié son magasin ouvert.
    """
    # Les établissements d'une commune à arrondissements portent le code de leur arrondissement.
    codes = BOROUGHS.get(code, (code,))
    url, where = (NEAR_URL, {"lat": near[0], "long": near[1], "radius": near[2]}) if near else (SIRENE_URL, {"code_commune": code})
    found, seen = [], set()
    for firm in _search(url, {**where, "activite_principale": ",".join(activities)}):
        establishments = list(firm.get("matching_etablissements") or [])
        if firm.get("nombre_etablissements", 1) > 1:
            establishments += firm_establishments(firm, codes, activities, near)
        for establishment in establishments:
            key = establishment.get("siret") or json.dumps(establishment, sort_keys=True)
            if key in seen or establishment.get("commune") not in codes \
                    or establishment.get("activite_principale") not in activities:
                continue
            seen.add(key)
            found.append((firm, establishment))
    return found


def firm_establishments(firm: dict, codes: tuple, activities: tuple, near: tuple | None = None) -> list:
    """
    Les établissements de cette société dans la commune, demandés à son nom.
    Sans nom cherché, l'API ne rend d'une grande société qu'une partie de ses établissements de la commune, sans dire
    lesquels. Pour Lidl (2 810 établissements), elle ne rendait à Saint-Renan que l'ancien magasin, fermé le 20 janvier
    2024, et pas le nouveau, ouvert le 25 septembre 2024 rue du Pont-de-Bois ; à Crozon, que celui du bourg, fermé en
    2021, et pas celui de Penandreff. L'agent des supermarchés, ne voyant que la fermeture, a écarté les deux Lidl
    (passage du 13 novembre 2026). Demandée à son nom, l'API rend bien le magasin ouvert.
    Le numéro de la société (SIREN) ne peut pas servir de nom : l'API ne rend alors aucun établissement.
    Autour d'un point, l'API refuse un nom : on demande dans tous les codes de la commune, puis on garde ceux du rayon.
    """
    name = firm.get("nom_raison_sociale") or firm.get("nom_complet")
    if not name:
        return []
    rows = []
    for other in _search(SIRENE_URL, {"q": name, "code_commune": ",".join(codes), "activite_principale": ",".join(activities)}):
        if other.get("siren") == firm["siren"]:
            rows += other.get("matching_etablissements") or []
    return [row for row in rows if _within(row, near)] if near else rows


def _within(establishment: dict, near: tuple) -> bool:
    """L'établissement est dans le rayon de lecture. Sans position (non diffusible), on ne peut pas le dire : il est écarté."""
    position = establishment.get("latitude"), establishment.get("longitude")
    if not all(re.fullmatch(r"-?\d+(\.\d+)?", str(value or "")) for value in position):
        return False
    return haversine_distance_km(near[0], near[1], float(position[0]), float(position[1])) <= near[2]


def near_radius(zone: dict, activities: tuple, radius_km: float) -> float:
    """
    Le rayon de lecture du registre autour d'une zone : radius_km, réduit de moitié tant que le registre y compte plus de
    NEAR_CAP sociétés. Autour du Vieux-Port de Marseille : 7 100 sociétés à 1,5 km, 3 000 à 750 m, 700 à 375 m, 200 à 190 m.
    """
    while radius_km > MIN_RADIUS_KM:
        found = _get(NEAR_URL, {"lat": zone["latitude"], "long": zone["longitude"], "radius": radius_km,
                                "activite_principale": ",".join(activities), "per_page": 1, "page": 1, "minimal": "true"})
        if found.get("total_results", 0) <= NEAR_CAP:
            break
        radius_km /= 2
    return radius_km


def active_firms(code: str, activities: tuple) -> int:
    """
    Le nombre de sociétés actives de la commune pour ces codes d'activité, en une seule question (une ligne demandée,
    le total lu). C'est un ordre de grandeur des lignes actives du registre : une société à deux établissements compte
    une fois, et une société radiée au BODACC compte encore.
    """
    found = _get(SIRENE_URL, {"code_commune": ",".join(BOROUGHS.get(code, (code,))), "activite_principale": ",".join(activities),
                              "etat_administratif": "A", "per_page": 1, "page": 1, "minimal": "true"})
    return found.get("total_results", 0)


def is_crowded(city: dict, activities: tuple, cap: int) -> bool:
    """
    La commune a-t-elle plus de `cap` sociétés actives au registre ? Elle est alors lue et cherchée autour de ses
    zones, sans lire tout son registre (Nice, 29 novembre 2026). Une commune à arrondissements l'est toujours.
    Si le registre ne répond pas, la commune est traitée comme avant, en lisant son registre entier.
    """
    try:
        code = city.get("insee") or commune_code(city["latitude"], city["longitude"])
        return bool(code) and (code in BOROUGHS or active_firms(code, activities) > cap)
    except (requests.RequestException, ValueError, KeyError) as error:
        logger.warning(f"[registre] {city['name']} : taille du registre inconnue ({error})")
        return False


def empty_register() -> dict:
    """Un registre sans ligne : celui d'une grande ville, avant la lecture de sa première zone."""
    return {"actifs": [], "enseignes_fermees": [], "radies": []}


def load_register(city: dict, activities: tuple = ACTIVITIES) -> dict | None:
    """Le registre entier de la commune, ou None s'il n'a pas pu être lu : la recherche se passe alors de lui."""
    try:
        code = city.get("insee") or commune_code(city["latitude"], city["longitude"])
        return read_register(code, activities) if code else None
    except (requests.RequestException, ValueError, KeyError) as error:
        logger.warning(f"[registre] {city['name']} : registre illisible ({error})")
        return None


def load_zone_register(city: dict, activities: tuple, zone: dict, radius_km: float, notices: dict) -> dict | None:
    """
    Le registre d'une grande ville autour d'une de ses zones, à radius_km ou moins si la zone est très dense
    (near_radius), ou None s'il n'a pas pu être lu. La chaîne des services le lit juste avant de chercher la zone :
    les recherches de Nice commencent après la lecture d'une zone, pas des onze.
    `notices` : les annonces du BODACC déjà lues dans les zones d'avant, pour ne pas les redemander.
    """
    try:
        code = city.get("insee") or commune_code(city["latitude"], city["longitude"])
        if not code:
            return None
        radius = near_radius(zone, activities, radius_km)
        if radius < radius_km:
            logger.info(f"[registre] {city['name']} : autour de « {zone.get('repere')} », lu à {round(radius * 1000)} m"
                        f" au lieu de {round(radius_km * 1000)} m")
        return read_register(code, activities, (zone["latitude"], zone["longitude"], radius), notices)
    except (requests.RequestException, ValueError, KeyError) as error:
        logger.warning(f"[registre] {city['name']} : registre illisible autour de « {zone.get('repere')} » ({error})")
        return None


def add_lines(register: dict, part: dict) -> None:
    """
    Ajoute au registre de la ville les lignes d'une zone qu'il n'a pas encore : un établissement vu de deux zones
    voisines n'y est gardé qu'une fois.
    """
    for kind, lines in part.items():
        known = {json.dumps(line, sort_keys=True, ensure_ascii=False) for line in register.setdefault(kind, [])}
        for line in lines:
            key = json.dumps(line, sort_keys=True, ensure_ascii=False)
            if key not in known:
                known.add(key)
                register[kind].append(line)


# --- Les annonces du BODACC qui déclarent une activité (load_notices) ---

def commune_postcodes(code: str) -> list:
    """Les codes postaux d'une commune : le BODACC range ses annonces par code postal, pas par code INSEE."""
    return _get(f"{COMMUNE_URL}/{code}", {"fields": "codesPostaux"}).get("codesPostaux") or []


def _json_field(notice: dict, field: str) -> dict:
    """Un champ du BODACC écrit en texte JSON (listepersonnes, listeetablissements), lu en dictionnaire."""
    try:
        return json.loads(notice.get(field) or "{}")
    except ValueError:
        return {}


def notice_establishments(notice: dict) -> list:
    """Les établissements d'une annonce : un seul le plus souvent, parfois une liste."""
    found = _json_field(notice, "listeetablissements").get("etablissement") or []
    return found if isinstance(found, list) else [found]


def notice_name(notice: dict, establishment: dict) -> str | None:
    """
    L'enseigne, sinon le nom commercial, sinon la dénomination de la société. Jamais le nom d'une personne : pour un
    entrepreneur individuel (personne physique, « pp »), sans enseigne, la ligne reste sans nom.
    """
    name = establishment.get("enseigne") or establishment.get("nomCommercial")
    person = _json_field(notice, "listepersonnes").get("personne") or {}
    if isinstance(person, list):
        person = person[0] if person else {}
    if name or person.get("typePersonne") == "pp":
        return name
    return person.get("denomination")


def notice_address(establishment: dict) -> str | None:
    """L'adresse de l'établissement, en une ligne, comme celles du registre (« 2 Rue du Centre 29100 Douarnenez »)."""
    address = establishment.get("adresse") or {}
    parts = [address.get(key) for key in ("numeroVoie", "typeVoie", "nomVoie", "complGeographique", "codePostal", "ville")]
    return " ".join(part for part in parts if part) or None


def declares(activity: str, words: tuple) -> bool:
    """L'activité déclarée contient-elle l'un de ces mots, écrit en entier, au singulier ou au pluriel ?"""
    return any(re.search(rf"\b{word}s?\b", activity, re.IGNORECASE) for word in words)


def notice_lines(notice: dict, words: tuple) -> list:
    """Les établissements d'une annonce dont l'activité déclarée contient un des mots, en lignes pour l'agent."""
    lines = []
    for establishment in notice_establishments(notice):
        activity = establishment.get("activite") or ""
        if declares(activity, words):
            lines.append({"nom": notice_name(notice, establishment), "adresse": notice_address(establishment),
                          "activite_declaree": activity[:NOTICE_ACTIVITY_SHOWN],
                          "annonce": f"{notice['familleavis_lib']} ({notice['dateparution']})"})
    return lines


def read_notices(postcodes: list, words: tuple) -> list:
    """
    Les annonces récentes de création, d'immatriculation et de vente à ces codes postaux, dont l'activité déclarée
    contient un des mots. La plus récente d'abord ; un établissement annoncé deux fois (création, puis vente) garde
    ses deux lignes : la vente dit qui l'exploite aujourd'hui.
    """
    oldest = f"{time.gmtime().tm_year - CLOSED_YEARS_KEPT}-01-01"
    places = " OR ".join(f'cp="{postcode}"' for postcode in postcodes)
    families = " OR ".join(f'familleavis_lib="{family}"' for family in OPENING_NOTICES)
    lines = []
    for word in words:
        where = f'({places}) AND ({families}) AND dateparution >= date\'{oldest}\' AND search("{word}")'
        notices = _get(BODACC_URL, {"where": where, "limit": NOTICES_READ, "order_by": "dateparution desc",
                                    "select": "dateparution,familleavis_lib,listepersonnes,listeetablissements"})["results"]
        for notice in notices:
            lines += [line for line in notice_lines(notice, words) if line not in lines]
    return lines


def load_notices(city: dict, words: tuple) -> list:
    """
    Les annonces du BODACC de la commune pour ces mots, ou une liste vide si elles n'ont pas pu être lues : elles ne
    sont qu'un indice, la recherche se fait sans elles.
    """
    try:
        code = city.get("insee") or commune_code(city["latitude"], city["longitude"])
        return read_notices(commune_postcodes(code), words) if code else []
    except (requests.RequestException, ValueError, KeyError) as error:
        logger.warning(f"[registre] {city['name']} : annonces du BODACC illisibles ({error})")
        return []
