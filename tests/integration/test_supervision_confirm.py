"""
La file « À confirmer » de la page Services, du clic de l'administratrice jusqu'à ce que voit le voyageur à l'étape 4 :
un service dont l'agent n'a laissé aucune information se confirme comme les autres. L'affichage dépend de plusieurs
tables (le service, sa fiche, ses doutes) : il se vérifie sur une vraie base.
"""
import json
from datetime import datetime

import pytest

MAPS_LINK = "https://www.google.com/maps/place/Ferme/@48.341,-4.701,17z/data=!3d48.341!4d-4.701"


@pytest.fixture
def farm_type(base) -> int:
    """Le type « Vente à la ferme »."""
    return base.insert("services", name="Vente à la ferme", category="farm")


@pytest.fixture
def treated_town(base, city, farm_type) -> None:
    """L'agent des commerces est passé à Plougonvelin : seuls les commerces qui ont une fiche y sont montrés."""
    poi = base.insert("poi", name="Ferme voisine", latitude=48.342, longitude=-4.70, masque=0,
                      address="Kerzavid, 29217 Plougonvelin")
    base.insert("poi_service", poi_id=poi, service_id=farm_type)
    base.insert("commerces", poi_id=poi, genre="ferme", categorie="producteur", trouve_le=datetime.now())


def waiting_farm(base, city: int, farm_type: int, latitude=48.341, longitude=-4.701) -> int:
    """Une ferme masquée, à confirmer, dont le signal ne porte pas les informations de l'agent (La Ferme de Kerdalar)."""
    poi = base.insert("poi", name="La Ferme de Kerdalar", latitude=latitude, longitude=longitude, masque=1, verifie=0,
                      description="Ferme et magasin.", address="Kerdalar, 29217 Plougonvelin")
    base.insert("poi_service", poi_id=poi, service_id=farm_type)
    base.insert("histo_poi", poi_id=poi, city_id=city, inserted_at=datetime.now())
    base.insert("poi_signals", poi_id=poi, source="agent_commerces", signal_type="a_confirmer", detected_at=datetime.now(),
                detail=json.dumps({"page": None, "raison": "masqué sans décision ni signal"}))
    return poi


def cards_to_confirm(admin_api) -> list:
    """Les cartes de la file « À confirmer »."""
    response = admin_api.get("/api/supervision/reviews/services", params={"file": "confirmer"})
    assert response.status_code == 200
    return response.json()["cards"]


def decide(admin_api, poi: int, decision: str):
    """Le clic sur un bouton de la carte."""
    return admin_api.post("/api/supervision/decisions", json={"objet": "service", "objet_ids": [poi], "file": "confirmer",
                                                              "decision": decision})


def shops_shown(api, city: int) -> dict:
    """Les commerces que le voyageur voit à l'étape 4 : {nom : sa carte}."""
    return {shop["name"]: shop for shop in api.get("/api/step4/poi", params={"city_id": city}).json()["commerce"]}


def test_a_farm_without_agent_information_is_confirmed_and_shown(admin_api, base, city, farm_type, treated_town):
    """Confirmée, La Ferme de Kerdalar quitte la file et s'affiche au voyageur avec son nom, son adresse et son type."""
    farm = waiting_farm(base, city, farm_type)
    [card] = cards_to_confirm(admin_api)
    assert [button["action"] for button in card["boutons"]][:2] == ["valider_pepite", "retirer"]
    assert "La Ferme de Kerdalar" not in shops_shown(admin_api, city)

    assert decide(admin_api, farm, "valider_pepite").status_code == 200

    assert cards_to_confirm(admin_api) == []
    shown = shops_shown(admin_api, city)["La Ferme de Kerdalar"]
    assert (shown["address"], shown["service_type"], shown["description"], shown["verifie"]) == (
        "Kerdalar, 29217 Plougonvelin", "Producteur, ferme", "Ferme et magasin.", 1)


def test_cancelling_the_confirmation_hides_the_farm_again(admin_api, base, city, farm_type, treated_town):
    """Annuler la confirmation cache de nouveau la ferme et la remet dans la file, où elle peut encore être confirmée."""
    farm = waiting_farm(base, city, farm_type)
    decide(admin_api, farm, "valider_pepite")
    [decision] = base.read("SELECT id FROM decisions WHERE objet_id = %s", farm)

    assert admin_api.delete(f"/api/supervision/decisions/{decision['id']}").status_code == 200

    assert "La Ferme de Kerdalar" not in shops_shown(admin_api, city)
    assert [card["poi_id"] for card in cards_to_confirm(admin_api)] == [farm]
    assert decide(admin_api, farm, "valider_pepite").status_code == 200


def test_a_removed_farm_leaves_the_queue_and_stays_hidden(admin_api, base, city, farm_type, treated_town):
    """Retirée, la ferme quitte la file et reste cachée au voyageur."""
    farm = waiting_farm(base, city, farm_type)
    assert decide(admin_api, farm, "retirer").status_code == 200
    assert cards_to_confirm(admin_api) == []
    assert "La Ferme de Kerdalar" not in shops_shown(admin_api, city)


def test_a_farm_without_position_needs_its_google_maps_link_first(admin_api, base, city, farm_type, treated_town):
    """Sans position, la confirmation est refusée et la ferme reste dans la file ; avec son lien Google Maps, elle s'affiche."""
    farm = waiting_farm(base, city, farm_type, latitude=None, longitude=None)

    refused = decide(admin_api, farm, "valider_pepite")
    assert refused.status_code == 422 and "lien Google Maps" in refused.json()["detail"]
    assert [card["poi_id"] for card in cards_to_confirm(admin_api)] == [farm]

    saved = admin_api.put(f"/api/supervision/services/{farm}", json={"changes": {"maps_url": MAPS_LINK}, "file": "confirmer"})
    assert saved.status_code == 200
    assert decide(admin_api, farm, "valider_pepite").status_code == 200
    assert "La Ferme de Kerdalar" in shops_shown(admin_api, city)


def test_a_doubtful_station_keeps_its_own_buttons(admin_api, base, city):
    """Une station-service muette garde ses boutons « Garder tel quel » et « Retirer le lieu », et rien de plus."""
    fuel = base.insert("services", name="Station-service", category="fuel")
    station = base.insert("poi", name="Carrefour", latitude=48.34, longitude=-4.70, masque=1, address="29217 Plougonvelin")
    base.insert("poi_service", poi_id=station, service_id=fuel)
    base.insert("poi_signals", poi_id=station, source="carburants_etat", signal_type="station_muette",
                detected_at=datetime.now(), detail=json.dumps({"raison": "aucun prix depuis six mois"}))
    [card] = cards_to_confirm(admin_api)
    assert [button["action"] for button in card["boutons"]] == ["garder", "retirer", "autre_nom", "autre_lien", "autre_maps"]
    assert decide(admin_api, station, "valider_pepite").status_code == 422
