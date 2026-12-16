"""
Les dates de mise à jour des données de l'État (api/routers/sources.py, issue #214), lues par la page des sources.
La base est remplacée : les deux lectures de sources.lu_le sont des fonctions factices.
"""
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import sources


def client_with(monkeypatch, prices_at, finess_at):
    """L'API des sources seule, avec les dates de lecture données pour les carburants et FINESS."""
    monkeypatch.setattr(sources, "prices_read_at", lambda: prices_at)
    monkeypatch.setattr(sources, "pharmacies_read_at", lambda: finess_at)
    app = FastAPI()
    app.include_router(sources.router, prefix="/api/sources")
    return TestClient(app)


def test_dates_give_the_day_of_the_last_full_read(monkeypatch):
    """La route rend le jour de la dernière lecture des prix des carburants et de FINESS, sans l'heure."""
    client = client_with(monkeypatch, datetime(2026, 12, 15, 7, 42), datetime(2026, 12, 14, 23, 5))
    response = client.get("/api/sources/dates")
    assert response.status_code == 200
    assert response.json() == {"prix_carburants": "2026-12-15", "finess": "2026-12-14"}


def test_never_read_source_has_no_date(monkeypatch):
    """Une source jamais lue (base neuve) rend None, et la page dit alors que la date est inconnue."""
    client = client_with(monkeypatch, None, None)
    assert client.get("/api/sources/dates").json() == {"prix_carburants": None, "finess": None}
