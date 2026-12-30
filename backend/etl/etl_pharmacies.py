"""
Les pharmacies, depuis le registre FINESS de l'État : extraction, transformation, chargement (carte #194).
Gratuit : aucun agent, aucune recherche web. Un fichier pour toute la France, téléchargé au plus une fois par jour
(api_finess.daily_pharmacies) : les passages suivants de la journée relisent les pharmacies déjà lues.

Même chemin que les carburants (etl_carburants.py) : l'État prouve que la pharmacie existe. Ici, il donne aussi
le nom, l'adresse et la position ; OSM ne sert qu'à remplacer un nom juridique (transform_pharmacies.py).

La règle de transition est à l'étape 4 (step4.keep_state_pharmacies) : les pharmacies d'OSM d'une commune ne sont
cachées qu'une fois ce passage fait sur elle. Avant, elles restent : une pharmacie, c'est l'urgence du voyageur.

À chaque passage, les pharmacies déjà en base qui ont fermé (ou sont sorties du fichier) sont masquées, dans toute
la France : le fichier est national. Puis la règle des doublons passe, comme après OSM (run_duplicates).

DEUX DÉCLENCHEURS AUTOMATIQUES, COMME LES CARBURANTS (carte #241)
    une ville ajoutée   : la chaîne « finess » lance run_new_city_etl, après OSM dans la file des passages ;
    chaque jour         : api/routers/step1.py lance refresh_pharmacies au début d'un voyage, si FINESS n'a pas encore
                          été relu aujourd'hui. Toutes les villes sont repassées : une pharmacie qui ouvre est ajoutée,
                          une pharmacie qui ferme est masquée, au plus tard un jour après (FINESS est refait chaque nuit).

UTILISATION (depuis backend/) :
    python -m etl.etl_pharmacies --ville Plougonvelin --essai     # n'écrit rien : affiche ce qui serait chargé
    python -m etl.etl_pharmacies --ville Plougonvelin --ville Brest
                                   # un nom porté par deux communes (Beaumont) fait passer les deux villes
    python -m etl.etl_pharmacies --toutes                          # toutes les villes de la table cities
"""
import argparse
import threading
from datetime import date, datetime

from etl.extract.api_finess import daily_pharmacies
from etl.load.load_pharmacies import (hide_closed, known_pharmacies, load_pharmacy_rows, mark_pharmacies_read,
                                      osm_pharmacies_near)
from etl.transform.transform_carburants import keep_near
from etl.transform.transform_pharmacies import closures, is_open, pharmacy_row, to_pharmacy
from utils.geo_utils import address_town, cities_named, get_all_cities, load_communes, spelling_key
from utils.logger_util import LoggerUtil
from utils.paris_time import paris_today

logger = LoggerUtil.get_logger("etl_pharmacies")

DISTANCE_KM = 5     # le carré de l'ETL OSM (api_osm.extract_osm) et de l'étape 4 (step4_services.js)

# Une ville ajoutée et la relecture du jour peuvent tourner en même temps, chacune dans son fil. Sans ce verrou, les deux
# pourraient créer la même pharmacie deux fois : rien n'empêche deux poi au même numéro FINESS dans la table.
write_lock = threading.Lock()


def read_pharmacies() -> list | None:
    """Toutes les pharmacies de FINESS du jour, ouvertes ou fermées. None si le fichier manque."""
    eges = daily_pharmacies()
    return [to_pharmacy(ege) for ege in eges] if eges is not None else None


def same_postcodes(nearby: list, located: list) -> list:
    """
    Toutes les pharmacies des codes postaux présents dans la zone, même hors de la zone. L'étape 4 cache les
    pharmacies d'OSM par code postal (step4.keep_state_pharmacies) : un code postal touché doit donc être chargé en
    entier. Essai du 14 novembre 2026 : 20 des 33 pharmacies de Brest seulement dans la zone de 5 km, et 29280 partagé
    entre Plouzané et Locmaria-Plouzané.
    """
    postcodes = {pharmacy["code_postal"] for pharmacy in nearby} - {None}
    return [pharmacy for pharmacy in located if pharmacy["code_postal"] in postcodes]


def city_rows(city: dict, pharmacies: list, today: date) -> list:
    """
    Les lignes à charger pour une ville : les pharmacies ouvertes des codes postaux de sa zone de DISTANCE_KM.
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}) : la zone est centrée sur sa
    position, jamais cherchée par son nom (deux communes peuvent le porter, issue #443).
    """
    latitude, longitude = city["latitude"], city["longitude"]
    located = [p for p in pharmacies if is_open(p, today) and p["latitude"] is not None]
    chosen = same_postcodes(keep_near(located, latitude, longitude, DISTANCE_KM), located)
    # Les pharmacies OSM d'un carré un peu plus grand : une pharmacie d'un code postal touché peut être hors de la zone.
    osm_pharmacies = osm_pharmacies_near(latitude, longitude, 2 * DISTANCE_KM)
    rows = [pharmacy_row(pharmacy, osm_pharmacies) for pharmacy in chosen]
    logger.info(f"[ETL] : {towns_summary(city['name'], rows)}")
    return rows


def run_city_etl(city: dict, pharmacies: list, communes_known: bool, dry_run: bool = False) -> int:
    """
    Renvoie le nombre de pharmacies chargées (ou qui le seraient).
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}).
    `communes_known` : la liste des communes de France a-t-elle pu être lue (geo_utils.load_communes) ?
    """
    rows = city_rows(city, pharmacies, paris_today())
    if dry_run:
        _print_report(city["name"], rows)
        return len(rows)
    return load_pharmacy_rows(rows, city, communes_known)


def run_new_city_etl(city: dict) -> int | None:
    """
    Les pharmacies d'une ville qui vient d'entrer dans l'application (carte #241), lancé par la chaîne « finess »,
    après OSM dans la file des passages, sans geste de l'administratrice. Le fichier du jour n'est téléchargé que s'il
    n'a pas encore été lu aujourd'hui ; sinon, les pharmacies déjà lues servent. None si le fichier ou la ville manquent.
    après OSM dans la file des passages, sans geste de l'administratrice. FINESS est téléchargé pour elle seule :
    une ville ajoutée est rare, et le fichier ne prend que quelques secondes. None si le fichier manque.
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}).
    """
    pharmacies = read_pharmacies()
    if pharmacies is None:
        return None
    with write_lock:
        loaded = run_city_etl(city, pharmacies, load_communes())
    # Hors du verrou des pharmacies : la règle a son propre verrou, commun à toutes les écritures de la file.
    run_duplicates([city])
    return loaded


def run_cities(cities: list, pharmacies: list, dry_run: bool = False) -> int:
    """
    Le passage sur plusieurs villes (des lignes de cities) : leurs pharmacies ouvertes chargées, puis les fermées masquées
    partout, puis la règle des doublons (sauf en essai).
    Renvoie le nombre de pharmacies chargées (une pharmacie de deux villes voisines compte deux fois).
    """
    # Une seule demande pour tout le passage : site muet, une demande par ville ferait attendre 10 secondes chacune.
    communes_known = load_communes()
    loaded = 0
    for city in cities:
        loaded += run_city_etl(city, pharmacies, communes_known, dry_run=dry_run) or 0
    hide_closed_pharmacies(pharmacies, dry_run=dry_run)
    if not dry_run:
        run_duplicates(cities)
    return loaded


def run_duplicates(cities: list) -> None:
    """
    La règle des doublons après le chargement des pharmacies (issue #464), comme après OSM (etl_osm.py) : sans elle, la
    pharmacie du registre restait à côté de sa jumelle d'OSM (353 paires de même nom à moins de 25 m le 6 décembre 2026).
    Une ville seule (une ville ajoutée, --ville) : la règle passe sur elle. Plusieurs villes (la relecture du jour,
    --toutes) : un seul passage sur toute la base. La règle lit de toute façon tous les lieux pour trouver les paires :
    la lancer ville par ville referait ce travail autant de fois qu'il y a de villes.
    """
    # Import ici, comme dans etl_osm.py : la règle charge les services de la supervision, inutiles pour lire ce module.
    from services import poi_duplicates_service
    if len(cities) == 1:
        poi_duplicates_service.after_load(cities[0]["id"])
    elif cities:
        poi_duplicates_service.after_load(None)


def refresh_pharmacies() -> int | None:
    """
    La relecture du jour (carte #241) : FINESS est relu, toutes les villes de la table cities sont repassées, les
    pharmacies fermées masquées. Lancée au début d'un voyage (api/routers/step1.py) ; la date du passage réussi est
    notée dans sources.lu_le, pour ne relire qu'une fois par jour. None si le fichier manque : rien n'est écrit.
    """
    pharmacies = read_pharmacies()
    if pharmacies is None:
        return None
    read_at = datetime.now().replace(microsecond=0)
    with write_lock:
        loaded = run_cities(get_all_cities(), pharmacies)
        mark_pharmacies_read(read_at)
    return loaded


def hide_closed_pharmacies(pharmacies: list, dry_run: bool = False) -> int:
    """Les pharmacies déjà en base qui ne sont plus ouvertes dans FINESS : masquées (ou seulement listées en essai)."""
    known = known_pharmacies()
    closed = closures(known, pharmacies, paris_today())
    if dry_run:
        for finess, closed_on in closed.items():
            print(f"  serait masquée : pharmacie {finess}, fermée le {closed_on or '? (sortie du fichier)'}")
        return len(closed)
    return hide_closed(closed, known)


def towns_summary(city: str, rows: list) -> str:
    """
    Le compte des pharmacies d'un passage, par commune : « Plougonvelin : 1 pharmacie dans la commune, 6 autour
    (Le Conquet 1, Locmaria-Plouzané 1, Plouzané 4) ». Un passage charge toute la zone de 5 km et ses codes postaux :
    le total seul laissait croire à 7 pharmacies à Plougonvelin, qui n'en a qu'une (essai du 14 novembre 2026).
    Les noms se comparent sans apostrophe : FINESS écrit « Penmarch », la ville s'écrivait « Penmarc'h », et le compte
    disait « 0 pharmacie dans la commune » (compte rendu de #194, 14 novembre 2026).
    """
    names, counts = {}, {}
    for row in rows:
        town = address_town(row["poi"]["address"]) or "commune inconnue"
        key = spelling_key(town)
        names.setdefault(key, town)
        counts[key] = counts.get(key, 0) + 1
    inside = counts.pop(spelling_key(city), 0)
    around = ", ".join(f"{names[key]} {count}" for key, count in sorted(counts.items()))
    summary = f"{city} : {inside} pharmacie{'s' if inside > 1 else ''} dans la commune"
    return summary + (f", {sum(counts.values())} autour ({around})" if counts else "")


def _print_report(city: str, rows: list) -> None:
    print(f"\n=== {towns_summary(city, rows)} ===")
    for row in rows:
        poi = row["poi"]
        origin = f" (nom pris à la pharmacie OSM {row['osm_poi_id']})" if row["osm_poi_id"] else ""
        print(f"- {poi['name']}{origin} | FINESS {row['finess']} « {row['nom_finess']} » | {poi['address']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Pharmacies du registre FINESS")
    parser.add_argument("--ville", action="append", help="une ville de la table cities (option répétable)")
    parser.add_argument("--toutes", action="store_true", help="toutes les villes de la table cities")
    parser.add_argument("--essai", action="store_true", help="n'écrit rien en base, affiche le résultat")
    args = parser.parse_args()
    cities = get_all_cities() if args.toutes else cities_named(args.ville or [])
    if not cities:
        parser.error("--ville ou --toutes")
    pharmacies = read_pharmacies()
    if pharmacies is None:
        return
    run_cities(cities, pharmacies, dry_run=args.essai)


if __name__ == "__main__":
    main()
