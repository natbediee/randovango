"""
Deux villes du même nom dans la supervision, page Services : Saint-Aignan est dans le Morbihan et en Gironde. Filtrer
sur l'une d'elles donnait une erreur 500, car la ville était cherchée par son nom seul (28 décembre 2026).
"""
from datetime import datetime

import pytest


@pytest.fixture
def namesakes(base) -> dict:
    """Les deux Saint-Aignan et Quimper, avec un service à relire dans chacune : {département : identifiant de la ville}."""
    source = base.insert("sources", name="osm")
    places = [("Saint-Aignan", "56203", "Morbihan", 48.1831, -3.01364, "Le Saint Aignan", "56480 Saint-Aignan"),
              ("Saint-Aignan", "33365", "Gironde", 44.9445, -0.29865, "Le Fronsac", "33126 Saint-Aignan"),
              ("Quimper", "29232", "Finistère", 47.996, -4.102, "Akira", "29000 Quimper")]
    cities = {}
    for name, insee, department, latitude, longitude, service, address in places:
        city = base.insert("cities", name=name, commune=name, insee=insee, department=department,
                           latitude=latitude, longitude=longitude)
        poi = base.insert("poi", name=service, address=address, latitude=latitude, longitude=longitude, source_id=source)
        base.insert("histo_poi", poi_id=poi, city_id=city)
        base.insert("poi_signals", poi_id=poi, source="agent", signal_type="a_confirmer", statut="a_relire",
                    detected_at=datetime.now(), detail="{}")
        cities[department] = city
    return cities


def reviews(admin_api, city) -> dict:
    """Ce que reçoit la page Services pour cette ville (son identifiant ou son nom), toutes files réunies."""
    response = admin_api.get("/api/supervision/reviews/services", params={"file": "tous", "ville": city})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("department, service", [("Morbihan", "Le Saint Aignan"), ("Gironde", "Le Fronsac")])
def test_each_namesake_shows_only_its_own_services(namesakes, admin_api, department, service):
    """Chaque Saint-Aignan montre ses services à relire et pas ceux de l'autre ; la réponse dit laquelle est choisie."""
    data = reviews(admin_api, namesakes[department])
    assert [card["nom"] for card in data["cards"]] == [service]
    assert data["ville"] == {"id": namesakes[department], "name": "Saint-Aignan", "departement": department}


def test_the_filter_tells_the_namesakes_apart(namesakes, admin_api):
    """Le filtre propose les deux Saint-Aignan avec leur département et leur code postal ; Quimper, seule de son nom, reste sans département."""
    offered = {city["id"]: (city["name"], city["departement"], city["codes"]) for city in reviews(admin_api, "")["cities"]}
    assert offered == {namesakes["Morbihan"]: ("Saint-Aignan", "Morbihan", ["56480"]),
                       namesakes["Gironde"]: ("Saint-Aignan", "Gironde", ["33126"]),
                       namesakes["Finistère"]: ("Quimper", "", ["29000"])}


def test_an_old_link_with_a_city_name_still_works(namesakes, admin_api):
    """Un ancien lien garde le nom de la ville (?ville=Quimper) : il ouvre toujours ses services."""
    assert [card["nom"] for card in reviews(admin_api, "Quimper")["cards"]] == ["Akira"]


@pytest.mark.parametrize("city, reason", [("Saint-Aignan", "Plusieurs villes s'appellent Saint-Aignan"),
                                          ("Atlantide", "Ville inconnue"), ("999999", "Ville inconnue")])
def test_a_city_that_cannot_be_told_is_refused(namesakes, admin_api, city, reason):
    """Un nom porté par deux villes, ou une ville inconnue, est refusé (422) avec son motif, au lieu d'une erreur 500."""
    response = admin_api.get("/api/supervision/reviews/services", params={"file": "tous", "ville": city})
    assert response.status_code == 422
    assert response.json()["detail"].startswith(reason)


@pytest.mark.parametrize("department, service", [("Morbihan", "Le Saint Aignan"), ("Gironde", "Le Fronsac")])
def test_modifier_shows_the_services_of_the_right_namesake(namesakes, admin_api, department, service):
    """Le lien « voir Modifier » ouvre la bonne ville : avant, chaque Saint-Aignan y montrait aussi les services de l'autre."""
    data = admin_api.get("/api/supervision/search/services", params={"ville": namesakes[department]}).json()
    assert [card["nom"] for card in data["cards"]] == [service]


def test_the_summary_counts_the_services_of_one_namesake(namesakes, admin_api):
    """Le bilan d'un Saint-Aignan compte ses services à relire, comme la page Services, sans ceux de l'autre."""
    data = admin_api.get("/api/supervision/reviews/summary", params={"ville": namesakes["Morbihan"]}).json()
    assert data["services"]["a_relire"] == 1
