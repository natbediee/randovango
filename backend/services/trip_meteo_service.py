"""
La météo d'une ville pour les jours d'un voyage, du premier au dernier jour demandés (étape 1).

TROIS SORTES DE JOURS, SELON LEUR ÉLOIGNEMENT
    - jusqu'à J+6, la prévision : celle que le tour quotidien range dans la table weather pour toutes les villes.
      Si la ville n'a pas encore la sienne (le tour n'est pas passé par elle), elle est redemandée tout de suite ;
    - de J+7 à J+15, la tendance : la prévision d'Open-Meteo pour ces dates, moins sûre au-delà de 7 à 10 jours.
      Elle est lue à la demande, pour cette ville seulement, et n'est pas rangée en base : le tour quotidien de
      toutes les villes reste à 7 jours ;
    - au-delà de J+15, la saison : le temps qu'il a fait ces mêmes jours les SEASON_YEARS dernières années
      (archives d'Open-Meteo), en moyenne. C'est le temps habituel à cette période, pas une prévision.
Chaque jour rendu porte sa sorte (« kind ») : la page la montre au voyageur.
"""
from collections import Counter
from datetime import date, timedelta

from etl.etl_meteo import run_meteo_etl
from etl.extract.api_meteo import extract_archive_between, extract_forecast_between
from utils.db_utils import MySQLUtils
from utils.logger_util import LoggerUtil
from utils.meteo_utils import meteo_code_to_picto

logger = LoggerUtil.get_logger("trip_meteo")

# Le dernier jour de la prévision (J+6) et de la tendance (J+15), comptés depuis aujourd'hui.
FORECAST_LAST_OFFSET = 6
TREND_LAST_OFFSET = 15
# Le nombre d'années passées dont on fait la moyenne pour la tendance de saison.
SEASON_YEARS = 5

FORECAST, TREND, SEASON = "forecast", "trend", "season"


def trip_days(first_day: date, last_day: date, today: date) -> list:
    """
    Les jours du voyage à montrer, du premier au dernier inclus, sans ceux déjà passés :
    un voyage commencé avant-hier ne montre la météo qu'à partir d'aujourd'hui.
    """
    first_shown = max(first_day, today)
    return [first_shown + timedelta(days=n) for n in range((last_day - first_shown).days + 1)]


def meteo_kind(day: date, today: date) -> str:
    """La sorte de météo d'un jour selon son éloignement : prévision (J+6), tendance (J+15) ou saison."""
    offset = (day - today).days
    if offset <= FORECAST_LAST_OFFSET:
        return FORECAST
    if offset <= TREND_LAST_OFFSET:
        return TREND
    return SEASON


def as_forecast(day: date, temp_max, temp_min, precipitation, wind, code, kind: str) -> dict:
    """Un jour de météo dans la forme que rend l'API à la page (la même que /cities), avec sa sorte."""
    return {
        "date": day,
        "temp_max": temp_max,
        "temp_min": temp_min,
        "weather_code": code,
        "picto": meteo_code_to_picto(code),
        "precipitation_sum": precipitation,
        "wind_speed_max": wind,
        "kind": kind,
    }


def from_open_meteo(row: tuple, kind: str) -> dict:
    """Un jour lu chez Open-Meteo (date en texte, voir api_meteo.daily_to_tuples) dans la forme de l'API."""
    day, temp_max, temp_min, precipitation, wind, code, _solar = row
    return as_forecast(date.fromisoformat(day), temp_max, temp_min, precipitation, wind, code, kind)


def read_stored_forecasts(city_id: int, days: list) -> dict:
    """Les prévisions rangées en base pour ces jours, par date ({date: ligne de weather})."""
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        cursor.execute("SELECT * FROM weather WHERE city_id = %s AND date BETWEEN %s AND %s ORDER BY date",
                       (city_id, days[0], days[-1]))
        return {row["date"]: row for row in cursor.fetchall()}


def forecast_days(city: dict, days: list) -> list:
    """
    Les prévisions (jusqu'à J+6) des jours demandés, lues en base. S'il en manque une, la ville n'a pas encore eu
    son tour du jour : sa météo est redemandée une fois (run_meteo_etl), puis relue. Un jour encore absent est omis.
    """
    if not days:
        return []
    stored = read_stored_forecasts(city["id"], days)
    if any(day not in stored for day in days):
        # Le bilan de l'ETL reste ici : il peut porter le texte d'une erreur interne (issue #213).
        run_meteo_etl(city)
        stored = read_stored_forecasts(city["id"], days)
    return [as_forecast(day, row["temp_max_c"], row["temp_min_c"], row["precipitation_mm"], row["wind_max_kmh"],
                        row["weather_code"], FORECAST)
            for day, row in stored.items() if day in days]


def trend_days(city: dict, days: list) -> list:
    """Les tendances (J+7 à J+15) des jours demandés, lues chez Open-Meteo pour cette ville, sans les ranger."""
    if not days:
        return []
    rows = extract_forecast_between(city, days[0], days[-1]) or []
    return [from_open_meteo(row, TREND) for row in rows]


def same_day_years_ago(day: date, years: int) -> date:
    """Le même jour, quelques années plus tôt. Un 29 février devient le 28 quand l'année n'est pas bissextile."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def mean(values: list):
    """La moyenne des valeurs connues, à un chiffre après la virgule ; None si aucune n'est connue."""
    known = [value for value in values if value is not None]
    return round(sum(known) / len(known), 1) if known else None


def usual_code(codes: list):
    """
    Le code météo du temps le plus fréquent ces jours-là. On compte les pictogrammes (pluie, soleil, nuages…) et
    non les codes : les archives en donnent de très variés d'une année à l'autre (bruine, pluie faible, pluie
    forte…), et compter les codes un par un ferait gagner une seule année. Cas réel à Plougonvelin, le 22 décembre
    des années 2021 à 2025 : un code « neige » à 10 °C, puis trois codes de pluie différents et un temps couvert ;
    le temps habituel est la pluie. À égalité, la première vue l'emporte (l'année la plus récente).
    Rend None si aucun code n'est connu.
    """
    known = [code for code in codes if code is not None]
    if not known:
        return None
    pictos = Counter(meteo_code_to_picto(code) for code in known)
    usual_picto = pictos.most_common(1)[0][0]
    return next(code for code in known if meteo_code_to_picto(code) == usual_picto)


def season_day(day: date, past_rows: list) -> dict:
    """
    Le temps habituel d'un jour à partir du même jour des années passées : la moyenne des températures, de la pluie
    et du vent, et le temps le plus fréquent (une moyenne de codes météo ne voudrait rien dire, voir usual_code).
    """
    return as_forecast(day,
                       mean([row[1] for row in past_rows]),
                       mean([row[2] for row in past_rows]),
                       mean([row[3] for row in past_rows]),
                       mean([row[4] for row in past_rows]),
                       usual_code([row[5] for row in past_rows]),
                       SEASON)


def season_days(city: dict, days: list, today: date) -> list:
    """
    La tendance de saison des jours demandés (au-delà de J+15) : les mêmes jours lus dans les archives, une lecture
    par année passée. Le décalage se compte en années depuis l'année dernière, pour rester dans le passé même pour
    un voyage dans deux ans. Une année qu'Open-Meteo ne rend pas est simplement laissée de côté.
    """
    if not days:
        return []
    shift = days[0].year - (today.year - 1)
    by_day = {day: [] for day in days}
    for years_back in range(shift, shift + SEASON_YEARS):
        past = [same_day_years_ago(day, years_back) for day in days]
        rows = extract_archive_between(city, past[0], past[-1]) or []
        rows_by_date = {row[0]: row for row in rows}
        for day, past_day in zip(days, past):
            if past_day.isoformat() in rows_by_date:
                by_day[day].append(rows_by_date[past_day.isoformat()])
    return [season_day(day, rows) for day, rows in by_day.items() if rows]


def trip_meteo(city: dict, first_day: date, last_day: date, today: date) -> list:
    """
    La météo d'une ville pour chaque jour du voyage encore à venir, dans l'ordre des dates, chaque jour avec sa sorte
    (prévision, tendance ou saison). Un jour dont la météo n'a pas pu être lue est omis.
    """
    days = trip_days(first_day, last_day, today)
    kinds = {kind: [day for day in days if meteo_kind(day, today) == kind] for kind in (FORECAST, TREND, SEASON)}
    return (forecast_days(city, kinds[FORECAST])
            + trend_days(city, kinds[TREND])
            + season_days(city, kinds[SEASON], today))
