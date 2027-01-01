"""
Les stations-service et leurs prix, depuis prix-carburants.gouv.fr : extraction, transformation, chargement.
Gratuit : aucun agent, aucune recherche web, aucun appel à Overpass. Un fichier d'environ 1 Mo pour toute la France,
et les stations OSM que l'étape OSM a rangées (table osm_fuel_stations) : Overpass n'est interrogé qu'une fois par
ville, par l'étape OSM. Celle-ci doit donc être passée avant.

Deux façons de passer :
    par ville  : les stations à moins de DISTANCE_KM du centre, reliées aux stations OSM pour avoir leur marque ;
    prix       : les prix des stations déjà en base. Le lien avec OSM déjà fait est gardé. Les stations apparues dans le
                 fichier de l'État près d'une ville de l'application sont ajoutées avant (add_new_stations).

UTILISATION (depuis backend/) :
    python -m etl.etl_carburants --ville Plougonvelin --essai      # n'écrit rien : affiche ce qui serait chargé
    python -m etl.etl_carburants --ville Plougonvelin --ville Saint-Renan
                                   # un nom porté par deux communes (Beaumont) fait passer les deux villes
    python -m etl.etl_carburants --toutes                           # toutes les villes de la table cities
    python -m etl.etl_carburants --prix                             # le rafraîchissement quotidien des prix
"""
import argparse
from datetime import datetime

from etl.extract.api_carburants import download_state_file
from etl.extract.api_osm import FUEL_DISTANCE_KM, OSM_FUEL_DISTANCE_KM
from etl.load.load_carburants import (known_stations, load_missing_signals, load_stations, mark_prices_read,
                                      osm_fuel_stations_near, osm_step_done)
from etl.transform.transform_carburants import (file_signals, keep_near, last_news, link_signals, link_to_osm,
                                                parse_state_file, station_rows)
from services import poi_triage_service
from utils.geo_utils import cities_named, get_all_cities, haversine_distance_km
from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("etl_carburants")

DISTANCE_KM = FUEL_DISTANCE_KM     # le carré des stations proposées pour une ville, celui de l'étape 4 (step4_services.js)


class FuelStationsNotStored(RuntimeError):
    """
    L'étape OSM n'a pas encore rangé les stations de la ville : c'est elle qu'il faut relancer, pas les carburants.
    Une erreur à part, pour ne pas la confondre avec le fichier de l'État illisible, qui revient tout seul (Ars-en-Ré,
    30 décembre 2026 : le message conseillait de relancer plus tard, et l'échec serait revenu à chaque fois).
    """


def _read_state_file() -> list | None:
    xml = download_state_file()
    return parse_state_file(xml) if xml else None


def city_rows(city: dict, stations: list) -> tuple:
    """
    (lignes à charger, stations OSM seules) pour une ville. Lève FuelStationsNotStored si l'étape OSM n'y a pas encore
    rangé les stations-service.
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}) : les stations sont prises autour de
    sa position.
    """
    # Sans les stations OSM, chaque station de l'État serait chargée sous « Station-service », sans marque : on attend.
    if not osm_step_done(city["id"]):
        raise FuelStationsNotStored(f"stations-service pas encore rangées pour {city['name']} ({city['id']}) : "
                                    "relancer d'abord OpenStreetMap")
    nearby = keep_near(stations, city["latitude"], city["longitude"], DISTANCE_KM)
    # Le nom est cherché un peu plus loin que la ville, et dans ce que les villes voisines ont rangé : le E. Leclerc de
    # Rochefort, juste hors du carré de Vergeroux, perdait son nom quand on relançait Vergeroux (issue #669).
    osm_stations = osm_fuel_stations_near(city["latitude"], city["longitude"], OSM_FUEL_DISTANCE_KM)
    # Les stations douteuses et les stations OSM seules restent celles du carré de la ville.
    osm_of_city = keep_near(osm_stations, city["latitude"], city["longitude"], DISTANCE_KM)
    read_at = datetime.now().replace(microsecond=0)
    rows, linked = [], set()
    for station in nearby:
        osm, link = link_to_osm(station, osm_stations)
        if osm:
            linked.add(osm["osm_element"])
        row = station_rows(station, osm, link, read_at)
        row["signaux"] = [] if osm else link_signals(station, osm_of_city)
        rows.append(row)
    osm_only = [osm for osm in osm_of_city if osm["osm_element"] not in linked]
    logger.info(f"[ETL] : {city['name']} : {len(rows)} stations de l'État, {len(osm_only)} stations OSM seules (masquées)")
    return rows, osm_only


def run_city_etl(city: dict, dry_run: bool = False, stations: list | None = None) -> int | None:
    """
    Renvoie le nombre de stations chargées (ou qui le seraient), None si le fichier de l'État est illisible.
    Lève FuelStationsNotStored si les stations OSM de la ville ne sont pas encore rangées (city_rows).
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}).
    """
    stations = stations if stations is not None else _read_state_file()
    if stations is None:
        return None
    rows, osm_only = city_rows(city, stations)
    if dry_run:
        _print_report(city["name"], rows, osm_only)
        return len(rows)
    loaded = load_stations(rows, city)
    poi_triage_service.hide_doubtful_stations()
    return loaded


def add_new_stations(stations: list, dry_run: bool = False) -> None:
    """
    Ajoute les stations du fichier de l'État encore absentes de la base, autour de chaque ville de l'application. Avant,
    une station apparue après le passage d'une ville n'y entrait que si on relançait ses carburants à la main (4 stations
    manquaient autour de 10 villes le 1er janvier 2027, dont le Total Access de Gattières, près de Nice).
    Une station retirée ou fusionnée à la main ne revient pas : elle reste en base, masquée, donc son numéro est connu.
    Une station proche de plusieurs villes est chargée pour chacune, comme au passage par ville : elle leur est rattachée.
    """
    known = known_stations()
    new_stations = [station for station in stations if station["pdv_id"] not in known]
    for city in get_all_cities():
        nearby = keep_near(new_stations, city["latitude"], city["longitude"], DISTANCE_KM)
        if not nearby:
            continue
        logger.info(f"[ETL] : {city['name']} : stations nouvelles {', '.join(station['pdv_id'] for station in nearby)}")
        try:
            run_city_etl(city, dry_run=dry_run, stations=nearby)
        except FuelStationsNotStored as error:   # ville tout juste ajoutée : son propre passage chargera ses stations
            logger.warning(f"[ETL] : {error}")


def refresh_prices(dry_run: bool = False) -> int | None:
    """
    L'ajout des stations nouvelles, puis les prix et l'état des stations déjà en base, sans redemander OSM. Lancé une
    fois par jour au début d'un voyage (api/routers/step1.py) ; la date du passage réussi est notée dans sources.lu_le.
    None si le fichier manque.
    """
    stations = _read_state_file()
    if stations is None:
        return None
    # D'abord les stations nouvelles : elles sont ensuite relues avec les autres, et signalées si elles sont muettes.
    add_new_stations(stations, dry_run)
    known = known_stations()
    read_at = datetime.now().replace(microsecond=0)
    rows, news = [], []
    for station in stations:
        stored = known.get(station["pdv_id"])
        if not stored:
            continue
        osm = None
        if stored["osm_element"]:
            osm = {"osm_element": stored["osm_element"], "name": stored["name"], "brand": stored["marque"],
                   "latitude": stored["latitude"], "longitude": stored["longitude"]}
        row = station_rows(station, osm, stored["lien_osm"], read_at)
        rows.append(row)
        news.append({"pdv_id": station["pdv_id"], "poi_id": stored["poi_id"], "name": stored["name"],
                     "address": row["poi"]["address"], "latitude": station["latitude"], "longitude": station["longitude"],
                     "last_news": last_news(row["prix"])})
    in_file = {row["station"]["pdv_id"] for row in rows}
    missing = [{"pdv_id": pdv_id} for pdv_id in known if pdv_id not in in_file]
    if missing:
        logger.warning(f"[ETL] : {len(missing)} stations en base absentes du fichier : envoyées en supervision")
    signals = file_signals(news, missing, read_at)
    for row in rows:
        row["signaux"] = signals[row["station"]["pdv_id"]]
    if dry_run:
        print(f"{len(rows)} stations seraient mises à jour, {len(missing)} absentes du fichier")
        for pdv_id, station_signals in sorted(signals.items()):
            for signal, detail in station_signals:
                print(f"  {signal:16} {pdv_id} {known[pdv_id]['name']} : {detail['raison']}")
        return len(rows)
    loaded = load_stations(rows, None)
    load_missing_signals({station["pdv_id"]: signals[station["pdv_id"]] for station in missing}, known)
    poi_triage_service.hide_doubtful_stations()
    mark_prices_read(read_at)
    return loaded


def _print_report(city: str, rows: list, osm_only: list) -> None:
    print(f"\n=== {city} : {len(rows)} stations de l'État ===")
    for row in rows:
        station, poi = row["station"], row["poi"]
        gap = haversine_distance_km(station["latitude_etat"], station["longitude_etat"], poi["latitude"],
                                    poi["longitude"]) * 1000
        print(f"- {poi['name']} [{station['lien_osm']}, {gap:.0f} m de la position de l'État] "
              f"{poi['address'] or '(adresse inutilisable : ' + str(station['adresse_etat']) + ')'}")
        if station["fermeture_type"]:
            print(f"    fermeture {station['fermeture_type']} depuis {station['fermeture_debut']}")
        for signal, detail in row.get("signaux", []):
            print(f"    {signal}, irait en supervision : {detail['raison']}")
        for price in row["prix"]:
            if price["prix"] is not None:
                print(f"    {price['carburant']:7} {price['prix']:.3f} €  relevé le {price['releve_le']}"
                      + (f"  (rupture {price['rupture_type']})" if price["rupture_type"] else ""))
            elif price["rupture_type"] == "temporaire":
                print(f"    {price['carburant']:7} rupture temporaire depuis {price['rupture_debut']}")
    for osm in osm_only:
        print(f"  OSM seule, masquée : {osm['name'] or osm['brand'] or '?'} ({osm['osm_element']})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Stations-service et prix des carburants (prix-carburants.gouv.fr)")
    parser.add_argument("--ville", action="append", help="une ville de la table cities (option répétable)")
    parser.add_argument("--toutes", action="store_true", help="toutes les villes de la table cities")
    parser.add_argument("--prix", action="store_true", help="ajouter les stations nouvelles et rafraîchir les prix")
    parser.add_argument("--essai", action="store_true", help="n'écrit rien en base, affiche le résultat")
    args = parser.parse_args()
    if args.prix:
        refresh_prices(dry_run=args.essai)
        return
    cities = get_all_cities() if args.toutes else cities_named(args.ville or [])
    if not cities:
        parser.error("--ville (une ville de la table cities), --toutes ou --prix")
    stations = _read_state_file()
    if stations is None:
        return
    for city in cities:
        try:
            run_city_etl(city, dry_run=args.essai, stations=stations)
        except FuelStationsNotStored as error:   # cette ville attend son OSM : les autres continuent
            logger.error(f"[ETL] : {error}")


if __name__ == "__main__":
    main()
