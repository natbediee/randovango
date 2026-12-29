"""
La route qui situe une commune absente de l'application (GET /api/step1/commune). Ni réseau ni base : la recherche
elle-même est testée dans tests/unit/utils/test_find_commune_by_name.py.
"""
import inspect

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import rate_limit
from api.routers import step1

COLLIOURE = {"name": "Collioure", "department": "Pyrénées-Orientales", "latitude": 42.5186, "longitude": 3.0759}


@pytest.fixture
def client(monkeypatch):
    """La vraie route, avec une recherche qui ne connaît que « coulioure »."""
    monkeypatch.setattr(step1, "find_commune_by_name", lambda name: COLLIOURE if name == "coulioure" else None)
    app = FastAPI()
    rate_limit.add_rate_limit(app)
    app.include_router(step1.router, prefix="/api/step1")
    return TestClient(app)


def test_the_commune_is_returned(client):
    """« coulioure » répond Collioure et sa position."""
    assert client.get("/api/step1/commune", params={"name": "coulioure"}).json() == COLLIOURE


def test_an_unknown_commune_answers_null(client):
    """Un nom inconnu, ou un service de l'État en panne, répond `null` et non une erreur."""
    response = client.get("/api/step1/commune", params={"name": "bilbao"})
    assert response.status_code == 200 and response.json() is None


def test_a_name_too_short_or_too_long_is_refused(client):
    """Un nom de moins de 3 lettres ou de plus de 100 est refusé, sans interroger l'État."""
    for name in ("co", "c" * 101):
        assert client.get("/api/step1/commune", params={"name": name}).status_code == 422


def test_the_route_does_not_block_the_other_pages():
    """La route est une route « def » : les autres pages répondent pendant qu'elle attend le service de l'État."""
    assert not inspect.iscoroutinefunction(step1.get_commune)
