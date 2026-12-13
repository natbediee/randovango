"""
Le journal des refus d'accès (api/refusal_log.py, issue #281) : chaque 401, 403 et 429 de l'API est noté dans
auth_log, avec la route, le code et l'adresse du visiteur transmise par nginx.

Les dépendances d'accès, les jetons et slowapi sont les vrais ; l'écriture dans auth_log est remplacée par la liste
refusal_journal de conftest.py (la vraie écriture est testée dans tests/unit/db_init/test_db_users.py).
"""
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from api import refusal_log
from api.dependencies import get_current_user
from api.rate_limit import add_rate_limit, limiter
from services.authentification import AUTH_COOKIE_NAME, create_access_token

ADDRESS = "203.0.113.5"


# Une petite API avec le journal des refus, construite une seule fois : slowapi retient chaque plafond par le nom de
# la route, et le déclarer à chaque test ajouterait un plafond de plus au même compteur.
app = FastAPI()
add_rate_limit(app)
refusal_log.add_refusal_log(app)


@app.get("/api/account")
def account(user=Depends(get_current_user)):
    """Une route de compte : 401 sans jeton, 403 pour un invité."""
    return {"ok": True}


@app.get("/api/admin_only")
def admin_only():
    """Une route qui refuse tout le monde (403), comme la supervision pour un contributeur."""
    return JSONResponse({"detail": "non"}, status_code=403)


@app.get("/api/limited")
@limiter.limit("1/minute")
def limited(request: Request):
    """Une route plafonnée à un appel par minute (compteurs remis à zéro par conftest.py)."""
    return {"ok": True}


@app.post("/api/auth/login")
def login():
    """Une connexion qui refuse toujours (401), comme un mauvais mot de passe."""
    return JSONResponse({"detail": "refusé"}, status_code=401)


@pytest.fixture
def client():
    """Un visiteur dont nginx transmet l'adresse dans X-Real-IP."""
    return TestClient(app, headers={"X-Real-IP": ADDRESS})


def test_missing_token_is_logged_with_route_code_and_address(client, refusal_journal):
    """Un appel sans jeton (401) laisse une ligne : route appelée, code, adresse du visiteur, sans compte."""
    assert client.get("/api/account?page=2").status_code == 401
    assert refusal_journal == [((None, None, "access_refused", "/api/account", 401), {"ip_address": ADDRESS})]


def test_forbidden_account_route_is_logged_for_the_guest(client, refusal_journal):
    """Un invité qui appelle une route de compte (403) laisse une ligne avec le code 403."""
    client.cookies.set(AUTH_COOKIE_NAME, create_access_token({"guest_id": "invite-1"}))
    assert client.get("/api/account").status_code == 403
    assert refusal_journal == [((None, None, "access_refused", "/api/account", 403), {"ip_address": ADDRESS})]


def test_known_account_is_named_in_the_refusal(client, refusal_journal):
    """Quand le jeton est celui d'un compte, la ligne du refus dit qui a essayé."""
    client.cookies.set(AUTH_COOKIE_NAME, create_access_token({"user_id": 7, "username": "camille"}))
    client.get("/api/admin_only")
    assert refusal_journal == [((7, "camille", "access_refused", "/api/admin_only", 403), {"ip_address": ADDRESS})]


def test_rate_limit_refusal_is_logged(client, refusal_journal):
    """Un plafond atteint (429) laisse une ligne rate_limited ; l'appel accepté avant lui n'en laisse aucune."""
    statuses = [client.get("/api/limited").status_code for _ in range(2)]
    assert statuses == [200, 429]
    assert refusal_journal == [((None, None, "rate_limited", "/api/limited", 429), {"ip_address": ADDRESS})]


def test_login_refusal_is_not_logged_twice(client, refusal_journal):
    """La connexion note déjà ses refus elle-même (failed_login…) : le middleware ne les note pas une seconde fois."""
    assert client.post("/api/auth/login").status_code == 401
    assert refusal_journal == []


def test_journal_failure_keeps_the_refusal(client, monkeypatch):
    """Si la base des comptes ne répond pas, le visiteur reçoit quand même son 401, pas une erreur 500."""
    def broken_journal(*args, **kwargs):
        raise OSError("base des comptes indisponible")

    monkeypatch.setattr(refusal_log, "insert_auth_log", broken_journal)
    assert client.get("/api/account").status_code == 401
