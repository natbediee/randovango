"""Tests du chargement de la météo : une seule prévision par ville et par jour, mise à jour quand on relit la météo."""
from contextlib import contextmanager

from etl.load import load_meteo

# Deux jours de prévisions, dans l'ordre que donne l'extraction Open-Meteo.
FORECASTS = [
    ("2026-12-07", 12.0, 6.0, 2.0, 30.0, 61, 1.5),
    ("2026-12-08", 10.0, 5.0, 0.0, 20.0, 3, 2.0),
]


class FakeCursor:
    """Un faux curseur qui retient les requêtes envoyées, sans base derrière."""
    def __init__(self):
        self.batches = []

    def executemany(self, query, rows):
        self.batches.append((query, rows))


class FakeConnection:
    """Une fausse connexion qui retient si l'enregistrement a été validé."""
    def __init__(self):
        self.cursor = FakeCursor()
        self.committed = False

    def commit(self):
        self.committed = True


def use_fake_base(monkeypatch) -> FakeConnection:
    """Branche le chargement sur une fausse connexion MySQL et la rend, pour regarder ce qui a été envoyé."""
    conn = FakeConnection()

    @contextmanager
    def open_cursor(**options):
        yield conn, conn.cursor

    monkeypatch.setattr(load_meteo.MySQLUtils, "open_cursor", open_cursor)
    return conn


def test_each_day_is_sent_once_with_its_city(monkeypatch) -> None:
    """Chaque jour de prévision part en une seule fois, avec le numéro de la ville devant, puis il est validé."""
    conn = use_fake_base(monkeypatch)
    load_meteo.load_weather_data(FORECASTS, 42)
    [(query, rows)] = conn.cursor.batches
    assert rows == [(42, *FORECASTS[0]), (42, *FORECASTS[1])]
    assert conn.committed


def test_a_known_day_is_updated_not_doubled(monkeypatch) -> None:
    """Un jour déjà en base est mis à jour avec la prévision relue, au lieu d'être ignoré ou ajouté une seconde fois."""
    conn = use_fake_base(monkeypatch)
    load_meteo.load_weather_data(FORECASTS, 42)
    [(query, rows)] = conn.cursor.batches
    assert "ON DUPLICATE KEY UPDATE" in query
    for column in ("temp_max_c", "temp_min_c", "precipitation_mm", "wind_max_kmh", "weather_code", "solar_energy_sum"):
        assert f"{column} = new.{column}" in query


def test_nothing_is_sent_without_forecasts(monkeypatch) -> None:
    """Sans prévision lue, rien n'est envoyé à la base."""
    conn = use_fake_base(monkeypatch)
    load_meteo.load_weather_data([], 42)
    assert conn.cursor.batches == []
    assert not conn.committed
