"""
Le contrôle require_vany (api/dependencies.py, issue #23) : seul un compte qui a débloqué Vany passe.

Une petite application de test porte une seule route protégée par require_vany : on l'appelle comme le
ferait le navigateur, avec le vrai cookie et de vrais jetons. Le droit lu en base est remplacé par une
réponse fixée dans chaque test : ces tests vérifient le contrôle, pas la lecture de la base.
"""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api import dependencies
from api.access import VANY, access_level
from services.authentification import AUTH_COOKIE_NAME, create_access_token, create_guest_token

ACCOUNT_TOKEN = {"user_id": 7, "username": "camille"}


@pytest.fixture
def app():
    """Une application avec une seule route, réservée aux comptes qui ont débloqué Vany."""
    app = FastAPI()

    @app.get("/chat")
    def chat(user: dict = Depends(dependencies.require_vany)):
        return {"username": user["username"]}

    return app


def call_chat(app, token: str | None = None):
    """Appelle la route protégée, avec le cookie de connexion si un jeton est donné."""
    client = TestClient(app)
    if token:
        client.cookies.set(AUTH_COOKIE_NAME, token)
    return client.get("/chat")


def test_vany_route_refuses_without_token(app):
    """Sans cookie de connexion, une route de Vany répond 401."""
    assert call_chat(app).status_code == 401


def test_vany_route_refuses_a_guest(app, monkeypatch):
    """Un invité est refusé (403) : il lui faut d'abord un compte pour débloquer Vany."""
    monkeypatch.setattr(dependencies, "has_vany_access", lambda user_id: True)
    assert call_chat(app, create_guest_token()).status_code == 403


def test_vany_route_refuses_an_account_without_the_right(app, monkeypatch):
    """Un compte connecté qui n'a pas débloqué Vany est refusé (403), quoi que dise son navigateur."""
    monkeypatch.setattr(dependencies, "has_vany_access", lambda user_id: False)
    response = call_chat(app, create_access_token(ACCOUNT_TOKEN))
    assert response.status_code == 403
    assert response.json()["detail"] == "Accès refusé : Vany n'est pas débloqué sur ce compte"


def test_vany_route_lets_an_account_with_the_right_in(app, monkeypatch):
    """Un compte qui a débloqué Vany passe (200)."""
    monkeypatch.setattr(dependencies, "has_vany_access", lambda user_id: user_id == 7)
    response = call_chat(app, create_access_token(ACCOUNT_TOKEN))
    assert response.status_code == 200
    assert response.json() == {"username": "camille"}


def test_vany_route_has_its_own_access_level(app):
    """La grille d'accès reconnaît une route protégée par require_vany, et /docs lui donne son niveau."""
    route = next(route for route in app.routes if getattr(route, "path", None) == "/chat")
    assert access_level(route) == VANY
