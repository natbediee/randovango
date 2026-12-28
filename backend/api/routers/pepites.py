"""
Les pépites de Vany : ses idées pour chaque jour du voyage.

Toutes ces routes exigent un jeton, de compte ou d'invité (carte #103) : la dépendance est posée
sur le router entier, pour qu'une route ajoutée plus tard ne puisse pas l'oublier. Celles qui
touchent un plan vérifient en plus qu'il appartient au voyageur (require_plan_owner, carte #104).
"""
from fastapi import APIRouter, Depends, Query

from api.dependencies import get_current_traveller, require_plan_owner
from api.models.trip_days import DaySeen, PepiteChoice
from api.trip_limits import check_trail_tips_count
from services import pepite_service

router = APIRouter(dependencies=[Depends(get_current_traveller)])


@router.get("/", summary="Les pépites de Vany pour un jour du voyage.",
            dependencies=[Depends(require_plan_owner)])
def get_pepites(plan_id: int = Query(...), day_number: int = Query(...)):
    """
    Ce que montre l'étape « Les pépites de Vany » pour un jour. Le champ `state` dit où en est Vany :

    - `recherche` : elle cherche encore, et aucune pépite n'est prête ;
    - `propositions` : ses pépites sont dans `ideas`, et `agenda_pending` dit si d'autres peuvent encore arriver ;
    - `rien` : elle a cherché, sans rien trouver ;
    - `pause` : elle n'a pas pu chercher, et n'a rien à proposer pour l'instant ;
    - `vide` : aucune recherche n'a été faite pour ce jour.

    La page rappelle cette route tant que Vany cherche.
    """
    # Le détail de chaque état est dans services/pepite_service.py (get_day_state).
    return pepite_service.get_day_state(plan_id, day_number)


@router.get("/trail-tips", summary="Les conseils « en chemin » de Vany pour les randonnées.")
def get_trail_tips(hike_ids: str = Query(..., description="Identifiants des randos, séparés par des virgules (7 au plus)")):
    """
    Les pépites repérées par Vany à moins de 400 m du tracé de chaque rando, à montrer dès le choix de la rando
    (étape 2). La réponse les range par identifiant de rando, dans l'ordre de la marche ; une rando sans pépite n'y
    est pas. Au-delà de 7 randos, la demande est refusée (422).
    """
    ids = [int(part) for part in hike_ids.split(",") if part.strip().isdigit()]
    # Une rando par jour d'un séjour gratuit : 7 au plus, sinon refus 422 avant de lire la base (issue #263).
    check_trail_tips_count(ids)
    return pepite_service.trail_tips_for_hikes(ids)


@router.get("/news", summary="Les nouvelles pépites de Vany pour un voyage, pas encore vues.",
            dependencies=[Depends(require_plan_owner)])
def get_news(plan_id: int = Query(...)):
    """
    Les pépites de saison arrivées après le passage du voyageur à l'étape des pépites, jour par jour, avec la phrase du
    rappel affiché en bas de la page (`text`).
    """
    return pepite_service.day_news(plan_id)


@router.put("/seen/{plan_id}", summary="Note que le voyageur a vu les pépites d'un jour du voyage.",
            dependencies=[Depends(require_plan_owner)])
def mark_seen(plan_id: int, body: DaySeen):
    """Le rappel de ce jour disparaît de la barre du bas : `{"day_number": 2}`."""
    pepite_service.mark_seen(plan_id, body.day_number)
    return {"ok": True}


@router.put("/choose/{plan_id}", summary="Ajoute une pépite à un jour du voyage, ou la retire.",
            dependencies=[Depends(require_plan_owner)])
def choose_pepite(plan_id: int, body: PepiteChoice):
    """
    Ajoute une pépite proposée par Vany à la journée : `{"day_number": 2, "pepite_id": 15, "added": true}` ;
    `"added": false` la retire. Plusieurs pépites peuvent être ajoutées. Répond par les pépites du jour, à jour.
    """
    pepite_service.set_added(plan_id, body.day_number, body.pepite_id, body.added)
    return pepite_service.get_day_state(plan_id, body.day_number)
