"""
L'étape Wikidata d'une ville : extraction, transformation, chargement des lieux connus de Wikidata (forts, phares...).

Elle passe à la fin de la partie OSM de la chaîne « osm » (services/etl_chains.py, issue #316) : avant, elle tournait
dans le fil de fond de chaque rando, hors de la file des passages. Elle reste juste après OSM, comme avant : un lieu de
Wikidata est souvent déjà venu d'OSM (Fort Montbarey, Tour Vauban), et la règle des doublons a besoin des deux.
"""
from etl.extract.api_wikidata import WikidataFailed, extract_wikidata
from etl.load.load_poi import load_wikidata_poi
from etl.transform.transform_wikidata import transform_wikidata
from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("etl_wikidata")


def run_wikidata_etl(city: dict) -> int | None:
    """
    Charge les lieux de Wikidata autour de la ville, puis repasse la règle des doublons ; rend leur nombre, ou None si
    le chargement a échoué chez nous (la base, par exemple).
    Ne lève qu'une erreur, WikidataFailed, quand Wikidata refuse ou ne répond pas : la chaîne OSM l'attrape pour la
    montrer dans la supervision, sans échouer elle-même (services/etl_chains.run_osm).
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}), désignée par son numéro (#443).
    """
    try:
        wikidata_json = extract_wikidata(city)
        df_wiki = transform_wikidata(wikidata_json=wikidata_json, city_name=city["name"])
        load_wikidata_poi(df_wiki, city)
        # Import ici : la règle charge les services de la supervision, inutiles pour lire ce module.
        from services import poi_duplicates_service
        poi_duplicates_service.after_load(city["id"])
    except WikidataFailed:
        raise       # déjà écrite dans le journal par l'extraction
    except Exception as error:
        logger.error(f"[Wikidata] Wikidata en échec pour {city['name']} ({city['id']}) : {error}")
        return None
    count = 0 if df_wiki is None else len(df_wiki)
    logger.info(f"[Wikidata] {count} lieux chargés pour {city['name']} ({city['id']})")
    return count
