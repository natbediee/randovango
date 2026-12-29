"""
Les codes postaux de la recherche de ville de la supervision (postcode_utils) : la vraie liste officielle du dépôt, sans base.
"""
import pytest

from utils.postcode_utils import city_choice, official_postcodes


@pytest.mark.parametrize("insee, codes", [
    ("29217", ["29930"]),                       # Pont-Aven
    ("01001", ["01400"]),                       # le zéro du début est gardé
    ("35238", ["35000", "35200", "35700"]),     # Rennes
])
def test_a_commune_gives_its_official_postcodes(insee, codes):
    """Le code INSEE d'une commune donne tous ses codes postaux."""
    assert official_postcodes()[insee] == codes


def test_every_borough_of_marseille_is_a_postcode_of_the_city():
    """Marseille a un code postal par arrondissement : chacun des seize doit la trouver."""
    assert official_postcodes()["13055"] == [f"130{number:02}" for number in range(1, 17)]


def test_two_namesakes_keep_their_own_postcode():
    """Les deux Saint-Aignan ont chacune leur département et leur code postal, même sans adresse de service."""
    morbihan = {"id": 233, "name": "Saint-Aignan", "insee": "56203", "country": "France"}
    gironde = {"id": 1202, "name": "Saint-Aignan", "insee": "33365", "country": "France"}
    departments = {233: "Morbihan", 1202: "Gironde"}
    choices = [city_choice(city, departments) for city in (morbihan, gironde)]
    assert [(choice["departement"], choice["codes"]) for choice in choices] == [("Morbihan", ["56480"]), ("Gironde", ["33126"])]


def test_the_official_postcodes_win_over_the_addresses():
    """Une adresse de Vannes en CEDEX (56017) n'ajoute pas ce code à la ville."""
    vannes = {"id": 4, "name": "Vannes", "insee": "56260", "country": "France"}
    assert city_choice(vannes, {}, ["56000", "56017"])["codes"] == ["56000"]


def test_a_foreign_city_gives_the_postcodes_of_its_addresses_or_its_country():
    """Une ville étrangère n'est pas dans la liste : elle prend les codes de ses adresses, et donne toujours son pays."""
    geneva = {"id": 389, "name": "Genève", "insee": None, "country": "Suisse"}
    assert city_choice(geneva, {}) == {"id": 389, "name": "Genève", "departement": "", "codes": [], "pays": "Suisse"}
    assert city_choice(geneva, {}, {"25551"})["codes"] == ["25551"]
