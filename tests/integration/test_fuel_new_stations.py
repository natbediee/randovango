"""
Les stations qui apparaissent dans le fichier de l'État, ajoutées par la relecture quotidienne des prix, avec une vraie
base et le vrai verrou d'écriture. Le fichier de l'État et geo.api.gouv.fr sont remplacés : aucun réseau.
"""
from datetime import datetime

import pytest

from etl import etl_carburants
from etl.load import load_carburants
from utils.db_utils import MySQLUtils

# Deux stations : celle de Gattières, à 2 km du Broc, et une station de Brest, loin de toute ville de l'application.
XML = """<?xml version="1.0" encoding="ISO-8859-1" standalone="yes"?>
<pdv_liste>
  <pdv id="6770002" latitude="4376700" longitude="720100" cp="06770" pop="R">
    <adresse>Z.I. LA MANDA</adresse>
    <ville>GATTIERES</ville>
    <prix nom="Gazole" id="1" maj="2027-01-01 00:01:00" valeur="1.856"/>
  </pdv>
  <pdv id="29200001" latitude="4839000" longitude="-448000" cp="29200" pop="R">
    <adresse>RUE DE SIAM</adresse>
    <ville>BREST</ville>
    <prix nom="Gazole" id="1" maj="2027-01-01 00:01:00" valeur="1.700"/>
  </pdv>
</pdv_liste>""".encode("iso-8859-1")


@pytest.fixture
def city(base, monkeypatch) -> int:
    """Le Broc, déjà passé par OpenStreetMap, qui connaît le Total Access de Gattières. Aucune station de l'État en base."""
    monkeypatch.setattr(etl_carburants, "download_state_file", lambda: XML)
    monkeypatch.setattr(load_carburants, "load_communes", lambda: False)
    read_at = datetime(2026, 12, 1)
    city_id = base.insert("cities", name="Le Broc", latitude=43.78, longitude=7.19, osm_stations_read_at=read_at)
    base.insert("osm_fuel_stations", city_id=city_id, osm_element="node/1", name="Total Access", brand="Total Access",
                state_ref="6770002", latitude=43.7655, longitude=7.2013, read_at=read_at)
    return city_id


def stations(base) -> list:
    """Les stations de l'État en base : numéro, nom, masquée ou non."""
    return base.read("SELECT original_id, name, masque FROM poi ORDER BY id")


def test_a_new_station_near_a_city_is_added_with_its_prices(base, city):
    """La station de Gattières, apparue près du Broc, entre avec son nom et ses prix ; celle de Brest, loin de tout, non."""
    assert etl_carburants.refresh_prices() == 1
    assert stations(base) == [{"original_id": "6770002", "name": "Total Access", "masque": 0}]
    assert [float(row["prix"]) for row in base.read("SELECT prix FROM prix_carburants")] == [1.856]
    assert [row["city_id"] for row in base.read("SELECT city_id FROM histo_poi")] == [city]


def test_a_trial_adds_no_station(base, city):
    """L'essai (--prix --essai) montre la station nouvelle sans l'écrire."""
    etl_carburants.refresh_prices(dry_run=True)
    assert stations(base) == []


@pytest.mark.parametrize("decision", ["retirer", "fusionner"])
def test_a_station_removed_or_merged_by_hand_does_not_come_back(base, city, decision):
    """Une station retirée ou fusionnée à la main reste masquée et n'est pas ajoutée une seconde fois."""
    etl_carburants.refresh_prices()
    poi_id = base.read("SELECT id FROM poi")[0]["id"]
    base.cursor.execute("UPDATE poi SET masque = 1 WHERE id = %s", (poi_id,))
    base.insert("decisions", objet_type="poi", objet_id=poi_id, decision=decision, decided_by="admin",
                decided_at=datetime(2027, 1, 1))
    etl_carburants.refresh_prices()
    assert stations(base) == [{"original_id": "6770002", "name": "Total Access", "masque": 1}]


def test_a_city_waiting_for_osm_does_not_stop_the_refresh(base, city):
    """Une ville dont les stations OpenStreetMap ne sont pas encore rangées est sautée : Le Broc reçoit sa station."""
    base.insert("cities", name="Gattières", latitude=43.76, longitude=7.18)
    assert etl_carburants.refresh_prices() == 1
    assert [row["city_id"] for row in base.read("SELECT city_id FROM histo_poi")] == [city]


def test_the_write_lock_is_free_while_a_new_station_asks_its_commune(base, city, monkeypatch):
    """Pendant que geo.api.gouv.fr est demandé pour une station nouvelle, personne ne tient le verrou d'écriture."""
    holders = []

    def slow_answer():
        """Au moment où le site est demandé, lit dans MySQL qui tient le verrou (None : personne)."""
        with MySQLUtils.open_cursor() as (connection, cursor):
            cursor.execute("SELECT IS_USED_LOCK(%s)", ("randovango_ecriture_file",))
            holders.append(cursor.fetchone()[0])
        return False

    monkeypatch.setattr(load_carburants, "load_communes", slow_answer)
    etl_carburants.refresh_prices()
    assert holders == [None, None]      # l'ajout de la station, puis la relecture des prix
