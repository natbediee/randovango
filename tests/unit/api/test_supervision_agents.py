"""
Les routes de l'onglet Agents (api/routers/supervision_agents.py, issue #260). Le routeur est le vrai ; le service est
remplacé : on regarde ce que la route transmet et ce qu'elle refuse. Les refus 401 et 403 sont dans la grille
(tests/functional/test_api_access.py) et dans features/supervision_droits.feature.
"""
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dependencies import require_admin
from api.routers import supervision_agents

KNOWN = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def api(monkeypatch):
    """Un client des routes de l'onglet Agents, connecté en admin ; asked note les fichiers et les filtres demandés."""
    state = SimpleNamespace(asked=[])

    def get_found(passage_id):
        state.asked.append(passage_id)
        return None if passage_id not in (None, KNOWN) else {"fichier": {"passage_id": passage_id or KNOWN}}

    monkeypatch.setattr(supervision_agents.agents_found, "get_found", get_found)
    monkeypatch.setattr(supervision_agents.agents_cost, "get_cost", lambda **filters: state.asked.append(filters) or {})
    monkeypatch.setattr(supervision_agents.agents_passages, "list_service_passages",
                        lambda limit, chain=None, city=None: state.asked.append(
                            {"limite": limit, "chaine": chain, "ville": city}) or {"derniers": []})
    app = FastAPI()
    app.include_router(supervision_agents.router, prefix="/api/supervision")
    app.dependency_overrides[require_admin] = lambda: {"username": "camille"}
    state.client = TestClient(app)
    return state


def test_without_a_file_the_view_opens_on_the_latest(api):
    """Sans fichier choisi, « Ce qu'ils ont trouvé » s'ouvre sur le dernier fichier exécuté."""
    response = api.client.get("/api/supervision/agents/found")
    assert response.status_code == 200
    assert api.asked == [None]


def test_a_chosen_file_is_passed_to_the_service(api):
    """Un fichier choisi dans le menu (ville et date) est celui que le service lit."""
    response = api.client.get(f"/api/supervision/agents/found?passage_id={KNOWN}")
    assert response.json()["fichier"]["passage_id"] == KNOWN


def test_an_unknown_file_is_refused_with_404(api):
    """Un fichier qui n'existe pas est refusé (404), avec un message en français."""
    response = api.client.get("/api/supervision/agents/found?passage_id=inconnu")
    assert response.status_code == 404
    assert response.json()["detail"] == "Ce fichier exécuté n'existe pas."


def test_the_cost_view_without_filters_covers_everything(api):
    """Sans filtre, « Ce qu'ils ont coûté » porte sur tous les appels depuis le début."""
    response = api.client.get("/api/supervision/agents/cost")
    assert response.status_code == 200
    assert api.asked == [{"jour": None, "depuis": None, "passage_id": None, "famille": None, "agent": None, "city_id": None}]


def test_the_cost_filters_are_passed_to_the_service(api):
    """Le jour, la famille et la ville choisis sont ceux que le service applique."""
    api.client.get("/api/supervision/agents/cost?jour=2026-12-01&famille=spots&ville=7")
    assert api.asked == [{"jour": date(2026, 12, 1), "depuis": None, "passage_id": None, "famille": "spots", "agent": None, "city_id": 7}]


def test_an_unknown_family_is_refused(api):
    """Une famille d'agents qui n'existe pas est refusée (422), avec un message en français."""
    response = api.client.get("/api/supervision/agents/cost?famille=inconnue")
    assert response.status_code == 422
    assert response.json()["detail"] == "Famille d'agents inconnue : inconnue."


def test_service_passages_take_their_limit(api):
    """La vue « Passages » demande le nombre de derniers passages voulu, toutes chaînes sans filtre."""
    response = api.client.get("/api/supervision/agents/passages?limite=40")
    assert (response.json(), api.asked[-1]) == ({"derniers": []}, {"limite": 40, "chaine": None, "ville": None})


def test_service_passages_take_the_chain_filter(api):
    """Le filtre « Chaîne » de la page arrive jusqu'à la lecture des derniers passages."""
    api.client.get("/api/supervision/agents/passages?limite=20&chaine=pepites")
    assert api.asked[-1] == {"limite": 20, "chaine": "pepites", "ville": None}


def test_service_passages_take_the_city_filter(api):
    """L'onglet Villes demande les passages de la ville ouverte, par son identifiant."""
    api.client.get("/api/supervision/agents/passages?limite=100&ville=622")
    assert api.asked[-1] == {"limite": 100, "chaine": None, "ville": 622}


def test_an_unknown_chain_filter_is_refused_with_422(api, monkeypatch):
    """Une chaîne inconnue dans le filtre est refusée (422), avec son message en français."""
    def unknown(limit, chain=None, city=None):
        raise ValueError("Chaîne inconnue : boulangeries")
    monkeypatch.setattr(supervision_agents.agents_passages, "list_service_passages", unknown)
    response = api.client.get("/api/supervision/agents/passages?chaine=boulangeries")
    assert response.status_code == 422 and "Chaîne inconnue" in response.json()["detail"]
