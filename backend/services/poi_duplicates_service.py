"""
Les doublons de services : un même lieu chargé deux fois, quel que soit son service (toilettes, attraction, café...).
OSM le dessine souvent deux fois (un point pour le commerce et le contour du bâtiment, ou deux points côte à côte), et
un lieu peut venir à la fois d'OSM, de Wikidata et d'un agent. Le chargement ne compare rien : la seule clé unique de
poi est (original_id, source_id), donc chaque objet devient un lieu.

    même lieu : même nom et même service, à DOUBLE_M au plus (SAME_SPOT_M pour un nom passe-partout comme « Toilettes
                publiques » ou « Point d'eau potable » : deux blocs sur une même plage restent deux lieux) ; ou même nom
                et même catégorie jusqu'à PAIR_M, sauf un nom de petit patrimoine (une cabane, un vendangeoir, des
                vestiges : HUMAN_ONLY_WORDS). L'un est masqué sous le nom RULE_AUTHOR, l'autre reste. Annulable dans
                la supervision ;
    doute     : même nom à plus de DOUBLE_M (jusqu'à PAIR_M) sans catégorie commune ou avec un nom de petit patrimoine,
                ou à un autre numéro de la rue, ou deux lieux déjà tranchés par un humain. Signal doublon_service, à
                trancher dans la file « Doublons » de /supervision/services ;
    voisins   : tout le reste. Rien n'est écrit.

D'UNE SOURCE À L'AUTRE, L'ADRESSE ET LA POSITION NE SE COMPARENT PAS AU MÈTRE
L'adresse d'OSM est souvent celle du point le plus proche (Nektar et L'Armen, au Conquet, portent la même « 10 rue
Poncelin, Lochrist »), et un agent place un lieu à son adresse, pas sur son bâtiment. Entre OSM et une autre source, le
numéro de la rue ne fait donc pas un doute (Kafé Kanggui, 5 et 3 rue Louis Pasteur, à 3 m), et un service d'agent est
le même lieu jusqu'à PAIR_M (Biocoop Biogastell, à 29 m).

DE 25 À 50 M, LE MÊME NOM ET LA MÊME CATÉGORIE SUFFISENT (issue #456) : le 6 décembre 2026, 149 doutes portaient le même
nom à 25-50 m, dont 96 pharmacies (celle du registre de l'État et celle d'OSM) et des commerces dessinés deux fois
(Monoprix, Le petit Chamarel). Un nom de petit patrimoine reste à l'humain : deux « Cabane en pierres sèches » à 35 m
sont souvent deux cabanes.

PHARMACIES : entre la pharmacie du registre de l'État et sa jumelle d'OSM (même nom, à PAIR_M au plus), jamais de doute
(issue #258) : celle d'OSM est masquée, même si les deux ont déjà été tranchées par un humain. L'étape 4 ne la montre
déjà plus ; elle ne sert qu'à donner son nom d'enseigne à une pharmacie du registre au nom de société.

LEQUEL RESTE : la station ou la pharmacie de la source de l'État (l'étape 4 ne montre que la station de l'État ; le
registre des pharmacies fait preuve, et une pharmacie qu'il dit fermée est masquée par son chargement), sinon celui qui a une fiche d'agent (restaurants, commerces), sinon celui qu'un humain a déjà tranché,
sinon celui qui a un lien, sinon celui d'OSM, sinon le plus ancien. Dans un groupe de plus de deux, c'est toujours le
même qui reste.

Deux restaurants qui ont chacun une fiche sont laissés à restaurant_duplicates_service.py, qui a sa propre règle.

JAMAIS DE MASQUAGE AUTOMATIQUE D'UNE FICHE D'AGENT : les agents prennent un lieu masqué pour une décision humaine et
ne le reprennent plus. Le jumeau sans fiche est masqué, celui qui a la fiche reste (les agents reprennent cette ligne).
Deux jumeaux qui ont chacun une fiche, ou un jumeau sans fiche déjà tranché par un humain, font un doute
(choix de l'utilisatrice du 7 novembre 2026 : le moins possible de cas à relire). Une exception : le café des commerces
qui a aussi sa fiche restaurant est masqué, comme les commerces l'écartent à l'enregistrement (Le Galion).

UNE DÉCISION HUMAINE PRIME : un lieu dont le signal a déjà été tranché n'est plus repris, et une fusion que quelqu'un a
annulée ne sera pas refaite par la règle. Rien n'est effacé.

7 novembre 2026, premier passage (pilote de 100 lieux puis passe complète) : 349 lieux masqués, 51 doutes. Le 8 novembre,
les abris, parkings et poubelles ont été supprimés de la base et ne sont plus importés : il reste 135 lieux masqués
(toilettes posées au même endroit, commerces dessinés deux fois dans OSM, copies OSM des fiches d'agent) et 25 doutes.

UTILISATION (dans le conteneur backend, depuis /usr/src/app) :
    python -m services.poi_duplicates_service --essai              # compte et liste, n'écrit rien
    python -m services.poi_duplicates_service --limite 100         # pilote : 100 lieux au plus
    python -m services.poi_duplicates_service --ville 2              # le numéro de la ville (cities.id)
    python -m services.poi_duplicates_service
"""
import argparse

from etl.load.load_poi_checks import save_signal
from etl.transform.transform_osm import DEFAULT_NAME_BY_TYPE
from services.supervision import services_review as review
from services.pepite_service import is_generic, name_key
from services.service_store import DUPLICATE_SIGNAL, DUPLICATE_SOURCE, same_name, street_words
from utils.db_utils import MySQLUtils
from utils.geo_utils import haversine_distance_km
from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("poi_duplicates")

SOURCE = DUPLICATE_SOURCE
SIGNAL = DUPLICATE_SIGNAL
TAB = "doublons"
RULE_AUTHOR = review.RULE_AUTHOR
DOUBLE_M = 25
PAIR_M = 50
SAME_SPOT_M = 3
# Environ 0,0005 degré de latitude = 55 m : au-delà, deux lieux triés par latitude ne peuvent plus faire une paire.
LATITUDE_WINDOW = 0.0005
SAME_PLACE, DOUBT = "meme_lieu", "doute"
OSM, WIKIDATA = "osm", "wikidata"
AGENT_SOURCES = tuple(review.CATEGORIES)     # la source des services créés par chaque catégorie d'agents
# Les stations de la source de l'État (etl/load/load_fuel) : les seules que l'étape 4 montre.
STATE_FUEL, FUEL = "prix-carburants", "fuel"
# Les pharmacies du registre de l'État (etl/load/load_pharmacies.py) : la référence, devant celles d'OSM.
STATE_PHARMACIES = "finess"
STATE_SOURCES = (STATE_FUEL, STATE_PHARMACIES)
PHARMACY = "pharmacy"
# Les mots d'un nom de petit patrimoine : deux lieux de ce nom à 25-50 m sont souvent deux lieux (deux cabanes en pierres
# sèches, deux vendangeoirs d'un même coteau). Ils restent à l'humain au-delà de DOUBLE_M.
HUMAN_ONLY_WORDS = {"cabane", "cabanes", "vendangeoir", "vendangeoirs", "vestige", "vestiges", "ruine", "ruines",
                    "borie", "bories", "capitainerie", "voie"}
CAFE_SHEET = "cafe"
# Les noms qui disent ce qu'est un lieu, pas lequel : ceux que le chargement OSM donne aux lieux sans nom, et quelques
# autres. 5 « Toilettes publiques » à 1 m l'une de l'autre à Quimper sont un seul endroit, pas 5.
PLAIN_NAMES = {name_key(name) for name in (*DEFAULT_NAME_BY_TYPE.values(), "Toilettes", "WC", "Sanitaires", "PMR", "Abri bus")}


def is_plain_name(name: str) -> bool:
    key = name_key(name)
    return not key or key in PLAIN_NAMES or is_generic(key)


def is_heritage_name(name: str) -> bool:
    """Un nom de petit patrimoine (« Cabane en pierres sèches », « Ancien vendangeoir ») : un doute au-delà de DOUBLE_M."""
    key = name_key(name)
    return is_generic(key) or bool(set(key.split()) & HUMAN_ONLY_WORDS)


def obvious_double(first: dict, second: dict) -> bool:
    """
    Le même lieu jusqu'à PAIR_M : une catégorie en commun (pharmacy et pharmacy, supermarket et supermarket) et un nom
    qui désigne un lieu précis. Le même nom suffit déjà à la paire (find_pairs).
    """
    return bool(first["categories"] & second["categories"]) and not is_heritage_name(first["name"])


def street_number(address: str | None) -> str | None:
    return next((word for word in street_words(address) if word.isdigit()), None)


def state_and_osm_pharmacy(first: dict, second: dict) -> bool:
    """
    Une pharmacie du registre de l'État et une pharmacie d'OSM. Le registre fait preuve et nomme (décision du 14 novembre
    2026) ; l'étape 4 ne montre déjà plus les pharmacies d'OSM là où il est passé (step4.keep_state_pharmacies).
    """
    both_pharmacies = PHARMACY in first["categories"] and PHARMACY in second["categories"]
    return both_pharmacies and {first["source"], second["source"]} == {STATE_PHARMACIES, OSM}


def same_service(first: dict, second: dict) -> bool:
    """
    Un service en commun, ou un même onglet de l'étape 4. Wikidata et les agents ne rangent pas un lieu comme OSM
    (« fortification » et « museum », « cafe » et « restaurant ») : le même nom au même endroit suffit alors.
    """
    # Une station ne fait la paire qu'avec une station : le Spar et sa pompe, à 44 m, sont deux services.
    fuel = [FUEL in place["categories"] for place in (first, second)]
    if any(fuel):
        return all(fuel)
    if first["categories"] & second["categories"]:
        return True
    if {first["source"], second["source"]} & {WIKIDATA, *AGENT_SOURCES}:
        return True
    tabs = {review.step4_tab(category) for category in first["categories"]}
    return bool(tabs - {review.NO_TAB} & {review.step4_tab(category) for category in second["categories"]})


def rank(place: dict) -> tuple:
    """Plus grand = celui qui reste."""
    return (place["source"] in STATE_SOURCES, place["sheet"], place["restaurant"], place["decided"], bool(place["url"]),
            place["source"] == OSM, -place["id"])


def _cafe_with_a_restaurant_sheet(first: dict, second: dict) -> bool:
    """Un café des commerces et un restaurant : les commerces écartent ce café à l'enregistrement, la fiche restaurant suffit."""
    return any(place["restaurant"] and other.get("shop") == CAFE_SHEET for place, other in ((first, second), (second, first)))


def _sheet_doubt(first: dict, second: dict) -> str | None:
    """La raison d'un doute dû aux fiches d'agent, ou None si l'un des deux peut être masqué."""
    if first["sheet"] and second["sheet"] and not _cafe_with_a_restaurant_sheet(first, second):
        return "même nom, deux fiches d'agent"
    if first["sheet"] != second["sheet"] and (second if first["sheet"] else first)["decided"]:
        return "même nom, le lieu sans fiche a déjà été tranché"
    return None


def verdict(first: dict, second: dict, distance_m: float) -> tuple | None:
    """(verdict, raison) pour deux lieux proches, ou None si ce sont deux voisins."""
    if not same_name(first["name"], second["name"]) or not same_service(first, second):
        return None
    if first["sheet"] and second["sheet"] and first["restaurant"] and second["restaurant"]:
        return None
    if is_plain_name(first["name"]):
        if distance_m >= SAME_SPOT_M:
            return None
        reason = _sheet_doubt(first, second)
        return (DOUBT, reason) if reason else (SAME_PLACE, "même nom, au même endroit")
    # Jamais un doute entre la pharmacie du registre et sa jumelle d'OSM (issue #258) : l'étape 4 a déjà tranché, il n'y
    # a rien à relire. Celle d'OSM est masquée et garde son nom d'enseigne pour remplacer un nom de société (SARL,
    # SELARL) au passage suivant (load_pharmacies.osm_pharmacies_near). Cas réel : « Pharmacie de l'Ocean » et
    # « Pharmacie de l'Océan » à 41 m, à Guidel, envoyées en relecture le 15 novembre 2026.
    if state_and_osm_pharmacy(first, second):
        return SAME_PLACE, "même nom, pharmacie du registre de l'État et pharmacie d'OSM"
    sources = {first["source"], second["source"]}
    numbers = street_number(first["address"]), street_number(second["address"])
    if all(numbers) and numbers[0] != numbers[1] and (len(sources) == 1 or OSM not in sources):
        return DOUBT, "même nom, autre numéro de la rue"
    if first["decided"] and second["decided"]:
        return DOUBT, "même nom, deux lieux déjà tranchés"
    if distance_m > DOUBLE_M and not sources & set(AGENT_SOURCES) and not obvious_double(first, second):
        return DOUBT, f"même nom, à plus de {DOUBLE_M} m"
    reason = _sheet_doubt(first, second)
    if reason:
        return DOUBT, reason
    if distance_m > DOUBLE_M and obvious_double(first, second):
        return SAME_PLACE, f"même nom, même catégorie, à moins de {PAIR_M} m"
    return SAME_PLACE, "même nom, même service"


def _distance_m(first: dict, second: dict) -> float:
    return 1000 * haversine_distance_km(first["latitude"], first["longitude"], second["latitude"], second["longitude"])


def find_pairs(places: list) -> list:
    """(distance en m, celui qui reste, l'autre, verdict, raison) pour chaque paire qui n'est pas de simples voisins."""
    places = sorted(places, key=lambda place: place["latitude"])
    pairs = []
    for index, first in enumerate(places):
        for second in places[index + 1:]:
            if second["latitude"] - first["latitude"] > LATITUDE_WINDOW:
                break
            distance_m = _distance_m(first, second)
            if distance_m > PAIR_M:
                continue
            found = verdict(first, second, distance_m)
            if found:
                kept, other = sorted((first, second), key=rank, reverse=True)
                pairs.append((round(distance_m), kept, other, *found))
    return pairs


def plan(pairs: list) -> list:
    """
    (verdict, lieu concerné, détails) pour chaque lieu à masquer ou à relire. Les meilleurs lieux passent d'abord : un
    lieu masqué ne fait masquer personne, sinon une chaîne de lieux à 20 m l'un de l'autre disparaîtrait en entier.
    """
    masked, actions, doubts = set(), {}, {}
    for distance, kept, other, found, reason in sorted(pairs, key=lambda pair: rank(pair[1]), reverse=True):
        detail = {"autre_id": kept["id"], "autre_nom": kept["name"], "autre_adresse": kept["address"],
                  "distance_m": distance, "raison": reason}
        if found == SAME_PLACE and kept["id"] not in masked and other["id"] not in masked:
            masked.add(other["id"])
            actions[other["id"]] = (SAME_PLACE, other, [detail])
        elif found == DOUBT:
            doubts.setdefault(other["id"], (other, []))[1].append(detail)
    for poi_id, (place, details) in doubts.items():
        if poi_id in actions:
            actions[poi_id][2].extend(details)
        else:
            actions[poi_id] = (DOUBT, place, details)
    return [actions[poi_id] for poi_id in sorted(actions)]


def _visible_places(cursor) -> list:
    cursor.execute("""
        SELECT p.id, p.name, p.address, p.url, p.latitude, p.longitude, s.name AS source,
               (SELECT GROUP_CONCAT(sv.category) FROM poi_service ps JOIN services sv ON sv.id = ps.service_id
                WHERE ps.poi_id = p.id) AS categories,
               EXISTS (SELECT 1 FROM restaurants r WHERE r.poi_id = p.id) AS restaurant,
               (SELECT c.categorie FROM commerces c WHERE c.poi_id = p.id) AS shop,
               EXISTS (SELECT 1 FROM decisions d WHERE d.objet_type = %s AND d.objet_id = p.id
                       AND d.annulee_at IS NULL AND d.decided_by <> %s) AS decided
        FROM poi p LEFT JOIN sources s ON s.id = p.source_id
        WHERE p.masque = 0 AND p.latitude IS NOT NULL AND p.longitude IS NOT NULL
    """, (review.POI, RULE_AUTHOR))
    return [{**row, "latitude": float(row["latitude"]), "longitude": float(row["longitude"]), "address": row["address"] or "",
             "categories": set((row["categories"] or "").lower().split(",")) - {""},
             "restaurant": bool(row["restaurant"]), "sheet": bool(row["restaurant"] or row["shop"]),
             "decided": bool(row["decided"])}
            for row in cursor.fetchall()]


def _city_ids(cursor, city_id: int) -> set:
    """
    Les lieux rattachés à la ville `city_id`. Par son numéro, pas par son nom : avec le nom, les lieux de Beaumont
    (Haute-Savoie) comptaient aussi pour Beaumont (Puy-de-Dôme) (issue #443).
    """
    cursor.execute("SELECT poi_id FROM histo_poi WHERE city_id = %s", (city_id,))
    return {row["poi_id"] for row in cursor.fetchall()}


def _signal_on_kept(cursor, kept_id: int, poi_id: int) -> dict | None:
    """
    Le signal de doute que porte le lieu qui reste, au sujet du lieu `poi_id`, ou None. Il existe quand l'ordre a changé
    depuis le doute : 96 pharmacies du registre de l'État portaient le doute face à celle d'OSM (issue #456).
    """
    cursor.execute("""SELECT id, poi_id, source, signal_type, detail, statut FROM poi_signals
                      WHERE poi_id = %s AND signal_type = %s AND detail->>'$.autre_id' = %s""",
                   (kept_id, SIGNAL, str(poi_id)))
    return cursor.fetchone()


def _already_handled(cursor, poi_id: int, kept_id: int) -> bool:
    """
    Le doute a été tranché, sur ce lieu ou sur celui qui reste, ou quelqu'un a annulé la fusion faite par la règle :
    on n'y revient pas.
    """
    cursor.execute("SELECT 1 FROM poi_signals WHERE poi_id = %s AND signal_type = %s AND statut <> 'a_relire'", (poi_id, SIGNAL))
    if cursor.fetchone():
        return True
    on_kept = _signal_on_kept(cursor, kept_id, poi_id)
    if on_kept and on_kept["statut"] != "a_relire":
        return True
    cursor.execute("""
        SELECT 1 FROM decisions WHERE objet_type = %s AND objet_id = %s AND decision = 'fusionner'
        AND decided_by = %s AND annulee_at IS NOT NULL
    """, (review.POI, poi_id, RULE_AUTHOR))
    return cursor.fetchone() is not None


def run(trial: bool, city_id: int | None = None, limit: int | None = None) -> dict:
    """
    Masque chaque doublon sûr et signale chaque doute, sur le lieu qui ne reste pas. Une transaction, sous le verrou
    commun aux étapes de la file, et refaite si MySQL l'annule pour interblocage (issue #361).
    `city_id` : seulement les paires dont un lieu est rattaché à cette ville (son numéro, cities.id) ; None : toutes.
    """
    return MySQLUtils.exclusive_write(lambda: _run_once(trial, city_id, limit),
                                      f"les doublons de {city_label(city_id)}")


def city_label(city_id: int | None) -> str:
    """« la ville 574 », ou « toutes les villes » sans ville : pour le journal."""
    return f"la ville {city_id}" if city_id else "toutes les villes"


def _run_once(trial: bool, city_id: int | None, limit: int | None) -> dict:
    """Un essai de run : la transaction entière, de la première paire au commit, puis le bilan."""
    summary = {"paires": 0, SAME_PLACE: 0, DOUBT: 0, "deja_tranches": 0}
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        pairs = find_pairs(_visible_places(cursor))
        if city_id:
            in_city = _city_ids(cursor, city_id)
            pairs = [pair for pair in pairs if pair[1]["id"] in in_city or pair[2]["id"] in in_city]
        summary["paires"] = len(pairs)
        for found, place, details in plan(pairs):
            if limit is not None and summary[SAME_PLACE] + summary[DOUBT] >= limit:
                break
            if _already_handled(cursor, place["id"], details[0]["autre_id"]):
                summary["deja_tranches"] += 1
                continue
            summary[found] += 1
            first = details[0]
            logger.info(f"[doublons] {found} : {place['id']} {place['name']} ({place['address']}) / {first['autre_id']} "
                        f"{first['autre_nom']}, {first['distance_m']} m, {first['raison']}")
            if trial:
                continue
            if found == SAME_PLACE:
                merge(cursor, place, details)
            else:
                save_signal(cursor, place["id"], SOURCE, SIGNAL, {**first, "autres": details})
        if trial:
            connection.rollback()
        else:
            connection.commit()
        cursor.close()
    except Exception:
        connection.rollback()
        raise
    finally:
        MySQLUtils.disconnect(connection)
    logger.info(f"[doublons] {'essai, rien écrit : ' if trial else ''}{city_label(city_id)} {summary}")
    return summary


def merge(cursor, place: dict, details: list) -> None:
    """
    Masque `place` au profit du lieu qui reste (details[0]["autre_id"]), sous le nom RULE_AUTHOR. Si c'est le lieu qui
    reste qui portait déjà le doute, c'est son « Garder ce lieu » qui est appliqué : son signal sort de la file, et la
    décision « fusionner » va sur `place`, annulable comme celle d'un humain.
    """
    kept_id = details[0]["autre_id"]
    on_kept = _signal_on_kept(cursor, kept_id, place["id"])
    if on_kept and on_kept["statut"] == "a_relire":
        review.keep_this_place(cursor, kept_id, {"autre_id": place["id"]}, [on_kept], "", RULE_AUTHOR)
        return
    save_signal(cursor, place["id"], SOURCE, SIGNAL, {**details[0], "autres": details})
    review.decide_one(cursor, TAB, place["id"], "fusionner", "", RULE_AUTHOR, None)


def after_load(city_id: int | None) -> None:
    """
    Après le chargement OSM, Wikidata ou des pharmacies de la ville `city_id` : ses nouveaux doublons sont traités tout
    de suite. None : toutes les villes, en un seul passage (la relecture des pharmacies du jour, etl/etl_pharmacies.py).
    Une erreur ici ne doit pas faire échouer le chargement, déjà fait.
    """
    try:
        run(False, city_id)
    except Exception as error:
        logger.error(f"[doublons] {city_label(city_id)} : règle des doublons en échec, à relancer à la main ({error})")


def cities_of(cursor, poi_ids: list) -> list:
    """Les numéros des villes (cities.id) d'où un passage a créé ces services (histo_poi), sans doublon et dans l'ordre."""
    if not poi_ids:
        return []
    marks = ", ".join(["%s"] * len(poi_ids))
    cursor.execute(f"SELECT DISTINCT city_id FROM histo_poi WHERE poi_id IN ({marks}) ORDER BY city_id", tuple(poi_ids))
    return [row["city_id"] for row in cursor.fetchall()]


def after_shown(poi_ids: list) -> None:
    """
    Des services masqués viennent d'être affichés (confirmés par la règle de la position lue sur la page, ou dans la
    supervision) : la règle des doublons repasse sur leurs villes. Sans elle, un service d'agent affiché après coup
    restait à côté de son jumeau d'OSM (issue #508 : 22 doublons, Le Coq Noir, Carrefour Market...).
    À appeler après l'enregistrement de l'affichage : la règle ouvre sa propre transaction, sous le verrou commun.
    Une erreur ne défait pas l'affichage, déjà enregistré ; elle est notée dans le journal (after_load).
    """
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        city_ids = cities_of(cursor, poi_ids)
        cursor.close()
    except Exception as error:
        logger.error(f"[doublons] services {poi_ids} : villes illisibles, règle des doublons à relancer à la main ({error})")
        return
    finally:
        MySQLUtils.disconnect(connection)
    for city_id in city_ids:
        after_load(city_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--essai", action="store_true", help="Compte et liste, n'écrit rien en base")
    parser.add_argument("--ville", type=int, help="Seulement les paires dont un lieu est rattaché à cette ville (son numéro)")
    parser.add_argument("--limite", type=int, help="Nombre de lieux traités au plus (pilote)")
    args = parser.parse_args()
    print(run(args.essai, args.ville, args.limite))


if __name__ == "__main__":
    main()
