"""
La recherche de la supervision : retrouver n'importe quel service ou spot pour le corriger, même sans rien à relire
(« Tous les spots » et « Tous les services »), et parcourir les pépites (section « Recherche » de /docs).

En lecture seule : ces routes ne changent rien en base. Elles sont réservées aux admins (require_admin).
"""
from fastapi import APIRouter, Depends, HTTPException

from api.dependencies import require_admin
from services.supervision import pepites_search, services_edit, spots_edit

router = APIRouter()


@router.get("/search/services", summary="Trouve n'importe quel service à corriger, signalé ou non.")
def get_service_search(ville: int | None = None, service: str | None = None, type: str | None = None,
                       nom: str | None = None, commune: str | None = None, page: int = 1, numero: int | None = None,
                       _admin=Depends(require_admin)):
    """
    Les services qui répondent aux filtres : `ville` (l'identifiant d'une ville de l'application) ou `commune` (celle
    d'une adresse, quand ce n'est pas une ville de l'application, par exemple « Guilvinec »), `service` (la catégorie),
    `type` (la sous-catégorie), `nom`, `numero` (un seul service, celui d'une décision passée). Il faut au moins une ville, une commune, une catégorie, un numéro ou deux lettres du nom :
    sinon la liste est vide. Elle vient par pages de 50 (`page`). Une ville inconnue est refusée (422).
    """
    try:
        return service_search({"ville": ville, "service": service, "type": type, "nom": nom, "commune": commune,
                               "page": page, "numero": numero})
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.get("/search/spots", summary="Trouve n'importe quel spot à corriger, en vérification ou non.")
def get_spot_search(ville: int | None = None, nom: str | None = None, commune: str | None = None,
                    numero: int | None = None, _admin=Depends(require_admin)):
    """
    Les spots d'une ville de l'application (`ville`, son identifiant) ou d'une `commune` qui n'en est pas une, ceux dont
    le nom contient `nom` (deux lettres au moins), ou les deux ensemble. `numero` : un seul spot, celui d'une décision
    passée. Sans ville, commune, nom ni numéro, la liste est vide ;
    elle montre 50 spots au plus, et `total` dit combien il y en a. Une ville inconnue est refusée (422).
    """
    try:
        return spot_search({"ville": ville, "nom": nom, "commune": commune, "numero": numero})
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.get("/search/pepites", summary="Parcourt les pépites trouvées par Vany.")
def get_pepite_search(ville: int | None = None, commune: str | None = None, categorie: str | None = None,
                      etat: str | None = None, nom: str | None = None, page: int = 1, _admin=Depends(require_admin)):
    """
    Les pépites d'une ville de l'application (`ville`, son identifiant) ou d'une `commune` qui n'en est pas une, sinon
    toutes, les dernières trouvées d'abord, par pages de 50 (`page`). `categorie` : `lieu`, `point_de_vue`, `activite`,
    `evenement`, `marche` ou `producteur`. `etat` : `en_cours` (par défaut) ou `terminees`, celles dont la date de fin
    est passée. `nom` : un bout du nom. Une ville, une catégorie ou un état inconnus sont refusés (422).
    """
    try:
        return pepites_search.search(ville, commune or None, categorie or None, etat or pepites_search.ONGOING,
                                     nom or None, page)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


def service_search(data: dict) -> dict:
    """
    La recherche de « Tous les services ». Un filtre vide ("") compte comme absent.
    """
    return services_edit.search(data.get("ville"), data.get("service") or None, data.get("type") or None,
                                data.get("nom") or None, data.get("commune") or None, data.get("page") or 1,
                                data.get("numero"))


def spot_search(data: dict) -> dict:
    """La recherche de « Tous les spots » : aussi la réponse des routes de correction d'un spot."""
    return spots_edit.search(data.get("ville"), data.get("nom") or None, data.get("commune") or None,
                             spot_id=data.get("numero"))
