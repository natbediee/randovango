"""
Le voyage d'un voyageur sans compte, de la première ville au carnet : les routes sont appelées dans le même ordre que
par le site, avec la vraie base. Deux jours, et une autre ville le deuxième jour.

Rien ne sort de la machine : les recherches de Vany (payantes) et la carte du carnet (dessinée avec des images
téléchargées) sont remplacées, voir nothing_goes_outside. Les lieux sont inventés.
"""
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from services.authentification import AUTH_COOKIE_NAME, create_access_token

# Les lieux de chaque jour. Les deux villes sont à plus de 60 km l'une de l'autre : chacune ne propose que les siens.
DAY_1 = {"city": "Plougonvelin", "latitude": 48.34, "longitude": -4.70,
         "hike": "Le tour des falaises", "spot": "Parking de la plage", "service": "Crêperie du Bourg"}
DAY_2 = {"city": "Carantec", "latitude": 48.66, "longitude": -3.91,
         "hike": "Le sentier de la baie", "spot": "Parking du port", "service": "Le Bistrot du Quai"}


@pytest.fixture
def traveller_api(api):
    """L'application appelée par un voyageur sans compte, avec son jeton d'invité."""
    api.cookies.set(AUTH_COOKIE_NAME, create_access_token({"guest_id": "invite-du-voyage"}))
    return api


@pytest.fixture(autouse=True)
def nothing_goes_outside(monkeypatch):
    """Remplace ce qui appellerait un agent payant (les recherches de Vany) ou un site extérieur (la carte du carnet)."""
    from api.routers import step1, step3
    from services import pdf_service

    monkeypatch.setattr(step1, "start_zone_search", lambda plan_id, day_number: None)
    monkeypatch.setattr(step3, "start_preparation", lambda plan_id, day_number: None)
    monkeypatch.setattr(pdf_service, "render_overview_map_png", lambda days, width, height: None)


@pytest.fixture
def booklet_pages(monkeypatch) -> list:
    """
    Les pages HTML données à WeasyPrint, l'outil qui les met en PDF. Il est remplacé, car il a besoin de bibliothèques
    système qu'une machine de test n'a pas forcément : on vérifie ce que contient le carnet, pas sa mise en page.
    """
    pages = []

    def fake_html(string):
        pages.append(string)
        return SimpleNamespace(write_pdf=lambda: b"%PDF-de-test")

    monkeypatch.setitem(sys.modules, "weasyprint", SimpleNamespace(HTML=fake_html))
    return pages


def add_places(base, day: dict) -> int:
    """Ajoute la ville d'un jour, avec sa rando, son spot et son restaurant ; rend l'identifiant de la ville."""
    position = {"latitude": day["latitude"], "longitude": day["longitude"]}
    city = base.insert("cities", name=day["city"], commune=day["city"], **position)
    base.insert("hikes", name=day["hike"], city_id=city, distance_km=8, estimated_duration_h=2.5, difficulte="Facile",
                start_latitude=day["latitude"], start_longitude=day["longitude"])
    base.insert("spots", name=day["spot"], place_label=day["spot"], type="PARKING JOUR ET NUIT", **position)
    restaurant = base.insert("poi", name=day["service"], address=f"1 rue du Bourg, {day['city']}", verifie=1, **position)
    category = base.insert("services", name="restaurant", category="restaurant")
    base.insert("poi_service", poi_id=restaurant, service_id=category)
    return city


@contextmanager
def trip_step(name: str):
    """
    Une étape du voyage : « with trip_step("jour 2, étape 3 (spot)"): … ». Si elle échoue, son nom est ajouté à l'erreur :
    le journal de la CI dit ainsi où le voyage s'est arrêté, en plus de l'erreur elle-même.
    """
    try:
        yield
    except Exception as error:
        error.add_note(f"Le voyage s'est arrêté ici : {name}")
        raise


def answer_of(response):
    """La réponse d'une route, après avoir vérifié qu'elle a réussi."""
    assert response.status_code == 200, f"réponse {response.status_code} : {response.text}"
    return response.json()


def only_choice(places: list, expected_name: str) -> int:
    """L'identifiant du seul lieu proposé, après avoir vérifié que c'est bien celui de la ville du jour."""
    assert [place["name"] for place in places] == [expected_name]
    return places[0]["id"]


def choose_day(api, plan: int, day_number: int, city: int, day: dict) -> None:
    """Choisit la rando, le spot et le service d'un jour, parmi ce que chaque étape propose (étapes 2, 3 et 4)."""
    with trip_step(f"jour {day_number}, étape 2 (rando)"):
        hike = only_choice(answer_of(api.get("/api/step2/hikes", params={"city_id": city})), day["hike"])
        answer_of(api.put(f"/api/step2/update_plan/{plan}", json={"day_number": day_number, "hike_id": hike}))

    with trip_step(f"jour {day_number}, étape 3 (spot)"):
        search = {"city_id": city, "hike_id": hike, "plan_id": plan, "day_number": day_number}
        spot = only_choice(answer_of(api.get("/api/step3/spots", params=search)), day["spot"])
        answer_of(api.put(f"/api/step3/update_plan/{plan}", json={"day_number": day_number, "spot_id": spot}))

    with trip_step(f"jour {day_number}, étape 4 (services)"):
        tabs = answer_of(api.get("/api/step4/poi", params={"city_id": city}))
        service = only_choice(tabs["restauration"], day["service"])
        answer_of(api.put(f"/api/step4/update_plan/{plan}", json={"day_number": day_number, "services": [service]}))


@pytest.fixture
def trip(base, traveller_api) -> int:
    """Le voyage composé en entier : créé à Plougonvelin pour deux jours, puis Carantec le deuxième jour."""
    first_city, second_city = add_places(base, DAY_1), add_places(base, DAY_2)

    with trip_step("étape 1 (création du voyage)"):
        new_trip = {"city_id": first_city, "duration_days": 2}
        plan = answer_of(traveller_api.post("/api/step1/create_plan", json=new_trip))["plan_id"]
    choose_day(traveller_api, plan, 1, first_city, DAY_1)

    with trip_step("jour 2, étape 1 (changement de ville)"):
        new_city = {"day_number": 2, "city_id": second_city}
        answer_of(traveller_api.put(f"/api/step1/update_day_city/{plan}", json=new_city))
    choose_day(traveller_api, plan, 2, second_city, DAY_2)
    return plan


def test_the_recap_shows_every_choice_on_its_day(traveller_api, trip):
    """Le récapitulatif montre la ville, la rando, le spot et le service de chaque jour, sans mélanger les deux jours."""
    with trip_step("récapitulatif"):
        recap = answer_of(traveller_api.get("/api/result/", params={"plan_id": trip}))

        shown = [{"city": day["city_name"], "hike": day["hike_name"], "spot": day["spot_name"],
                  "services": [service["name"] for service in day["pois"]]} for day in recap["days"]]
        assert shown == [{"city": day["city"], "hike": day["hike"], "spot": day["spot"], "services": [day["service"]]}
                         for day in (DAY_1, DAY_2)]


def test_the_booklet_contains_both_days(traveller_api, trip, booklet_pages):
    """Le carnet téléchargé contient la ville, la rando, le spot et le service des deux jours."""
    with trip_step("carnet"):
        response = traveller_api.get("/api/result/pdf", params={"plan_id": trip})

        assert response.status_code == 200, f"réponse {response.status_code} : {response.text}"
        assert response.headers["content-type"] == "application/pdf"
        [page] = booklet_pages
        for day in (DAY_1, DAY_2):
            for choice in ("city", "hike", "spot", "service"):
                assert day[choice] in page, f"« {day[choice]} » n'est pas dans le carnet"
