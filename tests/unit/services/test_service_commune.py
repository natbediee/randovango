"""La commune des services sans adresse (services/service_commune.py), pour leur bouton Google Maps. Ni réseau ni base."""
from unittest.mock import MagicMock

import pytest
import requests

from services import service_commune

BODILIS = {"id": 7, "name": "Bodilis"}
HERMINE = (48.5303, -4.11623)


@pytest.mark.parametrize("name,category,expected", [
    ("L'Hermine", "restaurant", True),
    ("Iliz Coz", "attraction", True),
    ("Laverie Carnot", "laundry", False),
    ("Lavoir", "drinking_water", False),
    ("Toilettes", "toilets", False),
    ("Sanitaires", "shower", False),
    ("Station Total", "fuel", False),
    ("Mairie", "townhall", False),
])
def test_only_a_proper_name_shown_in_a_tab_is_searched_by_its_commune(name, category, expected):
    """Un nom propre se cherche avec sa commune ; un nom courant, l'eau, les toilettes, une douche ou une station non."""
    assert service_commune.searches_by_commune(name, category) is expected


def test_a_new_position_clears_the_commune():
    """Une position corrigée efface la commune, qui décrivait l'ancien endroit ; un simple renommage n'y touche pas."""
    assert service_commune.reset_commune({"latitude": 48.5, "longitude": -4.1}) == {
        "latitude": 48.5, "longitude": -4.1, "commune": None}
    assert service_commune.reset_commune({"name": "L'Hermine"}) == {"name": "L'Hermine"}


def test_a_place_outside_france_gets_no_commune(monkeypatch):
    """Un café de Genève n'a pas de commune française : il reste sans commune, et les autres services continuent."""
    answers = {HERMINE[0]: "Bodilis", 46.2: None}
    monkeypatch.setattr(service_commune, "commune_name_at", lambda latitude, longitude, timeout: answers[latitude])
    assert service_commune.find_communes({1: (46.2, 6.15), 2: HERMINE}) == {2: "Bodilis"}


def test_a_silent_api_stops_the_search_and_keeps_what_was_found(monkeypatch):
    """Quand l'API de l'État ne répond plus, la recherche s'arrête à ce groupe et garde les communes des groupes d'avant."""
    asked = []

    def commune_name_at(latitude, longitude, timeout):
        asked.append(latitude)
        if latitude == 2:
            raise requests.ConnectionError("muette")
        return "Bodilis"

    monkeypatch.setattr(service_commune, "GROUP_SIZE", 1)
    monkeypatch.setattr(service_commune, "commune_name_at", commune_name_at)
    assert service_commune.find_communes({1: (1, 0), 2: (2, 0), 3: (3, 0)}) == {1: "Bodilis"}
    assert asked == [1, 2]


def test_the_communes_of_a_city_are_found_then_saved(monkeypatch):
    """Les services de la ville qui attendent leur commune la reçoivent, et le nombre trouvé est rendu."""
    saved = []
    monkeypatch.setattr(service_commune, "waiting_services", lambda city_id: {31608: HERMINE})
    monkeypatch.setattr(service_commune, "commune_name_at", lambda latitude, longitude, timeout: "Bodilis")
    monkeypatch.setattr(service_commune, "save_communes", lambda communes, services: saved.append(communes))
    assert service_commune.fill_communes(BODILIS) == 1
    assert saved == [{31608: "Bodilis"}]


def test_an_error_never_undoes_the_loading(monkeypatch):
    """Une base muette pendant la recherche des communes ne fait pas échouer le chargement de la ville, déjà enregistré."""
    monkeypatch.setattr(service_commune, "waiting_services", MagicMock(side_effect=RuntimeError("MySQL indisponible")))
    assert service_commune.fill_communes(BODILIS) == 0


def shown_service(**values) -> dict:
    """Un service affiché dans la supervision, sans adresse ni commune en base, trouvé en cherchant Morey-Saint-Denis."""
    return {"id": 151958, "address": None, "commune": None, "latitude": 47.1618, "longitude": 4.95517,
            "searched_city": "Morey-Saint-Denis", **values}


@pytest.mark.parametrize("values,expected", [
    ({"address": "Le Bourg, 21700 Vosne-Romanée", "commune": "Vougeot"}, "Vosne-Romanée"),
    ({"commune": "Vosne-Romanée"}, "Vosne-Romanée"),
    ({"latitude": None, "longitude": None}, "Morey-Saint-Denis"),
])
def test_the_shown_commune_is_known_without_asking_the_state(monkeypatch, values, expected):
    """L'adresse passe avant la commune en base ; sans position, il ne reste que la ville de la recherche. Rien n'est demandé."""
    monkeypatch.setattr(service_commune, "commune_name_at", MagicMock(side_effect=AssertionError("aucune demande attendue")))
    assert service_commune.shown_communes([shown_service(**values)]) == {151958: expected}


def test_the_state_places_a_service_whose_commune_is_unknown(monkeypatch):
    """« Ancien vendangeoir », trouvé depuis Morey-Saint-Denis, est placé à Vosne-Romanée d'après sa position."""
    monkeypatch.setattr(service_commune, "commune_name_at", lambda latitude, longitude, timeout: "Vosne-Romanée")
    assert service_commune.shown_communes([shown_service()]) == {151958: "Vosne-Romanée"}


@pytest.mark.parametrize("answer", [{"return_value": None}, {"side_effect": requests.ConnectionError("muette")}])
def test_an_unknown_commune_is_never_replaced_by_the_searched_city(monkeypatch, answer):
    """En mer, à l'étranger ou API muette : la commune reste inconnue, sans montrer la ville de la recherche à sa place."""
    monkeypatch.setattr(service_commune, "commune_name_at", MagicMock(**answer))
    assert service_commune.shown_communes([shown_service()]) == {151958: None}
