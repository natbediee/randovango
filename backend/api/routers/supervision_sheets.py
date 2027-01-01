"""
La fiche d'un service dans la supervision : tout ce que voit le voyageur à l'étape 4, à lire et à corriger d'un coup
(carte #186, section « Services » de /docs). La page la montre dans « Tous les services » et sur les cartes de
relecture (supervision_fiche.js).

Réservée aux admins (require_admin).
"""
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from api.dependencies import require_admin
from api.models.supervision import SheetCorrection
from services import poi_duplicates_service
from services.supervision import services_edit

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/services/{poi_id}", summary="Toutes les informations d'un service, telles que le voyageur les voit.")
def get_service_sheet(poi_id: int, _admin=Depends(require_admin)):
    """
    Tout ce que l'étape 4 montre d'un service (nom, adresse, liens, texte, saison…), prêt à être corrigé. Un service
    masqué dit pourquoi (`masque_pourquoi`) : la décision qui l'a masqué, sinon le signal qui attend une relecture, sinon
    ni l'un ni l'autre. Un service qui n'existe pas répond 404.
    """
    try:
        return services_edit.get_sheet(poi_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.put("/services/{poi_id}", summary="Enregistre un service corrigé : seulement les champs qui ont changé.")
def put_service_sheet(poi_id: int, body: SheetCorrection, background_tasks: BackgroundTasks, admin=Depends(require_admin)):
    """
    Corrige un service, depuis « Tous les services » ou depuis une file de relecture (`file`). Corriger le champ que cette
    file met en doute (le lien, le nom, la saison) règle le doute. Répond par le service, les champs changés et les
    numéros des décisions enregistrées (`decision_ids`), pour pouvoir les annuler aussitôt.
    Avec un lien Google Maps qui donne la position : depuis une file, le service à confirmer reste caché jusqu'à sa
    confirmation (POST /decisions) ; depuis « Tous les services », il est confirmé et affiché s'il n'attendait qu'elle.
    Une correction refusée (lien invalide ou trop long, rien de changé, service inconnu) répond 422 avec le motif.
    """
    try:
        changed, shown_ids, decision_ids = services_edit.decide_sheet(poi_id, body.changes, body.note, admin["username"], body.file)
    except ValueError as error:
        # Le motif du refus dans le journal : la page ne le montrait qu'en haut, hors de vue (8 novembre 2026).
        logger.warning("Fiche refusée (service %s, file %s, champs %s) : %s", poi_id, body.file,
                       sorted(body.changes), error)
        raise HTTPException(status_code=422, detail=str(error))
    # Un service qui vient d'être affiché passe par la règle des doublons, après la réponse car elle est longue
    # (comme supervision_decisions.post_decision).
    if shown_ids:
        background_tasks.add_task(poi_duplicates_service.after_shown, shown_ids)
    return {"poi_id": poi_id, "champs": changed, "decision_ids": decision_ids}
