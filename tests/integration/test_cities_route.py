"""
La liste des villes (/api/step1/cities), appelée comme le fait l'étape 1 : chaque ville arrive avec le bon nombre de
randos, de spots et de services, et avec sa météo. Les comptages sont faits par MySQL : seule une vraie base les vérifie.
"""
from datetime import timedelta

import pytest

from utils.paris_time import paris_today


@pytest.fixture
def cities_of(api, base, monkeypatch):
    """Demande la liste des villes et la rend rangée par nom, sans lancer les mises à jour (météo, prix, pharmacies)."""
    from api.routers import step1

    monkeypatch.setattr(step1, "start_fuel_prices_refresh", lambda: False)
    monkeypatch.setattr(step1, "start_pharmacies_refresh", lambda: False)
    monkeypatch.setattr(step1, "refresh_all_cities_meteo_background", lambda: None)

    def cities(**params) -> dict:
        response = api.get("/api/step1/cities", params=params)
        assert response.status_code == 200
        return {city["name"]: city for city in response.json()}
    return cities


def add_hike(base, name: str, latitude: float, city: int) -> int:
    """Ajoute une rando qui part de cette latitude, rangée dans cette ville."""
    return base.insert("hikes", name=name, start_latitude=latitude, start_longitude=-4.70, city_id=city)


def add_service(base, name: str, *categories: str, latitude: float = 48.341, masque: int = 0) -> None:
    """Ajoute un service, rangé dans une ou plusieurs catégories."""
    poi = base.insert("poi", name=name, latitude=latitude, longitude=-4.70, masque=masque)
    for category in categories:
        service = base.insert("services", name=category, category=category)
        base.insert("poi_service", poi_id=poi, service_id=service)


def test_a_city_counts_what_is_around_it(base, city, cities_of):
    """Une ville compte la rando, le spot et le service proches d'elle, pas ceux qui sont à 11 km."""
    for latitude in (48.341, 48.44):
        add_hike(base, "Le sentier", latitude, city)
        base.insert("spots", name="Le parking", latitude=latitude, longitude=-4.70)
        add_service(base, "Riboul", "restaurant", latitude=latitude)

    plougonvelin = cities_of()["Plougonvelin"]

    assert plougonvelin["stats"] == {"hikes": 1, "spots": 1, "poi": 1}
    assert plougonvelin["stats_labels"]["hikes"] == "1 randonnées"


def test_a_wider_radius_counts_further(base, city, cities_of):
    """Avec un rayon de 15 km, le spot à 11 km de la ville est compté aussi."""
    base.insert("spots", name="Le parking", latitude=48.44, longitude=-4.70)

    assert cities_of(distance_km=15)["Plougonvelin"]["stats"]["spots"] == 1


def test_a_city_with_nothing_around_shows_zeros(city, cities_of):
    """Une ville sans rien autour d'elle reste dans la liste, avec des zéros."""
    assert cities_of()["Plougonvelin"]["stats"] == {"hikes": 0, "spots": 0, "poi": 0}


def test_a_commune_counts_the_hikes_of_its_localities_once(base, cities_of):
    """Ploërdut compte la rando lointaine de Locuon, son lieu-dit, et une seule fois celle qui part de son centre."""
    commune = base.insert("cities", name="Ploërdut", commune="Ploërdut", insee="56163", latitude=48.09, longitude=-4.70)
    locality = base.insert("cities", name="Locuon", commune="Ploërdut", insee="56163", latitude=48.15, longitude=-4.70)
    add_hike(base, "La carrière de Locuon", 48.15, locality)
    add_hike(base, "Le bourg", 48.09, commune)

    cities = cities_of()

    assert cities["Ploërdut"]["stats"]["hikes"] == 2
    assert "Locuon" not in cities


def test_a_city_without_insee_code_counts_only_close_hikes(base, city, cities_of):
    """Deux villes sans code INSEE ne sont pas prises pour la même commune : chacune ne compte que ses randos."""
    base.insert("cities", name="Brest", commune="Brest", latitude=49.0, longitude=-4.70)
    add_hike(base, "Le sentier", 48.341, city)

    cities = cities_of()

    assert cities["Plougonvelin"]["stats"]["hikes"] == 1
    assert cities["Brest"]["stats"]["hikes"] == 0


def test_only_the_services_shown_at_step4_are_counted(base, city, cities_of):
    """Un service masqué ou d'une catégorie jamais affichée n'est pas compté ; un service à deux catégories l'est une fois."""
    add_service(base, "Le bar-restaurant", "restaurant", "cafe")
    add_service(base, "Le restaurant fermé", "restaurant", masque=1)
    add_service(base, "Le bureau", "categorie_jamais_affichee")

    assert cities_of()["Plougonvelin"]["stats"]["poi"] == 1


def test_a_new_spot_is_counted_at_the_next_visit(base, city, cities_of):
    """Un spot ajouté entre deux ouvertures de la page est compté tout de suite : rien n'est gardé en mémoire."""
    assert cities_of()["Plougonvelin"]["stats"]["spots"] == 0
    base.insert("spots", name="Le parking", latitude=48.341, longitude=-4.70)

    assert cities_of()["Plougonvelin"]["stats"]["spots"] == 1


def test_the_weather_starts_today(base, city, cities_of):
    """La météo d'une ville commence aujourd'hui : la prévision d'hier n'arrive pas."""
    today = paris_today()
    for day in (today - timedelta(days=1), today, today + timedelta(days=6)):
        base.insert("weather", city_id=city, date=day, temp_max_c=12, temp_min_c=7, precipitation_mm=0,
                    wind_max_kmh=20, weather_code=0)

    meteo = cities_of()["Plougonvelin"]["meteo"]

    assert [day["date"] for day in meteo] == [today.isoformat(), (today + timedelta(days=6)).isoformat()]
