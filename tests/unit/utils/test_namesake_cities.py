"""
Deux villes du même nom (geo_utils) : la supervision les distingue par leur département et leur code postal, sans base.
"""
from utils import geo_utils

MORBIHAN = {"id": 233, "name": "Saint-Aignan", "commune": "Saint-Aignan", "insee": "56203", "department": "Morbihan"}
GIRONDE = {"id": 1202, "name": "Saint-Aignan", "commune": "Saint-Aignan", "insee": "33365", "department": "Gironde"}
CONQUET = {"id": 1, "name": "Le Conquet", "commune": "Le Conquet", "insee": "29040", "department": "Finistère"}
LOCHRIST = {"id": 2, "name": "Lochrist", "commune": "Le Conquet", "insee": "29040", "department": "Finistère"}


def test_only_the_namesakes_carry_their_department():
    """Seules les villes au nom partagé donnent leur département : Le Conquet s'affiche comme avant."""
    assert geo_utils.namesake_departments([MORBIHAN, GIRONDE, CONQUET]) == {233: "Morbihan", 1202: "Gironde"}


def test_each_namesake_gets_its_own_postcodes():
    """Taper « 56480 » propose le Saint-Aignan du Morbihan, « 33126 » celui de la Gironde."""
    addresses = ["22 rue de Guerlédan, 56480 Saint-Aignan", "Le Bourg, 33126 Saint-Aignan"]
    codes, towns = geo_utils.town_choices(addresses, [MORBIHAN, GIRONDE])
    assert codes == {233: ["56480"], 1202: ["33126"]} and towns == []


def test_a_postcode_of_no_known_namesake_is_left_out():
    """Un Saint-Aignan d'un autre département (41110, Loir-et-Cher) ne donne son code postal à aucun des deux."""
    assert geo_utils.town_choices(["Quai, 41110 Saint-Aignan"], [MORBIHAN, GIRONDE]) == ({}, [])


def test_a_locality_is_not_a_namesake_of_its_commune():
    """Lochrist est dans la commune du Conquet : ce n'est pas une autre ville du même nom."""
    assert geo_utils.namesakes(LOCHRIST, [CONQUET, MORBIHAN]) == []
    assert geo_utils.namesakes(MORBIHAN, [CONQUET, MORBIHAN, GIRONDE]) == [GIRONDE]


def test_a_namesake_is_named_with_its_department():
    """« Saint-Aignan (Gironde) » dans les pages de la supervision ; Le Conquet, seul de son nom, s'écrit sans département."""
    departments = geo_utils.namesake_departments([MORBIHAN, GIRONDE, CONQUET])
    assert geo_utils.city_label(GIRONDE, departments) == "Saint-Aignan (Gironde)"
    assert geo_utils.city_label(CONQUET, departments) == "Le Conquet"
