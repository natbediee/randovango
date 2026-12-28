"""
L'onglet Agents de la supervision (issue #260, section « Agents » de /docs) : ce que les agents IA ont trouvé
(services/supervision/agents_found.py) et ce qu'ils ont coûté (services/supervision/agents_cost.py). Lecture seule : lancer et reprendre un passage restent dans les routes des passages
(api/routers/supervision_passages.py). Toutes les routes sont réservées aux admins (require_admin).
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException

from api.dependencies import require_admin
from services.supervision import agents_cost, agents_found, agents_passages

router = APIRouter()


@router.get("/agents/found", responses={404: {"description": "Ce fichier exécuté n'existe pas."}},
            summary="Ce qu'un fichier exécuté a produit : spots étape par étape, services, pépites et coût.")
def get_found(passage_id: str | None = None, _admin=Depends(require_admin)):
    """
    Ce que les agents ont trouvé pour un fichier exécuté (une lecture de la source des spots sur une ville) : le
    traitement des spots étape par étape, les spots proposés et masqués, les services rattachés par origine et par
    type, les pépites nommées et le coût de tous les passages que ce fichier a déclenchés. Sans `passage_id`, le
    fichier le plus récent. La liste des fichiers à choisir (ville et date) vient avec.
    """
    found = agents_found.get_found(passage_id or None)
    if found is None:
        raise HTTPException(status_code=404, detail="Ce fichier exécuté n'existe pas.")
    return found


@router.get("/agents/cost", responses={422: {"description": "Famille d'agents inconnue."}},
            summary="Ce que les agents ont coûté : chiffres clés, tokens par jour, bilan par agent, passages, appels.")
def get_cost(jour: date | None = None, depuis: date | None = None, passage_id: str | None = None, famille: str | None = None,
             agent: str | None = None, ville: int | None = None, _admin=Depends(require_admin)):
    """
    Ce que les appels d'agents ont coûté, pour les filtres choisis : une période (un jour de Paris, tous les jours
    depuis une date, ou un passage ; sinon depuis le début), une famille d'agents ou un agent, une ville (son identifiant). Vient avec : les choix des filtres,
    le coût total et ses chiffres clés, les tokens par jour (tous les jours, ceux de la période marqués), le bilan par
    agent, les passages et les derniers appels.
    """
    if famille and famille not in dict(agents_cost.FAMILIES):
        raise HTTPException(status_code=422, detail=f"Famille d'agents inconnue : {famille}.")
    return agents_cost.get_cost(jour=jour, depuis=depuis, passage_id=passage_id or None, famille=famille or None,
                                agent=agent or None, city_id=ville)


@router.get("/agents/cities", summary="Les villes où lancer un passage, la dernière intégrée d'abord.")
def get_cities(_admin=Depends(require_admin)):
    """
    Toutes les villes, pour le formulaire « Lancer un passage » de la vue « Passages des services » :
    [{"id": 160, "nom": "Quiberon", "integree_le": "2026-12-06T22:52:47+01:00"}]. integree_le est la date du premier
    passage de la chaîne des spots de la ville (null pour une ville d'avant les passages). Le lancement lui-même se fait
    par POST /api/supervision/passages.
    """
    return agents_passages.list_cities()


@router.get("/agents/passages", summary="Les passages en cours, à venir et les derniers finis, toutes chaînes ou une seule.")
def get_service_passages(limite: int = 20, chaine: str | None = None, _admin=Depends(require_admin)):
    """
    La vue « Passages » : en_cours (tout ce qui tourne) et en_file (dans l'ordre de départ), toutes chaînes confondues ;
    derniers compte les `limite` derniers passages finis ou en échec, de toutes les chaînes ou de la seule `chaine`
    (services, pepites, spots, osm…), sans ceux d'avant les passages (origine « ancien »). Une chaîne inconnue est
    refusée (422). Un passage se lance par POST /api/supervision/passages et se reprend par
    POST /api/supervision/passages/{passage_id}/resume.
    """
    try:
        return agents_passages.list_service_passages(limite, chaine)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
