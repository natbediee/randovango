"""
Les codes Vany (issue #23) : un admin crée un code pour un contributeur ; un voyageur connecté le saisit
pour débloquer Vany sur son compte.

Le code n'est vérifié que par le serveur : avant, n'importe quel texte passait. Un code ne sert qu'une fois,
et jusqu'à sa date d'expiration. Les tables sont dans backend/db_init/db_users.py (vany_codes, vany_access).
"""
import secrets
from datetime import datetime, timedelta, timezone

from services.authentification import connect

# Les lettres et chiffres d'un code. Ni O ni 0, ni I ni 1 : un voyageur qui recopie un code à la main ne doit pas
# pouvoir les confondre.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# Un code reste valable 90 jours après sa création : le temps que le contributeur le donne à quelqu'un.
CODE_LIFETIME_DAYS = 90

# Les refus, dits au voyageur tels quels par la page de déblocage.
UNKNOWN_CODE_MESSAGE = "Ce code n'existe pas. Vérifie-le, lettre par lettre."
USED_CODE_MESSAGE = "Ce code a déjà servi : un code ne débloque Vany qu'une seule fois."
EXPIRED_CODE_MESSAGE = "Ce code a expiré. Demande un nouveau code au contributeur qui te l'a donné."


def generate_code() -> str:
    """Un code neuf, tiré au hasard par le serveur, de la forme VANY-AB12-CD34."""
    def block() -> str:
        return "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
    return f"VANY-{block()}-{block()}"


def normalize_code(text: str) -> str:
    """Le code tel qu'il est rangé en base : sans espaces autour, en majuscules (« vany-ab12-cd34 » est accepté)."""
    return (text or "").strip().upper()


def sqlite_time(moment: datetime) -> str:
    """Une date écrite comme SQLite écrit CURRENT_TIMESTAMP (heure UTC) : les deux se comparent alors comme du texte."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def create_code(owner_id: int) -> dict:
    """
    Crée un code pour ce contributeur, valable CODE_LIFETIME_DAYS jours, et le renvoie avec sa date d'expiration.
    Vérifier que owner_id est bien un contributeur revient à la route : la base ne sait pas lire les rôles.
    """
    code = generate_code()
    expires_at = sqlite_time(datetime.now(timezone.utc) + timedelta(days=CODE_LIFETIME_DAYS))
    with connect() as conn:
        conn.execute("INSERT INTO vany_codes(code, owner_id, expires_at) VALUES (?, ?, ?)", (code, owner_id, expires_at))
    return {"code": code, "expires_at": expires_at}


def refusal_for(row, now: str) -> str | None:
    """Pourquoi ce code ne peut pas servir : inconnu, déjà utilisé ou expiré. None s'il est libre."""
    if row is None:
        return UNKNOWN_CODE_MESSAGE
    _code_id, expires_at, used_at = row
    if used_at is not None:
        return USED_CODE_MESSAGE
    if expires_at <= now:
        return EXPIRED_CODE_MESSAGE
    return None


def redeem_code(user_id: int, text: str) -> str | None:
    """
    Débloque Vany sur ce compte avec ce code. Renvoie None si c'est fait, sinon le message du refus.

    Tout se passe dans une seule transaction : le code est marqué utilisé, puis le droit posé. La mise à jour
    ne touche le code que s'il est encore libre (used_at IS NULL) : si deux comptes envoient le même code au
    même instant, un seul change la ligne, et l'autre reçoit « déjà servi ».
    """
    now = sqlite_time(datetime.now(timezone.utc))
    with connect() as conn:
        row = conn.execute("SELECT id, expires_at, used_at FROM vany_codes WHERE code = ?",
                           (normalize_code(text),)).fetchone()
        refusal = refusal_for(row, now)
        if refusal is not None:
            return refusal
        taken = conn.execute("UPDATE vany_codes SET used_at = ? WHERE id = ? AND used_at IS NULL", (now, row[0]))
        if taken.rowcount != 1:
            return USED_CODE_MESSAGE
        conn.execute("INSERT INTO vany_access(user_id, source, code_id) VALUES (?, 'code', ?)", (user_id, row[0]))
    return None
