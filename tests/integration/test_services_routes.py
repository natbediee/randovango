"""
La route des services (/api/step4/poi), appelée comme le fait l'étape 4 : les textes écrits par les agents des
restaurants et des commerces arrivent dans le bon onglet, et ce que la supervision a écarté n'arrive pas.
"""
from datetime import datetime

import pytest


@pytest.fixture
def add_service(base):
    """Ajoute un service de Plougonvelin : add_service("Riboul", "restaurant") ; rend son identifiant."""
    def add(name: str, category: str, **values) -> int:
        poi = base.insert("poi", name=name, **({"latitude": 48.341, "longitude": -4.70, "verifie": 1,
                                                "address": "1 rue du Bourg, 29217 Plougonvelin"} | values))
        service = base.insert("services", name=category, category=category)
        base.insert("poi_service", poi_id=poi, service_id=service)
        return poi
    return add


def services_of(api, city: int) -> dict:
    """La réponse de l'étape 4 pour cette ville, onglet par onglet."""
    response = api.get("/api/step4/poi", params={"city_id": city})
    assert response.status_code == 200
    return response.json()


def test_step4_shows_the_sheet_written_by_the_restaurant_agent(api, base, city, add_service):
    """Un restaurant arrive avec la phrase de l'agent, sa catégorie, son budget et ses jours de fermeture."""
    riboul = add_service("Riboul", "restaurant")
    base.insert("restaurants", poi_id=riboul, genre="crêperie", pourquoi="Crêpes au blé noir du pays.", categorie="regionale",
                budget="15 à 20 €", jours_fermeture="lundi", trouve_le=datetime.now())

    [table] = services_of(api, city)["restauration"]

    assert table["name"] == "Riboul"
    assert table["description"] == table["pourquoi"] == "Crêpes au blé noir du pays."
    assert table["service_type_label"] == "Cuisine régionale"
    assert (table["budget"], table["jours_fermeture"]) == ("15 à 20 €", "lundi")
    assert table["badge"]["text"] == "Vérifié"


def test_step4_shows_the_sheet_written_by_the_shop_agent(api, base, city, add_service):
    """Un marché arrive dans l'onglet des commerces avec la phrase de l'agent et son jour."""
    market = add_service("Marché de Plougonvelin", "marketplace")
    base.insert("commerces", poi_id=market, genre="marché", pourquoi="Les producteurs du coin.", categorie="marche",
                jours="dimanche matin", trouve_le=datetime.now())

    [shop] = services_of(api, city)["commerce"]

    assert (shop["name"], shop["pourquoi"], shop["jours"]) == ("Marché de Plougonvelin", "Les producteurs du coin.", "dimanche matin")


def test_a_place_the_agent_did_not_keep_is_not_shown(api, base, city, add_service):
    """Là où l'agent des restaurants est passé, un restaurant sans fiche n'arrive pas à l'étape 4."""
    riboul = add_service("Riboul", "restaurant")
    base.insert("restaurants", poi_id=riboul, genre="crêperie", trouve_le=datetime.now())
    add_service("Ancien restaurant d'OSM", "restaurant")

    assert [table["name"] for table in services_of(api, city)["restauration"]] == ["Riboul"]


def test_a_doubt_waiting_for_review_is_shown_as_not_verified(api, base, city, add_service):
    """Un service dont un doute attend une relecture arrive « Non vérifié », même si la base le dit vérifié."""
    riboul = add_service("Riboul", "restaurant")
    base.insert("restaurants", poi_id=riboul, genre="crêperie", trouve_le=datetime.now())
    base.insert("poi_signals", poi_id=riboul, source="agent", signal_type="fermeture_agent", detected_at=datetime.now())

    [table] = services_of(api, city)["restauration"]
    assert table["badge"]["text"] == "Non vérifié"


def test_a_hidden_service_never_reaches_the_traveller(api, city, add_service):
    """Un service masqué n'arrive pas à l'étape 4, et la phrase du haut de page ne compte que les services montrés."""
    add_service("Point d'eau du port", "drinking_water")
    add_service("Point d'eau supprimé", "drinking_water", masque=1)

    answer = services_of(api, city)

    assert [water["name"] for water in answer["eau"]] == ["Point d'eau du port"]
    assert answer["subtitles"]["eau"].startswith("1 ")


def test_an_unknown_city_gives_empty_tabs(api, base):
    """Une ville inconnue donne des onglets vides, pas une erreur."""
    answer = services_of(api, 999999)
    assert answer["restauration"] == [] and answer["commerce"] == []
