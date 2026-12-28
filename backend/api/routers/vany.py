"""
Le déblocage de Vany, tenu par le serveur (issue #23).

Un voyageur connecté saisit un code contributeur : le serveur le vérifie et pose le droit sur son compte.
Un admin crée les codes, en attendant que l'espace contributeur en donne un pour chaque contribution validée.
Le paiement n'existe pas encore : il ne débloque rien, et la page le dit.
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Request

from api.dependencies import get_current_user, require_admin
from api.models.vany import VanyCodeCreate, VanyCodeRedeem
from api.rate_limit import VANY_CODE_LIMIT, VANY_CODE_MESSAGE, limiter
from services.authentification import get_roles_for_user, get_user_by_username
from services.vany_access import has_vany_access
from services.vany_codes import create_code, redeem_code

router = APIRouter()

# Le compte « anonymous » de la base (db_init/db_users.py) n'est pas une personne : il ne reçoit jamais Vany.
ANONYMOUS_USERNAME = "anonymous"
# Les comptes à qui un admin peut donner un code : ceux qui contribuent.
CODE_OWNER_ROLES = {"admin", "contributor"}


@router.post("/redeem", summary="Débloque Vany sur le compte connecté avec un code contributeur.")
# Plafonné (api/rate_limit.py) : sinon un script pourrait essayer tous les codes.
@limiter.limit(VANY_CODE_LIMIT, error_message=VANY_CODE_MESSAGE)
def redeem(request: Request, body: VanyCodeRedeem = Body(...), user: dict = Depends(get_current_user)) -> dict:
    """
    Vérifie le code et pose le droit sur le compte. Un code inconnu, déjà utilisé ou expiré est refusé (400),
    avec un message que la page affiche tel quel. Un compte qui a déjà Vany le garde, sans dépenser le code.
    Au-delà de 10 essais par heure pour un compte : 429.
    """
    # Une route « def » : elle lit et écrit la base des comptes sans rendre la main (même raison que la connexion).
    if user["username"] == ANONYMOUS_USERNAME:
        raise HTTPException(status_code=403, detail="Accès refusé : compte requis")
    if has_vany_access(user["user_id"]):
        return {"vany": True, "message": "Vany est déjà débloqué sur ton compte."}
    refusal = redeem_code(user["user_id"], body.code)
    if refusal is not None:
        raise HTTPException(status_code=400, detail=refusal)
    return {"vany": True, "message": "Vany est débloqué sur ton compte."}


@router.post("/codes", status_code=201, summary="Crée un code Vany pour un contributeur.",
             dependencies=[Depends(require_admin)])
def create(body: VanyCodeCreate = Body(...)) -> dict:
    """
    Un admin donne un nouveau code à un contributeur, qui l'offrira à qui il veut. Le code sert une seule fois, dans
    les 90 jours. Un compte introuvable ou inactif répond 404 ; un compte qui n'a pas le rôle contributor ou admin
    est refusé (400).
    """
    # La base ne peut pas vérifier le rôle du compte qui reçoit le code : la route le fait.
    owner = get_user_by_username(body.owner_username)
    if owner is None or not owner[3]:
        raise HTTPException(status_code=404, detail="Compte introuvable ou inactif")
    if not CODE_OWNER_ROLES & set(get_roles_for_user(owner[0])):
        raise HTTPException(status_code=400, detail="Ce compte n'est pas contributeur : il ne peut pas recevoir de code")
    return {"owner_username": owner[1], **create_code(owner[0])}
