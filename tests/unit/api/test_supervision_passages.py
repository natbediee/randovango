"""
Les routes des passages des chaînes d'agents (api/routers/supervision_passages.py, issue #204) : lancer un passage,
suivre son état, le reprendre.

Le routeur est le vrai ; le service des passages est remplacé : on regarde ce que la route transmet, ce qu'elle répond
et ce qu'elle refuse. Aucun agent n'est appelé. Les refus 401 et 403 de chaque route sont dans la grille
(tests/functional/test_api_access.py) ; le dernier test refait le chemin entier avec un vrai jeton d'admin.
"""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import dependencies
from api.dependencies import require_admin
from api.routers import supervision_passages
from services.authentification import AUTH_COOKIE_NAME, create_access_token
from services.passage_service import PassageConflict

PASSAGE_ID = "0123456789abcdef0123456789abcdef"


def state_of(passage_id: str, status: str = "en_file") -> dict:
    """Un état de passage, tel que le rend passage_service.read_passage (réduit à ce que les tests regardent)."""
    return {"passage_id": passage_id, "chaine": "services", "etat": status, "origine": "supervision",
            "ville": {"id": 12, "nom": "Guidel", "commune": "Guidel"}, "categories": []}


@pytest.fixture
def api(monkeypatch):
    """
    Un client des routes des passages, connecté en admin ; state note les passages créés, repris, lancés en direct
    (il ne doit plus y en avoir) et les réveils de la file.
    """
    state = SimpleNamespace(created=[], ran=[], woken=[], resumed=[], conflict=None, refusal=None, known={PASSAGE_ID})
    service = supervision_passages.passage_service

    def create_passage(chain, city_id, parts, origin):
        if state.refusal:
            raise ValueError(state.refusal)
        if state.conflict:
            raise PassageConflict(state.conflict)
        state.created.append((chain, city_id, parts, origin))
        state.known.add("nouveau")
        return "nouveau"

    def resume_passage(passage_id, origin):
        if state.conflict:
            raise PassageConflict(state.conflict)
        if passage_id not in state.known:
            return None
        state.resumed.append((passage_id, origin))
        return "reprise"

    monkeypatch.setattr(service, "create_passage", create_passage)
    monkeypatch.setattr(service, "resume_passage", resume_passage)
    monkeypatch.setattr(service, "run_passage", state.ran.append)
    monkeypatch.setattr(supervision_passages.passage_queue, "wake", lambda: state.woken.append(True))
    monkeypatch.setattr(service, "read_passage", lambda passage_id: state_of(passage_id) if passage_id in state.known | {"reprise"} else None)
    def list_passages(limit, item_type=None, item_id=None):
        if item_type == "restaurant":
            raise ValueError("Objet incomplet ou inconnu : objet attendu parmi service, spot, pepite, avec objet_id")
        return {"en_cours": [], "en_file": [state_of("nouveau")], "derniers": [], "limite": limit,
                "objet": [item_type, item_id]}
    monkeypatch.setattr(service, "list_passages", list_passages)
    app = FastAPI()
    app.include_router(supervision_passages.router, prefix="/api/supervision")
    app.dependency_overrides[require_admin] = lambda: {"username": "camille"}
    state.client = TestClient(app)
    return state


def test_a_launch_answers_at_once_and_puts_the_passage_in_the_queue(api):
    """Le lancement répond tout de suite (202) par l'état « en file » du passage, et réveille la file, qui le fait partir à son tour (#332)."""
    body = {"chaine": "services", "ville_id": 12, "categories": ["restaurants", "laveries"]}
    response = api.client.post("/api/supervision/passages", json=body)
    assert response.status_code == 202
    assert response.json()["passage_id"] == "nouveau" and response.json()["etat"] == "en_file"
    assert api.created == [("services", 12, ["restaurants", "laveries"], "supervision")]
    assert api.woken == [True] and api.ran == []


def test_a_launch_is_always_a_real_update(api):
    """Un champ d'essai envoyé par la page est ignoré : depuis la supervision, un passage enregistre toujours ce qu'il trouve."""
    api.client.post("/api/supervision/passages", json={"chaine": "services", "ville_id": 12, "essai": True})
    assert api.created == [("services", 12, None, "supervision")]


def test_a_launch_while_a_passage_runs_gets_a_clear_message(api):
    """Si un passage tourne déjà, le lancement est refusé (409) avec le message qui le nomme, et rien ne part."""
    api.conflict = "Un passage « Recherche des services » tourne déjà sur Guidel, depuis le 19/11/2026 à 10 h 05"
    response = api.client.post("/api/supervision/passages", json={"chaine": "services", "ville_id": 12})
    assert response.status_code == 409
    assert response.json()["detail"].startswith("Un passage « Recherche des services » tourne déjà sur Guidel")
    assert api.ran == []


@pytest.mark.parametrize("body", [{"chaine": "services"}, {"chaine": "services", "ville_id": "Guidel"}])
def test_a_launch_without_a_valid_city_is_refused(api, body):
    """Sans ville, ou avec un nom à la place de son numéro, le lancement est refusé (422) avant d'entrer dans la route."""
    assert api.client.post("/api/supervision/passages", json=body).status_code == 422
    assert api.created == []


def test_an_unknown_chain_is_refused_with_its_reason(api):
    """Une chaîne pas encore branchée est refusée (422) avec le motif du service."""
    api.refusal = "Chaîne inconnue : chaine_future (attendu : services)"
    response = api.client.post("/api/supervision/passages", json={"chaine": "chaine_future", "ville_id": 12})
    assert response.status_code == 422 and response.json()["detail"].startswith("Chaîne inconnue : chaine_future")


def test_the_state_of_a_passage_is_read(api):
    """L'état d'un passage connu est rendu (200) ; un passage inconnu répond 404."""
    response = api.client.get(f"/api/supervision/passages/{PASSAGE_ID}")
    assert response.status_code == 200 and response.json()["ville"]["nom"] == "Guidel"
    assert api.client.get("/api/supervision/passages/inconnu").status_code == 404


def test_the_list_gives_running_queued_and_recent_passages(api):
    """La liste des passages rend les trois groupes de l'espace Agents, avec la limite demandée."""
    response = api.client.get("/api/supervision/passages?limite=5")
    assert response.status_code == 200
    assert response.json()["limite"] == 5 and response.json()["en_file"][0]["passage_id"] == "nouveau"


def test_a_failed_passage_is_resumed_through_the_queue(api):
    """La reprise d'un passage en échec répond (202) par le nouveau passage, qui entre dans la file et part à son tour (#332)."""
    response = api.client.post(f"/api/supervision/passages/{PASSAGE_ID}/resume")
    assert response.status_code == 202 and response.json()["passage_id"] == "reprise"
    assert api.resumed == [(PASSAGE_ID, "supervision")] and api.woken == [True] and api.ran == []


def test_a_resume_that_cannot_start_is_refused(api):
    """Reprendre un passage inconnu répond 404 ; un passage qui n'est pas en échec, 409 avec le motif."""
    assert api.client.post("/api/supervision/passages/inconnu/resume").status_code == 404
    api.conflict = "Ce passage est « fini » : seul un passage en échec se reprend."
    response = api.client.post(f"/api/supervision/passages/{PASSAGE_ID}/resume")
    assert response.status_code == 409 and "seul un passage en échec" in response.json()["detail"]
    assert api.ran == []


def test_an_admin_with_a_real_token_launches_a_passage(api, monkeypatch):
    """Avec un vrai jeton de compte et le rôle admin relu en base, le lancement passe (202) : le chemin 401 / 403 / 200 est complet."""
    api.client.app.dependency_overrides.clear()
    monkeypatch.setattr(dependencies, "get_roles_for_user", lambda user_id: {"admin"})
    api.client.cookies.set(AUTH_COOKIE_NAME, create_access_token({"user_id": 1, "username": "camille"}))
    response = api.client.post("/api/supervision/passages", json={"chaine": "services", "ville_id": 12})
    assert response.status_code == 202 and api.woken == [True]


@pytest.fixture
def settings(api, monkeypatch):
    """Le service du budget remplacé : saved note chaque changement demandé, avec le nom de l'admin."""
    saved = []

    def save_settings(changes, changed_by, reason=None):
        if changes.get("daily_budget_eur", 0) > 100:
            raise ValueError("Le plafond du jour ne peut pas dépasser l'enveloppe du mois.")
        saved.append((changes, changed_by) if reason is None else (changes, changed_by, reason))
        return {"services_apres_etl": changes.get("services_after_etl", True), "modifie_par": changed_by}

    budget = supervision_passages.budget_service
    monkeypatch.setattr(budget, "budget_state", lambda: {"services_apres_etl": True, "budget_atteint": None})
    monkeypatch.setattr(budget, "save_settings", save_settings)
    return saved


def test_the_settings_are_read_by_an_admin(api, settings):
    """Le réglage des agents et l'état du budget se lisent (200), et « settings » n'est pas pris pour un passage."""
    response = api.client.get("/api/supervision/passages/settings")
    assert response.status_code == 200 and response.json() == {"services_apres_etl": True, "budget_atteint": None}


def test_a_change_sends_only_the_fields_given_with_the_admin_name(api, settings):
    """Couper la mise à jour automatique n'envoie que ce champ, sous son nom de colonne, avec le nom de l'admin."""
    response = api.client.put("/api/supervision/passages/settings", json={"services_apres_etl": False})
    assert response.status_code == 200 and response.json()["services_apres_etl"] is False
    assert settings == [({"services_after_etl": False}, "camille")]


@pytest.mark.parametrize("body", [{"plafond_du_jour_eur": -1}, {"plafond_du_jour_eur": 150}])
def test_a_wrong_amount_is_refused(api, settings, body):
    """Un montant négatif, ou un plafond du jour plus grand que l'enveloppe, est refusé (422) et rien ne change."""
    assert api.client.put("/api/supervision/passages/settings", json=body).status_code == 422
    assert settings == []


def test_the_reason_of_a_change_goes_with_it(api, settings):
    """La raison libre écrite dans la supervision part avec le changement ; elle n'est pas prise pour un réglage."""
    api.client.put("/api/supervision/passages/settings", json={"plafond_du_jour_eur": 5, "raison": "test du budget atteint"})
    assert settings == [({"daily_budget_eur": 5}, "camille", "test du budget atteint")]


def test_a_change_without_any_known_rate_is_refused(api, monkeypatch):
    """Sans aucun taux de la BCE, un montant en euros ne peut pas être converti : la route répond 503 et le dit."""
    def save_settings(changes, changed_by, reason=None):
        raise supervision_passages.RateUnavailable("aucun taux de la BCE connu")

    monkeypatch.setattr(supervision_passages.budget_service, "save_settings", save_settings)
    response = api.client.put("/api/supervision/passages/settings", json={"plafond_du_jour_eur": 6})
    assert response.status_code == 503 and "Taux du dollar inconnu" in response.json()["detail"]


def test_the_chains_say_which_are_free_and_which_are_paid(api):
    """La route des chaînes dit chacune, gratuite (OSM, FINESS, carburants) ou payante (services, spots, pépites), et chaque partie."""
    response = api.client.get("/api/supervision/passages/chains")
    assert response.status_code == 200
    chains = {chain["chaine"]: chain for chain in response.json()}
    assert {key: chain["payant"] for key, chain in chains.items()} == {
        "services": True, "spots": True, "pepites": True, "osm": False, "finess": False, "carburants": False}
    assert [part["cle"] for part in chains["services"]["categories"]] == [
        "restaurants", "commerces", "supermarches", "laveries"]
    assert chains["osm"]["libelle"] == "Lieux d'OpenStreetMap"
    # La source des spots est gratuite dans une chaîne payante : le budget ne la retient pas.
    assert {part["cle"]: part["payant"] for part in chains["spots"]["categories"]} == {
        "source": False, "harmonisation": True, "ouvertures": True, "verification": True}


def test_the_docs_show_a_real_launch_as_example():
    """L'exemple de /docs pour lancer un passage est un vrai lancement, pas une catégorie « string » refusée."""
    from api.models.supervision import PassageRequest
    examples = PassageRequest.model_json_schema()["examples"]
    assert examples == [{"chaine": "osm", "ville_id": 7}]
    assert PassageRequest(**examples[0]).categories is None



def test_the_docs_example_of_the_settings_changes_a_single_field(api, settings):
    """L'exemple de /docs pour le réglage ne change qu'un champ : envoyé tel quel, les autres montants restent (essai du 20 novembre 2026)."""
    from api.models.supervision import AgentSettingsRequest
    [example] = AgentSettingsRequest.model_json_schema()["examples"]
    assert len(example) == 1
    api.client.put("/api/supervision/passages/settings", json=example)
    assert settings == [({"daily_budget_eur": 5}, "camille")]


def test_the_docs_say_to_read_the_settings_before_changing_them(api):
    """La description de la route du réglage, dans /docs, dit de lire d'abord le réglage actuel par GET."""
    route = api.client.app.openapi()["paths"]["/api/supervision/passages/settings"]["put"]
    assert "GET /api/supervision/passages/settings" in route["description"]

def test_the_list_is_filtered_on_an_information(api):
    """?objet=spot&objet_id=3893 transmet l'objet au service : la liste garde sa forme, réduite aux passages qui l'ont apporté."""
    response = api.client.get("/api/supervision/passages?objet=spot&objet_id=3893")
    assert response.status_code == 200 and response.json()["objet"] == ["spot", 3893]


def test_an_unknown_object_is_refused_with_its_reason(api):
    """Un objet d'un type inconnu est refusé (422), avec les types attendus."""
    response = api.client.get("/api/supervision/passages?objet=restaurant&objet_id=3")
    assert response.status_code == 422 and "service, spot, pepite" in response.json()["detail"]


def test_the_never_run_updates_are_read_by_an_admin(api, monkeypatch):
    """La route des mises à jour jamais lancées rend la liste du service, ville par ville (issue #382)."""
    rows = [{"ville": {"id": 140, "nom": "Penmarch", "commune": "Penmarch"},
             "mises_a_jour": [{"chaine": "services", "libelle_chaine": "Recherche des services", "cle": "supermarches",
                               "libelle": "Recherche des supermarchés", "payant": True}]}]
    monkeypatch.setattr(supervision_passages.never_run_service, "list_never_run", lambda: rows)
    response = api.client.get("/api/supervision/passages/never-run")
    assert response.status_code == 200 and response.json() == rows


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/supervision/passages/jamais-lancees"),
    ("GET", "/api/supervision/passages/chaines"),
    ("GET", "/api/supervision/passages/reglage"),
    ("PUT", "/api/supervision/passages/reglage"),
    ("POST", f"/api/supervision/passages/{PASSAGE_ID}/reprise"),
])
def test_the_old_french_paths_no_longer_answer(api, method, path):
    """Les anciens chemins français des passages ne répondent plus : un GET y est lu comme un passage inconnu (404)."""
    response = api.client.request(method, path, json={"services_apres_etl": False})
    assert response.status_code in (404, 405)
    assert api.created == [] and api.resumed == []


def test_a_never_run_update_is_launched_like_any_other(api):
    """La recherche des supermarchés jamais faite à Penmarch se lance avec sa chaîne et sa clé ; budget atteint, elle est refusée (409)."""
    body = {"chaine": "services", "ville_id": 140, "categories": ["supermarches"]}
    assert api.client.post("/api/supervision/passages", json=body).status_code == 202
    assert api.created == [("services", 140, ["supermarches"], "supervision")]
    api.conflict = "Budget des agents atteint (plafond du jour atteint)."
    response = api.client.post("/api/supervision/passages", json=body)
    assert response.status_code == 409 and response.json()["detail"].startswith("Budget des agents atteint")


def test_the_models_and_their_prices_are_read_by_an_admin(api, monkeypatch):
    """Les modèles des agents et leur tarif se lisent (200), et « models » n'est pas pris pour un passage."""
    state = {"niveaux": [], "tarif_manquant": "pas de tarif pour le modèle claude-sonnet-6-0 (niveau rapide)"}
    monkeypatch.setattr(supervision_passages.model_prices_service, "models_state", lambda: state)
    response = api.client.get("/api/supervision/passages/models")
    assert response.status_code == 200 and response.json() == state


def test_the_average_city_and_trip_are_read(api, monkeypatch):
    """Le coût moyen d'une ville et d'un voyage se lit (200)."""
    averages = {"ville": {"nombre": 2}, "voyage": {"nombre": 0}, "taux": None}
    monkeypatch.setattr(supervision_passages.llm_calls_service, "average_costs", lambda: averages)
    response = api.client.get("/api/supervision/passages/costs/averages")
    assert response.status_code == 200 and response.json() == averages
