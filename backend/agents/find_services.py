"""
Le lancement de la chaîne des services (service_chain.py) : un passage par commune, pour toutes ses catégories.

UN PASSAGE, UN IDENTIFIANT
Toutes les catégories d'une commune (restaurants, commerces, supermarchés, laveries) passent l'une après l'autre sous le même identifiant, porté
par chaque appel d'agent jusque dans llm_calls et par chaque fichier JSON. On relit ainsi tout ce que la commune a coûté
et l'enchaînement de ses agents (services/llm_calls_service.passage_calls).
Les catégories passent dans l'ordre de CATEGORIES : la suivante trouve en base ce que la précédente vient d'enregistrer.

UN SEUL PASSAGE À LA FOIS
Avant de créer un service, l'enregistrement cherche s'il existe déjà (service_store.find_known). Deux lancements en même
temps sur deux communes voisines liraient chacun la base avant que l'autre ait écrit, et créeraient le même service deux
fois. Un verrou tenu par MySQL (single_passage) l'empêche : le second lancement s'arrête tout de suite, avec un message.

UTILISATION (dans le conteneur backend, depuis /usr/src/app) :
    python -m agents.find_services --ville Plougonvelin
    python -m agents.find_services --ville Plougonvelin --categorie restaurants
    python -m agents.find_services --ville Plougonvelin --essai      # rien en base, les fichiers seuls

REPRENDRE UN PASSAGE ARRÊTÉ EN ROUTE
Une grande ville est cherchée zone par zone, pendant des heures. Si le passage s'arrête (quota, coupure), --reprendre
repart du fichier qu'il a laissé : son registre et ses zones finies sont repris, seules les zones restantes sont payées.
Une catégorie qui n'a rien d'arrêté n'est pas cherchée de nouveau.
    python -m agents.find_services --ville Marseille --categorie restaurants --essai
    python -m agents.find_services --ville Marseille --categorie restaurants --essai --reprendre

REJOUER LES RÈGLES, SANS AUCUN APPEL PAYANT
Après une règle corrigée, --rejouer reprend le dernier fichier de chaque passage et l'enregistre avec les règles
d'aujourd'hui (service_chain.replay_rules). Avec --essai, rien n'est écrit : le bilan dit ce qui changerait.
    python -m agents.find_services --rejouer --essai                 # tous les passages déjà payés
    python -m agents.find_services --rejouer --ville Plougonvelin    # le nom que porte le fichier du passage
Un fichier écrit avec d'anciennes consignes n'est rejoué qu'à l'essai : sa fiche porte l'ancienne grille de catégories,
la réécrire déferait un reclassement.
"""
import argparse
import json
import threading
from contextlib import contextmanager

from agents import service_chain
from agents.find_commerces import COMMERCES
from agents.find_laveries import LAVERIES
from agents.find_restaurants import RESTAURANTS
from agents.find_supermarches import SUPERMARCHES
from agents.llm_config import model_of
from agents.llm_service import mesure_passage, new_passage_id
from services import service_store
from utils.db_utils import MySQLUtils
from utils.geo_utils import city_commune
from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("agent_services")

# Les catégories de la chaîne, dans l'ordre où elles passent sur une commune.
CATEGORIES = (RESTAURANTS, COMMERCES, SUPERMARCHES, LAVERIES)


# Le nom du verrou de MySQL : un seul lancement de la chaîne à la fois, quel que soit le conteneur qui le lance.
LOCK_NAME = "randovango_passage_services"
# La connexion qui tient le verrou, gardée fil par fil (threading.local) tant qu'un lancement est en cours. Dans l'API,
# chaque requête tourne dans son propre fil : une variable commune à tout le programme ferait croire au second lancement
# qu'il tient déjà le verrou, et il passerait sans lui (issue #204).
_held = threading.local()


def lock_connection():
    """La connexion qui tient le verrou dans ce fil, ou None si ce fil ne le tient pas."""
    return getattr(_held, "connection", None)


class PassageRunning(RuntimeError):
    """Un autre lancement de la chaîne des services est en cours."""


@contextmanager
def single_passage():
    """
    Tient le verrou « un seul passage à la fois » pendant le bloc, ou lève PassageRunning si un autre lancement le tient.
    Le verrou appartient à une connexion MySQL gardée ouverte (GET_LOCK) : il se libère à la fin du bloc, et tout seul si le
    programme s'arrête brutalement. Un bloc dans un bloc du même fil ne le reprend pas : main le tient pour toutes ses
    communes, et run_passage le retrouve déjà tenu. Un autre fil, lui, le demande à MySQL comme tout autre lancement.
    """
    if lock_connection() is not None:
        # Déjà tenu par ce lancement. Une requête garde la connexion éveillée entre deux communes ; si elle a été coupée,
        # le verrou est perdu et l'erreur remonte au lieu de continuer sans lui.
        cursor = lock_connection().cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        cursor.close()
        yield
        return
    connection = MySQLUtils.connect()
    cursor = connection.cursor()
    try:
        cursor.execute("SELECT GET_LOCK(%s, 0)", (LOCK_NAME,))
        if cursor.fetchone()[0] != 1:
            raise PassageRunning("Un passage de la chaîne des services est déjà en cours : attendre sa fin avant d'en lancer un autre.")
        _held.connection = connection
        try:
            yield
        finally:
            _held.connection = None
            cursor.execute("SELECT RELEASE_LOCK(%s)", (LOCK_NAME,))
            cursor.fetchone()
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


def lock_is_free() -> bool:
    """
    Le verrou est-il libre ? Demandé à MySQL depuis une autre connexion (IS_FREE_LOCK), sans le prendre : la supervision
    s'en sert pour refuser un lancement tout de suite, avec un message, et pour reconnaître un passage resté « en cours »
    alors que plus personne ne le fait tourner (un redémarrage du serveur pendant le passage).
    """
    connection = MySQLUtils.connect()
    cursor = connection.cursor()
    try:
        cursor.execute("SELECT IS_FREE_LOCK(%s)", (LOCK_NAME,))
        return cursor.fetchone()[0] == 1
    finally:
        cursor.close()
        MySQLUtils.disconnect(connection)


def search_and_save(category, city: dict, trial: bool = False, stopped: dict | None = None,
                    before_saving=lambda: None, check_budget=lambda: None) -> dict:
    """
    Une catégorie d'une commune : la chaîne des agents cherche, puis le code enregistre. À l'essai, rien n'est écrit :
    on renvoie les lieux trouvés. `stopped` est le fichier d'un passage arrêté en route, à reprendre sans repayer ses
    zones finies. `before_saving` est appelé juste avant l'enregistrement, qui n'appelle aucun agent : la supervision
    y note l'étape « enregistrement » (services/passage_service.py). `check_budget` est appelé avant chaque zone d'une
    grande ville : il arrête la recherche quand le budget des agents est atteint (#211).
    """
    answer = service_chain.search_commune(category, city, stopped, check_budget)
    if trial:
        return {"lieux": [row["nom"] for row in answer[category.key]]}
    before_saving()
    summary = service_store.save_commune(category, city, answer, category.prompt_version, model_of(category.find_agent))
    summary["places_par_la_page"] = place_by_page(city)
    fill_communes(city)
    return summary


def fill_communes(city: dict) -> None:
    """Les services enregistrés sans adresse reçoivent leur commune, pour leur bouton Google Maps (service_commune.py)."""
    # Ici et pas en tête, comme place_by_page : les services ne sont chargés qu'au moment de s'en servir.
    from services import service_commune
    service_commune.fill_communes(city)


def place_by_page(city: dict) -> int:
    """
    Les services de la commune restés « position introuvable » sont placés par la position de leur page, quand elle
    n'en donne qu'une, dans leur commune (services/page_position_service.py). Rend le nombre de services placés.
    Gratuit, et après l'enregistrement : une erreur ici (une page, l'API de l'État) ne défait pas le passage, déjà
    enregistré ; les services restent à confirmer et seront repris au passage suivant.
    """
    # Ici et pas en tête : la règle passe par la supervision (services_review), qui lit ce module à son chargement.
    from services import page_position_service
    try:
        return page_position_service.place_waiting(city=city)[page_position_service.PLACED]
    except Exception as error:
        logger.warning(f"[services] {city['name']} : positions des pages non lues ({type(error).__name__} : {error})")
        return 0


def run_passage(city: dict, categories: tuple = CATEGORIES, trial: bool = False, resume: bool = False) -> dict:
    """
    Un passage d'une commune : chaque catégorie est cherchée puis enregistrée, sous un seul identifiant. À l'essai, rien
    n'est écrit en base. Renvoie l'identifiant et, par catégorie, le bilan de l'enregistrement ou les lieux trouvés.
    Lève LLMUnavailable si un agent n'a pas pu répondre : les catégories déjà passées restent enregistrées.
    Lève PassageRunning si un autre lancement est en cours, et RegisterUnavailable si le registre d'une grande ville
    n'a pas pu être lu.
    Avec resume, seules les catégories dont le dernier passage s'est arrêté en route sont cherchées, à partir de leur
    fichier (service_chain.interrupted_trace).
    """
    passage_id = new_passage_id()
    results = {"passage": passage_id}
    with single_passage(), mesure_passage(passage_id):
        logger.info(f"[services] {city['name']} : passage {passage_id}, {[category.key for category in categories]}")
        for category in categories:
            stopped = service_chain.interrupted_trace(category, city) if resume else None
            if resume and not stopped:
                results[category.key] = {"passe": "aucun passage arrêté à reprendre"}
                continue
            results[category.key] = search_and_save(category, city, trial, stopped)
    return results


def replay_passage(city: dict, files: dict, categories: tuple = CATEGORIES, trial: bool = False) -> dict:
    """
    Rejoue les règles d'aujourd'hui sur un passage déjà payé, pour chaque catégorie, sans appeler d'agent.
    `files` : {clé de la catégorie : son fichier pour ce passage} (service_chain.latest_traces).
    Renvoie par catégorie le bilan de l'enregistrement, ou pourquoi elle est passée.
    Lève PassageRunning si un autre lancement est en cours.
    """
    results = {}
    with single_passage():
        for category in categories:
            trace = files.get(category.key)
            if not trace:
                results[category.key] = {"passe": "aucun fichier"}
            elif trace["version"] != category.prompt_version and not trial:
                results[category.key] = {"passe": f"consignes {trace['version']}, aujourd'hui {category.prompt_version} :"
                                                  " à l'essai seulement"}
            else:
                answer = service_chain.replay_rules(category, trace)
                results[category.key] = {**service_store.save_commune(category, city, answer, trace["version"],
                                                                      model_of(category.find_agent), trial=trial),
                                         "preuve_a_chercher": answer["preuve_a_chercher"]}
    return results


def main():
    by_key = {category.key: category for category in CATEGORIES}
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ville", action="append", help="Commune de la table cities (répétable) ; avec --rejouer, le nom du passage, tous par défaut")
    parser.add_argument("--rejouer", action="store_true", help="Rejoue les règles sur les fichiers déjà payés, sans appeler d'agent")
    parser.add_argument("--categorie", action="append", choices=list(by_key), help="Une catégorie seulement (répétable) ; toutes par défaut")
    parser.add_argument("--essai", action="store_true", help="N'écrit rien en base : les réponses restent dans les fichiers")
    parser.add_argument("--reprendre", action="store_true", help="Repart du fichier d'un passage arrêté en route, sans repayer ses zones finies")
    args = parser.parse_args()
    categories = tuple(by_key[key] for key in args.categorie or by_key)
    if not args.ville and not args.rejouer:
        parser.error("--ville est obligatoire, sauf avec --rejouer")
    # Les fichiers sont lus une fois pour tout le lancement ; sans --ville, le rejeu prend tous les passages qui en ont un.
    traces = {category.key: service_chain.latest_traces(category) for category in categories} if args.rejouer else {}
    names = args.ville or sorted({name for found in traces.values() for name in found})
    searched = set()
    try:
        # Le verrou est tenu pour toutes les communes du lancement : un autre ne peut pas se glisser entre deux.
        with single_passage():
            for name in names:
                city = service_store.load_city(name)
                if not city:
                    logger.error(f"[services] {name} : commune inconnue")
                elif args.rejouer:
                    # Chaque fichier est un passage payé, rejoué sous le nom qu'il porte : les passages d'avant le
                    # 8 novembre 2026 portent le nom de la ville (Morgat, Le Fret), pas celui de la commune (Crozon).
                    files = {key: found.get(name) for key, found in traces.items()}
                    print(json.dumps({"ville": name, **replay_passage(city, files, categories, args.essai)}, ensure_ascii=False))
                elif service_store.commune_key(city) in searched:
                    # Une commune n'est cherchée qu'une fois : --ville Morgat --ville Le Fret ne paie qu'un passage de Crozon.
                    logger.info(f"[services] {name} : {city_commune(city)} déjà cherchée")
                else:
                    if city["name"] != name:
                        logger.info(f"[services] {name} : cherchée comme {city_commune(city)}, depuis la ville {city['name']}")
                    searched.add(service_store.commune_key(city))
                    print(json.dumps({"ville": name, **run_passage(city, categories, args.essai, args.reprendre)}, ensure_ascii=False))
    except (PassageRunning, service_chain.RegisterUnavailable) as error:
        logger.error(f"[services] {error}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
