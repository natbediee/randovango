"""
L'ordre du tour météo (api/routers/step1, issue #367) : les villes des voyages pas encore finis passent d'abord,
puis les plus choisies par les voyageurs, puis les autres ; la météo d'une ville choisie se redemande sans bloquer le
serveur, et sans jamais montrer d'erreur interne au navigateur ; elle suit les dates du voyage (issue #371). Et la page des villes ne fait pas attendre les autres
requêtes pendant sa lecture en base. Ni réseau ni base : la base et l'appel météo sont remplacés.
"""
import inspect
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import rate_limit
from api.routers import step1

TODAY = date(2026, 11, 28)
CONQUET, PLOUGONVELIN, BREST, MORLAIX = ({"id": i, "name": name, "latitude": 48.0, "longitude": -4.0}
                                         for i, name in enumerate(["Le Conquet", "Plougonvelin", "Brest", "Morlaix"], 1))


def trip(plan_id, city, start_date, duration_days=3):
    """Une ligne de TRIP_CITIES_QUERY : un voyage qui passe par une ville."""
    return {"plan_id": plan_id, "city_id": city["id"], "start_date": start_date, "duration_days": duration_days}


def names(cities):
    """Les noms des villes, dans l'ordre."""
    return [city["name"] for city in cities]


def test_cities_of_coming_trips_come_first():
    """La ville d'un voyage qui n'a pas encore eu lieu passe avant toutes les autres, même plus choisies par le passé."""
    trips = [trip(1, BREST, date(2026, 6, 1)), trip(2, BREST, date(2026, 7, 1)), trip(3, MORLAIX, date(2026, 12, 5))]
    ordered = step1.order_cities_for_meteo([CONQUET, PLOUGONVELIN, BREST, MORLAIX], trips, TODAY)
    assert names(ordered) == ["Morlaix", "Brest", "Le Conquet", "Plougonvelin"]


def test_a_trip_on_its_way_still_counts_as_coming():
    """Un voyage parti il y a deux jours pour trois jours n'est pas fini : sa ville passe encore en premier."""
    ordered = step1.order_cities_for_meteo([CONQUET, PLOUGONVELIN], [trip(1, PLOUGONVELIN, date(2026, 11, 26))], TODAY)
    assert names(ordered) == ["Plougonvelin", "Le Conquet"]


def test_a_finished_trip_only_counts_as_a_choice():
    """Un voyage fini la veille ne donne plus la priorité, seulement un choix de plus pour sa ville."""
    trips = [trip(1, PLOUGONVELIN, date(2026, 11, 25)), trip(2, BREST, date(2026, 10, 1)), trip(3, BREST, date(2026, 9, 1))]
    ordered = step1.order_cities_for_meteo([CONQUET, PLOUGONVELIN, BREST], trips, TODAY)
    assert names(ordered) == ["Brest", "Plougonvelin", "Le Conquet"]


def test_cities_never_chosen_keep_the_table_order():
    """Sans aucun voyage, le tour garde l'ordre de la table des villes."""
    assert names(step1.order_cities_for_meteo([CONQUET, PLOUGONVELIN, BREST], [], TODAY)) == [
        "Le Conquet", "Plougonvelin", "Brest"]


class FakeCursor:
    """Un curseur qui rend les villes, puis les villes des voyages, dans l'ordre des requêtes."""

    def __init__(self, cities, trips):
        self.answers, self.answer = [cities, trips], None

    def execute(self, query, params=None):
        self.answer = self.answers.pop(0)

    def fetchall(self):
        return self.answer


@pytest.fixture
def weather_calls(monkeypatch):
    """Les villes dont la météo est demandée, dans l'ordre ; ni attente ni appel réel."""
    calls = []
    cursor = FakeCursor([CONQUET, PLOUGONVELIN, BREST], [trip(1, BREST, date(2026, 12, 20))])

    @contextmanager
    def open_cursor(dictionary=False, buffered=False):
        yield None, cursor

    monkeypatch.setattr(step1.MySQLUtils, "open_cursor", open_cursor)
    monkeypatch.setattr(step1, "paris_today", lambda: TODAY)
    monkeypatch.setattr(step1.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(step1, "run_meteo_etl", lambda city: calls.append(city["name"]))
    return calls


def test_the_daily_refresh_starts_with_the_cities_of_travellers(weather_calls):
    """Le rafraîchissement quotidien demande d'abord la météo de Brest, ville d'un voyage de décembre, puis les autres."""
    step1.refresh_all_cities_meteo_background()
    assert weather_calls == ["Brest", "Le Conquet", "Plougonvelin"]
    assert step1.meteo_refresh_in_progress is False


def test_the_weather_of_a_chosen_city_does_not_hold_the_server():
    """La route de la météo du voyage est une route « def » : les autres pages répondent pendant qu'elle attend Open-Meteo."""
    assert not inspect.iscoroutinefunction(step1.get_trip_meteo)


class CityCursor:
    """Le curseur de trip-meteo : la ville demandée (fetchone)."""

    def __init__(self, city):
        self.city = city

    def execute(self, query, params=None):
        pass

    def fetchone(self):
        return self.city


def trip_meteo_client(monkeypatch, open_cursor):
    """La vraie route trip-meteo, avec une base remplacée, un jour fixe et un journal muet."""
    monkeypatch.setattr(step1.MySQLUtils, "open_cursor", open_cursor)
    monkeypatch.setattr(step1, "logger", MagicMock())
    monkeypatch.setattr(step1, "paris_today", lambda: TODAY)
    app = FastAPI()
    rate_limit.add_rate_limit(app)
    app.include_router(step1.router, prefix="/api/step1")
    return TestClient(app)


def city_cursor(city):
    """Une base qui rend cette ville."""
    @contextmanager
    def open_cursor(dictionary=False, buffered=False):
        yield None, CityCursor(city)
    return open_cursor


TRIP_URL = "/api/step1/trip-meteo/2?start_date=2026-12-01&end_date=2026-12-04"


def test_the_trip_weather_follows_the_trip_dates(monkeypatch):
    """Un départ le 1er décembre à Plougonvelin demande la météo du 1er au 4 décembre, et chaque jour arrive prêt à afficher (essai du 28 novembre 2026)."""
    asked = []

    def trip_meteo(city, first, last, today):
        asked.append((city["name"], first, last, today))
        return [{"date": date(2026, 12, 1), "temp_max": 12, "temp_min": 5, "weather_code": 3, "picto": "cloud",
                 "precipitation_sum": 0, "wind_speed_max": 20, "kind": "forecast"}]

    monkeypatch.setattr(step1, "trip_meteo", trip_meteo)
    answer = trip_meteo_client(monkeypatch, city_cursor(PLOUGONVELIN)).get(TRIP_URL).json()

    assert asked == [("Plougonvelin", date(2026, 12, 1), date(2026, 12, 4), TODAY)]
    assert answer["meteo"][0]["day_label"] == "Mardi 1 déc" and answer["meteo"][0]["kind_label"] is None


def test_a_trip_weather_of_more_than_seven_days_is_refused(monkeypatch):
    """Une demande de météo sur plus de 7 jours, ou à l'envers, répond 422 sans lire la base ni Open-Meteo."""
    monkeypatch.setattr(step1, "trip_meteo", MagicMock(side_effect=AssertionError("Open-Meteo appelé")))
    client = trip_meteo_client(monkeypatch, city_cursor(PLOUGONVELIN))

    too_long = client.get("/api/step1/trip-meteo/2?start_date=2026-12-01&end_date=2026-12-08")
    backwards = client.get("/api/step1/trip-meteo/2?start_date=2026-12-04&end_date=2026-12-01")

    assert too_long.status_code == backwards.status_code == 422


def test_the_weather_of_an_unknown_city_is_not_found(monkeypatch):
    """Une ville qui n'existe pas répond 404, sans appeler Open-Meteo."""
    monkeypatch.setattr(step1, "trip_meteo", MagicMock(side_effect=AssertionError("Open-Meteo appelé")))

    assert trip_meteo_client(monkeypatch, city_cursor(None)).get(TRIP_URL).status_code == 404


def test_a_failed_trip_weather_does_not_show_the_internal_error(monkeypatch):
    """Une demande de météo qui plante répond 500 avec un message simple, sans le texte de l'erreur (issue #213)."""
    @contextmanager
    def open_cursor(dictionary=False, buffered=False):
        raise RuntimeError("Access denied for user 'root'@'db_randovango'")
        yield

    response = trip_meteo_client(monkeypatch, open_cursor).get(TRIP_URL)

    assert response.status_code == 500
    assert response.json() == {"detail": step1.METEO_REFRESH_FAILED_MESSAGE}


def test_the_trip_weather_is_capped(monkeypatch):
    """Au-delà de 30 demandes de météo en une heure, la réponse est 429 avec un message clair, et Open-Meteo n'est plus appelé (issue #213)."""
    calls = []
    monkeypatch.setattr(step1, "trip_meteo", lambda *args: calls.append(args) or [])
    client = trip_meteo_client(monkeypatch, city_cursor(PLOUGONVELIN))

    statuses = [client.get(TRIP_URL).status_code for _ in range(31)]

    assert statuses == [200] * 30 + [429]
    assert len(calls) == 30
    assert client.get(TRIP_URL).json() == {"detail": rate_limit.METEO_REFRESH_MESSAGE}


SLOW_READ_SECONDS = 0.5


@pytest.fixture
def slow_cities_client(monkeypatch):
    """La vraie route /cities, sur une base remplacée qui met une demi-seconde à répondre, comme une vraie lecture."""
    class CitiesCursor:
        def execute(self, query, params=None):
            pass

        def fetchone(self):
            return {"count": 1}   # la météo de J+6 est déjà en base : aucun tour météo ne part

    @contextmanager
    def open_cursor(dictionary=False, buffered=False):
        time.sleep(SLOW_READ_SECONDS)   # une lecture bloquante, qui ne rend pas la main au serveur
        yield None, CitiesCursor()

    monkeypatch.setattr(step1.MySQLUtils, "open_cursor", open_cursor)
    monkeypatch.setattr(step1, "load_communes", lambda cursor: [])
    monkeypatch.setattr(step1, "get_all_city_stats", lambda cursor, cities, distance_km: {})
    monkeypatch.setattr(step1, "start_fuel_prices_refresh", lambda: False)
    monkeypatch.setattr(step1, "start_pharmacies_refresh", lambda: False)
    app = FastAPI()
    app.include_router(step1.router, prefix="/api/step1")
    # « with » : un seul serveur pour toutes les requêtes du test, comme uvicorn.
    with TestClient(app) as client:
        yield client


def test_two_travellers_opening_the_cities_do_not_wait_for_each_other(slow_cities_client):
    """Deux voyageurs qui ouvrent la page des villes en même temps sont servis ensemble, pas l'un après l'autre (1,2 s par lecture le 27 novembre 2026)."""
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: slow_cities_client.get("/api/step1/cities").status_code, range(2)))
    elapsed = time.monotonic() - start

    assert statuses == [200, 200]
    assert elapsed < 2 * SLOW_READ_SECONDS
