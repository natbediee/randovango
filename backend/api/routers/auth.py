"""
Connexion et déconnexion des comptes (contributeurs, admins), et session des voyageurs sans compte.

Le jeton de connexion est posé dans un cookie httpOnly (services/authentification.py,
set_auth_cookie) : il n'apparaît jamais dans le JSON renvoyé, donc le JavaScript du front
ne le voit pas et ne peut pas le ranger dans le localStorage.
"""
from fastapi import APIRouter, Request, Body
from api.models.auth import UserLogin
from fastapi.responses import ORJSONResponse
from passlib.hash import bcrypt
from datetime import datetime, timedelta
from api.rate_limit import (
    GUEST_TOKEN_LIMIT, GUEST_TOKEN_MESSAGE, LOGIN_FAILURES_MESSAGE, client_ip, count_login_failure, limiter,
    login_blocked,
)
from services.authentification import (
    ACCESS_TOKEN_EXPIRE_MINUTES, GUEST_TOKEN_EXPIRE_DAYS, clear_auth_cookie, create_access_token,
    create_guest_token, get_roles_for_user, get_user_by_username, insert_auth_log, set_auth_cookie,
)

router = APIRouter()

# Le même message pour un compte inconnu et pour un mauvais mot de passe (issue #282) : la page de
# connexion ne doit pas laisser deviner quels comptes existent.
LOGIN_FAILED_MESSAGE = "Identifiant ou mot de passe invalide"

# Un mot de passe chiffré qui n'appartient à aucun compte, calculé une fois au démarrage avec le même
# réglage que les vrais (bcrypt par défaut). Pour un compte inconnu, on vérifie le mot de passe contre lui :
# bcrypt prend alors le même temps que pour un vrai compte, et la durée de la réponse ne trahit plus rien.
UNKNOWN_ACCOUNT_HASH = bcrypt.hash("aucun-compte")


def password_matches(user, password: str) -> bool:
    """
    Dit si le mot de passe est celui du compte. Pour un compte inconnu (user vaut None), le calcul a lieu
    quand même, contre UNKNOWN_ACCOUNT_HASH, puis la réponse est « non » : le temps de réponse est le même.
    """
    stored_hash = user[2] if user else UNKNOWN_ACCOUNT_HASH
    matches = bcrypt.verify(password or "", stored_hash)
    return matches and user is not None


@router.post("/login", summary="Connecte un utilisateur : le JWT est posé dans un cookie httpOnly.")
def login(request: Request, body: UserLogin = Body(...)) -> ORJSONResponse:
    """
    Vérifie le mot de passe, puis pose le jeton dans le cookie. La réponse donne seulement
    ce que le front affiche (nom, rôles) et l'heure d'expiration de la session.
    Au-delà de 5 échecs pour un compte, ou de 20 pour une adresse, en 15 minutes : 429 (api/rate_limit.py).

    Une route « def », et non « async def » (issue #384, même piège que les issues #328, #367 et #342) : bcrypt
    vérifie le mot de passe par un calcul volontairement lent (0,2 à 0,3 seconde), et la base des comptes se lit
    et s'écrit sans rendre la main. En « async def », tout le serveur attendait la fin de la connexion. Une route
    « def », FastAPI la fait tourner à part, et les autres pages continuent de répondre.
    """
    username = body.username
    password = body.password
    ip = client_ip(request)
    user = get_user_by_username(username)
    # Trop d'essais manqués pour cette adresse ou ce compte (issue #264) : refusé sans vérifier le
    # mot de passe, sinon un script continuerait d'essayer. Le refus est noté comme les autres essais.
    if login_blocked(ip, username):
        insert_auth_log(user[0] if user else None, username, "login_rate_limited", "/auth/login", 429, filename=None)
        return ORJSONResponse(content={"detail": LOGIN_FAILURES_MESSAGE}, status_code=429)
    if not password_matches(user, password):
        count_login_failure(ip, username)
        insert_auth_log(user[0] if user else None, username, "failed_login", "/auth/login", 401, filename=None)
        return ORJSONResponse(
            content={"success": False, "message": LOGIN_FAILED_MESSAGE},
            status_code=401,
        )
    if not user[3]:
        insert_auth_log(user[0], user[1], "login_inactive", "/auth/login", 401, filename=None)
        return ORJSONResponse(
            content={"success": False, "message": "Utilisateur inactif"},
            status_code=401,
        )
    roles = list(get_roles_for_user(user[0]))
    token_data = {
        "user_id": user[0],
        "username": user[1],
        "roles": roles
    }
    expires_delta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    token = create_access_token(token_data, expires_delta)
    expires_at = (datetime.utcnow() + expires_delta).isoformat() + "Z"
    insert_auth_log(user[0], user[1], "login", "/auth/login", 200, filename=None)
    response = ORJSONResponse(
        content={
            "success": True,
            "user": {"id": int(user[0]), "username": user[1], "roles": roles},
            "expires_at": expires_at
        }
    )
    set_auth_cookie(response, token, expires_delta)
    return response


@router.post("/guest", summary="Ouvre une session invité : un JWT pour un voyageur sans compte.")
# Compté par adresse IP (carte #21, api/rate_limit.py).
@limiter.limit(GUEST_TOKEN_LIMIT, key_func=client_ip, error_message=GUEST_TOKEN_MESSAGE)
async def guest(request: Request) -> ORJSONResponse:
    """
    Un voyageur sans compte reçoit un jeton invité, dans le même cookie httpOnly qu'une connexion.
    Les routes du voyage exigent un jeton (carte #103) : c'est par lui qu'un voyageur est reconnu.
    """
    expires_delta = timedelta(days=GUEST_TOKEN_EXPIRE_DAYS)
    expires_at = (datetime.utcnow() + expires_delta).isoformat() + "Z"
    response = ORJSONResponse(content={"success": True, "expires_at": expires_at})
    set_auth_cookie(response, create_guest_token(), expires_delta)
    return response


@router.post("/logout", summary="Déconnecte l'utilisateur : le cookie est effacé.")
async def logout(request: Request) -> ORJSONResponse:
    """Efface le cookie de connexion : seul le serveur le peut, puisque le JavaScript ne le voit pas."""
    response = ORJSONResponse(content={"success": True, "message": "Logged out"})
    clear_auth_cookie(response)
    return response
