"""
« Décisions passées » des spots (GET /api/supervision/decisions?objet=spots) : spots gardés ou retirés et ouvertures fixées,
avec les mêmes filtres que les services. Les filtres sont en SQL : ils se vérifient sur une vraie base.
"""
import json
from datetime import datetime, timedelta

import pytest

from services.supervision.spots_review import RULE_AUTHOR

URL = "/api/supervision/decisions"


def add_spot(base, name: str, town: str = "29217 Plougonvelin", latitude: float = 48.34, **values) -> int:
    """Un parking, à Plougonvelin sauf si le test dit autre chose."""
    return base.insert("spots", name=name, place_label=name, type="PARKING JOUR ET NUIT", latitude=latitude, longitude=-4.70,
                       address=f"Rue du Port, {town}", verifie=1, **values)


def add_decision(base, spot: int, decision: str = "retirer", by: str = "camille", days_ago: int = 0, **values) -> int:
    """Une décision « garder » ou « retirer » sur ce spot."""
    return base.insert("decisions", objet_type="spot", objet_id=spot, decision=decision, decided_by=by,
                       decided_at=datetime.now() - timedelta(days=days_ago), detail=json.dumps({"avant": {"verifie": True}}),
                       **values)


def add_opening(base, spot: int, read_text: str) -> int:
    """Une ouverture fixée du 1er avril au 31 octobre, en lisant ce texte."""
    detail = {"debut": "04-01", "fin": "10-31", "convention": True, "texte": read_text, "avant": {}}
    return base.insert("decisions", objet_type="ouverture", objet_id=spot, decision="periode", decided_by="camille",
                       decided_at=datetime.now(), detail=json.dumps(detail))


def past_decisions(admin_api, **filters) -> dict:
    """La réponse de la page « Décisions passées » des spots avec ces filtres."""
    response = admin_api.get(URL, params={"objet": "spots", **filters})
    assert response.status_code == 200, response.text
    return response.json()


def ids(answer: dict) -> list:
    """Les spots de la liste, dans l'ordre."""
    return [row["objet_id"] for row in answer["decisions"]]


def test_a_line_says_when_who_and_what(admin_api, base):
    """Chaque ligne dit quand, qui et quoi : un retrait par la règle, un spot gardé avec sa note, une ouverture avec ses dates."""
    port = add_spot(base, "Parking du port", opening_period="Avril à octobre")
    add_decision(base, port, "garder", note="Vu sur place", a_savoir_corrige="Barrière la nuit")
    add_opening(base, port, "Avril à octobre")
    add_decision(base, add_spot(base, "Aire du phare"), by=RULE_AUTHOR)
    removed, opening, kept = past_decisions(admin_api)["decisions"]
    assert (removed["decision"], removed["par"]) == ("retiré", "règle automatique")
    assert (opening["decision"], opening["champs"]) == ("ouvert du 01/04 au 31/10", "dates par convention")
    assert (kept["decision"], kept["par"], kept["note"]) == ("gardé", "administratrice", "Vu sur place")
    assert (kept["champs"], kept["commune"]) == ("« À savoir » corrigé", "Plougonvelin")
    assert datetime.fromisoformat(kept["le"]).tzinfo is not None


@pytest.mark.parametrize("filters, expected", [
    ({"auteur": "regle"}, ["phare"]), ({"auteur": "administratrice"}, ["port", "halte"]),
    ({"periode": "aujourdhui"}, ["phare"]), ({"periode": "semaine"}, ["phare", "port"]),
    ({"decision": "garder"}, ["port"]), ({"nom": "parking"}, ["port"]),
    ({"nom": "", "auteur": "", "periode": "", "decision": ""}, ["phare", "port", "halte"]),
])
def test_each_filter_narrows_the_list(admin_api, base, filters, expected):
    """Auteur, période, décision et nom réduisent la liste des spots ; vides, ils ne filtrent rien."""
    spots = {"halte": add_spot(base, "Halte verte"), "port": add_spot(base, "Parking du port"),
             "phare": add_spot(base, "Aire du phare")}
    add_decision(base, spots["halte"], days_ago=30)
    add_decision(base, spots["port"], "garder", days_ago=3)
    add_decision(base, spots["phare"], by=RULE_AUTHOR)
    assert ids(past_decisions(admin_api, **filters)) == [spots[key] for key in expected]


def test_the_city_and_the_commune_filter_by_address(admin_api, base, city):
    """Plougonvelin, ville de l'application, et Guilvinec, simple commune proposée par la recherche, ne montrent que leurs spots."""
    port, harbour = add_spot(base, "Parking du port"), add_spot(base, "Quai", town="29730 Guilvinec", latitude=47.8)
    add_decision(base, port)
    add_decision(base, harbour)
    answer = past_decisions(admin_api, ville=city)
    assert ids(answer) == [port]
    assert answer["towns"] == [{"nom": "Guilvinec", "codes": ["29730"]}]
    assert ids(past_decisions(admin_api, commune="Guilvinec")) == [harbour]


def test_the_counts_tell_kept_removed_and_openings(admin_api, base):
    """Les nombres du haut, sans les filtres ni les décisions annulées : en tout, gardés, retirés, ouvertures corrigées."""
    port = add_spot(base, "Parking du port")
    add_decision(base, port, "garder")
    add_opening(base, port, None)
    add_decision(base, add_spot(base, "Aire du phare"))
    add_decision(base, add_spot(base, "Halte verte"), annulee_at=datetime.now())
    answer = past_decisions(admin_api, decision="garder")
    assert answer["counts"] == {"total": 3, "gardes": 1, "retires": 1, "ouvertures": 1, "textes_changes": 0}
    assert answer["total"] == 1


def test_a_changed_opening_text_is_reported(admin_api, base):
    """Le texte du spot a changé depuis que l'ouverture a été fixée : la ligne donne les deux textes, et le nombre le compte."""
    add_opening(base, add_spot(base, "Parking du port", opening_period="Mai à septembre"), "Avril à octobre")
    answer = past_decisions(admin_api)
    assert answer["decisions"][0]["texte_change"] == {"avant": "Avril à octobre", "maintenant": "Mai à septembre"}
    assert answer["counts"]["textes_changes"] == 1


def test_an_opening_and_a_removal_are_cancelled_apart(admin_api, base):
    """Ouverture fixée, puis spot gardé et retiré : l'ouverture s'annule toujours, le « garder » attend l'annulation du retrait."""
    port = add_spot(base, "Parking du port")
    add_opening(base, port, None)
    add_decision(base, port, "garder")
    add_decision(base, port, "retirer")
    assert [row["annulable"] for row in past_decisions(admin_api)["decisions"]] == [True, False, True]


def test_the_name_opens_the_right_spot(admin_api, base):
    """Deux spots portent le même nom : le numéro de la décision ne donne que celui qui a été décidé."""
    _, second = add_spot(base, "Parking du port"), add_spot(base, "Parking du port")
    answer = admin_api.get("/api/supervision/search/spots", params={"numero": second}).json()
    assert [card["spot_id"] for card in answer["cards"]] == [second]


def test_an_unknown_object_is_refused(admin_api):
    """On relit les décisions des services ou des spots ; un autre objet est refusé (422)."""
    assert admin_api.get(URL, params={"objet": "randos"}).status_code == 422
