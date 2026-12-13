"""
Les routes des pépites de Vany (/api/pepites), appelées comme le font l'étape 2, l'étape 5 et le rappel de la barre du
bas. Les pépites sont déjà en base : aucun agent n'est appelé.
"""
from datetime import datetime

import pytest

from services import pepite_service
from services.authentification import AUTH_COOKIE_NAME, create_access_token
from utils.paris_time import paris_today

GUEST = "invite-des-tests"


@pytest.fixture
def traveller_api(api):
    """L'application appelée par un voyageur sans compte, avec son jeton d'invité."""
    api.cookies.set(AUTH_COOKIE_NAME, create_access_token({"guest_id": GUEST}))
    return api


def add_plan(base, city: int, owner: str = GUEST) -> tuple:
    """Un voyage d'un jour qui commence aujourd'hui ; rend (id du voyage, id de son jour)."""
    plan = base.insert("trip_plans", start_date=paris_today(), duration_days=1, city_id=city, user_token=owner)
    return plan, base.insert("trip_days", trip_plan_id=plan, day_number=1, city_id=city)


def add_pepite(base, name: str, **values) -> int:
    """Une pépite proche du centre de Plougonvelin, bien notée, visible toute l'année ; values change ou ajoute des champs."""
    pepite = {"categorie": "lieu", "description": f"{name}, décrit par l'agent.", "latitude": 48.345, "longitude": -4.70,
              "creneau": "libre", "duree_h": 1, "permanent": 1, "note": 9, "sources": '["https://exemple.fr/page"]',
              "found_at": datetime.now(), "verified_at": datetime.now()}
    return base.insert("pepites", nom=name, **(pepite | values))


def ideas_by_name(state: dict) -> dict:
    """Les idées d'une réponse, rangées par leur nom."""
    return {idea["nom"]: idea for idea in state["ideas"]}


def test_step5_receives_the_texts_written_by_vany(traveller_api, base, city):
    """L'étape 5 reçoit le nom, la description, la raison de Vany et la source de chaque pépite du jour."""
    plan, day = add_plan(base, city)
    base.insert("trip_day_pepites", trip_day_id=day, pepite_id=add_pepite(base, "Fort de Bertheaume"),
                pourquoi="Pour finir la journée face à la mer.")

    response = traveller_api.get("/api/pepites/", params={"plan_id": plan, "day_number": 1})

    assert response.status_code == 200
    assert response.json()["state"] == "propositions"
    idea = ideas_by_name(response.json())["Fort de Bertheaume"]
    assert idea["description"] == "Fort de Bertheaume, décrit par l'agent."
    assert idea["why"] == "Pour finir la journée face à la mer."
    assert idea["source_url"] == "https://exemple.fr/page"
    assert idea["added"] is False


def test_step5_leaves_out_an_idea_that_does_not_fit_the_day(traveller_api, base, city):
    """Une pépite trop loin de la ville ou trop mal notée, même rattachée au jour, n'arrive pas à l'étape 5."""
    plan, day = add_plan(base, city)
    for pepite in (add_pepite(base, "Fort de Bertheaume"), add_pepite(base, "Trop loin", latitude=48.80),
                   add_pepite(base, "Mal notée", note=3)):
        base.insert("trip_day_pepites", trip_day_id=day, pepite_id=pepite)

    state = traveller_api.get("/api/pepites/", params={"plan_id": plan, "day_number": 1}).json()

    assert list(ideas_by_name(state)) == ["Fort de Bertheaume"]


def test_a_chosen_idea_stays_chosen_until_it_is_removed(traveller_api, base, city):
    """Une pépite ajoutée à la journée l'est encore quand la page se recharge, puis ne l'est plus une fois retirée."""
    plan, day = add_plan(base, city)
    pepite = add_pepite(base, "Fort de Bertheaume")
    base.insert("trip_day_pepites", trip_day_id=day, pepite_id=pepite)

    for added in (True, False):
        answer = traveller_api.put(f"/api/pepites/choose/{plan}",
                                   json={"day_number": 1, "pepite_id": pepite, "added": added})
        reloaded = traveller_api.get("/api/pepites/", params={"plan_id": plan, "day_number": 1})
        assert answer.status_code == 200
        assert ideas_by_name(answer.json())["Fort de Bertheaume"]["added"] is added
        assert ideas_by_name(reloaded.json())["Fort de Bertheaume"]["added"] is added


def test_the_reminder_of_new_ideas_disappears_once_seen(traveller_api, base, city):
    """La barre du bas annonce une pépite datée pas encore vue ; l'annonce disparaît quand le voyageur a vu le jour."""
    plan, day = add_plan(base, city)
    base.insert("trip_day_pepites", trip_day_id=day, pepite_id=add_pepite(base, "Fest-noz", permanent=0))

    news = traveller_api.get("/api/pepites/news", params={"plan_id": plan}).json()
    assert [item["day_number"] for item in news] == [1]
    assert news[0]["text"].startswith("Vany a trouvé 1 idée pour ton ")

    assert traveller_api.put(f"/api/pepites/seen/{plan}", json={"day_number": 1}).status_code == 200
    assert traveller_api.get("/api/pepites/news", params={"plan_id": plan}).json() == []


def test_step2_receives_the_places_along_the_hike(traveller_api, base, monkeypatch):
    """
    L'étape 2 reçoit les lieux « en chemin » d'une rando dans l'ordre de la marche, sans ceux qui sont loin du tracé.
    Le tracé est dans MongoDB : lui seul est remplacé ici.
    """
    monkeypatch.setattr(pepite_service, "fetch_hike_trace", lambda mongo_id: [(-4.70, 48.34), (-4.70, 48.35), (-4.70, 48.36)])
    hike = base.insert("hikes", name="Le tour de la pointe", mongo_id="trace-des-tests")
    add_pepite(base, "Arrivée", latitude=48.36)
    add_pepite(base, "Départ", latitude=48.34)
    add_pepite(base, "À l'écart", latitude=48.35, longitude=-4.68)

    response = traveller_api.get("/api/pepites/trail-tips", params={"hike_ids": str(hike)})

    assert response.status_code == 200
    tips = response.json()[str(hike)]
    assert [tip["nom"] for tip in tips] == ["Départ", "Arrivée"]
    assert tips[0]["description"] == "Départ, décrit par l'agent."


def test_the_ideas_of_another_traveller_are_refused(traveller_api, base, city):
    """Un voyageur qui change le numéro du voyage dans l'adresse ne lit pas les pépites d'un autre (403)."""
    plan, _ = add_plan(base, city, owner="un-autre-invite")
    assert traveller_api.get("/api/pepites/", params={"plan_id": plan, "day_number": 1}).status_code == 403
