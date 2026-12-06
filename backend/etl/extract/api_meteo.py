import requests

from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("etl_meteo")

# Délai maximal d'attente d'Open-Meteo, en secondes. Sans délai, un serveur muet ferait attendre l'appel sans fin :
# l'envoi d'une rando resterait figé sur ce fichier, et le fil de fond qui charge un envoi en masse avec lui.
# Au-delà de ce délai, requests lève une erreur Timeout : la rando est chargée sans météo et l'envoi continue.
TIMEOUT_SECONDS = 10

def extract_weather_data(city: dict) -> list | None:
    """
    Récupère les prévisions météo d'une ville via l'API Open-Meteo, à sa position.
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}, voir geo_utils.get_city). Sa position
    vient de sa ligne, jamais de son nom : deux communes peuvent le porter (Beaumont, Puy-de-Dôme et Haute-Savoie).
    Renvoie None si l'API ne répond pas dans le délai TIMEOUT_SECONDS ou répond en erreur : la météo manque, sans plus.
    """
    BASE_URL = "https://api.open-meteo.com/v1/forecast"
    latitude, longitude = city["latitude"], city["longitude"]
    logger.info(f"[Extract] : Météo de {city['name']} ({city['id']}) : {latitude}, {longitude}")

    # Paramètres de l'API Open-Meteo
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": "Europe/Paris",
        "daily": [
            "weather_code",
            "temperature_2m_max",
            "temperature_2m_min",
            "precipitation_sum",
            "wind_speed_10m_max",
            "shortwave_radiation_sum"
        ],
        "forecast_days": 7
    }

    try:
        logger.info("[Extract] : Appel de l'API météo...")
        response = requests.get(BASE_URL, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        data = response.json()
        daily_data = data.get('daily', {})
        weather_list = []
        # Transformation des données en une liste de tuples pour l'insertion SQL
        for i in range(len(daily_data.get('time', []))):
            weather_tuple = (
                daily_data['time'][i],
                daily_data['temperature_2m_max'][i],
                daily_data['temperature_2m_min'][i],
                daily_data['precipitation_sum'][i],
                daily_data['wind_speed_10m_max'][i],
                daily_data['weather_code'][i],
                daily_data['shortwave_radiation_sum'][i]
            )
            weather_list.append(weather_tuple)

        logger.info(f"[Extract] : {len(weather_list)} jours de prévisions récupérés")
        return weather_list
    except requests.exceptions.RequestException as e:
        logger.error(f"[Extract] : Échec de l'extraction API météo : {e}")
        return None

