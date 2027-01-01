"""
Les routes de la supervision (/api/supervision), appelées comme le font les pages Spots et Services : ce que les agents
proposent arrive avec ses preuves, et la décision de l'administratrice change ce que voit le voyageur.
"""
import json
from datetime import date, datetime

import pytest


@pytest.fixture
def doubtful_spot(base) -> int:
    """Un spot que l'agent propose de retirer, avec sa raison et un commentaire de voyageur."""
    spot = base.insert("spots", name="Parking du phare", type="PARKING JOUR ET NUIT", place_label="Parking du phare",
                       city_label="Plougonvelin", latitude=48.33, longitude=-4.77, verifie=1,
                       address="29217 Plougonvelin")
    base.insert("spot_verifications", spot_id=spot, verified_at=datetime.now(), statut="incertain", utilisable="non",
                raison="Un panneau interdit la nuit.", resume="Deux voyageurs parlent d'un panneau.",
                sources=json.dumps(["https://exemple.fr/arrete"]), a_savoir="[]")
    base.insert("spot_reviews", spot_id=spot, p4n_review_id="avis-1", review_date=date(2026, 10, 3), rating=2,
                text="Panneau neuf à l'entrée.")
    return spot


@pytest.fixture
def doubtful_restaurant(base, city) -> int:
    """Un restaurant décrit par un agent, et qu'une page lue par l'agent dit fermé."""
    poi = base.insert("poi", name="Riboul", latitude=48.341, longitude=-4.70, verifie=1,
                      address="1 rue du Bourg, 29217 Plougonvelin")
    service = base.insert("services", name="restaurant", category="restaurant")
    base.insert("poi_service", poi_id=poi, service_id=service)
    base.insert("restaurants", poi_id=poi, genre="crêperie", pourquoi="Crêpes au blé noir.", trouve_le=datetime.now())
    base.insert("poi_signals", poi_id=poi, source="agent", signal_type="fermeture_agent", detected_at=datetime.now(),
                detail=json.dumps({"type": "definitive", "citation": "Fermé depuis octobre"}))
    return poi


def spots_to_review(admin_api) -> dict:
    """La réponse de la page Spots."""
    response = admin_api.get("/api/supervision/reviews/spots")
    assert response.status_code == 200
    return response.json()


def closures_to_review(admin_api) -> dict:
    """La réponse de la page Services, file des fermetures."""
    response = admin_api.get("/api/supervision/reviews/services", params={"file": "fermetures"})
    assert response.status_code == 200
    return response.json()


def restaurants_shown(api, city: int) -> list:
    """Les noms des restaurants que le voyageur voit à l'étape 4."""
    return [table["name"] for table in api.get("/api/step4/poi", params={"city_id": city}).json()["restauration"]]


def test_a_spot_to_review_comes_with_the_proofs_of_the_agent(admin_api, doubtful_spot):
    """Un spot à relire arrive avec la raison, le résumé et les sources de l'agent, et les commentaires des voyageurs."""
    [review] = spots_to_review(admin_api)["reviews"]

    assert (review["objet_id"], review["probleme"]) == (doubtful_spot, "retrait")
    assert review["raison"] == "Un panneau interdit la nuit."
    assert review["resume"] == "Deux voyageurs parlent d'un panneau."
    assert review["sources"] == ["https://exemple.fr/arrete"]
    assert review["commentaires"] == [{"date": "03/10/2026", "texte": "Panneau neuf à l'entrée."}]


def test_a_kept_spot_leaves_the_list_until_the_decision_is_cancelled(admin_api, doubtful_spot):
    """Un spot gardé quitte la liste avec le nom de qui a décidé ; annuler la décision le remet à relire."""
    decision = {"objet": "spot", "objet_id": doubtful_spot, "decision": "garder", "note": "Le panneau vise le parking voisin"}
    assert admin_api.post("/api/supervision/decisions", json=decision).status_code == 200

    page = spots_to_review(admin_api)
    assert page["reviews"] == []
    [recent] = page["recent"]
    assert (recent["decision"], recent["par"], recent["note"]) == ("garder", "camille", "Le panneau vise le parking voisin")

    assert admin_api.delete(f"/api/supervision/decisions/{recent['id']}").status_code == 200
    assert [review["objet_id"] for review in spots_to_review(admin_api)["reviews"]] == [doubtful_spot]


def test_a_service_to_review_comes_with_the_sheet_and_the_proof(admin_api, doubtful_restaurant):
    """Un service à relire arrive avec le doute de l'agent, sa citation, et le texte que lit le voyageur."""
    page = closures_to_review(admin_api)

    [card] = page["cards"]
    assert page["counts"]["fermetures"] == 1
    assert (card["poi_id"], card["nom"]) == (doubtful_restaurant, "Riboul")
    assert "Fermé depuis octobre" in card["preuves"][0]["texte"]
    assert card["fiche"]["texte"] == "Crêpes au blé noir."


def test_a_removed_service_disappears_for_the_traveller(admin_api, city, doubtful_restaurant):
    """Un service retiré en supervision n'est plus montré à l'étape 4 ; annuler la décision le fait revenir."""
    assert restaurants_shown(admin_api, city) == ["Riboul"]

    decision = {"objet": "service", "objet_ids": [doubtful_restaurant], "file": "fermetures", "decision": "retirer"}
    answer = admin_api.post("/api/supervision/decisions", json=decision)
    assert answer.status_code == 200
    assert restaurants_shown(admin_api, city) == []

    assert closures_to_review(admin_api)["cards"] == []
    [decision_id] = answer.json()["decision_ids"]
    assert admin_api.delete(f"/api/supervision/decisions/{decision_id}").status_code == 200
    assert restaurants_shown(admin_api, city) == ["Riboul"]


def test_the_ratings_only_count_the_decisions_still_in_force(base, admin_api):
    """La vue « Coûts » compte les propositions notées par catégorie, sans celles dont la décision a été annulée."""
    cafe = base.insert("services", name="café", category="cafe")
    poi = base.insert("poi", name="Ty Kalon", latitude=47.79, longitude=-3.49)
    base.insert("poi_service", poi_id=poi, service_id=cafe)
    rated = {"objet_id": poi, "decision": "garder", "decided_by": "camille", "decided_at": datetime.now()}
    base.insert("decisions", objet_type="poi", pertinence="juste", **rated)
    base.insert("decisions", objet_type="poi", pertinence="fausse", annulee_at=datetime.now(), **rated)
    response = admin_api.get("/api/supervision/agents/ratings")
    assert response.status_code == 200, response.text
    assert [(row["label"], row["n"]) for row in response.json()] == [("Café, bar", 1)]
