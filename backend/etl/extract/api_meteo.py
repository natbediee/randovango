"""
La météo lue chez Open-Meteo (gratuit, sans clé), à la position d'une ville.

Trois lectures, une même forme de réponse (une liste de tuples, un par jour, voir daily_to_tuples) :
    - extract_weather_data : les 7 jours qui suivent (J à J+6), pour le tour quotidien de toutes les villes ;
      ils sont rangés dans la table weather ;
    - extract_forecast_between : les prévisions de dates choisies, jusqu'à J+15, pour le voyage d'un voyageur ;
    - extract_archive_between : le temps qu'il a fait à des dates passées, pour la tendance de saison.
Les deux dernières ne servent qu'à la demande d'un voyageur et ne sont pas rangées en base.
"""
from datetime import date

import requests

from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("etl_meteo")

# Délai maximal d'attente d'Open-Meteo, en secondes. Sans délai, un serveur muet ferait attendre l'appel sans fin :
# l'envoi d'une rando resterait figé sur ce fichier, et le fil de fond qui charge un envoi en masse avec lui.
# Au-delà de ce délai, requests lève une erreur Timeout : la rando est chargée sans météo et l'envoi continue.
TIMEOUT_SECONDS = 10

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
# Les archives d'Open-Meteo : le temps observé, jour par jour, depuis 1940 (gratuit, sans clé).
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

# Le tour quotidien lit 7 jours : aujourd'hui (J) puis J+1 à J+6.
DAILY_TOUR_DAYS = 7

# Les valeurs de chaque jour, dans l'ordre des colonnes de la table weather (après la date).
DAILY_FIELDS = [
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "wind_speed_10m_max",
    "weather_code",
    "shortwave_radiation_sum",
]


def city_params(city: dict) -> dict:
    """
    Les paramètres communs à toutes les lectures : la position de la ville, l'heure de Paris, les valeurs du jour.
    La position vient de la ligne de la ville, jamais de son nom : deux communes peuvent le porter (Beaumont).
    """
    return {
        "latitude": city["latitude"],
        "longitude": city["longitude"],
        "timezone": "Europe/Paris",
        "daily": DAILY_FIELDS,
    }


def daily_to_tuples(daily: dict) -> list:
    """
    La réponse d'Open-Meteo (une liste par valeur) en une liste de jours :
    (date, temp_max, temp_min, pluie, vent, code météo, énergie solaire), prête pour l'insertion SQL.
    """
    return [tuple([day] + [daily[field][i] for field in DAILY_FIELDS])
            for i, day in enumerate(daily.get("time", []))]


def read_open_meteo(url: str, params: dict, city: dict) -> list | None:
    """
    Appelle Open-Meteo et rend ses jours (voir daily_to_tuples).
    Renvoie None si l'API ne répond pas dans le délai TIMEOUT_SECONDS ou répond en erreur : la météo manque, sans plus.
    """
    try:
        response = requests.get(url, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        days = daily_to_tuples(response.json().get("daily", {}))
        logger.info(f"[Extract] : {len(days)} jours de météo lus pour {city['name']} ({city['id']})")
        return days
    except requests.exceptions.RequestException as e:
        logger.error(f"[Extract] : Échec de la lecture météo de {city['name']} ({city['id']}) : {e}")
        return None


def extract_weather_data(city: dict) -> list | None:
    """
    Les prévisions des 7 jours qui suivent pour une ville (tour quotidien), à sa position.
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}, voir geo_utils.get_city).
    """
    logger.info(f"[Extract] : Météo de {city['name']} ({city['id']}) : {city['latitude']}, {city['longitude']}")
    params = city_params(city) | {"forecast_days": DAILY_TOUR_DAYS}
    return read_open_meteo(FORECAST_URL, params, city)


def extract_forecast_between(city: dict, first_day: date, last_day: date) -> list | None:
    """
    Les prévisions d'une ville du premier au dernier jour demandés (inclus). Open-Meteo prévoit jusqu'à J+15 :
    au-delà de J+7 à J+10, ce sont des tendances, moins sûres qu'une prévision.
    """
    params = city_params(city) | {"start_date": first_day.isoformat(), "end_date": last_day.isoformat()}
    return read_open_meteo(FORECAST_URL, params, city)


def extract_archive_between(city: dict, first_day: date, last_day: date) -> list | None:
    """Le temps qu'il a fait dans une ville du premier au dernier jour donnés (inclus), des dates passées."""
    params = city_params(city) | {"start_date": first_day.isoformat(), "end_date": last_day.isoformat()}
    return read_open_meteo(ARCHIVE_URL, params, city)
