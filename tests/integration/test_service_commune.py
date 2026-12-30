"""
La commune des services sans adresse, du remplissage (services/service_commune.py) au bouton Google Maps de l'étape 4,
avec une vraie base. Seule l'API de l'État est remplacée.
"""
import pytest

from services import service_commune, service_store
from services.supervision import services_edit, services_review


@pytest.fixture
def city_row(base, city) -> dict:
    """La ville des tests, telle que l'étape OSM la reçoit."""
    return base.read("SELECT id, name, latitude, longitude FROM cities WHERE id = %s", city)[0]


@pytest.fixture
def add_service(base, city):
    """Ajoute un service trouvé autour de la ville, sans adresse par défaut ; rend son identifiant."""
    def add(name: str, category: str, **values) -> int:
        poi = base.insert("poi", name=name, **({"latitude": 48.341, "longitude": -4.70, "verifie": 1} | values))
        service = base.insert("services", name=category, category=category)
        base.insert("poi_service", poi_id=poi, service_id=service)
        base.insert("histo_poi", poi_id=poi, city_id=city)
        return poi
    return add


@pytest.fixture(autouse=True)
def state_api(monkeypatch):
    """L'API de l'État répond Bodilis pour tout point, sans réseau."""
    monkeypatch.setattr(service_commune, "commune_name_at", lambda latitude, longitude, timeout: "Bodilis")


def communes(base) -> dict:
    """La commune écrite pour chaque service, par son nom."""
    return {row["name"]: row["commune"] for row in base.read("SELECT name, commune FROM poi")}


def test_only_the_services_whose_link_needs_it_get_their_commune(api, base, city, city_row, add_service):
    """L'Hermine, sans adresse, reçoit sa commune et son lien la cherche ; une adresse, des toilettes ou un lien saisi n'en reçoivent pas."""
    add_service("L'Hermine", "restaurant")
    add_service("Riboul", "restaurant", address="1 rue du Bourg, 29217 Plougonvelin")
    add_service("Toilettes", "toilets")
    add_service("Kervouroc", "restaurant", maps_url="https://maps.app.goo.gl/x")

    assert service_commune.fill_communes(city_row) == 1

    assert communes(base) == {"L'Hermine": "Bodilis", "Riboul": None, "Toilettes": None, "Kervouroc": None}
    tables = api.get("/api/step4/poi", params={"city_id": city}).json()["restauration"]
    links = {table["name"]: table["maps_url"].split("query=")[-1] for table in tables}
    assert links["L'Hermine"] == "L%27Hermine+Bodilis"
    assert links["Riboul"] == "Riboul+29217+Plougonvelin"


def test_a_position_corrected_by_hand_and_its_cancellation_clear_the_commune(base, city_row, add_service):
    """Un lien Google Maps saisi déplace le service : sa commune est effacée, et de nouveau quand la décision est annulée."""
    poi = add_service("L'Hermine", "restaurant", commune="Bodilis")
    link = "https://www.google.com/maps/place/x/@48.53,-4.11,17z"
    services_edit.decide_one(base.cursor, poi, "autre_maps", "", "admin", url=link)
    assert communes(base) == {"L'Hermine": None}

    base.cursor.execute("UPDATE poi SET commune = 'Bodilis' WHERE id = %s", (poi,))
    services_review.undo_service_decision(base.cursor, poi, {"signal_ids": [], "avant": {"latitude": 48.341, "longitude": -4.70}})
    assert communes(base) == {"L'Hermine": None}


def test_a_new_name_keeps_the_commune(base, add_service):
    """Renommer un service ne le déplace pas : sa commune reste."""
    poi = add_service("L'Hermine", "restaurant", commune="Bodilis")
    services_edit.decide_one(base.cursor, poi, "autre_nom", "", "admin", name="Crêperie L'Hermine")
    assert communes(base) == {"Crêperie L'Hermine": "Bodilis"}


def test_a_foreign_city_is_not_searched(base, city, city_row, add_service):
    """Autour de Genève, aucun service n'est demandé à l'État, qui ne connaît que les communes de France."""
    base.cursor.execute("UPDATE cities SET country = 'Suisse' WHERE id = %s", (city,))
    add_service("Café du Lys", "cafe")
    assert service_commune.fill_communes(city_row) == 0
    assert communes(base) == {"Café du Lys": None}


def test_a_position_rounded_by_mysql_still_gets_its_commune(base, city_row, add_service):
    """L'Hermine est en 48.5303504, que MySQL rend arrondi à 48.5304 : sa commune est quand même enregistrée."""
    add_service("L'Hermine", "restaurant", latitude=48.5303504, longitude=-4.1162286)
    assert service_commune.fill_communes(city_row) == 1
    assert communes(base) == {"L'Hermine": "Bodilis"}


def test_an_agent_clears_the_commune_only_when_it_moves_the_service(base, add_service):
    """Un agent qui réécrit la même position garde la commune ; quand il déplace le service, elle est effacée."""
    position = (48.5303504, -4.1162286)
    poi = add_service("L'Hermine", "restaurant", latitude=position[0], longitude=position[1], commune="Bodilis")
    service, found = {"id": poi, "name": "L'Hermine"}, {"nom": "L'Hermine", "adresse": None}

    service_store._update_poi(base.cursor, service, found, position)
    assert communes(base) == {"L'Hermine": "Bodilis"}

    service_store._update_poi(base.cursor, service, found, (48.6, -4.2))
    assert communes(base) == {"L'Hermine": None}
