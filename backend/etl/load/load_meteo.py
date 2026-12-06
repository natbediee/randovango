
from utils.logger_util import LoggerUtil
from utils.db_utils import MySQLUtils

logger = LoggerUtil.get_logger("etl_meteo")

def load_weather_data(data, city_id) -> None:
    """
    Enregistre les prévisions météo d'une ville dans weather, sans doublon pour un même jour.
    `city_id` : le numéro de la ville (cities.id), pas son nom. Avec le nom, une ville dont une autre commune porte le
    nom (Beaumont) faisait planter la requête (« Unread result found ») : elle n'avait plus sa météo.
    """
    # « with » : la connexion se ferme à la sortie du bloc, même en cas d'erreur (issue #206).
    with MySQLUtils.open_cursor() as (cnx, cursor):
        # Filtrer les tuples déjà présents (city_id, date)
        filtered_data = []
        for row in data:
            date = row[0]
            cursor.execute("SELECT 1 FROM weather WHERE city_id = %s AND date = %s", (city_id, date))
            if cursor.fetchone() is None:
                # On recompose le tuple avec city_id devant
                filtered_data.append((city_id, *row))
        if filtered_data:
            sql = ("""
                INSERT INTO weather (
                    city_id, date, temp_max_c, temp_min_c, precipitation_mm, wind_max_kmh, weather_code, solar_energy_sum
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """)
            cursor.executemany(sql, filtered_data)
            cnx.commit()
