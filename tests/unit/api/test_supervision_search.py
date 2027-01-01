"""
Les routes de recherche (/search/…) et la fiche d'un service (/services/{poi_id}) répondent à un admin (carte #186).

Les routeurs sont les vrais ; l'admin connecté et les services sont remplacés : on regarde ce que la route transmet au
service et ce qu'elle refuse. Les refus 401 / 403 sont testés à part (tests/functional/test_api_access.py et
supervision_droits.feature).
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dependencies import require_admin
from api.routers import supervision_search, supervision_sheets


@pytest.fixture
def client(monkeypatch):
    """Un client connecté en admin dont les recherches rendent ce qu'on leur a demandé, pour lire les filtres reçus."""
    monkeypatch.setattr(supervision_search.services_edit, "search", lambda *args: {"services": list(args)})
    monkeypatch.setattr(supervision_search.spots_edit, "search",
                        lambda *args, spot_id=None: {"spots": [*args, spot_id]})
    monkeypatch.setattr(supervision_search.pepites_search, "search", lambda *args: {"pepites": list(args)})
    app = FastAPI()
    app.include_router(supervision_search.router, prefix="/api/supervision")
    app.include_router(supervision_sheets.router, prefix="/api/supervision")
    app.dependency_overrides[require_admin] = lambda: {"username": "camille"}
    return TestClient(app)


def test_the_service_search_passes_its_filters(client):
    """Les crêperies de Guilvinec, commune d'adresse sans ville de l'appli : filtres transmis, les vides comptent absents."""
    response = client.get("/api/supervision/search/services?service=restauration&type=Crêperie&nom=&commune=Guilvinec")
    assert response.status_code == 200
    assert response.json() == {"services": [None, "restauration", "Crêperie", None, "Guilvinec", 1, None]}


def test_the_service_search_passes_the_page(client):
    """La page 3 de toutes les boulangeries : le numéro de page arrive au service."""
    response = client.get("/api/supervision/search/services?service=commerce&type=Boulangerie&page=3")
    assert response.json() == {"services": [None, "commerce", "Boulangerie", None, None, 3, None]}


def test_the_service_search_passes_the_number_of_one_service(client):
    """Le service ouvert depuis « Décisions passées » est demandé par son numéro : plusieurs portent le même nom."""
    response = client.get("/api/supervision/search/services?numero=32498")
    assert response.json() == {"services": [None, None, None, None, None, 1, 32498]}


def test_the_spot_search_passes_the_city_and_the_name(client):
    """Les spots du Conquet dont le nom contient « port » : la ville et le nom arrivent au service."""
    response = client.get("/api/supervision/search/spots?ville=12&nom=port")
    assert response.status_code == 200
    assert response.json() == {"spots": [12, "port", None, None]}


def test_the_spot_search_passes_a_commune_outside_the_app(client):
    """Une commune choisie dans « À trancher », sans ville de l'appli, arrive à la recherche de « Tous les spots »."""
    response = client.get("/api/supervision/search/spots?commune=Guilvinec")
    assert response.json() == {"spots": [None, None, "Guilvinec", None]}


def test_the_spot_search_passes_the_number_of_a_past_decision(client):
    """Le lien d'une décision passée demande un seul spot, par son numéro."""
    assert client.get("/api/supervision/search/spots?numero=1368").json() == {"spots": [None, None, None, 1368]}


def test_the_pepite_search_passes_its_filters(client):
    """Les marchés terminés du Conquet, page 2 : chaque filtre arrive au service."""
    response = client.get("/api/supervision/search/pepites?ville=33&categorie=marche&etat=terminees&nom=port&page=2")
    assert response.status_code == 200
    assert response.json() == {"pepites": [33, None, "marche", "terminees", "port", 2]}


def test_the_pepite_search_opens_on_what_is_not_over(client):
    """Sans filtre, ou avec des filtres vides, la route demande toutes les pépites qui ne sont pas terminées."""
    response = client.get("/api/supervision/search/pepites?commune=&categorie=&etat=&nom=")
    assert response.json() == {"pepites": [None, None, None, "en_cours", None, 1]}


def test_an_unknown_category_of_pepite_answers_422(monkeypatch, client):
    """Une catégorie de pépite qui n'existe pas répond 422 avec son motif."""
    def refuse(*args):
        raise ValueError("Catégorie inconnue : restaurant")
    monkeypatch.setattr(supervision_search.pepites_search, "search", refuse)
    response = client.get("/api/supervision/search/pepites?categorie=restaurant")
    assert (response.status_code, response.json()["detail"]) == (422, "Catégorie inconnue : restaurant")


def test_a_refused_search_answers_422(monkeypatch, client):
    """Une recherche que le service refuse (ni ville ni nom) répond 422 avec son message."""
    def refuse(*args):
        raise ValueError("Choisis une ville ou tape un nom")
    monkeypatch.setattr(supervision_search.services_edit, "search", refuse)
    response = client.get("/api/supervision/search/services")
    assert response.status_code == 422
    assert response.json()["detail"] == "Choisis une ville ou tape un nom"


def test_the_sheet_of_a_service_answers_an_admin(monkeypatch, client):
    """La fiche de la Cave de Keruzas (n° 32498) : ce que voit le voyageur, pour la corriger."""
    monkeypatch.setattr(supervision_sheets.services_edit, "get_sheet", lambda poi_id: {"poi_id": poi_id})
    response = client.get("/api/supervision/services/32498")
    assert response.status_code == 200
    assert response.json() == {"poi_id": 32498}


def test_the_sheet_of_an_unknown_service_answers_404(monkeypatch, client):
    """Un service qui n'existe plus : 404, avec le message du service."""
    def unknown(poi_id):
        raise ValueError("Lieu inconnu")
    monkeypatch.setattr(supervision_sheets.services_edit, "get_sheet", unknown)
    response = client.get("/api/supervision/services/1")
    assert response.status_code == 404
