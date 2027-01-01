"""
Les chaînes gratuites de l'ajout d'une ville (services/etl_chains.py, issue #276) : chaque partie rend ce qu'elle a
chargé, ou lève un échec avec une raison lisible ; le verrou d'une chaîne sur une ville est demandé à MySQL.
Ni réseau ni base : les étapes de l'ETL et la connexion à MySQL sont remplacées.
"""
from unittest.mock import MagicMock

import pytest

from agents.find_services import PassageRunning
from etl.etl_carburants import FuelStationsNotStored
from etl.extract.api_wikidata import WikidataFailed
from services import etl_chains
from services.etl_chains import StepFailed

GUIDEL = {"id": 12, "name": "Guidel"}


@pytest.fixture(autouse=True)
def filled(monkeypatch):
    """Les villes dont la commune des services sans adresse a été demandée, notées sans base ni réseau."""
    cities = []
    monkeypatch.setattr(etl_chains.service_commune, "fill_communes", lambda city: cities.append(city["id"]))
    return cities


def test_the_communes_are_filled_once_osm_and_wikidata_are_loaded(monkeypatch, filled):
    """Après OSM et Wikidata, les services sans adresse de la ville reçoivent leur commune, une seule fois."""
    monkeypatch.setattr(etl_chains, "run_osm_etl", lambda city: 42)
    monkeypatch.setattr(etl_chains, "run_wikidata_etl", lambda city: 5 if not filled else pytest.fail("trop tôt"))
    etl_chains.run_osm("p1", "osm", GUIDEL, False, lambda: None)
    assert filled == [12]


@pytest.mark.parametrize("run_part,etl_name,summary", [
    (etl_chains.run_osm, "run_osm_etl", {"lieux": 42}),
    (etl_chains.run_finess, "run_pharmacy_etl", {"pharmacies": 42}),
    (etl_chains.run_fuel, "run_fuel_etl", {"stations": 42}),
])
def test_each_free_chain_loads_the_city_and_gives_its_count(monkeypatch, run_part, etl_name, summary):
    """OSM, FINESS et les carburants chargent la ville reçue du passage (son numéro, pas son nom) et rendent en bilan le nombre de lieux chargés."""
    asked = []
    monkeypatch.setattr(etl_chains, "run_wikidata_etl", lambda city: None)      # Wikidata non chargé : bilan d'OSM seul
    monkeypatch.setattr(etl_chains, etl_name, lambda city: asked.append(city) or 42)
    assert run_part("p1", "x", GUIDEL, False, lambda: None) == summary
    assert asked == [GUIDEL]


@pytest.mark.parametrize("run_part,etl_name,reason", [
    (etl_chains.run_osm, "run_osm_etl", "OpenStreetMap n'a pas répondu"),
    (etl_chains.run_finess, "run_pharmacy_etl", "fichier FINESS illisible"),
    (etl_chains.run_fuel, "run_fuel_etl", "fichier des prix des carburants"),
])
def test_a_free_chain_that_loads_nothing_fails_with_a_readable_reason(monkeypatch, run_part, etl_name, reason):
    """Une étape qui ne peut rien lire (Saint-Philibert sans réponse d'OSM) devient un échec avec sa raison, pas un silence."""
    monkeypatch.setattr(etl_chains, etl_name, lambda name: None)
    with pytest.raises(StepFailed, match=reason):
        run_part("p1", "x", GUIDEL, False, lambda: None)


def test_fuel_says_to_run_osm_first_when_the_stations_are_not_stored(monkeypatch):
    """Ars-en-Ré, stations pas encore rangées : le message dit de relancer d'abord OpenStreetMap, pas d'attendre."""
    def not_stored(city):
        """L'étape des carburants d'une ville dont l'OSM date d'avant le rangement des stations."""
        raise FuelStationsNotStored("Ars-en-Ré")

    monkeypatch.setattr(etl_chains, "run_fuel_etl", not_stored)
    with pytest.raises(StepFailed, match="relance d'abord OpenStreetMap") as failure:
        etl_chains.run_fuel("p1", "carburants", GUIDEL, False, lambda: None)
    assert "plus tard" not in str(failure.value)


def test_fuel_says_to_try_later_when_the_state_file_is_unreadable(monkeypatch):
    """Fichier de l'État illisible : le message garde « relancer plus tard » et ne parle pas d'OpenStreetMap."""
    monkeypatch.setattr(etl_chains, "run_fuel_etl", lambda city: None)
    with pytest.raises(StepFailed, match="illisible : relancer plus tard") as failure:
        etl_chains.run_fuel("p1", "carburants", GUIDEL, False, lambda: None)
    assert "OpenStreetMap" not in str(failure.value)


def test_osm_then_wikidata_load_the_city_and_both_counts_are_in_the_summary(monkeypatch):
    """La partie OSM charge OSM puis Wikidata sur la ville, dans cet ordre, et son bilan donne les deux nombres de lieux."""
    order = []
    monkeypatch.setattr(etl_chains, "run_osm_etl", lambda city: order.append(("osm", city["id"])) or 42)
    monkeypatch.setattr(etl_chains, "run_wikidata_etl", lambda city: order.append(("wikidata", city["id"])) or 5)
    assert etl_chains.run_osm("p1", "osm", GUIDEL, False, lambda: None) == {"lieux": 42, "lieux_wikidata": 5}
    assert order == [("osm", 12), ("wikidata", 12)]


def test_a_refusal_of_wikidata_is_in_the_summary_and_osm_goes_on(monkeypatch, filled):
    """Wikidata refuse (403, Marans) : la partie OSM finit, ses services reçoivent leur commune, et le bilan garde le code d'erreur."""
    def refuse(city):
        """Wikidata qui refuse la demande."""
        raise WikidataFailed("refus", 403)
    monkeypatch.setattr(etl_chains, "run_osm_etl", lambda city: 40)
    monkeypatch.setattr(etl_chains, "run_wikidata_etl", refuse)
    assert etl_chains.run_osm("p1", "osm", GUIDEL, False, lambda: None) == {"lieux": 40, "echec_wikidata": 403}
    assert filled == [12]


def test_wikidata_is_not_asked_when_osm_fails(monkeypatch):
    """OSM sans réponse : Wikidata n'est pas lu, la reprise du passage chargera les deux ensemble (la règle des doublons a besoin d'OSM)."""
    asked = []
    monkeypatch.setattr(etl_chains, "run_osm_etl", lambda name: None)
    monkeypatch.setattr(etl_chains, "run_wikidata_etl", lambda name: asked.append(name) or 5)
    with pytest.raises(StepFailed):
        etl_chains.run_osm("p1", "osm", GUIDEL, False, lambda: None)
    assert asked == []


@pytest.fixture
def mysql(monkeypatch):
    """Une connexion MySQL factice : `answer` est la réponse de GET_LOCK ou IS_FREE_LOCK (1 : obtenu ou libre)."""
    cursor = MagicMock()
    connection = MagicMock()
    connection.cursor.return_value = cursor
    monkeypatch.setattr(etl_chains.MySQLUtils, "connect", lambda: connection)
    monkeypatch.setattr(etl_chains.MySQLUtils, "disconnect", lambda conn: None)
    return cursor


def test_the_lock_is_taken_per_chain_and_city_then_released(mysql):
    """Le verrou porte le nom de la chaîne et de la ville, et se libère à la fin du passage."""
    mysql.fetchone.return_value = (1,)
    with etl_chains.city_lock("osm", 12):
        pass
    sql = [call.args for call in mysql.execute.call_args_list]
    assert sql == [("SELECT GET_LOCK(%s, 0)", ("randovango_osm_12",)), ("SELECT RELEASE_LOCK(%s)", ("randovango_osm_12",))]


def test_a_lock_already_held_leaves_the_passage_in_the_queue(mysql):
    """La même chaîne déjà lancée sur la même ville : PassageRunning, qui laisse le passage en file au lieu d'un échec."""
    mysql.fetchone.return_value = (0,)
    with pytest.raises(PassageRunning):
        with etl_chains.city_lock("osm", 12):
            pass
    mysql.fetchone.return_value = (0,)
    assert etl_chains.city_lock_is_free("osm", 12) is False
