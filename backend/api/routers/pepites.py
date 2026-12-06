"""
Les pépites de Vany : ses idées pour chaque jour du voyage.

Toutes ces routes exigent un jeton, de compte ou d'invité (carte #103) : la dépendance est posée
sur le router entier, pour qu'une route ajoutée plus tard ne puisse pas l'oublier. Celles qui
touchent un plan vérifient en plus qu'il appartient au voyageur (require_plan_owner, carte #104).
"""
from fastapi import APIRouter, Body, Depends, Query

from api.dependencies import get_current_traveller, require_plan_owner
from api.trip_limits import check_trail_tips_count
from services import pepite_service

router = APIRouter(dependencies=[Depends(get_current_traveller)])


@router.get("/", summary="Les idées de Vany (pépites) pour un jour du voyage.",
            dependencies=[Depends(require_plan_owner)])
def get_pepites(plan_id: int = Query(...), day_number: int = Query(...)):
    """
    Contenu de l'étape « Les pépites de Vany » pour un jour : 'recherche', 'propositions',
    'rien' ou 'vide' (voir pepite_service.get_day_state).
    La page rappelle cette route tant que l'état vaut 'recherche'.
    """
    return pepite_service.get_day_state(plan_id, day_number)


@router.get("/trail-tips", summary="Les conseils « en chemin » de Vany pour les randonnées.")
def get_trail_tips(hike_ids: str = Query(..., description="Identifiants des randos, séparés par des virgules (7 au plus)")):
    """
    Lieux repérés par Vany à moins de 400 m du tracé de chaque rando, pour les
    recommander dès le choix de la rando (étape 2) : {"12": [{nom, description,
    latitude, longitude}, ...]}.
    """
    ids = [int(part) for part in hike_ids.split(",") if part.strip().isdigit()]
    # Une rando par jour d'un séjour gratuit : 7 au plus, sinon refus 422 avant de lire la base (issue #263).
    check_trail_tips_count(ids)
    return pepite_service.trail_tips_for_hikes(ids)


@router.get("/news", summary="Les nouvelles idées de Vany pour un voyage, pas encore vues.",
            dependencies=[Depends(require_plan_owner)])
def get_news(plan_id: int = Query(...)):
    """Idées du séjour arrivées après le passage du voyageur : rappel de la barre du bas."""
    return pepite_service.day_news(plan_id)


@router.put("/seen/{plan_id}", summary="Le voyageur a vu les idées d'un jour du voyage.",
            dependencies=[Depends(require_plan_owner)])
def mark_seen(plan_id: int, data: dict = Body(...)):
    """data = {"day_number": 2} : le rappel de ce jour disparaît."""
    pepite_service.mark_seen(plan_id, data.get("day_number", 1))
    return {"ok": True}


@router.put("/choose/{plan_id}", summary="Ajoute une idée à un jour du voyage, ou la retire.",
            dependencies=[Depends(require_plan_owner)])
def choose_pepite(plan_id: int, data: dict = Body(...)):
    """
    data = {"day_number": 2, "pepite_id": 15, "added": true} pour ajouter une idée
    à la journée, "added": false pour la retirer. Plusieurs idées peuvent être ajoutées.
    """
    day_number = data.get("day_number", 1)
    pepite_service.set_added(plan_id, day_number, data["pepite_id"], bool(data.get("added", True)))
    return pepite_service.get_day_state(plan_id, day_number)
