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


def farm_without_position(base, city: int, farm_type: int) -> int:
    """Une ferme que l'agent a décrite, mais que rien ne place : son seul doute est « position introuvable »."""
    farm = waiting_farm(base, city, farm_type, latitude=None, longitude=None)
    detail = {"raison": "position introuvable", "fiche": {"genre": "ferme laitière", "categorie": "producteur"}}
    base.cursor.execute("UPDATE poi_signals SET detail = %s WHERE poi_id = %s", (json.dumps(detail), farm))
    return farm


def decide(admin_api, poi: int, decision: str, **sheet):
    """Le clic sur un bouton de la carte ; sheet : les corrections tapées dans la fiche (maps_url=...), s'il y en a."""
    body = {"objet": "service", "objet_ids": [poi], "file": "confirmer", "decision": decision}
    return admin_api.post("/api/supervision/decisions", json={**body, "fiche": sheet} if sheet else body)


def decisions_on(base, poi: int) -> list:
    """Les décisions enregistrées sur un service."""
    return base.read("SELECT id, decision FROM decisions WHERE objet_id = %s ORDER BY id", poi)


def state_of(base, poi: int) -> dict:
    """Ce que la confirmation d'un service change dans poi : son lien Google Maps, sa position, son affichage."""
    [row] = base.read("SELECT maps_url, latitude, longitude, masque, address FROM poi WHERE id = %s", poi)
    return row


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


def test_a_google_maps_link_and_the_confirmation_go_together(admin_api, base, city, farm_type, treated_town):
    """Coller le lien Google Maps puis « Confirmer » : aucun refus, la ferme quitte la file et s'affiche (29 décembre 2026)."""
    farm = farm_without_position(base, city, farm_type)
    assert decide(admin_api, farm, "valider_pepite", maps_url=MAPS_LINK).status_code == 200
    assert cards_to_confirm(admin_api) == []
    assert "La Ferme de Kerdalar" in shops_shown(admin_api, city)


def test_confirming_with_a_link_is_one_decision_cancelled_at_once(admin_api, base, city, farm_type, treated_town):
    """Le lien, l'adresse corrigée et la confirmation font une seule décision : l'annuler remet tout, et la ferme dans la file."""
    farm = farm_without_position(base, city, farm_type)
    before = state_of(base, farm)
    decide(admin_api, farm, "valider_pepite", maps_url=MAPS_LINK, address="Kerdalar Vihan, 29217 Plougonvelin")
    [decision] = decisions_on(base, farm)
    assert decision["decision"] == "valider_pepite"

    assert admin_api.delete(f"/api/supervision/decisions/{decision['id']}").status_code == 200

    assert state_of(base, farm) == before
    assert [card["poi_id"] for card in cards_to_confirm(admin_api)] == [farm]


def test_a_text_corrected_while_confirming_is_shown(admin_api, base, city, farm_type, treated_town):
    """Un genre et un texte corrigés avec la confirmation sont ceux que garde la fiche du service."""
    farm = farm_without_position(base, city, farm_type)
    assert decide(admin_api, farm, "valider_pepite", maps_url=MAPS_LINK, genre="fromagerie",
                  texte="Tomes au lait cru.").status_code == 200
    assert base.read("SELECT genre FROM commerces WHERE poi_id = %s", farm) == [{"genre": "fromagerie"}]
    assert shops_shown(admin_api, city)["La Ferme de Kerdalar"]["description"] == "Tomes au lait cru."


def test_a_genre_corrected_after_a_cancelled_confirmation_is_kept(admin_api, base, city, farm_type, treated_town):
    """Confirmée, annulée, puis confirmée avec un genre corrigé : la ferme garde ce genre, pas celui qu'avait préparé l'agent."""
    farm = farm_without_position(base, city, farm_type)
    decide(admin_api, farm, "valider_pepite", maps_url=MAPS_LINK)
    [decision] = decisions_on(base, farm)
    admin_api.delete(f"/api/supervision/decisions/{decision['id']}")

    assert decide(admin_api, farm, "valider_pepite", maps_url=MAPS_LINK, genre="fromagerie").status_code == 200

    assert base.read("SELECT genre FROM commerces WHERE poi_id = %s", farm) == [{"genre": "fromagerie"}]


def test_a_service_already_settled_is_refused_and_keeps_its_values(admin_api, base, city, farm_type, treated_town):
    """Une autre personne a déjà retiré la ferme : confirmer avec un lien est refusé avec le motif, et rien n'est enregistré."""
    farm = farm_without_position(base, city, farm_type)
    decide(admin_api, farm, "retirer")
    before = state_of(base, farm)

    refused = decide(admin_api, farm, "valider_pepite", maps_url=MAPS_LINK)

    assert refused.status_code == 422 and "plus rien à relire" in refused.json()["detail"]
    assert state_of(base, farm) == before
    assert [decision["decision"] for decision in decisions_on(base, farm)] == ["retirer"]


def test_a_short_link_without_position_is_refused_and_not_saved(admin_api, base, city, farm_type, treated_town):
    """Un lien Google Maps court ne porte pas de position : la confirmation est refusée en demandant le lien complet."""
    farm = farm_without_position(base, city, farm_type)
    before = state_of(base, farm)
    refused = decide(admin_api, farm, "valider_pepite", maps_url="https://maps.app.goo.gl/abc123")
    assert refused.status_code == 422 and "lien Google Maps complet" in refused.json()["detail"]
    assert state_of(base, farm) == before and decisions_on(base, farm) == []


def test_a_sheet_already_saved_does_not_stop_the_confirmation(admin_api, base, city, farm_type, treated_town):
    """La fiche envoyée est déjà celle de la base (page ouverte dans deux onglets) : le service est confirmé quand même."""
    farm = waiting_farm(base, city, farm_type)
    assert decide(admin_api, farm, "valider_pepite", address="Kerdalar, 29217 Plougonvelin").status_code == 200
    assert [decision["decision"] for decision in decisions_on(base, farm)] == ["valider_pepite"]


def save_sheet(admin_api, poi: int, file: str | None, **changes):
    """Une fiche enregistrée : depuis une carte de relecture (« Enregistrer mes corrections ») ou, sans file, « Tous les services »."""
    return admin_api.put(f"/api/supervision/services/{poi}", json={"changes": changes, "file": file})


def cancel(admin_api, decision: dict) -> None:
    """Le clic sur « annuler », dans « Décisions passées »."""
    assert admin_api.delete(f"/api/supervision/decisions/{decision['id']}").status_code == 200


@pytest.mark.parametrize("file", ["confirmer", "doublons"])
def test_saving_the_link_from_a_card_keeps_the_service_hidden(admin_api, base, city, farm_type, treated_town, file):
    """« Enregistrer mes corrections » garde le lien Google Maps, mais la ferme reste cachée et à confirmer (issue #647)."""
    farm = farm_without_position(base, city, farm_type)
    assert save_sheet(admin_api, farm, file, maps_url=MAPS_LINK).status_code == 200
    assert state_of(base, farm)["maps_url"] == MAPS_LINK
    assert [card["poi_id"] for card in cards_to_confirm(admin_api)] == [farm]
    assert "La Ferme de Kerdalar" not in shops_shown(admin_api, city)


def test_a_saved_link_is_one_decision_cancelled_at_once(admin_api, base, city, farm_type, treated_town):
    """Le lien enregistré fait une seule décision : l'annuler remet la ferme sans lien ni position."""
    farm = farm_without_position(base, city, farm_type)
    before = state_of(base, farm)
    save_sheet(admin_api, farm, "confirmer", maps_url=MAPS_LINK)
    [decision] = decisions_on(base, farm)
    assert decision["decision"] == "modifier_fiche"
    cancel(admin_api, decision)
    assert state_of(base, farm) == before


def test_a_service_saved_with_its_link_is_then_confirmed(admin_api, base, city, farm_type, treated_town):
    """Le lien enregistré d'abord, « Confirmer et afficher le lieu » ensuite : la ferme s'affiche sans redonner le lien."""
    farm = farm_without_position(base, city, farm_type)
    save_sheet(admin_api, farm, "confirmer", maps_url=MAPS_LINK)
    assert decide(admin_api, farm, "valider_pepite").status_code == 200
    assert "La Ferme de Kerdalar" in shops_shown(admin_api, city)


def test_a_link_saved_in_the_full_list_is_one_decision_cancelled_at_once(admin_api, base, city, farm_type, treated_town):
    """Dans « Tous les services », le lien affiche la ferme en une seule décision : l'annuler remet tout, et la ferme dans la file."""
    farm = farm_without_position(base, city, farm_type)
    before = state_of(base, farm)
    save_sheet(admin_api, farm, None, maps_url=MAPS_LINK, genre="fromagerie")
    assert "La Ferme de Kerdalar" in shops_shown(admin_api, city)
    [decision] = decisions_on(base, farm)
    cancel(admin_api, decision)
    assert state_of(base, farm) == before
    assert [card["poi_id"] for card in cards_to_confirm(admin_api)] == [farm]


def test_a_service_shown_from_the_full_list_is_compared_to_its_twin(admin_api, base, city, farm_type, treated_town):
    """La ferme affichée par son lien passe par la règle des doublons : à côté de sa jumelle, une seule reste affichée."""
    farm = farm_without_position(base, city, farm_type)
    twin = base.insert("poi", name="La Ferme de Kerdalar", latitude=48.341, longitude=-4.701, masque=0,
                       address="Kerdalar, 29217 Plougonvelin")
    base.insert("poi_service", poi_id=twin, service_id=farm_type)
    base.insert("histo_poi", poi_id=twin, city_id=city, inserted_at=datetime.now())
    save_sheet(admin_api, farm, None, maps_url=MAPS_LINK)
    assert len(base.read("SELECT id FROM poi WHERE name = 'La Ferme de Kerdalar' AND masque = 0")) == 1


def test_a_field_corrected_while_confirming_is_kept_from_the_agents(admin_api, base, city, farm_type, treated_town):
    """Le lien Google Maps et l'adresse donnés en confirmant sont protégés : un nouveau passage d'agent ne les réécrit pas."""
    from services.supervision.services_edit import human_fields

    farm = farm_without_position(base, city, farm_type)
    decide(admin_api, farm, "valider_pepite", maps_url=MAPS_LINK, address="Kerdalar Vihan, 29217 Plougonvelin")
    assert human_fields(base.cursor, farm) == {"maps_url", "address"}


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
