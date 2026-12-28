"""
Les routes du déblocage de Vany (issue #23) : GET /api/auth/me, POST /api/vany/redeem, POST /api/vany/codes.
Les routes, les services et la base des comptes SQLite sont les vrais (fixture users_db de tests/conftest.py) ;
les jetons aussi. Seuls les comptes sont rangés à la main au début de chaque test.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from passlib.hash import bcrypt

from api import rate_limit
from api.routers import auth, vany
from services.authentification import AUTH_COOKIE_NAME, create_access_token, create_guest_token

CAMILLE = {"user_id": 7, "username": "camille"}
LOUIS = {"user_id": 8, "username": "louis"}
ADMIN = {"user_id": 2, "username": "admin"}


@pytest.fixture
def client(users_db):
    """Les routes de connexion et de Vany, plafonds compris, sur une base qui a un contributeur, une admin et deux voyageurs."""
    with users_db() as conn:
        conn.executescript("""
            INSERT INTO roles(id, name) VALUES (1, 'admin'), (2, 'user'), (3, 'contributor');
            INSERT INTO users(id, username, password_hash) VALUES
                (1, 'contributor1', 'hash'), (2, 'admin', 'hash'), (7, 'camille', 'hash'), (8, 'louis', 'hash');
            INSERT INTO user_role(user_id, role_id) VALUES (1, 3), (2, 1), (7, 2), (8, 2);
            INSERT INTO vany_codes(code, owner_id, expires_at) VALUES ('VANY-AAAA-BBBB', 1, '2999-01-01 00:00:00');
        """)
    app = FastAPI()
    rate_limit.add_rate_limit(app)
    app.include_router(auth.router, prefix="/api/auth")
    app.include_router(vany.router, prefix="/api/vany")
    return TestClient(app)


def as_traveller(client, token: str) -> TestClient:
    """Le navigateur du voyageur : le jeton est dans le cookie, comme après une connexion."""
    client.cookies.set(AUTH_COOKIE_NAME, token)
    return client


def test_me_says_vany_is_locked_before_the_code(client):
    """Un compte qui n'a pas saisi de code reçoit vany: false : le navigateur ne peut plus en décider seul."""
    response = as_traveller(client, create_access_token(CAMILLE)).get("/api/auth/me")
    assert response.json() == {"account": True, "username": "camille", "vany": False}


def test_me_tells_a_guest_to_create_an_account(client):
    """Un invité reçoit account: false et vany: false : la page l'invite à se connecter avant de débloquer Vany."""
    response = as_traveller(client, create_guest_token()).get("/api/auth/me")
    assert response.json() == {"account": False, "username": None, "vany": False}


def test_good_code_unlocks_vany_for_every_browser(client):
    """Un bon code débloque Vany sur le compte : un autre navigateur, avec un nouveau jeton du même compte, l'a aussi."""
    response = as_traveller(client, create_access_token(CAMILLE)).post("/api/vany/redeem", json={"code": "vany-aaaa-bbbb"})
    assert response.status_code == 200
    client.cookies.clear()
    other_browser = as_traveller(client, create_access_token(CAMILLE))
    assert other_browser.get("/api/auth/me").json()["vany"] is True


@pytest.mark.parametrize("code, message", [
    ("VANY-ZZZZ-ZZZZ", "Ce code n'existe pas. Vérifie-le, lettre par lettre."),
    ("n'importe quoi", "Ce code n'existe pas. Vérifie-le, lettre par lettre."),
])
def test_unknown_code_is_refused_with_a_clear_message(client, code, message):
    """Un code inconnu est refusé (400) avec un message en français que la page affiche tel quel."""
    response = as_traveller(client, create_access_token(CAMILLE)).post("/api/vany/redeem", json={"code": code})
    assert response.status_code == 400
    assert response.json()["detail"] == message


def test_used_code_is_refused_for_another_account(client):
    """Un code déjà utilisé par Camille est refusé (400) pour Louis."""
    as_traveller(client, create_access_token(CAMILLE)).post("/api/vany/redeem", json={"code": "VANY-AAAA-BBBB"})
    response = as_traveller(client, create_access_token(LOUIS)).post("/api/vany/redeem", json={"code": "VANY-AAAA-BBBB"})
    assert response.status_code == 400
    assert "déjà servi" in response.json()["detail"]


def test_account_that_has_vany_keeps_it_without_spending_a_code(client, users_db):
    """Un compte qui a déjà Vany le garde, et le code saisi reste libre pour quelqu'un d'autre."""
    with users_db() as conn:
        conn.execute("INSERT INTO vany_access(user_id, source) VALUES (7, 'payment')")
    response = as_traveller(client, create_access_token(CAMILLE)).post("/api/vany/redeem", json={"code": "VANY-AAAA-BBBB"})
    assert response.json()["vany"] is True
    with users_db() as conn:
        assert conn.execute("SELECT used_at FROM vany_codes").fetchone()[0] is None


def test_guest_cannot_redeem_a_code(client):
    """Un invité ne peut pas saisir de code (403) : il lui faut un compte."""
    response = as_traveller(client, create_guest_token()).post("/api/vany/redeem", json={"code": "VANY-AAAA-BBBB"})
    assert response.status_code == 403


def test_anonymous_account_never_gets_vany(client, users_db):
    """Le compte « anonymous » de la base n'est pas une personne : il ne reçoit jamais Vany (403)."""
    with users_db() as conn:
        conn.execute("INSERT INTO users(id, username, password_hash) VALUES (9, 'anonymous', ?)", (bcrypt.hash(""),))
    token = create_access_token({"user_id": 9, "username": "anonymous"})
    assert as_traveller(client, token).post("/api/vany/redeem", json={"code": "VANY-AAAA-BBBB"}).status_code == 403


def test_code_attempts_are_capped(client):
    """Au-delà de 10 essais de code en une heure, la réponse est 429 : on ne devine pas un code en essayant tout."""
    camille = as_traveller(client, create_access_token(CAMILLE))
    for _ in range(10):
        assert camille.post("/api/vany/redeem", json={"code": "VANY-ZZZZ-ZZZZ"}).status_code == 400
    response = camille.post("/api/vany/redeem", json={"code": "VANY-AAAA-BBBB"})
    assert response.status_code == 429
    assert response.json()["detail"] == "Trop d'essais de code en peu de temps. Réessaie dans une heure au plus."


def test_admin_creates_a_code_for_a_contributor(client):
    """Une admin crée un code pour un contributeur (201) ; un voyageur peut ensuite s'en servir."""
    response = as_traveller(client, create_access_token(ADMIN)).post("/api/vany/codes", json={"owner_username": "contributor1"})
    assert response.status_code == 201
    code = response.json()["code"]
    assert as_traveller(client, create_access_token(CAMILLE)).post("/api/vany/redeem", json={"code": code}).status_code == 200


def test_code_owner_is_found_without_case(client):
    """Une admin qui écrit « Contributor1 » avec des espaces autour donne bien le code au compte contributor1."""
    response = as_traveller(client, create_access_token(ADMIN)).post("/api/vany/codes", json={"owner_username": " Contributor1 "})
    assert response.status_code == 201
    assert response.json()["owner_username"] == "contributor1"


@pytest.mark.parametrize("owner, status", [("camille", 400), ("personne", 404)])
def test_code_goes_only_to_an_existing_contributor(client, owner, status):
    """Un code ne se donne qu'à un compte contributeur qui existe : un voyageur simple (400) ou un nom inconnu (404) est refusé."""
    response = as_traveller(client, create_access_token(ADMIN)).post("/api/vany/codes", json={"owner_username": owner})
    assert response.status_code == status


def test_only_admins_create_codes(client):
    """Un voyageur connecté ne peut pas se créer un code (403) : c'est réservé aux admins."""
    response = as_traveller(client, create_access_token(CAMILLE)).post("/api/vany/codes", json={"owner_username": "contributor1"})
    assert response.status_code == 403
