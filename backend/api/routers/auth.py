"""
Connexion et déconnexion des comptes (contributeurs, admins), et session des voyageurs sans compte.

Le jeton de connexion est posé dans un cookie httpOnly (services/authentification.py,
set_auth_cookie) : il n'apparaît jamais dans le JSON renvoyé, donc le JavaScript du front
ne le voit pas et ne peut pas le ranger dans le localStorage.

Un compte reçoit deux jetons (issue #62) : un jeton d'accès de 15 minutes, et un jeton de rafraîchissement
qui le renouvelle sur /api/auth/refresh, jusqu'à la fin de la session (services/refresh_sessions.py).
"""
from fastapi import APIRouter, Request, Body, Depends
from api.dependencies import get_current_traveller
from api.models.auth import UserLogin
from fastapi.responses import ORJSONResponse
from passlib.hash import bcrypt
from datetime import datetime, timedelta
from api.rate_limit import (
    GUEST_TOKEN_LIMIT, GUEST_TOKEN_MESSAGE, LOGIN_FAILURES_MESSAGE, client_ip, count_login_failure, limiter,
    login_blocked,
)
from services.authentification import (
    ACCESS_TOKEN_EXPIRE_MINUTES, GUEST_TOKEN_EXPIRE_DAYS, REFRESH_COOKIE_NAME, clear_auth_cookie,
    clear_refresh_cookie, create_access_token, create_guest_token, get_roles_for_user, get_user_by_id,
    get_user_by_username, insert_auth_log, set_auth_cookie, set_refresh_cookie,
)
from services.vany_access import has_vany_access
from services.refresh_sessions import (
    get_session, now_utc, open_session, read_session_id, refusal_reason, revoke_session, rotate_session,
    session_ends_at,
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


@router.post("/login", summary="Connecte un compte : le jeton est posé dans un cookie httpOnly.")
def login(request: Request, body: UserLogin = Body(...)) -> ORJSONResponse:
    """
    Vérifie le mot de passe, puis pose deux cookies : le jeton d'accès (15 minutes) et le jeton de rafraîchissement,
    qui le renouvelle par `POST /api/auth/refresh`. La réponse donne seulement ce que la page affiche (nom, rôles) et
    l'heure de fin du jeton d'accès.

    Un compte inconnu, un mauvais mot de passe ou un compte désactivé : 401. Au-delà de 5 essais manqués pour un
    compte, ou de 20 pour une adresse IP, en 15 minutes : 429.
    """
    # Une route « def », et non « async def » (issue #384, même piège que les issues #328, #367 et #342) : bcrypt
    # vérifie le mot de passe par un calcul volontairement lent (0,2 à 0,3 seconde), et la base des comptes se lit
    # et s'écrit sans rendre la main. En « async def », tout le serveur attendait la fin de la connexion. Une route
    # « def », FastAPI la fait tourner à part, et les autres pages continuent de répondre.
    username = body.username
    password = body.password
    ip = client_ip(request)
    user = get_user_by_username(username)
    # Trop d'essais manqués pour cette adresse ou ce compte (issue #264) : refusé sans vérifier le
    # mot de passe, sinon un script continuerait d'essayer. Le refus est noté comme les autres essais.
    if login_blocked(ip, username):
        insert_auth_log(user[0] if user else None, username, "login_rate_limited", "/auth/login", 429, ip_address=ip)
        return ORJSONResponse(content={"detail": LOGIN_FAILURES_MESSAGE}, status_code=429)
    if not password_matches(user, password):
        count_login_failure(ip, username)
        insert_auth_log(user[0] if user else None, username, "failed_login", "/auth/login", 401, ip_address=ip)
        return ORJSONResponse(
            content={"success": False, "message": LOGIN_FAILED_MESSAGE},
            status_code=401,
        )
    if not user[3]:
        insert_auth_log(user[0], user[1], "login_inactive", "/auth/login", 401, ip_address=ip)
        return ORJSONResponse(
            content={"success": False, "message": "Utilisateur inactif"},
            status_code=401,
        )
    roles = list(get_roles_for_user(user[0]))
    refresh_token, session_created_at = open_session(user[0])
    insert_auth_log(user[0], user[1], "login", "/auth/login", 200, ip_address=ip)
    return account_response(user[0], user[1], roles, refresh_token, session_created_at)


def account_response(user_id: int, username: str, roles: list, refresh_token: str, session_created_at) -> ORJSONResponse:
    """
    La réponse d'une connexion ou d'un renouvellement réussi : un jeton d'accès neuf (15 minutes) et le jeton de
    rafraîchissement, chacun dans son cookie. Le JSON donne seulement ce que le front affiche (nom, rôles) et
    l'heure de fin du jeton d'accès.
    """
    token_data = {"user_id": user_id, "username": username, "roles": roles}
    expires_delta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    token = create_access_token(token_data, expires_delta)
    expires_at = (datetime.utcnow() + expires_delta).isoformat() + "Z"
    response = ORJSONResponse(
        content={
            "success": True,
            "user": {"id": int(user_id), "username": username, "roles": roles},
            "expires_at": expires_at
        }
    )
    set_auth_cookie(response, token, expires_delta)
    # Le cookie du jeton de rafraîchissement disparaît à la fin de la session : 12 heures après la connexion.
    set_refresh_cookie(response, refresh_token, session_ends_at(session_created_at) - now_utc())
    return response


def session_over_response() -> ORJSONResponse:
    """
    Le refus d'un renouvellement : 401, et les deux cookies effacés. Le front invite alors le voyageur ou
    l'admin à se reconnecter ; il ne lui donne jamais un jeton invité à sa place (issue #62).
    """
    response = ORJSONResponse(content={"detail": "Session terminée : reconnexion nécessaire"}, status_code=401)
    clear_auth_cookie(response)
    clear_refresh_cookie(response)
    return response


@router.post("/refresh", summary="Renouvelle la connexion d'un compte : un nouveau jeton d'accès et un nouveau jeton de rafraîchissement.")
def refresh(request: Request) -> ORJSONResponse:
    """
    À appeler quand le jeton d'accès a expiré (401) : la connexion continue sans redemander le mot de passe. Le jeton
    de rafraîchissement, lu dans son cookie, est vérifié en base, puis remplacé par un nouveau.

    Refusé (401) quand la session est finie, fermée ou trop longtemps inactive, quand le compte est désactivé, ou
    quand le jeton a déjà servi : il faut alors se reconnecter. Un invité n'a pas de jeton de rafraîchissement.
    """
    # Les règles du refus sont dans services/refresh_sessions.py (refusal_reason). Les rôles sont relus en base.
    # Une route « def » : elle lit et écrit la base des comptes sans rendre la main (même raison que login).
    token = request.cookies.get(REFRESH_COOKIE_NAME)
    session_id = read_session_id(token)
    if session_id is None:
        return session_over_response()
    session = get_session(session_id)
    user = get_user_by_id(session["user_id"]) if session else None
    roles = list(get_roles_for_user(user[0])) if user else []
    reason = refusal_reason(session, token, roles, now_utc()) if user else "unknown"
    # Un compte désactivé depuis la connexion ne garde pas sa session.
    if reason is None and not user[3]:
        reason = "inactive"
    if reason is not None:
        # La session est fermée pour de bon : même un jeton encore inconnu du voleur ne la rouvrira pas.
        if session is not None:
            revoke_session(session_id)
        insert_auth_log(user[0] if user else None, user[1] if user else None, f"refresh_{reason}", "/auth/refresh", 401,
                        ip_address=client_ip(request))
        return session_over_response()
    new_refresh_token = rotate_session(session)
    return account_response(user[0], user[1], roles, new_refresh_token, session["created_at"])


@router.post("/guest", summary="Reconnaît un voyageur sans compte : un jeton invité, posé dans un cookie.")
# Compté par adresse IP (carte #21, api/rate_limit.py).
@limiter.limit(GUEST_TOKEN_LIMIT, key_func=client_ip, error_message=GUEST_TOKEN_MESSAGE)
async def guest(request: Request) -> ORJSONResponse:
    """
    Un voyageur sans compte reçoit un jeton invité, valable 30 jours, dans le même cookie httpOnly qu'une connexion.
    Les routes du voyage exigent un jeton : c'est par lui que le voyageur retrouve son voyage.
    Au-delà de 10 jetons invités par heure pour une même adresse IP : 429.
    """
    expires_delta = timedelta(days=GUEST_TOKEN_EXPIRE_DAYS)
    expires_at = (datetime.utcnow() + expires_delta).isoformat() + "Z"
    response = ORJSONResponse(content={"success": True, "expires_at": expires_at})
    set_auth_cookie(response, create_guest_token(), expires_delta)
    return response


@router.post("/logout", summary="Déconnecte le compte : la session est fermée et les cookies effacés.")
def logout(request: Request) -> ORJSONResponse:
    """
    Ferme la session en base : son jeton de rafraîchissement ne vaut plus rien, même copié avant la déconnexion.
    Puis efface les deux cookies : seul le serveur le peut, puisque le JavaScript ne les voit pas.
    """
    # Une route « def » : elle écrit dans la base des comptes sans rendre la main.
    session_id = read_session_id(request.cookies.get(REFRESH_COOKIE_NAME))
    if session_id is not None:
        revoke_session(session_id)
    response = ORJSONResponse(content={"success": True, "message": "Logged out"})
    clear_auth_cookie(response)
    clear_refresh_cookie(response)
    return response


@router.get("/me", summary="Dit qui est connecté, et si Vany est débloqué sur son compte.")
def me(traveller: dict = Depends(get_current_traveller)) -> dict:
    """
    Dit si le voyageur a un compte (`account`), son nom, et si Vany est débloqué (`vany`). Ce droit est lu en base,
    jamais dans le navigateur. Un invité n'a jamais Vany : il lui faut un compte.
    """
    # Une route « def » : elle lit la base des comptes sans rendre la main.
    if traveller["user_id"] is None:
        return {"account": False, "username": None, "vany": False}
    return {"account": True, "username": traveller["username"], "vany": has_vany_access(traveller["user_id"])}
