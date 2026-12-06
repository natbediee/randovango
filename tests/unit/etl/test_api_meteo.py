"""
La météo d'une ville ne bloque pas un envoi : l'appel à Open-Meteo a un délai maximal. Sans réponse dans ce délai,
la rando est chargée sans météo et l'envoi passe au fichier suivant.

Ni réseau ni base : l'appel HTTP, la recherche de la commune et l'enregistrement en base sont remplacés.
"""
import shutil
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from etl import etl_pipeline
from etl.extract import api_meteo, gpx
from etl.transform import transform_gpx

SAMPLES = Path(__file__).parent / "gpx_samples"
CONQUET = {"name": "Le Conquet", "insee": "29040", "department": "Finistère", "region": "Bretagne"}
CONQUET_CITY = {"id": 3, "name": "Le Conquet", "latitude": 48.36, "longitude": -4.77}


def silent_open_meteo(*args, **kwargs):
    """Un Open-Meteo qui ne répond pas : requests lève Timeout une fois le délai passé."""
    raise requests.exceptions.ReadTimeout("Open-Meteo n'a pas répondu")


def test_the_weather_call_has_a_time_limit(monkeypatch) -> None:
    """L'appel à Open-Meteo donne à requests un délai de quelques secondes, jamais une attente sans fin."""
    http_get = MagicMock(side_effect=silent_open_meteo)
    monkeypatch.setattr(api_meteo.requests, "get", http_get)

    api_meteo.extract_weather_data(CONQUET_CITY)

    assert 0 < http_get.call_args.kwargs["timeout"] <= 30


def test_a_silent_open_meteo_gives_no_weather(monkeypatch) -> None:
    """Sans réponse d'Open-Meteo dans le délai, l'extraction rend None au lieu de lever une erreur."""
    monkeypatch.setattr(api_meteo.requests, "get", silent_open_meteo)

    assert api_meteo.extract_weather_data(CONQUET_CITY) is None


def open_meteo_answering(daily):
    """Un Open-Meteo qui répond ces jours (forme « daily » de l'API), et garde les paramètres de chaque appel."""
    response = MagicMock()
    response.json.return_value = {"daily": daily}
    return MagicMock(return_value=response)


DAILY = {"time": ["2026-12-14"], "temperature_2m_max": [12.4], "temperature_2m_min": [6.1], "precipitation_sum": [1.2],
         "wind_speed_10m_max": [30.0], "weather_code": [53], "shortwave_radiation_sum": [2.5]}


def test_the_daily_tour_stays_at_seven_days(monkeypatch) -> None:
    """Le tour quotidien de toutes les villes lit toujours 7 jours de prévisions (J à J+6), pas les 16 d'Open-Meteo (issue #371)."""
    http_get = open_meteo_answering(DAILY)
    monkeypatch.setattr(api_meteo.requests, "get", http_get)

    api_meteo.extract_weather_data(CONQUET_CITY)

    assert http_get.call_args.kwargs["params"]["forecast_days"] == 7


def test_a_day_is_read_in_the_order_of_the_weather_table(monkeypatch) -> None:
    """Un jour lu chez Open-Meteo garde l'ordre des colonnes de weather : date, températures, pluie, vent, code, soleil."""
    monkeypatch.setattr(api_meteo.requests, "get", open_meteo_answering(DAILY))

    assert api_meteo.extract_weather_data(CONQUET_CITY) == [("2026-12-14", 12.4, 6.1, 1.2, 30.0, 53, 2.5)]


def test_the_trip_forecast_asks_for_the_trip_dates(monkeypatch) -> None:
    """Les prévisions d'un voyage se demandent du premier au dernier jour voulus, à la position de la ville."""
    http_get = open_meteo_answering(DAILY)
    monkeypatch.setattr(api_meteo.requests, "get", http_get)

    api_meteo.extract_forecast_between(CONQUET_CITY, date(2026, 12, 14), date(2026, 12, 20))

    params = http_get.call_args.kwargs["params"]
    assert http_get.call_args.args[0] == api_meteo.FORECAST_URL
    assert (params["start_date"], params["end_date"]) == ("2026-12-14", "2026-12-20")
    assert (params["latitude"], params["longitude"]) == (48.36, -4.77)
    assert "forecast_days" not in params


def test_past_weather_is_read_in_the_archives(monkeypatch) -> None:
    """Le temps des années passées se lit dans les archives d'Open-Meteo, pas dans ses prévisions."""
    http_get = open_meteo_answering(DAILY)
    monkeypatch.setattr(api_meteo.requests, "get", http_get)

    api_meteo.extract_archive_between(CONQUET_CITY, date(2025, 7, 1), date(2025, 7, 3))

    assert http_get.call_args.args[0] == api_meteo.ARCHIVE_URL
    assert http_get.call_args.kwargs["params"]["start_date"] == "2025-07-01"


@pytest.fixture
def waiting_dir(tmp_path, monkeypatch):
    """Un dossier d'attente vide, à la place de /usr/src/data, et aucune rando encore en base, ni au même nom ni au même tracé."""
    monkeypatch.setattr(gpx, "GPX_DIR", tmp_path)
    monkeypatch.setattr(gpx, "gpx_already_in_mysql", lambda fname: False)
    # Aucune rando au même tracé en base : sans ce remplacement, le test lirait la vraie base MySQL.
    monkeypatch.setattr(gpx, "find_same_path_hike", lambda points: None)
    return tmp_path


def test_a_bulk_upload_goes_on_when_open_meteo_is_silent(waiting_dir, monkeypatch) -> None:
    """Dans un envoi en masse, deux randos de deux villes sont chargées sans météo quand Open-Meteo ne répond pas (cas craint après le fil de fond de l'envoi en masse)."""
    monkeypatch.setattr(transform_gpx, "get_commune_at", lambda lat, lon: CONQUET)
    monkeypatch.setattr(transform_gpx, "get_city_from_coordinates", lambda *args, **kwargs: "Le Conquet")
    # Le faux chargement rend une ville différente par fichier, pour que chacune demande sa météo.
    cities = iter([{"id": 3, "name": "Le Conquet"}, {"id": 4, "name": "Plougonvelin"}])
    monkeypatch.setattr(etl_pipeline, "load_gpx_data", lambda data, gpx_path, verifie: next(cities))
    monkeypatch.setattr(etl_pipeline, "get_city", lambda city_id: {**CONQUET_CITY, "id": city_id})
    monkeypatch.setattr(api_meteo.requests, "get", silent_open_meteo)
    stored_weather = MagicMock()
    monkeypatch.setattr(etl_pipeline, "load_weather_data", stored_weather)
    monkeypatch.setattr(etl_pipeline, "request_chains_of_cities", lambda cities: None)
    for name in ("trace_1.gpx", "trace_2.gpx"):
        shutil.copy(SAMPLES / "trace.gpx", waiting_dir / name)

    outcomes = etl_pipeline.process_waiting_folder(user_role="admin")

    assert [(o["city"], o["reason"]) for o in outcomes] == [("Le Conquet", None), ("Plougonvelin", None)]
    stored_weather.assert_not_called()
