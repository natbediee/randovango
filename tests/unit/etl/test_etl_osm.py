"""L'étape OSM d'une ville : le nombre de lieux chargés, ou None quand OSM ne répond pas."""
from unittest.mock import MagicMock

import pandas as pd
import pytest

from etl import etl_osm
from services import poi_duplicates_service

# La ville telle que la chaîne OSM la reçoit : sa ligne de cities, avec son numéro et sa position (issue #443).
DINARD = {"id": 40, "name": "Dinard", "latitude": 48.63, "longitude": -2.06}


@pytest.fixture
def steps(monkeypatch):
    """Les étapes de l'OSM d'une ville (extraction, transformation, chargement, doublons), remplacées par un faux."""
    fake = MagicMock()
    fake.extract.return_value = {"elements": [{"id": 1}]}
    fake.transform.return_value = pd.DataFrame([{"osm_id": 1}, {"osm_id": 2}])
    monkeypatch.setattr(etl_osm, "extract_osm", fake.extract)
    monkeypatch.setattr(etl_osm, "transform_osm", fake.transform)
    monkeypatch.setattr(etl_osm, "load_osm_poi", fake.load)
    monkeypatch.setattr(etl_osm, "save_osm_fuel_stations", fake.save_stations)
    monkeypatch.setattr(poi_duplicates_service, "after_load", fake.duplicates)
    return fake


def test_success_returns_the_number_of_places(steps) -> None:
    """Dinard chargée : l'étape rend le nombre de lieux retenus, puis la règle des doublons repasse sur la ville."""
    assert etl_osm.run_osm_etl(DINARD) == 2
    steps.load.assert_called_once()
    steps.duplicates.assert_called_once_with(DINARD["id"])


def test_the_fuel_stations_of_the_same_answer_are_stored_for_the_fuel_step(steps) -> None:
    """Les stations-service de la réponse d'Overpass sont rangées pour la ville : l'étape des carburants n'y revient pas."""
    steps.extract.return_value = {"elements": [
        {"type": "node", "id": 9, "lat": 48.6, "lon": -2.0, "tags": {"amenity": "fuel", "brand": "Total"}}]}
    etl_osm.run_osm_etl(DINARD)
    city, stations, _ = steps.save_stations.call_args.args
    assert city == DINARD
    assert [(station["osm_element"], station["brand"]) for station in stations] == [("node/9", "Total")]


def test_failure_returns_none_and_nothing_is_loaded(steps) -> None:
    """OSM muet pour Dinard : l'étape rend None (la chaîne « osm » en fait un échec gardé en base), rien n'est chargé."""
    steps.extract.return_value = None
    assert etl_osm.run_osm_etl(DINARD) is None
    steps.transform.assert_not_called()
    steps.load.assert_not_called()
    steps.save_stations.assert_not_called()


def test_a_loading_error_goes_up_to_the_chain(steps) -> None:
    """Une erreur de MySQL au chargement remonte : la chaîne « osm » la garde comme raison de l'échec."""
    steps.load.side_effect = RuntimeError("MySQL indisponible")
    with pytest.raises(RuntimeError):
        etl_osm.run_osm_etl(DINARD)


def test_osm_places_cancelled_for_deadlock_are_loaded_again(deadlocked_base, monkeypatch):
    """Les lieux OSM d'une ville, annulés par MySQL pendant qu'une autre étape écrit, sont rechargés au second essai."""
    from etl.load import load_poi
    monkeypatch.setattr(load_poi, "address_with_commune", lambda address, lat, lon: address)
    deadlocked_base.cursor.return_value.lastrowid = 5
    places = pd.DataFrame([{"osm_id": "node/1", "name": "Boulangerie du Port", "lat": 48.36, "lon": -4.77, "type": "bakery"}])

    load_poi.load_osm_poi(places, {"id": 3, "name": "Le Conquet"})

    assert deadlocked_base.commit.call_count == 2


def test_a_place_is_linked_to_the_city_by_its_number() -> None:
    """Un lieu OSM de Beaumont (Puy-de-Dôme) est rattaché à la ville 574 par son numéro, sans chercher la ville par son nom (« Unread result found » le 30 novembre 2026)."""
    from etl.load import load_poi
    cursor = MagicMock()

    load_poi.insert_histo_poi(cursor, 99, 574)

    query, params = cursor.execute.call_args.args
    assert cursor.execute.call_count == 1 and "INSERT IGNORE INTO histo_poi" in query and params == (99, 574)
