"""L'ETL météo d'une ville : ses prévisions lues à sa position (Open-Meteo), puis rangées sous son numéro."""
from utils.logger_util import LoggerUtil
from utils.geo_utils import get_city
from etl.extract.api_meteo import extract_weather_data
from etl.load.load_meteo import load_weather_data


def run_meteo_etl(city: dict) -> dict:
    """
    Charge les prévisions d'une ville et rend un petit bilan ({"city", "meteo"} ou {"warning"} ou {"error"}).
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}) : son numéro, pas son nom, désigne
    la ville où ranger la météo (deux communes peuvent porter le même nom).
    """
    logger = LoggerUtil.get_logger("etl_meteo")
    city_name = city["name"]
    logger.info(f"[ETL] : Début ETL météo pour la ville : {city_name} ({city['id']})")
    try:
        meteo_data = extract_weather_data(city)
        if not meteo_data:
            logger.warning(f"[ETL] : Pas de données météo extraites pour {city_name}")
            return {"warning": f"Pas de données météo pour {city_name}"}
        load_result = load_weather_data(meteo_data, city["id"])
        logger.info(f"[ETL] : Données météo extraites et chargées pour {city_name}")
        return {"city": city_name, "meteo": meteo_data, "load_result": load_result}
    except Exception as e:
        logger.error(f"[ETL] : Erreur lors du traitement de la ville {city_name} : {e}")
        return {"error": str(e), "city": city_name}


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python3 -m etl.etl_meteo <city_id>")
        sys.exit(1)
    # Le numéro de la ville (cities.id), pas son nom : deux communes peuvent porter le même.
    city = get_city(int(sys.argv[1]))
    print(run_meteo_etl(city) if city else f"Ville {sys.argv[1]} inconnue")
