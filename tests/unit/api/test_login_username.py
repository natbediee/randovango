"""
L'identifiant de connexion se lit sans majuscules ni espaces autour (issue #576).

La base des comptes est une base de test neuve, avec la vraie structure (users_db, tests/conftest.py) : c'est la
vraie requête de get_user_by_username qui cherche le compte. Le mot de passe et les plafonds sont aussi les vrais.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from passlib.hash import bcrypt

from api import rate_limit
from api.routers import auth
from services import refresh_sessions

PASSWORD = "bon-mot-de-passe"
# Les façons d'écrire « admin » qui doivent toutes désigner le même compte.
SPELLINGS = ["admin", "Admin", "ADMIN", "  admin  ", " Admin "]


@pytest.fixture
def client(users_db, monkeypatch):
    """L'API de connexion seule, sur une base de test qui contient les comptes « admin », « Camille » et « ÉVA »."""
    password_hash = bcrypt.hash(PASSWORD)
    with users_db() as conn:
        conn.executemany("INSERT INTO users(id, username, password_hash) VALUES (?, ?, ?)",
                         [(1, "admin", password_hash), (7, "Camille", password_hash), (8, "ÉVA", password_hash)])
    monkeypatch.setattr(refresh_sessions, "connect", users_db)
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")
    return TestClient(app)


def login(client, username, password=PASSWORD):
    """Un essai de connexion avec cet identifiant, tel qu'il est tapé."""
    return client.post("/api/auth/login", json={"username": username, "password": password})


@pytest.mark.parametrize("username", SPELLINGS)
def test_login_ignores_case_and_spaces(client, username):
    """« Admin », « ADMIN » ou «  admin  » connectent le compte admin : un clavier avait mis l'identifiant en majuscules."""
    response = login(client, username)
    assert response.status_code == 200
    assert response.json()["user"]["username"] == "admin"


def test_account_stored_with_a_capital_is_found(client):
    """Un compte rangé en base avec une majuscule (« Camille ») se connecte aussi en tapant « camille »."""
    response = login(client, "camille")
    assert response.status_code == 200
    assert response.json()["user"]["username"] == "Camille"


def test_account_with_a_capital_accent_is_found(client):
    """Un compte « ÉVA » se connecte avec son nom exact : SQLite ne met pas « É » en minuscule, Python si."""
    assert login(client, "ÉVA").status_code == 200


@pytest.mark.parametrize("username", SPELLINGS + ["inconnu", "INCONNU"])
def test_wrong_password_gets_the_same_message(client, username):
    """Un mauvais mot de passe reçoit le même refus, que le compte existe ou non et quelle que soit l'écriture."""
    response = login(client, username, password="faux")
    assert response.status_code == 401
    assert response.json() == {"success": False, "message": auth.LOGIN_FAILED_MESSAGE}


def test_all_spellings_share_the_failure_cap(client):
    """Cinq échecs avec cinq écritures du même identifiant bloquent le compte : le plafond n'a pas changé."""
    statuses = [login(client, username, password="faux").status_code for username in SPELLINGS]
    assert statuses == [401] * 5
    response = login(client, "admin")
    assert response.status_code == 429
    assert response.json() == {"detail": rate_limit.LOGIN_FAILURES_MESSAGE}
