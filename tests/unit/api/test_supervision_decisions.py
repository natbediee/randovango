"""
Les gestes de décision de la supervision (carte #186) : décider sur un spot, ses dates d'ouverture ou un service
(POST /decisions) et corriger le texte d'une décision (PUT /decisions/{id}).

Le routeur est le vrai ; l'admin connecté et les services sont remplacés : on regarde ce que la route transmet, ce
qu'elle répond, et ce qu'elle refuse. Les droits d'accès sont testés à part (tests/functional/test_supervision_droits.py).
"""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dependencies import require_admin
from api.routers import supervision_decisions


@pytest.fixture
def api(monkeypatch):
    """Un client de l'API des décisions, connecté en admin ; state.calls garde ce que reçoivent les services."""
    state = SimpleNamespace(calls=[], refuse=False, shown=[], after_shown=[])

    def record(*args):
        if state.refuse:
            raise ValueError("Décision de spot introuvable ou annulée")
        state.calls.append(args)

    monkeypatch.setattr(supervision_decisions.spots_review, "correct_a_savoir", record)
    monkeypatch.setattr(supervision_decisions.spots_review, "decide", record)
    monkeypatch.setattr(supervision_decisions.spots_edit, "decide_opening", record)
    monkeypatch.setattr(supervision_decisions.services_review, "decide",
                        lambda *args: record("relecture", *args) or (state.shown, [71]))
    monkeypatch.setattr(supervision_decisions.poi_duplicates_service, "after_shown", lambda poi_ids: state.after_shown.append(poi_ids))
    monkeypatch.setattr(supervision_decisions.services_edit, "decide", lambda *args: record("modifier", *args) or [74, 73])
    monkeypatch.setattr(supervision_decisions.services_edit, "confirm_sheet",
                        lambda *args: record("fiche confirmée", *args) or (state.shown, [72]))
    app = FastAPI()
    app.include_router(supervision_decisions.router, prefix="/api/supervision")
    app.dependency_overrides[require_admin] = lambda: {"username": "camille"}
    state.client = TestClient(app)
    return state


def test_a_corrected_text_reaches_the_spot_decision(api):
    """Le texte « À savoir » corrigé du parking du port arrive à sa décision, et la route répond par lui."""
    response = api.client.put("/api/supervision/decisions/55", json={"a_savoir": "Barrière la nuit"})
    assert response.status_code == 200
    assert response.json() == {"id": 55, "a_savoir": "Barrière la nuit"}
    assert api.calls == [(55, "Barrière la nuit")]


@pytest.mark.parametrize("body", [{}, {"a_savoir": None}, {"a_savoir": 3}])
def test_a_text_correction_without_text_is_refused(api, body):
    """Un corps sans texte, ou d'un autre type, est refusé (422) par le modèle, avant d'arriver au service."""
    assert api.client.put("/api/supervision/decisions/55", json=body).status_code == 422
    assert api.calls == []


def test_a_text_correction_on_another_decision_is_refused(api):
    """Le numéro d'une décision de service, ou d'une décision annulée, n'a pas de texte « À savoir » : 422."""
    api.refuse = True
    response = api.client.put("/api/supervision/decisions/2915", json={"a_savoir": ""})
    assert response.status_code == 422
    assert response.json()["detail"] == "Décision de spot introuvable ou annulée"


@pytest.mark.parametrize("method, path", [("PUT", "/edit/spots/decisions/55"), ("POST", "/services/audit/71"),
                                          ("POST", "/decisions/71/audit")])
def test_the_old_routes_are_gone(api, method, path):
    """Les anciennes routes de correction et de contrôle (« C'est juste ») n'existent plus."""
    assert api.client.request(method, f"/api/supervision{path}", json={}).status_code in (404, 405)


def test_a_spot_decision_reaches_the_spot_with_its_text(api):
    """Garder le parking du port avec un texte corrigé : la décision arrive au spot, et la route répond par elle."""
    body = {"objet": "spot", "objet_id": 1368, "decision": "garder", "note": "Vu sur Street View",
            "a_savoir": "Barrière la nuit"}
    response = api.client.post("/api/supervision/decisions", json=body)
    assert response.status_code == 200
    assert response.json()["objet_id"] == 1368
    assert api.calls == [(1368, "garder", "Vu sur Street View", "camille", "Barrière la nuit", None, None)]


def test_opening_dates_reach_the_spot(api):
    """Les dates d'ouverture tapées dans « Tous les spots » (1er avril au 31 octobre) arrivent au spot par la même route."""
    body = {"objet": "ouverture", "objet_id": 1368, "statut": "periode", "debut": "01/04", "fin": "31/10"}
    response = api.client.post("/api/supervision/decisions", json=body)
    assert response.status_code == 200
    assert api.calls == [(1368, "periode", "01/04", "31/10", "", "camille", False)]


@pytest.mark.parametrize("body", [
    {"objet_id": 1368, "decision": "garder"},                                     # sans objet
    {"objet": "pépite", "objet_id": 1368, "decision": "garder"},                  # objet inconnu
    {"objet": "spot", "objet_id": 1368, "decision": "supprimer"},                 # décision inconnue
    {"objet": "spot", "decision": "garder"},                                      # sans spot
    {"objet": "ouverture", "objet_id": 1368},                                     # ouverture sans statut
])
def test_a_malformed_decision_is_refused_before_the_service(api, body):
    """Un corps sans objet, d'un objet inconnu, ou à qui il manque un champ, est refusé (422) par le modèle."""
    assert api.client.post("/api/supervision/decisions", json=body).status_code == 422
    assert api.calls == []


def test_a_refused_spot_decision_answers_422(api):
    """Un spot inconnu est refusé par le service (422), avec son motif que la page affiche."""
    api.refuse = True
    response = api.client.post("/api/supervision/decisions", json={"objet": "spot", "objet_id": 1, "decision": "garder"})
    assert response.status_code == 422


@pytest.mark.parametrize("path", ["/edit/spots/decisions", "/edit/spots/openings"])
def test_the_old_spot_routes_are_gone(api, path):
    """Les deux anciennes routes de correction pour les spots n'existent plus : on décide par POST /decisions."""
    assert api.client.post(f"/api/supervision{path}", json={}).status_code in (404, 405)


def test_a_service_decision_from_a_review_file_settles_the_file(api):
    """Retirer la crêperie de la file « fermetures », notée « à corriger » : la décision va à la relecture des services."""
    body = {"objet": "service", "objet_ids": [2686], "file": "fermetures", "decision": "retirer",
            "pertinence": "a_corriger", "raison": "nom_adresse"}
    response = api.client.post("/api/supervision/decisions", json=body)
    assert response.status_code == 200
    assert api.calls == [("relecture", "fermetures", [2686], "retirer", "", "camille", None, None, None,
                          "a_corriger", "nom_adresse")]


def test_a_service_decision_from_the_full_list_corrects_the_service(api):
    """« Retirer le lieu » dans « Tous les services », sans file : la décision corrige le service, même sans signal."""
    response = api.client.post("/api/supervision/decisions",
                               json={"objet": "service", "objet_ids": [32498], "decision": "retirer"})
    assert response.status_code == 200
    assert api.calls == [("modifier", 32498, "retirer", "", "camille", None, None, None)]


@pytest.mark.parametrize("body, expected", [
    ({"objet": "service", "objet_ids": [2686], "file": "fermetures", "decision": "retirer"}, [71]),
    ({"objet": "service", "objet_ids": [32498], "decision": "autre_maps", "url": "https://maps.app.goo.gl/x"}, [74, 73]),
    ({"objet": "spot", "objet_id": 1368, "decision": "garder"}, []),
])
def test_the_answer_gives_the_decisions_to_cancel(api, body, expected):
    """La réponse donne les numéros des décisions d'un service, pour proposer « Annuler » ; un spot n'en donne pas encore."""
    assert api.client.post("/api/supervision/decisions", json=body).json()["decision_ids"] == expected


def test_the_full_list_corrects_one_service_at_a_time(api):
    """Dans « Tous les services », un lot de services est refusé (422) : seuls les liens d'une file se valident par lot."""
    body = {"objet": "service", "objet_ids": [12, 13], "decision": "retirer"}
    assert api.client.post("/api/supervision/decisions", json=body).status_code == 422
    assert api.calls == []


def test_a_correction_in_the_full_list_is_not_rated(api):
    """Une note de pertinence sans file est refusée (400) : dans « Tous les services », il n'y a pas de proposition de l'agent."""
    body = {"objet": "service", "objet_ids": [32498], "decision": "retirer", "pertinence": "juste"}
    assert api.client.post("/api/supervision/decisions", json=body).status_code == 400
    assert api.calls == []


def test_a_service_decision_without_service_is_refused(api):
    """Une décision sur une liste de services vide est refusée (422) par le modèle."""
    body = {"objet": "service", "objet_ids": [], "decision": "retirer"}
    assert api.client.post("/api/supervision/decisions", json=body).status_code == 422


@pytest.mark.parametrize("path", ["/services/decisions", "/edit/services/decisions"])
def test_the_old_service_routes_are_gone(api, path):
    """Les deux anciennes routes de décision sur un service, une par page, n'existent plus : on décide par POST /decisions."""
    assert api.client.post(f"/api/supervision{path}", json={}).status_code in (404, 405)


def test_a_confirmed_service_runs_the_duplicates_rule_after_the_answer(api):
    """Un service confirmé et affiché depuis la file « à confirmer » fait repasser la règle des doublons sur ses villes (issue #508)."""
    api.shown = [65099]
    response = api.client.post("/api/supervision/decisions",
                               json={"objet": "service", "objet_ids": [65099], "file": "confirmer", "decision": "valider_pepite"})
    assert response.status_code == 200
    assert api.after_shown == [[65099]]


def test_a_decision_that_shows_nothing_runs_no_duplicates_rule(api):
    """Une décision qui n'affiche aucun service (retirer, « Tous les services ») ne fait pas repasser la règle des doublons."""
    api.client.post("/api/supervision/decisions",
                    json={"objet": "service", "objet_ids": [2686], "file": "fermetures", "decision": "retirer"})
    api.client.post("/api/supervision/decisions", json={"objet": "service", "objet_ids": [32498], "decision": "retirer"})
    assert api.after_shown == []


def test_a_service_confirmed_with_its_corrected_sheet_is_one_request(api):
    """Le lien Google Maps collé part avec la confirmation et sa note ; la règle des doublons repasse ensuite."""
    api.shown = [32369]
    sheet = {"maps_url": "https://www.google.com/maps/place/x/@48.07,-4.19,17z"}
    response = api.client.post("/api/supervision/decisions", json={
        "objet": "service", "objet_ids": [32369], "file": "confirmer", "decision": "valider_pepite", "note": "vu sur place",
        "fiche": sheet, "pertinence": "a_corriger", "raison": "nom_adresse"})
    assert response.status_code == 200
    assert api.calls == [("fiche confirmée", 32369, sheet, "vu sur place", "camille", "a_corriger", "nom_adresse")]
    assert api.after_shown == [[32369]]


@pytest.mark.parametrize("change", [{"decision": "retirer"}, {"file": "liens"}, {"file": None}, {"objet_ids": [12, 13]}])
def test_a_corrected_sheet_goes_only_with_a_confirmation(api, change):
    """Une fiche corrigée jointe à une autre décision est refusée (422) : l'ignorer perdrait la saisie sans le dire."""
    body = {"objet": "service", "objet_ids": [12], "file": "confirmer", "decision": "valider_pepite", "fiche": {"name": "X Y"}}
    assert api.client.post("/api/supervision/decisions", json={**body, **change}).status_code == 422
    assert api.calls == []
