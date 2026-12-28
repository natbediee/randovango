"""
Les dates de mise à jour des données de l'État, pour la page « Sources et crédits » du front (issue #214).

La Licence Ouverte demande de citer la source et la date de sa dernière mise à jour. Deux jeux sont relus en entier
et gardent cette date dans sources.lu_le : les prix des carburants (rafraîchis une fois par jour au début d'un voyage)
et FINESS (les pharmacies). Le registre des entreprises, lui, est interrogé à chaque recherche des services d'une
ville : il n'a pas de date d'ensemble, la page le dit en toutes lettres.

La route est publique : ces dates ne disent rien sur un voyageur, et la page des sources se lit sans voyage.
"""
from fastapi import APIRouter

from etl.load.load_carburants import prices_read_at
from etl.load.load_pharmacies import pharmacies_read_at

router = APIRouter()


def day_or_none(read_at):
    """Le jour d'une lecture (AAAA-MM-JJ), ou None si la source n'a jamais été lue."""
    return read_at.date().isoformat() if read_at else None


@router.get("/dates", summary="Les dates de mise à jour des données de l'État.")
def source_dates():
    """
    Le jour de la dernière lecture complète des prix des carburants et de FINESS (le registre des pharmacies), pour la
    page « Sources et crédits » ; null pour une source jamais lue.
    """
    return {
        "prix_carburants": day_or_none(prices_read_at()),
        "finess": day_or_none(pharmacies_read_at()),
    }
