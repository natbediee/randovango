"""
Sessions des comptes et jetons de rafraîchissement (issue #62).

Pourquoi deux jetons :
- le jeton d'accès (cookie access_token) ouvre les routes de l'API. Il ne vit que 15 minutes : volé, il ne sert
  pas longtemps. L'API le vérifie sans lire la base (signature seule), donc elle ne peut pas le révoquer ;
- le jeton de rafraîchissement (cookie refresh_token) ne sert qu'à demander un nouveau jeton d'accès, sur
  /api/auth/refresh. Lui est vérifié en base, dans refresh_sessions : la déconnexion le révoque vraiment.

Une ligne de refresh_sessions est une session ouverte d'un compte, sur un appareil. Elle garde l'empreinte
(SHA-256) du jeton de rafraîchissement en cours, jamais le jeton lui-même : une base copiée ne donne aucun
jeton utilisable.

Rotation : à chaque renouvellement, un nouveau jeton de rafraîchissement remplace l'ancien. Si l'ancien revient
quand même, quelqu'un l'a copié (vol probable) : la session est fermée, pour le voleur comme pour le titulaire,
qui se reconnecte.

Fin de session :
- après une inactivité de 30 minutes pour un admin ou un contributeur (ils changent ce que voient tous les
  voyageurs), de 2 heures pour un voyageur (seul son voyage est en jeu, et un invité garde déjà le sien 30 jours) ;
- 12 heures après la connexion, dans tous les cas (plafond du NIST SP 800-63B, niveau 2).
L'inactivité se compte depuis le dernier renouvellement, la seule activité que voit la base. Elle est donc
comptée un peu large (jusqu'à 15 minutes de plus, la durée d'un jeton d'accès) : la session se ferme plutôt
un peu tôt que trop tard.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt

from services.authentification import ALGORITHM, SECRET_KEY, connect

# Plafond d'une session, connexion comprise : au-delà, il faut se reconnecter, même en restant actif.
SESSION_MAX_DURATION = timedelta(hours=12)
# Inactivité permise avant la fin de la session, selon le rôle.
STAFF_IDLE_TIMEOUT = timedelta(minutes=30)
TRAVELLER_IDLE_TIMEOUT = timedelta(hours=2)
# Les rôles qui modifient ce que voient tous les voyageurs : ils ont la durée courte.
STAFF_ROLES = {"admin", "contributor"}

# Écrit dans le jeton de rafraîchissement : la route qui contrôle les accès refuse un jeton qui n'a ni
# user_id ni guest_id (api/dependencies.py), donc un jeton de rafraîchissement n'y ouvre rien.
REFRESH_TOKEN_TYPE = "refresh"


def now_utc() -> datetime:
    """L'heure actuelle, en UTC et sans fuseau : c'est la forme rangée dans la base SQLite."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def idle_timeout_for(roles) -> timedelta:
    """L'inactivité permise pour un compte : 30 minutes avec un rôle admin ou contributeur, 2 heures sinon."""
    if STAFF_ROLES & set(roles):
        return STAFF_IDLE_TIMEOUT
    return TRAVELLER_IDLE_TIMEOUT


def token_fingerprint(token: str) -> str:
    """L'empreinte SHA-256 d'un jeton : c'est elle qu'on range et qu'on compare, jamais le jeton."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_ends_at(created_at: datetime) -> datetime:
    """L'heure où la session prend fin quoi qu'il arrive : 12 heures après la connexion."""
    return created_at + SESSION_MAX_DURATION


def create_refresh_token(session_id: int, created_at: datetime) -> str:
    """
    Un jeton de rafraîchissement signé, pour une session. Il porte le numéro de la session (sid) et un tirage au
    hasard (jti), pour que deux jetons de la même session ne se ressemblent jamais. Il expire avec la session.
    """
    payload = {
        "type": REFRESH_TOKEN_TYPE,
        "sid": session_id,
        "jti": secrets.token_urlsafe(16),
        "exp": session_ends_at(created_at).replace(tzinfo=timezone.utc),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def read_session_id(token: str | None) -> int | None:
    """
    Le numéro de session écrit dans un jeton de rafraîchissement, ou None s'il manque, est faux (signature),
    expiré, ou n'est pas un jeton de rafraîchissement.
    """
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None
    if payload.get("type") != REFRESH_TOKEN_TYPE:
        return None
    return payload.get("sid")


# --- Base des comptes (table refresh_sessions, créée par db_init/db_users.py) ---

def get_session(session_id: int) -> dict | None:
    """Une session lue en base, ou None si elle n'existe pas."""
    with connect() as c:
        row = c.execute(
            "SELECT id, user_id, token_hash, created_at, last_used_at, revoked_at FROM refresh_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "user_id": row[1],
        "token_hash": row[2],
        "created_at": datetime.fromisoformat(row[3]),
        "last_used_at": datetime.fromisoformat(row[4]),
        "revoked_at": row[5],
    }


def open_session(user_id: int) -> tuple[str, datetime]:
    """
    Ouvre une session à la connexion d'un compte. Renvoie le premier jeton de rafraîchissement et l'heure de
    connexion. La ligne est d'abord écrite avec une empreinte provisoire : le jeton porte le numéro de la ligne,
    qu'on ne connaît qu'après l'avoir écrite.
    """
    created_at = now_utc()
    with connect() as c:
        cursor = c.execute(
            "INSERT INTO refresh_sessions(user_id, token_hash, created_at, last_used_at) VALUES (?, ?, ?, ?)",
            (user_id, secrets.token_hex(32), created_at.isoformat(), created_at.isoformat()),
        )
        session_id = cursor.lastrowid
        token = create_refresh_token(session_id, created_at)
        c.execute("UPDATE refresh_sessions SET token_hash = ? WHERE id = ?", (token_fingerprint(token), session_id))
        c.commit()
    return token, created_at


def rotate_session(session: dict) -> str:
    """Remplace le jeton de rafraîchissement d'une session (rotation), et note l'heure de ce renouvellement."""
    token = create_refresh_token(session["id"], session["created_at"])
    with connect() as c:
        c.execute(
            "UPDATE refresh_sessions SET token_hash = ?, last_used_at = ? WHERE id = ?",
            (token_fingerprint(token), now_utc().isoformat(), session["id"]),
        )
        c.commit()
    return token


def revoke_session(session_id: int) -> None:
    """Ferme une session (déconnexion, rejeu d'un ancien jeton) : son jeton de rafraîchissement ne vaut plus rien."""
    with connect() as c:
        c.execute(
            "UPDATE refresh_sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (now_utc().isoformat(), session_id),
        )
        c.commit()


def refusal_reason(session: dict | None, token: str, roles, now: datetime) -> str | None:
    """
    Pourquoi ce jeton de rafraîchissement est refusé, ou None s'il est accepté. Le mot rendu est noté dans
    auth_log, pour que l'administratrice voie ce qui s'est passé.
    - « unknown » : aucune session à ce numéro ;
    - « revoked » : la session a été fermée (déconnexion, rejeu) ;
    - « reused » : le jeton n'est plus celui en cours, il a déjà servi (vol probable) ;
    - « expired » : 12 heures depuis la connexion ;
    - « idle » : trop longtemps sans activité pour ce rôle.
    """
    if session is None:
        return "unknown"
    if session["revoked_at"] is not None:
        return "revoked"
    if not secrets.compare_digest(session["token_hash"], token_fingerprint(token)):
        return "reused"
    if now >= session_ends_at(session["created_at"]):
        return "expired"
    if now - session["last_used_at"] >= idle_timeout_for(roles):
        return "idle"
    return None
