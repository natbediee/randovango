"""Le chargement de la météo : range les prévisions d'une ville dans la table weather, une par jour."""
from utils.logger_util import LoggerUtil
from utils.db_utils import MySQLUtils

logger = LoggerUtil.get_logger("etl_meteo")

# Une ligne par jour. Si la ville a déjà une prévision pour ce jour (unicité city_id, date, issue #399), MySQL ne
# l'ajoute pas : il remplace ses valeurs par celles qu'on vient de lire, plus récentes. Le voyageur lit ainsi une seule
# météo par jour, et la plus fraîche. « AS new » nomme la ligne qu'on propose : new.temp_max_c est sa valeur.
UPSERT_WEATHER = """
    INSERT INTO weather (
        city_id, date, temp_max_c, temp_min_c, precipitation_mm, wind_max_kmh, weather_code, solar_energy_sum
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) AS new
    ON DUPLICATE KEY UPDATE
        temp_max_c = new.temp_max_c,
        temp_min_c = new.temp_min_c,
        precipitation_mm = new.precipitation_mm,
        wind_max_kmh = new.wind_max_kmh,
        weather_code = new.weather_code,
        solar_energy_sum = new.solar_energy_sum
"""


def load_weather_data(data, city_id) -> None:
    """
    Enregistre les prévisions météo d'une ville dans weather : un jour déjà présent est mis à jour, pas doublé.
    `data` : une ligne par jour (date, temp_max, temp_min, pluie, vent, code météo, énergie solaire).
    `city_id` : le numéro de la ville (cities.id), pas son nom. Avec le nom, une ville dont une autre commune porte le
    nom (Beaumont) faisait planter la requête (« Unread result found ») : elle n'avait plus sa météo.
    """
    if not data:
        return
    # Le numéro de la ville se place devant chaque ligne, dans l'ordre des colonnes de la requête.
    rows = [(city_id, *row) for row in data]
    # « with » : la connexion se ferme à la sortie du bloc, même en cas d'erreur (issue #206).
    with MySQLUtils.open_cursor() as (cnx, cursor):
        cursor.executemany(UPSERT_WEATHER, rows)
        cnx.commit()
