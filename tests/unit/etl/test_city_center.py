"""
Les recherches autour d'une ville partent de sa position dans la table `cities`, jamais de son nom seul.

Cas réels : Saint-Philibert (Morbihan), créée depuis un GPX. Son nom seul, géocodé, donne la commune homonyme de
Côte-d'Or, à 600 km : 97 spots y ont été récupérés. Beaumont (Puy-de-Dôme) et Beaumont (Haute-Savoie), Saint-Aignan
(Gironde) et Saint-Aignan (Morbihan) : retrouvées par leur nom, la plus ancienne était prise (issue #443).
"""
from contextlib import contextmanager
from unittest.mock import MagicMock

import pytest

from etl.extract import api_meteo, api_wikidata, scraper_p4n
from utils import geo_utils

MORBIHAN = (47.5868, -3.00045)
# Saint-Philibert telle que les chaînes la reçoivent : sa ligne de cities, avec son numéro et sa position.
SAINT_PHILIBERT = {"id": 7, "name": "Saint-Philibert", "latitude": MORBIHAN[0], "longitude": MORBIHAN[1]}


def test_a_city_is_read_by_its_number(monkeypatch) -> None:
    """La ville d'un passage se lit par son numéro (cities.id), jamais par son nom que deux communes peuvent porter."""
    cursor = MagicMock()
    cursor.fetchone.return_value = SAINT_PHILIBERT

    @contextmanager
    def open_cursor(dictionary=False, buffered=False):
        yield None, cursor
    monkeypatch.setattr(geo_utils.MySQLUtils, "open_cursor", open_cursor)

    assert geo_utils.get_city(7) == SAINT_PHILIBERT
    query, params = cursor.execute.call_args.args
    assert "WHERE id = %s" in query and params == (7,)


def test_wikidata_searches_around_the_coordinates_not_the_name(monkeypatch) -> None:
    """Wikidata est interrogé autour de la position de Saint-Philibert (Morbihan), sans son nom, qui prendrait toutes les homonymes."""
    response = MagicMock()
    response.json.return_value = {"results": {"bindings": [{"item": {}}]}}
    http_get = MagicMock(return_value=response)
    monkeypatch.setattr(api_wikidata.requests, "get", http_get)

    data = api_wikidata.extract_wikidata(SAINT_PHILIBERT)

    query = http_get.call_args.kwargs["params"]["query"]
    assert data is not None
    # Le format WKT attend la longitude d'abord : l'inverse tomberait en plein océan.
    assert '"Point(-3.00045 47.5868)"^^geo:wktLiteral' in query
    # Plus de recherche par nom : elle prenait toutes les communes homonymes.
    assert "Saint-Philibert" not in query
    assert "rdfs:label ?name" not in query


def test_the_spots_are_searched_around_the_coordinates_of_the_city(monkeypatch) -> None:
    """La source des spots est lue autour de la position de Saint-Philibert (Morbihan), pas autour de l'homonyme de Côte-d'Or."""
    driver = MagicMock()
    link = MagicMock()
    link.get_attribute.return_value = "https://park4night.com/fr/place/18293"
    driver.find_elements.return_value = [link]
    monkeypatch.setattr(scraper_p4n, "create_driver", lambda is_headless: driver)
    monkeypatch.setattr(scraper_p4n, "WebDriverWait", MagicMock())
    monkeypatch.setattr(scraper_p4n, "dismiss_cookies", lambda driver, wait: None)
    monkeypatch.setattr(scraper_p4n, "p4n_id_exists", lambda p4n_id: True)

    scraper_p4n.run_p4n_scraper(SAINT_PHILIBERT)

    search_url = driver.get.call_args_list[0].args[0]
    assert f"lat={MORBIHAN[0]}&lng={MORBIHAN[1]}" in search_url


@pytest.mark.parametrize("error", [scraper_p4n.TimeoutException(), RuntimeError("Chrome instance exited")])
def test_p4n_failure_returns_none_without_stopping_the_program(monkeypatch, error) -> None:
    """Une page des spots qui n'arrive pas, ou un navigateur qui s'arrête, rend None sans arrêter le programme."""
    # Cas réel : sys.exit dans le thread de l'ETL arrêtait aussi les étapes suivantes, sans message.
    monkeypatch.setattr(scraper_p4n, "create_driver", MagicMock(side_effect=error))

    assert scraper_p4n.run_p4n_scraper(SAINT_PHILIBERT) is None


def test_weather_asks_open_meteo_at_the_position_of_the_city(monkeypatch) -> None:
    """La météo de Saint-Philibert est demandée à la position de sa ligne de cities (Morbihan), jamais par son nom (homonyme en Côte-d'Or)."""
    response = MagicMock()
    response.json.return_value = {"daily": {
        "time": ["2026-11-04"], "temperature_2m_max": [12], "temperature_2m_min": [5], "precipitation_sum": [0],
        "wind_speed_10m_max": [20], "weather_code": [3], "shortwave_radiation_sum": [4],
    }}
    http_get = MagicMock(return_value=response)
    monkeypatch.setattr(api_meteo.requests, "get", http_get)

    data = api_meteo.extract_weather_data(SAINT_PHILIBERT)

    params = http_get.call_args.kwargs["params"]
    assert (params["latitude"], params["longitude"]) == MORBIHAN
    assert data == [("2026-11-04", 12, 5, 0, 20, 3, 4)]
