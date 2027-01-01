"""
Les décisions de la supervision : décider, relire, corriger, annuler (carte #186, section « Décisions » de /docs).

Un seul chemin par geste, quel que soit ce qui est décidé (spot, ouverture, service) : le type est lu dans la
décision, ou donné dans le corps de la demande. Une route de décision répond par la décision elle-même, pas par la
page : chaque page recharge ensuite sa liste par sa route de lecture (relecture ou recherche), avec ses filtres.
Toutes sont réservées aux admins (require_admin) ; les règles communes sont dans services/supervision/decisions.py.
"""
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from api.dependencies import require_admin
from api.models.supervision import Decision, OpeningDecision, ServiceDecision, SpotDecision, TextCorrection
from services import poi_duplicates_service
from services.supervision import (decisions, past_decisions, past_spot_decisions, rating, services_edit, services_review,
                                  spots_edit, spots_review)

router = APIRouter()


def checked_rating(pertinence: str | None, raison: str | None) -> tuple:
    """
    La note facultative de la proposition de l'agent (#201) : (pertinence, raison), None pour ce qui n'est pas noté
    (une liste laissée vide sur la page envoie une chaîne vide). Une valeur que rating ne connaît pas est refusée (400) :
    rien n'est enregistré.
    """
    pertinence, raison = pertinence or None, raison or None
    try:
        rating.check_rating(pertinence, raison)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return pertinence, raison


def decide_spot(body: SpotDecision, decided_by: str) -> None:
    """Garde ou retire un spot, avec son texte corrigé et la note de la proposition de l'agent."""
    pertinence, raison = checked_rating(body.pertinence, body.raison)
    spots_review.decide(body.objet_id, body.decision, body.note, decided_by, body.a_savoir, pertinence, raison)


def decide_opening(body: OpeningDecision, decided_by: str) -> None:
    """Enregistre les dates d'ouverture d'un spot."""
    spots_edit.decide_opening(body.objet_id, body.statut, body.debut, body.fin, body.note, decided_by, body.convention)


def confirm_corrected_service(body: ServiceDecision, decided_by: str, pertinence: str | None, raison: str | None) -> tuple:
    """
    Confirme un service avec les corrections tapées sur sa carte, en une seule décision. Une fiche jointe à une autre
    décision est refusée (ValueError) : l'ignorer perdrait la saisie sans le dire.
    """
    if (body.file, body.decision) != (services_edit.CONFIRM_TAB, services_edit.CONFIRM_ACTION) or len(body.objet_ids) > 1:
        raise ValueError("Une fiche corrigée ne s'envoie qu'en confirmant un service")
    return services_edit.confirm_sheet(body.objet_ids[0], body.fiche, body.note, decided_by, pertinence, raison)


def decide_service(body: ServiceDecision, decided_by: str) -> tuple:
    """
    Décide sur un service. Depuis une file de relecture (body.file), la décision tranche aussi les signaux de la file
    (services_review) ; depuis « Tous les services », elle corrige le service, même sans signal (services_edit).
    Rend les services que la décision a confirmés et affichés (aucun depuis « Tous les services »), et les numéros des
    décisions enregistrées.
    """
    pertinence, raison = checked_rating(body.pertinence, body.raison)
    if pertinence and (len(body.objet_ids) > 1 or not body.file):
        # La note juge une proposition de l'agent : un lot de liens, ou une correction dans « Tous les services », n'en a pas.
        raise HTTPException(status_code=400, detail="Seule une décision sur une proposition de l'agent se note")
    if body.fiche:
        return confirm_corrected_service(body, decided_by, pertinence, raison)
    if body.file:
        return services_review.decide(body.file, body.objet_ids, body.decision, body.note, decided_by, body.mois,
                                      body.url, body.nom, pertinence, raison)
    if len(body.objet_ids) > 1:
        raise ValueError("Dans « Tous les services », on corrige un service à la fois")
    return [], services_edit.decide(body.objet_ids[0], body.decision, body.note, decided_by, body.mois, body.url, body.nom)


@router.post("/decisions", summary="Enregistre une décision sur un spot, ses dates d'ouverture ou un service.")
def post_decision(body: Decision, background_tasks: BackgroundTasks, admin=Depends(require_admin)):
    """
    Une seule route pour décider, depuis les pages Spots et Services : le champ `objet` dit sur quoi.

    - un spot : `{"objet": "spot", "objet_id": 1368, "decision": "garder", "note": "Vu sur Street View",
      "pertinence": "fausse", "raison": "preuve_faible"}`
    - ses dates d'ouverture : `{"objet": "ouverture", "objet_id": 1368, "statut": "periode", "debut": "01/04",
      "fin": "31/10", "convention": false}`
    - un service à relire : `{"objet": "service", "objet_ids": [2686], "file": "fermetures", "decision": "retirer",
      "pertinence": "a_corriger", "raison": "nom_adresse"}`
    - un service à confirmer, avec les corrections de sa fiche : `{"objet": "service", "objet_ids": [32369],
      "file": "confirmer", "decision": "valider_pepite", "fiche": {"maps_url": "https://www.google.com/maps/place/..."}}`
    - un service, depuis « Tous les services » : `{"objet": "service", "objet_ids": [32498], "decision": "autre_nom",
      "nom": "Cave de Keruzas"}`

    Un spot ou un service inconnu, une action non permise, une date ou un lien mal tapé est refusé (422) avec le motif ;
    une note de la proposition (`pertinence`, `raison`) qui ne va pas est refusée (400). Rien n'est alors enregistré.
    Répond par la décision reçue ; la page recharge ensuite sa liste. Pour un service, `decision_ids` donne les numéros des
    décisions enregistrées, la plus récente d'abord : la page propose de les annuler aussitôt (DELETE /decisions/{id}).
    """
    # Un service confirmé et affiché fait repasser la règle des doublons sur ses villes, après la réponse : elle parcourt
    # toute la base (environ 8 s le 14 décembre 2026), l'admin n'a pas à l'attendre (issue #508).
    decision_ids = []
    try:
        if body.objet == "spot":
            decide_spot(body, admin["username"])
        elif body.objet == "ouverture":
            decide_opening(body, admin["username"])
        else:
            shown_ids, decision_ids = decide_service(body, admin["username"])
            if shown_ids:
                background_tasks.add_task(poi_duplicates_service.after_shown, shown_ids)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {**body.model_dump(), "decision_ids": decision_ids}


@router.get("/decisions", summary="Relit les décisions déjà prises sur les services ou sur les spots, avec des filtres.")
def get_decisions(objet: Literal["services", "spots"] = "services", ville: int | None = None,
                  commune: str | None = None, periode: str | None = None,
                  auteur: str | None = None, decision: str | None = None, nom: str | None = None, page: int = 1,
                  _admin=Depends(require_admin)):
    """
    Les décisions encore valables, la plus récente d'abord, par pages de 50 (`page`). `objet` : `services` (par défaut) ou
    `spots`, ouvertures comprises. Tous les filtres sont facultatifs et se combinent ; un filtre vide compte comme absent.

    - `ville` : l'identifiant d'une ville de l'application, ou `commune`, celle d'une adresse qui n'en est pas une ;
    - `periode` : `semaine` (depuis sept jours) ou `aujourdhui`, à l'heure de Paris ;
    - `auteur` : `administratrice` ou `regle` ;
    - `decision` : le nom d'une décision, parmi ceux que donne `decision_choices` ;
    - `nom` : un bout du nom du service ou du spot.

    `counts` dit combien de décisions valables il y a en tout, sans tenir compte des filtres ; pour les spots, il compte à
    part les spots gardés, les spots retirés et les ouvertures corrigées. Une ville, une période ou
    un auteur inconnus sont refusés (422).
    """
    past = past_spot_decisions if objet == "spots" else past_decisions
    try:
        return past.search(city_id=ville, town=commune, period=periode or None, author=auteur or None,
                           decision=decision or None, name=nom, page=page)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.delete("/decisions/{decision_id}", summary="Annule une décision (spot, ouverture, service) ; elle reste enregistrée.")
def delete_decision(decision_id: int, _admin=Depends(require_admin)):
    """
    Annule une décision, quelle que soit la page d'où vient le clic : ce qu'elle avait changé revient comme avant, et
    elle reste en base, marquée annulée. Une décision inconnue ou déjà annulée (double clic) est refusée (422), comme
    une décision suivie d'une autre, encore valable, sur le même spot ou le même service : la plus récente s'annule d'abord.
    Répond par la décision annulée : son numéro, ce qu'elle visait (objet_type, objet_id).
    """
    try:
        return decisions.cancel_decision(decision_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.put("/decisions/{decision_id}", summary="Corrige le texte « À savoir » gardé par une décision sur un spot.")
def put_decision(decision_id: int, body: TextCorrection, _admin=Depends(require_admin)):
    """
    Corrige le texte « À savoir » d'une décision sur un spot, sans refaire la décision. Un numéro qui n'est pas celui
    d'une décision de spot encore valable est refusé (422). Répond par la décision et son nouveau texte.
    """
    try:
        spots_review.correct_a_savoir(decision_id, body.a_savoir)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"id": decision_id, "a_savoir": body.a_savoir}
