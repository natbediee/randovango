"""
Le journal des refus d'accès (issue #281) : chaque réponse 401, 403 ou 429 de l'API laisse une ligne dans auth_log,
avec la route, le code et l'adresse du visiteur.

Avant, un refus ne laissait qu'une ligne dans la console du conteneur : perdue au redémarrage, et elle portait
l'adresse de nginx, pas celle du visiteur. L'administratrice ne pouvait ni repérer une attaque (une même adresse
qui enchaîne les refus sur la supervision, par exemple) ni la prouver.

Les refus naissent à plusieurs endroits : les dépendances de api/dependencies.py (401, 403), les routes elles-mêmes,
les plafonds de slowapi (429). Plutôt que d'ajouter une écriture dans chacun, un middleware regarde la réponse une
fois qu'elle est prête : il voit tous les refus, y compris ceux des routes ajoutées plus tard.
"""
from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from api.dependencies import get_current_traveller
from api.rate_limit import client_ip
from services.authentification import AUTH_COOKIE_NAME, insert_auth_log
from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("refusal_log")

# L'action notée pour chaque code de refus : l'accès refusé (401, 403), ou un plafond de débit atteint (429).
REFUSAL_ACTIONS = {401: "access_refused", 403: "access_refused", 429: "rate_limited"}

# Ces routes notent déjà leurs refus elles-mêmes, avec plus de détail (le compte visé, le motif : failed_login,
# refresh_expired…) : le middleware les laisse de côté, sinon chaque refus y serait noté deux fois.
SELF_LOGGED_ROUTES = {"/api/auth/login", "/api/auth/refresh"}


def refusal_action(path: str, status_code: int) -> str | None:
    """L'action à noter pour cette réponse, ou None quand il n'y a rien à noter (pas un refus, ou déjà noté)."""
    if path in SELF_LOGGED_ROUTES:
        return None
    return REFUSAL_ACTIONS.get(status_code)


def account_of(request: Request) -> tuple:
    """
    Le compte qui a essayé, quand le cookie porte un jeton de compte valide : (user_id, username).
    C'est le cas d'un 403 (« je sais qui tu es, et c'est non »). Pour un invité, un jeton absent, faux ou expiré
    (un 401), le refus est noté sans compte : (None, None).
    """
    try:
        traveller = get_current_traveller(request.cookies.get(AUTH_COOKIE_NAME))
    except HTTPException:
        return None, None
    return traveller["user_id"], traveller["username"]


def log_refusal(request: Request, action: str, status_code: int) -> None:
    """
    Écrit la ligne du refus dans auth_log. La route est le chemin appelé, sans les paramètres après le « ? ».
    Une écriture ratée (base des comptes indisponible) est signalée dans la console, mais ne change pas la réponse :
    le visiteur reçoit son refus, pas une erreur 500.
    """
    user_id, username = account_of(request)
    try:
        insert_auth_log(user_id, username, action, request.url.path, status_code, ip_address=client_ip(request))
    except Exception as error:
        logger.error(f"[REFUS] Refus {status_code} sur {request.url.path} non noté dans auth_log : {error}")


async def log_refusals(request: Request, call_next):
    """
    Le middleware : laisse passer la requête, puis, si la réponse est un refus, le note.
    L'écriture dans SQLite attend le disque sans rendre la main : elle tourne à part (run_in_threadpool),
    pour que les autres requêtes continuent d'être servies (même piège que l'issue #384).
    """
    response = await call_next(request)
    action = refusal_action(request.url.path, response.status_code)
    if action is not None:
        await run_in_threadpool(log_refusal, request, action, response.status_code)
    return response


def add_refusal_log(app) -> None:
    """Branche le journal des refus sur l'application."""
    app.middleware("http")(log_refusals)
