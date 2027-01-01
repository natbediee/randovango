"""
Le nom et la marque des stations-service, avec une vraie base : ils ne dépendent pas de la dernière ville relancée
(issue #669). Le fichier de l'État et geo.api.gouv.fr sont remplacés : aucun réseau.

Les positions sont celles du 30 décembre 2026. L'État et OpenStreetMap ne placent pas une station exactement au même
endroit : au bord du carré d'une ville, la station de l'État est dedans et celle d'OpenStreetMap dehors.
"""
from datetime import datetime

import pytest

from etl import etl_carburants
from etl.load import load_carburants

READ_AT = datetime(2026, 12, 30, 10, 0)

# Le E. Leclerc de Rochefort : rangé par OpenStreetMap sous Rochefort, juste hors du carré de Vergeroux.
LECLERC = {
    "state": {"pdv_id": "17300003", "latitude": 45.929, "longitude": -0.958, "code_postal": "17300",
              "adresse": "Impasse du 11 Novembre 1918", "ville": "ROCHEFORT"},
    "osm": {"osm_element": "way/90805102", "name": "Station Service E. Leclerc", "brand": "E. Leclerc",
            "state_ref": "17300003", "latitude": 45.9226923, "longitude": -0.9594253},
    "seen_by": {"name": "Rochefort", "latitude": 45.9469, "longitude": -0.96325},
    "missed_by": {"name": "Vergeroux", "latitude": 45.9685, "longitude": -0.98306},
}
# L'Esso Express près d'Annecy : rangé sous Sevrier, juste hors du carré d'Annecy.
ESSO = {
    "state": {"pdv_id": "74960003", "latitude": 45.906, "longitude": 6.113, "code_postal": "74960",
              "adresse": "1 Avenue de la République", "ville": "Cran-Gevrier"},
    "osm": {"osm_element": "node/5594514361", "name": "Esso Express", "brand": "Esso",
            "state_ref": "74960003", "latitude": 45.9064151, "longitude": 6.1130649},
    "seen_by": {"name": "Sevrier", "latitude": 45.8639, "longitude": 6.14214},
    "missed_by": {"name": "Annecy", "latitude": 45.8611, "longitude": 6.08244},
}


def _state_station(state: dict) -> dict:
    """Une station du fichier de l'État, sans prix ni horaires : seuls son identifiant et sa position comptent ici."""
    empty = dict.fromkeys(("route", "automate_24_24", "horaires", "services", "fermeture_type", "fermeture_debut",
                           "fermeture_fin"))
    return {**empty, **state, "carburants": {}}


def _add_city(base, city: dict) -> dict:
    """Une ville où l'étape OSM est déjà passée, telle que la chaîne des carburants la reçoit."""
    city_id = base.insert("cities", commune=city["name"], osm_stations_read_at=READ_AT, **city)
    return {"id": city_id, **city}


def _stored_stations(base) -> list:
    """Le nom et la marque des stations en base, telles que l'étape 4 les montre."""
    return base.read("SELECT p.name, sc.marque FROM poi p JOIN stations_carburant sc ON sc.poi_id = p.id")


@pytest.fixture(autouse=True)
def no_state_site(monkeypatch):
    """geo.api.gouv.fr n'est pas demandé : l'adresse des stations ne compte pas ici."""
    monkeypatch.setattr(load_carburants, "load_communes", lambda: False)


@pytest.mark.parametrize("case", [LECLERC, ESSO], ids=["leclerc-rochefort", "esso-annecy"])
def test_a_station_keeps_its_name_when_the_next_city_is_run_again(base, case):
    """Une station bien nommée par une ville garde son nom et sa marque quand on relance la ville voisine."""
    seen_by, missed_by = _add_city(base, case["seen_by"]), _add_city(base, case["missed_by"])
    base.insert("osm_fuel_stations", city_id=seen_by["id"], read_at=READ_AT, **case["osm"])

    for city in (seen_by, missed_by):
        assert etl_carburants.run_city_etl(city, stations=[_state_station(case["state"])]) == 1

    assert _stored_stations(base) == [{"name": case["osm"]["name"], "marque": case["osm"]["brand"]}]


def test_a_name_corrected_by_hand_does_not_change(base):
    """Le nom corrigé à la main du E. Leclerc de Rochefort reste, même si OpenStreetMap en donne un autre."""
    rochefort = _add_city(base, LECLERC["seen_by"])
    etl_carburants.run_city_etl(rochefort, stations=[_state_station(LECLERC["state"])])
    [station] = base.read("SELECT id FROM poi")
    base.cursor.execute("UPDATE poi SET name = 'Leclerc Rochefort Sud' WHERE id = %s", (station["id"],))
    base.insert("decisions", objet_type="poi", objet_id=station["id"], decision="corriger",
                decided_by="camille", decided_at=READ_AT, detail='{"avant": {"name": "Station-service"}}')
    base.insert("osm_fuel_stations", city_id=rochefort["id"], read_at=READ_AT, **LECLERC["osm"])

    etl_carburants.run_city_etl(rochefort, stations=[_state_station(LECLERC["state"])])

    assert _stored_stations(base) == [{"name": "Leclerc Rochefort Sud", "marque": "E. Leclerc"}]


def test_a_station_only_in_openstreetmap_is_still_not_proposed(base):
    """Une station OpenStreetMap rangée par la ville voisine, absente du fichier de l'État, n'entre pas dans les services."""
    rochefort, vergeroux = _add_city(base, LECLERC["seen_by"]), _add_city(base, LECLERC["missed_by"])
    base.insert("osm_fuel_stations", city_id=rochefort["id"], read_at=READ_AT, **LECLERC["osm"])
    base.insert("osm_fuel_stations", city_id=rochefort["id"], read_at=READ_AT, osm_element="node/1", name="Total",
                latitude=45.95, longitude=-0.97)

    etl_carburants.run_city_etl(vergeroux, stations=[_state_station(LECLERC["state"])])

    assert [station["name"] for station in base.read("SELECT name FROM poi")] == ["Station Service E. Leclerc"]


def test_a_station_that_changed_brand_takes_the_latest_name(base):
    """Une station qui change d'enseigne prend le nom lu le plus récemment, même en relançant la ville restée à l'ancien."""
    rochefort, trizay = _add_city(base, LECLERC["seen_by"]), _add_city(
        base, {"name": "Trizay", "latitude": 45.88, "longitude": -0.95})
    base.insert("osm_fuel_stations", city_id=rochefort["id"], read_at=READ_AT, **LECLERC["osm"])
    base.insert("osm_fuel_stations", city_id=trizay["id"], read_at=datetime(2026, 12, 31),
                **{**LECLERC["osm"], "name": "Station U", "brand": "Super U"})

    etl_carburants.run_city_etl(rochefort, stations=[_state_station(LECLERC["state"])])

    assert _stored_stations(base) == [{"name": "Station U", "marque": "Super U"}]
