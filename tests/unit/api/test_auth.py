"""
Connexion et déconnexion (api/routers/auth.py, carte #24) : le jeton part dans un cookie
httpOnly, jamais dans le JSON que lit le JavaScript du front.

Les comptes et le journal des connexions (SQLite) sont remplacés ; le mot de passe, le jeton
et le cookie sont les vrais. Et une connexion ne fait pas attendre les autres requêtes (issue #384).
"""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from passlib.hash import bcrypt

from api.routers import auth
from services import refresh_sessions

PASSWORD = "bon-mot-de-passe"
# Une ligne de la table users : id, username, password_hash, is_active.
ACCOUNT = (7, "camille", bcrypt.hash(PASSWORD), 1)


def fake_open_session(user_id):
    """Une session ouverte sans base des comptes : les sessions sont testées à part (test_refresh.py)."""
    return "jeton-de-rafraichissement", refresh_sessions.now_utc()


@pytest.fixture
def client(monkeypatch):
    """L'API de connexion seule, avec un compte « camille » admin."""
    monkeypatch.setattr(auth, "get_user_by_username", lambda username: ACCOUNT if username == "camille" else None)
    monkeypatch.setattr(auth, "get_roles_for_user", lambda user_id: {"admin"})
    monkeypatch.setattr(auth, "insert_auth_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(auth, "open_session", fake_open_session)
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")
    return TestClient(app)


def login(client, password=PASSWORD):
    return client.post("/api/auth/login", json={"username": "camille", "password": password})


def test_login_puts_the_token_in_an_httponly_cookie(client):
    """La connexion pose le jeton dans un cookie que le JavaScript ne peut pas lire (httpOnly), réservé à l'API."""
    cookie = login(client).headers["set-cookie"].lower()
    assert cookie.startswith("access_token=")
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/api" in cookie


def test_login_answer_has_no_token(client):
    """Le JSON de la connexion donne le nom, les rôles et l'heure de fin, mais plus le jeton, qui finissait dans le localStorage."""
    body = login(client).json()
    assert body["user"] == {"id": 7, "username": "camille", "roles": ["admin"]}
    assert "expires_at" in body
    assert "token" not in body


def test_login_journal_holds_no_token(client, monkeypatch):
    """La connexion est notée dans auth_log sans le jeton : avant la carte #61, il y était écrit en clair."""
    journal = []
    monkeypatch.setattr(auth, "insert_auth_log", lambda *args, **kwargs: journal.append((args, kwargs)))
    token = login(client).cookies["access_token"]
    assert len(journal) == 1
    assert token not in str(journal)


def test_login_journal_keeps_the_address_sent_by_nginx(client, monkeypatch):
    """La connexion est notée avec l'adresse du visiteur que nginx transmet dans X-Real-IP (issue #281)."""
    journal = []
    monkeypatch.setattr(auth, "insert_auth_log", lambda *args, **kwargs: journal.append(kwargs))
    client.post("/api/auth/login", json={"username": "camille", "password": PASSWORD}, headers={"X-Real-IP": "203.0.113.5"})
    assert journal == [{"ip_address": "203.0.113.5"}]


def test_wrong_password_sets_no_cookie(client):
    """Un mauvais mot de passe reçoit 401, sans cookie."""
    response = login(client, password="faux")
    assert response.status_code == 401
    assert "set-cookie" not in response.headers


def test_unknown_account_and_wrong_password_get_the_same_answer(client):
    """Un compte inconnu et un mauvais mot de passe reçoivent le même 401 et le même message (issue #282)."""
    wrong_password = login(client, password="faux")
    unknown_account = client.post("/api/auth/login", json={"username": "inconnu", "password": "faux"})
    assert wrong_password.status_code == unknown_account.status_code == 401
    assert wrong_password.json() == unknown_account.json()
    assert unknown_account.json()["message"] == "Identifiant ou mot de passe invalide"


def test_unknown_account_still_checks_a_password(client, monkeypatch):
    """Pour un compte inconnu, bcrypt vérifie quand même un mot de passe : la réponse ne vient pas plus vite (issue #282)."""
    checked_hashes = []
    real_verify = auth.bcrypt.verify
    monkeypatch.setattr(auth.bcrypt, "verify", lambda secret, hashed: checked_hashes.append(hashed) or real_verify(secret, hashed))
    response = client.post("/api/auth/login", json={"username": "inconnu", "password": "aucun-compte"})
    assert response.status_code == 401
    assert checked_hashes == [auth.UNKNOWN_ACCOUNT_HASH]


def test_cookie_is_secure_by_default(client, monkeypatch):
    """Par défaut, le cookie ne part qu'en HTTPS (préprod, prod)."""
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    assert "secure" in login(client).headers["set-cookie"].lower()


def test_cookie_can_travel_over_http_in_development(client, monkeypatch):
    """COOKIE_SECURE=0 laisse passer le cookie en HTTP, pour le poste de développement (Safari sur http://localhost)."""
    monkeypatch.setenv("COOKIE_SECURE", "0")
    assert "secure" not in login(client).headers["set-cookie"].lower()


def test_guest_session_puts_a_guest_token_in_the_cookie(client):
    """Un voyageur sans compte reçoit un jeton invité dans le même cookie httpOnly, valable 30 jours."""
    response = client.post("/api/auth/guest")
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith("access_token=")
    assert "httponly" in cookie
    assert f"max-age={30 * 24 * 3600}" in cookie
    assert "token" not in response.json()


def test_logout_clears_the_cookie(client):
    """La déconnexion efface le cookie : seul le serveur le peut, le JavaScript ne le voit pas."""
    cookie = client.post("/api/auth/logout").headers["set-cookie"].lower()
    assert cookie.startswith('access_token=""') or cookie.startswith("access_token=;")
    assert "max-age=0" in cookie
    assert "path=/api" in cookie


SLOW_ACCOUNT_SECONDS = 0.5


@pytest.fixture
def slow_login_client(monkeypatch):
    """La vraie route de connexion, sur une base des comptes remplacée qui met une demi-seconde à répondre."""
    def get_user_by_username(username):
        time.sleep(SLOW_ACCOUNT_SECONDS)   # une lecture bloquante, qui ne rend pas la main au serveur
        return ACCOUNT if username == "camille" else None

    monkeypatch.setattr(auth, "get_user_by_username", get_user_by_username)
    monkeypatch.setattr(auth, "get_roles_for_user", lambda user_id: {"admin"})
    monkeypatch.setattr(auth, "insert_auth_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(auth, "open_session", fake_open_session)
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")
    # « with » : un seul serveur pour toutes les requêtes du test, comme uvicorn.
    with TestClient(app) as client:
        yield client


def test_two_logins_at_the_same_time_do_not_wait_for_each_other(slow_login_client):
    """Deux connexions lancées ensemble sont servies ensemble, pas l'une après l'autre, et chacune reçoit son cookie."""
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: login(slow_login_client), range(2)))
    elapsed = time.monotonic() - start

    assert [response.status_code for response in responses] == [200, 200]
    assert all(response.headers["set-cookie"].startswith("access_token=") for response in responses)
    assert elapsed < 2 * SLOW_ACCOUNT_SECONDS
