"""
« Décisions passées » de la supervision (GET /api/supervision/decisions) : retrouver une décision par ses filtres, et
l'annuler sans abîmer une décision plus récente. Les filtres sont en SQL : ils se vérifient sur une vraie base.
"""
import json
from datetime import datetime, timedelta

import pytest

from services.supervision.services_review import RULE_AUTHOR

URL = "/api/supervision/decisions"


@pytest.fixture
def bakery(base) -> int:
    """La catégorie « boulangerie » de la base."""
    return base.insert("services", name="boulangerie", category="bakery")


def add_place(base, service: int, name: str, town: str = "29217 Plougonvelin", latitude: float = 48.34) -> int:
    """Un service affiché, à Plougonvelin sauf si le test dit autre chose."""
    poi = base.insert("poi", name=name, latitude=latitude, longitude=-4.70, address=f"1 rue du Bourg, {town}", masque=0)
    base.insert("poi_service", poi_id=poi, service_id=service)
    return poi


def add_decision(base, poi: int, decision: str = "retirer", by: str = "camille", days_ago: int = 0, **values) -> int:
    """Une décision sur ce service, telle que l'écrit record_decision."""
    detail = {"file": "fermetures", "signal_ids": [], "avant": {"masque": 0}}
    return base.insert("decisions", objet_type="poi", objet_id=poi, decision=decision, decided_by=by,
                       decided_at=datetime.now() - timedelta(days=days_ago), detail=json.dumps(detail), **values)


def past_decisions(admin_api, **filters) -> dict:
    """La réponse de la page « Décisions passées » avec ces filtres."""
    response = admin_api.get(URL, params=filters)
    assert response.status_code == 200, response.text
    return response.json()


def names(answer: dict) -> list:
    """Les noms des services de la liste, dans l'ordre."""
    return [row["nom"] for row in answer["decisions"]]


def test_a_line_says_when_who_and_what(admin_api, base, bakery):
    """Chaque ligne dit quand, qui et quoi, avec le service et sa commune ; la dernière décision vient en premier."""
    add_decision(base, add_place(base, bakery, "Le Fournil"), days_ago=2, note="fermé depuis l'été")
    add_decision(base, add_place(base, bakery, "Ty Bara"), "garder", by=RULE_AUTHOR)
    answer = past_decisions(admin_api)
    assert names(answer) == ["Ty Bara", "Le Fournil"]
    rule_row, admin_row = answer["decisions"]
    assert (rule_row["decision"], rule_row["par"]) == ("gardé", "règle automatique")
    assert (admin_row["decision"], admin_row["par"], admin_row["note"]) == ("retiré", "administratrice", "fermé depuis l'été")
    assert (admin_row["service"], admin_row["commune"]) == ("boulangerie", "Plougonvelin")
    assert datetime.fromisoformat(admin_row["le"]).tzinfo is not None


@pytest.mark.parametrize("filters, expected", [
    ({"auteur": "regle"}, ["Ty Bara"]),
    ({"auteur": "administratrice"}, ["Le Fournil", "Vieux Four"]),
    ({"periode": "aujourdhui"}, ["Ty Bara"]),
    ({"periode": "semaine"}, ["Ty Bara", "Le Fournil"]),
    ({"decision": "garder"}, ["Ty Bara"]),
    ({"nom": "four"}, ["Le Fournil", "Vieux Four"]),
    ({"nom": "four", "periode": "semaine"}, ["Le Fournil"]),
    ({"auteur": "", "periode": "", "decision": "", "nom": ""}, ["Ty Bara", "Le Fournil", "Vieux Four"]),
])
def test_each_filter_narrows_the_list(admin_api, base, bakery, filters, expected):
    """Auteur, période, décision et nom réduisent la liste, seuls ou ensemble ; vides, ils ne filtrent rien."""
    add_decision(base, add_place(base, bakery, "Vieux Four"), days_ago=30)
    add_decision(base, add_place(base, bakery, "Le Fournil"), days_ago=3)
    add_decision(base, add_place(base, bakery, "Ty Bara"), "garder", by=RULE_AUTHOR)
    assert names(past_decisions(admin_api, **filters)) == expected


def test_the_city_and_the_commune_filter_by_address(admin_api, base, city, bakery):
    """Plougonvelin, ville de l'application, et Guilvinec, simple commune d'adresse, ne montrent que leurs services."""
    add_decision(base, add_place(base, bakery, "Le Fournil"))
    add_decision(base, add_place(base, bakery, "Ty Bara", town="29730 Guilvinec", latitude=47.8))
    assert names(past_decisions(admin_api, ville=city)) == ["Le Fournil"]
    assert names(past_decisions(admin_api, commune="Guilvinec")) == ["Ty Bara"]
    assert names(past_decisions(admin_api, commune="Brest")) == []


def test_the_counts_ignore_the_filters_and_the_cancelled_decisions(admin_api, base, bakery):
    """Les nombres du haut comptent toutes les décisions valables, même filtrées ; une décision annulée n'y est plus."""
    add_decision(base, add_place(base, bakery, "Le Fournil"))
    add_decision(base, add_place(base, bakery, "Ty Bara"), by=RULE_AUTHOR)
    add_decision(base, add_place(base, bakery, "Vieux Four"), annulee_at=datetime.now())
    answer = past_decisions(admin_api, nom="fournil")
    assert answer["counts"] == {"total": 2, "administratrice": 1, "regle": 1}
    assert (names(answer), answer["total"]) == (["Le Fournil"], 1)
    assert answer["decision_choices"] == [{"value": "retirer", "label": "retiré"}]


def test_the_list_comes_by_pages(admin_api, base, bakery):
    """51 décisions font deux pages de 50 ; un numéro de page trop grand ramène à la dernière."""
    poi = add_place(base, bakery, "Le Fournil")
    first, *_ = [add_decision(base, poi) for _ in range(51)]
    assert len(past_decisions(admin_api)["decisions"]) == 50
    last = past_decisions(admin_api, page=9)
    assert (last["page"], last["pages"], last["total"]) == (2, 2, 51)
    assert [row["id"] for row in last["decisions"]] == [first]


@pytest.mark.parametrize("filters", [{"ville": 999}, {"periode": "hier"}, {"auteur": "vany"}])
def test_an_unknown_filter_is_refused(admin_api, filters):
    """Une ville, une période ou un auteur inconnus sont refusés (422), plutôt qu'une liste vide sans explication."""
    assert admin_api.get(URL, params=filters).status_code == 422


def test_only_the_last_decision_of_a_service_is_cancelled(admin_api, base, bakery):
    """Retiré puis remis : la première décision ne s'annule qu'après la seconde, et le service reprend alors son premier état."""
    poi = add_place(base, bakery, "Le Fournil")
    for action in ("retirer", "garder"):
        body = {"objet": "service", "objet_ids": [poi], "decision": action}
        assert admin_api.post(URL, json=body).status_code == 200
    last, first = past_decisions(admin_api)["decisions"]
    assert (last["annulable"], first["annulable"]) == (True, False)

    refused = admin_api.delete(f"{URL}/{first['id']}")
    assert (refused.status_code, "annule d'abord la plus récente" in refused.json()["detail"]) == (422, True)
    assert admin_api.delete(f"{URL}/{last['id']}").status_code == 200
    assert admin_api.delete(f"{URL}/{first['id']}").status_code == 200
    assert past_decisions(admin_api)["decisions"] == []
    assert base.read("SELECT masque FROM poi WHERE id = %s", poi) == [{"masque": 0}]


def test_a_kept_twin_decided_since_blocks_the_cancellation(admin_api, base, bakery):
    """Un doublon fusionné garde aussi l'état du lieu gardé : si ce lieu a été renommé depuis, la fusion ne s'annule pas d'abord."""
    kept, twin = add_place(base, bakery, "Le Fournil"), add_place(base, bakery, "Fournil")
    detail = {"file": "doublons", "signal_ids": [], "avant": {"masque": 0}, "garde": {"poi_id": kept, "avant": {"masque": 1}}}
    merge = base.insert("decisions", objet_type="poi", objet_id=twin, decision="fusionner", decided_by="camille",
                        decided_at=datetime.now(), detail=json.dumps(detail))
    add_decision(base, kept, "autre_nom")
    assert admin_api.delete(f"{URL}/{merge}").status_code == 422


def test_the_name_opens_the_right_service(admin_api, base, bakery):
    """Deux services portent le même nom : le numéro de la décision ne donne que celui qui a été décidé."""
    first, second = (add_place(base, bakery, "Le Fournil") for _ in range(2))
    add_decision(base, second)
    [row] = past_decisions(admin_api)["decisions"]
    answer = admin_api.get("/api/supervision/search/services", params={"numero": row["objet_id"]}).json()
    assert [card["poi_id"] for card in answer["cards"]] == [second] and first != second


def test_removing_both_twins_gives_two_decisions_to_cancel(admin_api, base, bakery):
    """« Retirer les deux lieux » rend ses deux décisions, et pas celles d'avant ; les annuler réaffiche les deux services."""
    first, second = (add_place(base, bakery, "Le Fournil") for _ in range(2))
    older = add_decision(base, add_place(base, bakery, "Ty Bara"))
    base.insert("poi_signals", poi_id=first, source="doublons", signal_type="doublon_service", statut="a_relire",
                detected_at=datetime.now(), detail=json.dumps({"autre_id": second, "autre_nom": "Le Fournil"}))
    body = {"objet": "service", "objet_ids": [first], "file": "doublons", "decision": "retirer_les_deux"}
    decision_ids = admin_api.post(URL, json=body).json()["decision_ids"]
    assert len(decision_ids) == 2 and older not in decision_ids
    for decision_id in decision_ids:
        assert admin_api.delete(f"{URL}/{decision_id}").status_code == 200
    assert base.read("SELECT masque FROM poi WHERE id IN (%s, %s)", first, second) == [{"masque": 0}, {"masque": 0}]


def test_a_corrected_service_gives_its_decision_to_cancel(admin_api, base, bakery):
    """Un service renommé dans « Tous les services » rend le numéro de sa décision ; l'annuler remet l'ancien nom."""
    poi = add_place(base, bakery, "Le Fournil")
    answer = admin_api.put(f"/api/supervision/services/{poi}", json={"changes": {"name": "Ty Bara"}})
    [decision_id] = answer.json()["decision_ids"]
    assert admin_api.delete(f"{URL}/{decision_id}").status_code == 200
    assert base.read("SELECT name FROM poi WHERE id = %s", poi) == [{"name": "Le Fournil"}]
