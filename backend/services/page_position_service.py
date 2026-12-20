"""
La règle de la position lue sur la page : un service qui n'attend une relecture que pour sa « position introuvable »
est placé par la position que donne la page acceptée par l'agent, sans action humaine.

POURQUOI (6 décembre 2026)
1 377 services attendaient dans « À confirmer » pour cette seule raison. La Base Adresse ne les place pas (marchés,
chalets, plages, lieux sans adresse), mais la page de l'office de tourisme ou du guide que l'agent a acceptée porte
souvent la position GPS du lieu (17 pages sur 25). La lire ne coûte aucun appel payant (utils/page_position.py).

LA PAGE LUE : le lien du service (poi.url). Quand un agent crée un service « position introuvable », il y écrit sa
meilleure page acceptée (service_store.flag, best_link).

CE QUE FAIT LA RÈGLE, SERVICE PAR SERVICE
    placé        : la page donne une seule position pour son lieu principal (les lieux voisins « à proximité » et le
                   site lui-même ne comptent pas : utils/page_position.main_positions), et elle tombe dans la commune
                   du service. Le service est confirmé comme le ferait le bouton « Confirmer et afficher le lieu »
                   (décision valider_pepite), sous le nom RULE_AUTHOR et avec la position de la page : sa fiche est
                   écrite et il s'affiche, SANS le badge « Vérifié » (ce n'est pas un humain qui l'a vu). La décision s'annule dans la supervision : le service
                   redevient masqué, sans position, et revient dans « À confirmer » ;
    laissé       : la page ne donne aucune position, en donne plusieurs (une page de liste : on ne sait pas laquelle est
                   la sienne), une position hors de sa commune, ou ne répond pas. Rien n'est écrit : il reste à confirmer.

LA COMMUNE DU SERVICE : celle de la ville d'où un passage l'a créé (histo_poi, par son code INSEE), ou celle que nomme
son adresse après le code postal. La commune de la position vient du découpage de l'État (geo.api.gouv.fr, gratuit).

UNE DÉCISION HUMAINE PRIME : un service dont une confirmation a été annulée (un humain l'a remis en attente) n'est
plus repris par la règle.

PUIS LA RÈGLE DES DOUBLONS : les services placés étaient masqués quand la règle des doublons est passée sur leur
commune. Elle repasse sur leurs villes à la fin (poi_duplicates_service.after_shown) : un service d'agent ne reste pas
affiché à côté de son jumeau d'OSM (issue #508, 22 doublons fusionnés le 8 décembre 2026).

QUAND ELLE PASSE : après l'enregistrement de chaque catégorie d'un passage (agents/find_services.search_and_save), pour
les services de la commune ; et à la main pour ceux qui attendaient déjà.

UTILISATION (dans le conteneur backend, depuis /usr/src/app) :
    python -m services.page_position_service --essai --limite 30    # pilote : lit 30 pages, n'écrit rien
    python -m services.page_position_service --limite 100           # 100 services au plus
    python -m services.page_position_service --lieu 65306           # un service (poi.id), répétable
    python -m services.page_position_service
"""
import argparse
import json

import mysql.connector
import requests

from agents.pepite_common import BROWSER_HEADERS, is_excluded_site
from services import poi_duplicates_service, service_store
from services.supervision import services_review as review
from utils.db_utils import DeadlockRetriesExhausted, MySQLUtils, WriteLockTimeout
from utils.geo_utils import address_town, get_commune_at, same_spelling
from utils.logger_util import LoggerUtil
from utils.page_position import main_positions, single_position

logger = LoggerUtil.get_logger("page_position")

RULE_AUTHOR = review.RULE_AUTHOR
NOTE = "position lue sur la page acceptée par l'agent"
FETCH_TIMEOUT_SECONDS = 20
# Ce que la règle a fait de chaque service, pour le bilan.
PLACED, NO_PAGE, NO_POSITION, SEVERAL, OUT_OF_COMMUNE = ("place", "page_illisible", "aucune_position",
                                                         "plusieurs_positions", "hors_commune")
NOT_WRITTEN = "non_ecrit"   # placé par la règle, mais l'écriture n'a pas pu se faire (place_alone) : repris plus tard


def waiting_services(cursor, city: dict | None = None, poi_ids: list | None = None, limit: int | None = None) -> list:
    """
    Les services que la règle peut placer : masqués et sans position, avec un lien, qui n'attendent une relecture que
    pour leur « position introuvable » avec la fiche préparée par l'agent (sans elle, confirmer est impossible), et
    dont aucune confirmation n'a été annulée. Ceux de la commune de `city` seulement, ou ces poi_ids, si on les donne.
    """
    filters, params = [], []
    if city:
        # La commune entière : un service créé depuis Morgat se reprend depuis Crozon (même code INSEE).
        filters.append("EXISTS (SELECT 1 FROM histo_poi h JOIN cities c ON c.id = h.city_id"
                       " WHERE h.poi_id = p.id AND (c.id = %s OR c.insee = %s))")
        params += [city["id"], city.get("insee")]
    if poi_ids:
        filters.append(f"p.id IN ({', '.join(['%s'] * len(poi_ids))})")
        params += list(poi_ids)
    cursor.execute(f"""
        SELECT p.id, p.name, p.address, p.url FROM poi p
        WHERE p.masque = 1 AND p.latitude IS NULL AND p.url IS NOT NULL
          AND EXISTS (SELECT 1 FROM poi_signals sg WHERE sg.poi_id = p.id AND sg.signal_type = 'a_confirmer'
                      AND sg.statut = 'a_relire')
          AND NOT EXISTS (SELECT 1 FROM decisions d WHERE d.objet_type = 'poi' AND d.objet_id = p.id
                          AND d.decision = 'valider_pepite' AND d.annulee_at IS NOT NULL)
          {''.join(f' AND {condition}' for condition in filters)}
        ORDER BY p.id {'LIMIT %s' if limit else ''}
    """, (*params, *([limit] if limit else [])))
    return [poi for poi in cursor.fetchall() if only_position_missing(cursor, poi["id"])]


def only_position_missing(cursor, poi_id: int) -> bool:
    """
    Le service n'attend une relecture que pour sa position : tous ses signaux « à confirmer » disent « position
    introuvable » et portent la fiche préparée par l'agent. La même condition que pour un lien Google Maps saisi par
    un humain (services_review.confirm_located) : une alerte du registre, elle, reste à l'humain.
    """
    cursor.execute("""SELECT detail FROM poi_signals WHERE poi_id = %s AND signal_type = 'a_confirmer'
                      AND statut = 'a_relire'""", (poi_id,))
    details = [review.signal_detail(signal) for signal in cursor.fetchall()]
    return bool(details) and all(detail.get("raison") == service_store.NO_POSITION
                                 and (detail.get("fiche") or {}).get("genre") for detail in details)


def read_page(url: str) -> str | None:
    """
    Le code de la page, tel que le serveur l'envoie. None si elle ne répond pas, si c'est un PDF (il ne porte pas de
    position lisible) ou si c'est un site exclu (Google, Tripadvisor... : on n'en reprend rien).
    """
    if is_excluded_site(url):
        return None
    try:
        response = requests.get(url, headers=BROWSER_HEADERS, timeout=FETCH_TIMEOUT_SECONDS, allow_redirects=True)
    except requests.RequestException as error:
        logger.info(f"[position] {url} : pas de réponse ({type(error).__name__})")
        return None
    if response.status_code >= 400 or "html" not in response.headers.get("Content-Type", "html").lower():
        return None
    return response.text


def page_position(page: str) -> tuple:
    """
    (ce que dit la page, sa position) : la position seulement si la page n'en donne qu'une pour son lieu principal
    (issue #509 : les lieux voisins « à proximité » et le site lui-même ne comptent pas).
    """
    positions = main_positions(page)
    if not positions:
        return NO_POSITION, None
    position = single_position(positions)
    return (PLACED, position) if position else (SEVERAL, None)


def service_communes(cursor, poi: dict) -> tuple:
    """
    (codes INSEE, nom de commune de l'adresse) du service : les communes des villes d'où un passage l'a créé
    (histo_poi), et la commune que nomme son adresse (« ..., 13600 La Ciotat »), s'il y en a une.
    """
    cursor.execute("""SELECT DISTINCT c.insee FROM histo_poi h JOIN cities c ON c.id = h.city_id
                      WHERE h.poi_id = %s AND c.insee IS NOT NULL""", (poi["id"],))
    return {row["insee"] for row in cursor.fetchall()}, address_town(poi.get("address"))


def in_its_commune(insees: set, town: str | None, position: tuple) -> bool:
    """
    La position tombe-t-elle dans la commune du service ? Par le code INSEE de la commune qui contient le point, sinon
    par son nom comparé à celui de l'adresse. Si l'État ne répond pas, non : le service attendra le passage suivant.
    """
    commune = get_commune_at(*position)
    if not commune:
        return False
    return commune["insee"] in insees or bool(town and same_spelling(town, commune["name"]))


def place(cursor, poi_id: int, position: tuple) -> None:
    """
    Confirme le service avec la position de sa page, comme le bouton « Confirmer et afficher le lieu », sous le nom de
    la règle : sa fiche est écrite, il est affiché, et la décision garde sa position d'avant (aucune) pour l'annulation.
    Le badge « Vérifié » reste éteint : c'est le code qui l'a placé, pas un humain qui l'a vu.
    """
    review.decide_one(cursor, "confirmer", poi_id, "valider_pepite", NOTE, RULE_AUTHOR, None, position=position)
    service_store.set_verified(cursor, poi_id, False)


def place_alone(connection, cursor, poi: dict, position: tuple) -> bool:
    """
    Place le service sous le verrou commun des écritures (MySQLUtils.exclusive_commit), comme les passages : un
    passage qui enregistre une commune garde des lignes de poi le temps de sa transaction, et la règle, qui écrivait
    sans ce verrou, s'est arrêtée sur « Lock wait timeout » au premier passage complet (6 décembre 2026, Ferme Soubille).
    Rend False sans rien écrire si l'écriture échoue (la base reste occupée, ou un passage vient de trancher le service
    entre-temps : decide_one ne trouve plus rien à relire) ; le service sera repris plus tard.
    """
    try:
        MySQLUtils.exclusive_commit(cursor, lambda: place(cursor, poi["id"], position), f"la position de {poi['name']}")
        return True
    except (ValueError, mysql.connector.Error, WriteLockTimeout, DeadlockRetriesExhausted) as error:
        connection.rollback()
        logger.warning(f"[position] {poi['id']} {poi['name']} : non placé ({type(error).__name__} : {error})")
        return False


def judge(cursor, poi: dict) -> tuple:
    """(ce que la règle fait du service, la position lue) : lit la page, puis vérifie la commune. N'écrit rien."""
    page = read_page(poi["url"])
    if page is None:
        return NO_PAGE, None
    outcome, position = page_position(page)
    if outcome != PLACED:
        return outcome, None
    if not in_its_commune(*service_communes(cursor, poi), position):
        return OUT_OF_COMMUNE, position
    return PLACED, position


def place_waiting(city: dict | None = None, poi_ids: list | None = None, limit: int | None = None,
                  trial: bool = False) -> dict:
    """
    Passe la règle sur les services en attente (waiting_services) et rend le bilan : combien de chaque issue.
    Chaque service placé l'est dans sa propre transaction : une page lente ne garde pas la base occupée. À l'essai
    (trial), les pages sont lues et jugées, rien n'est écrit.
    """
    summary = {outcome: 0 for outcome in (PLACED, NO_PAGE, NO_POSITION, SEVERAL, OUT_OF_COMMUNE, NOT_WRITTEN)}
    placed_ids = []
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        services = waiting_services(cursor, city, poi_ids, limit)
        # La liste est lue : la transaction de lecture se termine, pour ne rien garder ouvert pendant la lecture des pages.
        connection.commit()
        for poi in services:
            outcome, position = judge(cursor, poi)
            connection.commit()
            if outcome == PLACED and not trial:
                if place_alone(connection, cursor, poi, position):
                    placed_ids.append(poi["id"])
                else:
                    outcome = NOT_WRITTEN
            summary[outcome] += 1
            logger.info(f"[position] {poi['id']} {poi['name']} : {outcome} {position or ''} ({poi['url']})")
        cursor.close()
    except Exception:
        connection.rollback()
        raise
    finally:
        MySQLUtils.disconnect(connection)
    # Un service affiché passe par la règle des doublons de sa commune (issue #508), une fois par ville, après coup.
    if placed_ids:
        poi_duplicates_service.after_shown(placed_ids)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--essai", action="store_true", help="Lit et juge les pages, n'écrit rien")
    parser.add_argument("--limite", type=int, help="Nombre de services au plus")
    parser.add_argument("--lieu", type=int, action="append", help="Un service (poi.id), répétable")
    args = parser.parse_args()
    print(json.dumps(place_waiting(poi_ids=args.lieu, limit=args.limite, trial=args.essai), ensure_ascii=False))


if __name__ == "__main__":
    main()
