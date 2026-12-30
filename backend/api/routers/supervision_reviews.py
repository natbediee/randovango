"""
Les relectures de la supervision : ce qui reste à trancher (carte #186, section « Relectures » de /docs).

Une route par relecture (spots, services, bilan), en lecture seule : elles ne changent rien en base. Les gestes
(décider, annuler, corriger) sont dans les routes des décisions. Toutes sont réservées aux admins (require_admin).
"""
from fastapi import APIRouter, Depends, HTTPException

from api.dependencies import require_admin
from services.supervision import cities_overview, services_edit, services_review, spots_review, summary

router = APIRouter()


@router.get("/reviews/spots", summary="Les spots qui attendent une décision humaine (retrait proposé, ou non vérifiés).")
def get_spot_reviews(ville: int | None = None, commune: str | None = None, categorie: str | None = None,
                     probleme: str | None = None, nom: str | None = None, _admin=Depends(require_admin)):
    """
    Les spots à trancher (retrait proposé par l'agent, ou non vérifié), avec les preuves de l'agent, les dernières
    décisions et les ouvertures décidées. Filtres : `ville` (l'identifiant d'une ville de l'application), `commune`
    (celle d'une adresse, quand ce n'est pas une ville de l'application), `categorie` (gratuit, payant, autres),
    `probleme` (retrait, non_verifie), `nom` (un bout du nom du spot). Une catégorie ou un problème inconnu est refusé (422).
    """
    try:
        return spots_review.get_reviews(ville, commune or None, categorie or None, probleme or None, nom or None)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.get("/reviews/services", summary="Les vérifications de services qui attendent une décision humaine, une file à la fois.")
def get_service_reviews(file: str = "liens", service: str | None = None, ville: str | None = None,
                        type: str | None = None, commune: str | None = None, nom: str | None = None,
                        _admin=Depends(require_admin)):
    """
    Une file des services à relire (`file` : liens, fermetures, saison, doublons, confirmer, ou tous). Filtres :
    `service` (la catégorie), `type` (la sous-catégorie), `ville` (une ville de l'application) ou `commune` (celle
    d'une adresse, quand ce n'est pas une ville de l'application), `nom` (un bout du nom du service). `ville` est l'identifiant de la ville ; son nom est
    encore accepté quand une seule ville le porte. Une file ou une ville inconnue, ou un nom porté par plusieurs
    villes, est refusé (422).
    """
    try:
        return service_reviews(file, service or None, ville or None, type or None, commune or None, nom or None)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


def service_reviews(file: str, service: str | None = None, city: str | None = None, kind: str | None = None,
                    town: str | None = None, name: str | None = None) -> dict:
    """
    Une file de relecture des services, chaque lieu avec sa fiche complète (services_edit.attach_sheets) : ce que
    montre la page Services, et la réponse des routes de décision sur un service tant qu'elles la renvoient.
    """
    return services_edit.attach_sheets(services_review.get_reviews(file, service, city, kind, town, name))


@router.get("/reviews/summary", summary="Combien de décisions restent à prendre, file par file.")
def get_summary(ville: int | None = None, commune: str | None = None, listes: bool = True,
                _admin=Depends(require_admin)):
    """
    Le bilan : combien il reste à trancher, file par file, et les notes données aux propositions des agents. Il dit aussi
    ce qu'il y a : les spots et les services (`ville`), et les pépites (`pepites`, sans les évènements déjà finis).
    Un seul filtre : `ville` (l'identifiant d'une ville de l'application) ou `commune` (celle d'une adresse). Une ville
    inconnue est refusée (422). Avec `listes=false`, la réponse vient sans les listes de la recherche de ville
    (`cities` et `towns`), dont l'accueil de la supervision n'a pas besoin.
    """
    try:
        data = summary.get_summary(ville, commune or None)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return data if listes else without_lists(data)


# Les listes de la recherche de ville du bilan : environ 175 villes et 120 communes, que seule la page Bilan affiche.
CITY_SEARCH_LISTS = ("cities", "towns")


def without_lists(data: dict) -> dict:
    """Le bilan sans les listes de la recherche de ville (CITY_SEARCH_LISTS) : tout le reste est rendu tel quel."""
    return {key: value for key, value in data.items() if key not in CITY_SEARCH_LISTS}


@router.get("/reviews/cities", summary="Les villes qui demandent un œil : à trancher, ou mise à jour en échec.")
def get_city_flags(_admin=Depends(require_admin)):
    """
    Les pastilles de la liste de l'onglet Villes : [{"id": 622, "a_trancher": 3, "echecs": 1}]. `a_trancher` est le
    `total` de GET /reviews/summary?ville=622 ; `echecs` compte les mises à jour dont le dernier essai a échoué. Une ville
    absente n'a rien à trancher ni en échec. Les noms et les codes postaux des villes viennent de GET /search/spots.
    """
    return cities_overview.list_flags()
