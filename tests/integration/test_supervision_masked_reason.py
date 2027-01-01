"""
Pourquoi un service est masqué (GET /api/supervision/services/{id}, champ masque_pourquoi) : la décision qui l'a masqué,
sinon le signal qui attend une relecture, sinon rien. Les trois cas existent dans la base.
"""
import json
from datetime import datetime

import pytest

from services.supervision.services_review import RULE_AUTHOR


@pytest.fixture
def masked(base) -> int:
    """Un service masqué, sans décision ni signal."""
    return base.insert("poi", name="Le Fournil", latitude=48.34, longitude=-4.70, masque=1,
                       address="1 rue du Bourg, 29217 Plougonvelin")


def add_decision(base, poi: int, decision: str, before: dict, by: str = "camille", **values) -> int:
    """Une décision sur ce service, avec l'état d'avant qu'elle garde."""
    return base.insert("decisions", objet_type="poi", objet_id=poi, decision=decision, decided_by=by,
                       decided_at=datetime.now(), detail=json.dumps({"signal_ids": [], "avant": before}), **values)


def reason_of(admin_api, poi: int) -> dict | None:
    """Ce que la page reçoit pour dire pourquoi le service est masqué."""
    response = admin_api.get(f"/api/supervision/services/{poi}")
    assert response.status_code == 200, response.text
    return response.json()["masque_pourquoi"]


def test_a_removed_service_gives_the_decision(admin_api, base, masked):
    """Retiré par l'administratrice : la raison dit la décision, qui, quand, et sa note."""
    add_decision(base, masked, "retirer", {"masque": 0}, note="fermé")
    reason = reason_of(admin_api, masked)
    assert (reason["type"], reason["decision"], reason["par"], reason["note"]) == \
        ("decision", "retirer", "administratrice", "fermé")
    assert datetime.fromisoformat(reason["le"]).tzinfo is not None


def test_a_later_correction_does_not_hide_the_reason(admin_api, base, masked):
    """Fusionné par la règle, puis renommé : le service reste masqué par la fusion, pas par son nouveau nom."""
    add_decision(base, masked, "fusionner", {"masque": 0}, by=RULE_AUTHOR)
    add_decision(base, masked, "autre_nom", {"name": "Fournil"})
    reason = reason_of(admin_api, masked)
    assert (reason["decision"], reason["par"]) == ("fusionner", "règle automatique")


def add_signal(base, poi: int, statut: str = "a_relire") -> None:
    """Un service que l'agent des commerces n'a pas pu confirmer."""
    base.insert("poi_signals", poi_id=poi, source="agent_commerces", signal_type="a_confirmer", statut=statut,
                detected_at=datetime.now(), detail="{}")


def test_a_service_waiting_for_a_review_gives_its_signal(admin_api, base, masked):
    """Sans décision, la raison est le signal en attente : « À confirmer », de l'agent des commerces."""
    add_signal(base, masked)
    reason = reason_of(admin_api, masked)
    assert (reason["type"], reason["signal"], reason["source"]) == ("signal", "À confirmer", "agent des commerces")


def test_a_service_shown_then_hidden_again_gives_its_signal(admin_api, base, masked):
    """Retiré, remis, puis caché par un nouveau doute : l'ancien retrait n'est plus la raison."""
    add_decision(base, masked, "retirer", {"masque": 0})
    add_decision(base, masked, "garder", {"masque": 1})
    add_signal(base, masked)
    assert reason_of(admin_api, masked)["type"] == "signal"


def test_nothing_explains_the_mask(admin_api, base, masked):
    """Une décision annulée et un signal déjà tranché n'expliquent rien : la page dit « sans décision ni signal »."""
    add_decision(base, masked, "retirer", {"masque": 0}, annulee_at=datetime.now())
    add_signal(base, masked, statut="rejete")
    assert reason_of(admin_api, masked) == {"type": "inconnue"}


def test_a_shown_service_has_no_reason(admin_api, base, masked):
    """Un service affiché n'a rien à expliquer."""
    base.cursor.execute("UPDATE poi SET masque = 0 WHERE id = %s", (masked,))
    assert reason_of(admin_api, masked) is None
