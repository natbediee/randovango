"""
Le droit d'utiliser Vany, tenu par le serveur (issue #23).

Avant, ce droit ne vivait que dans le navigateur : n'importe qui pouvait se le donner depuis la console.
Il est maintenant rangé sur le compte, dans la base des comptes (table vany_access, backend/db_init/db_users.py) :
il tient d'un navigateur à l'autre, et seul le serveur peut le poser.
"""
from services.authentification import connect


def has_vany_access(user_id: int) -> bool:
    """Ce compte a-t-il le droit d'utiliser Vany ? Relu en base à chaque appel, comme les rôles."""
    with connect() as conn:
        row = conn.execute("SELECT 1 FROM vany_access WHERE user_id = ?", (user_id,)).fetchone()
    return row is not None
