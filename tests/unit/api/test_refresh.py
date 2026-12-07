"""
Jetons de rafraîchissement et fin de session des comptes (issue #62) : api/routers/auth.py (login, refresh, logout)
et services/refresh_sessions.py.

La base des comptes est une vraie base SQLite en mémoire, avec la structure de db_init/db_users.py. Les jetons,
les cookies et leur signature sont les vrais. L'horloge est remplacée, pour avancer de 30 minutes ou de 12 heures
sans attendre.
"""
import importlib
import sqlite3
from datetime import timedelta

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from passlib.hash import bcrypt

from api import dependencies
from api.routers import auth
from services import authentification, refresh_sessions
from services.authentification import AUTH_COOKIE_NAME, REFRESH_COOKIE_NAME

PASSWORD = "bon-mot-de-passe"
SEED_VARIABLES = ("SEED_ADMIN_PASSWORD", "SEED_CONTRIBUTOR1_PASSWORD", "SEED_USER1_PASSWORD", "SEED_CONTRIBUTOR2_PASSWORD")


class Clock:
    """
    Une horloge qu'on avance à la main : elle remplace now_utc partout où les sessions lisent l'heure.
    Elle part de l'heure réelle : la signature des jetons vérifie leur expiration avec la vraie horloge.
    """

    def __init__(self):
        self.now = refresh_sessions.now_utc()

    def advance(self, **duration):
        self.now += timedelta(**duration)


@pytest.fixture
def clock(monkeypatch):
    """L'heure des sessions, qui n'avance que sur demande."""
    current = Clock()
    monkeypatch.setattr(refresh_sessions, "now_utc", lambda: current.now)
    monkeypatch.setattr(auth, "now_utc", lambda: current.now)
    return current


@pytest.fixture
def conn(monkeypatch):
    """
    Une base des comptes en mémoire, avec la vraie structure, et trois comptes : camille (admin),
    lou (voyageur, rôle user) et sam (désactivé). check_same_thread=False : FastAPI sert les routes « def »
    dans un autre fil que celui du test.
    """
    for name in SEED_VARIABLES:
        monkeypatch.setenv(name, "mot-de-passe-de-test")
    db_users = importlib.import_module("db_init.db_users")
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.executescript(db_users.DDL)
    password_hash = bcrypt.hash(PASSWORD)
    connection.executemany(
        "INSERT INTO users(id, username, password_hash, is_active) VALUES (?, ?, ?, ?)",
        [(7, "camille", password_hash, 1), (8, "lou", password_hash, 1), (9, "sam", password_hash, 1)],
    )
    connection.executemany("INSERT INTO roles(id, name) VALUES (?, ?)", [(1, "admin"), (2, "user")])
    connection.executemany("INSERT INTO user_role(user_id, role_id) VALUES (?, ?)", [(7, 1), (8, 2), (9, 2)])
    connection.commit()
    monkeypatch.setattr(authentification, "connect", lambda: connection)
    monkeypatch.setattr(refresh_sessions, "connect", lambda: connection)
    return connection


@pytest.fixture
def client(conn, clock, monkeypatch):
    """L'API de connexion seule, en HTTP (cookies non « Secure », comme sur le poste de développement)."""
    monkeypatch.setenv("COOKIE_SECURE", "0")
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")
    return TestClient(app)


def login(client, username="camille"):
    """Connecte un compte ; ses deux cookies restent dans le client, comme dans un navigateur."""
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200
    return response


def refresh_cookie(client) -> str:
    """Le jeton de rafraîchissement que garde le client (le navigateur)."""
    return client.cookies.get(REFRESH_COOKIE_NAME)


def present_refresh_token(client, token: str):
    """Présente un jeton de rafraîchissement choisi, comme le ferait quelqu'un qui l'a copié."""
    client.cookies.clear()
    client.cookies.set(REFRESH_COOKIE_NAME, token)
    return client.post("/api/auth/refresh")


def test_login_sets_a_short_access_token_and_a_refresh_token(client):
    """La connexion pose un jeton d'accès de 15 minutes, et un jeton de rafraîchissement httpOnly réservé à /api/auth."""
    cookies = login(client).headers.get_list("set-cookie")
    access = next(c.lower() for c in cookies if c.startswith(AUTH_COOKIE_NAME + "="))
    refresh = next(c.lower() for c in cookies if c.startswith(REFRESH_COOKIE_NAME + "="))
    assert "max-age=900" in access
    assert "httponly" in refresh
    assert "path=/api/auth" in refresh
    assert f"max-age={12 * 3600}" in refresh


def test_refresh_token_is_never_stored_in_clear(client, conn):
    """La base garde l'empreinte du jeton de rafraîchissement, jamais le jeton : une base copiée n'ouvre aucune session."""
    login(client)
    stored = conn.execute("SELECT token_hash FROM refresh_sessions").fetchone()[0]
    assert stored != refresh_cookie(client)
    assert stored == refresh_sessions.token_fingerprint(refresh_cookie(client))


def test_refresh_gives_new_tokens(client, clock):
    """Après 15 minutes, le renouvellement donne un nouveau jeton d'accès et remplace le jeton de rafraîchissement."""
    login(client)
    first_refresh = refresh_cookie(client)
    clock.advance(minutes=16)
    response = client.post("/api/auth/refresh")
    assert response.status_code == 200
    assert response.json()["user"] == {"id": 7, "username": "camille", "roles": ["admin"]}
    assert client.cookies.get(AUTH_COOKIE_NAME)
    assert refresh_cookie(client) != first_refresh


def test_reused_refresh_token_closes_the_session(client, clock):
    """Un ancien jeton de rafraîchissement présenté après la rotation (vol probable) ferme la session, même pour le jeton en cours."""
    login(client)
    stolen = refresh_cookie(client)
    clock.advance(minutes=16)
    client.post("/api/auth/refresh")
    current = refresh_cookie(client)
    assert present_refresh_token(client, stolen).status_code == 401
    assert present_refresh_token(client, current).status_code == 401


def test_admin_session_ends_after_30_minutes_idle(client, clock):
    """Un admin inactif depuis 30 minutes doit se reconnecter : il change ce que voient tous les voyageurs."""
    login(client, "camille")
    clock.advance(minutes=30)
    assert client.post("/api/auth/refresh").status_code == 401


def test_traveller_session_survives_one_hour_idle(client, clock):
    """Un voyageur qui revient après une heure de pause retrouve sa session sans se reconnecter."""
    login(client, "lou")
    clock.advance(hours=1)
    assert client.post("/api/auth/refresh").status_code == 200


def test_traveller_session_ends_after_two_hours_idle(client, clock):
    """Un voyageur inactif depuis 2 heures doit se reconnecter."""
    login(client, "lou")
    clock.advance(hours=2)
    assert client.post("/api/auth/refresh").status_code == 401


def test_session_ends_twelve_hours_after_login(client, clock):
    """Même actif sans pause, un compte doit se reconnecter 12 heures après la connexion."""
    login(client, "lou")
    for _ in range(11 * 4 + 3):   # un renouvellement toutes les 15 minutes, jusqu'à 11 h 45
        clock.advance(minutes=15)
        assert client.post("/api/auth/refresh").status_code == 200
    clock.advance(minutes=15)
    assert client.post("/api/auth/refresh").status_code == 401


def test_refused_refresh_clears_both_cookies(client, clock):
    """Une session finie efface les deux cookies : le front sait qu'il faut se reconnecter."""
    login(client)
    clock.advance(hours=1)
    cookies = " ".join(client.post("/api/auth/refresh").headers.get_list("set-cookie")).lower()
    assert f"{AUTH_COOKIE_NAME}=" in cookies
    assert f"{REFRESH_COOKIE_NAME}=" in cookies
    assert cookies.count("max-age=0") == 2


def test_logout_closes_the_session(client):
    """Après la déconnexion, un jeton de rafraîchissement copié avant ne rouvre pas la session."""
    login(client)
    copied = refresh_cookie(client)
    client.post("/api/auth/logout")
    assert present_refresh_token(client, copied).status_code == 401


def test_deactivated_account_cannot_refresh(client, conn, clock):
    """Un compte désactivé après sa connexion ne peut plus renouveler sa session."""
    login(client, "sam")
    conn.execute("UPDATE users SET is_active = 0 WHERE id = 9")
    conn.commit()
    clock.advance(minutes=16)
    assert client.post("/api/auth/refresh").status_code == 401


def test_refresh_without_cookie_is_refused(client):
    """Sans jeton de rafraîchissement, le renouvellement est refusé : un invité n'a pas de session à renouveler."""
    assert client.post("/api/auth/refresh").status_code == 401


def test_access_token_cannot_be_used_as_refresh_token(client):
    """Un jeton d'accès présenté comme jeton de rafraîchissement est refusé."""
    login(client)
    access = client.cookies.get(AUTH_COOKIE_NAME)
    assert present_refresh_token(client, access).status_code == 401


def test_refresh_token_opens_no_api_route(client):
    """Un jeton de rafraîchissement posé dans le cookie d'accès n'ouvre aucune route de l'API."""
    login(client)
    with pytest.raises(HTTPException) as error:
        dependencies.get_current_traveller(refresh_cookie(client))
    assert error.value.status_code == 401
