"""
Les cas importants de la règle des carburants, sur une ville entière (etl_carburants.city_rows) et au chargement :
la station de l'État est prouvée, la station seulement dans OSM est masquée, un prix absent reste vide,
chaque carburant a sa ligne.
"""
import threading
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from etl import etl_carburants
from etl.load import load_carburants
from etl.transform.transform_carburants import osm_station, parse_state_file
from utils.db_utils import MySQLUtils

# Une station de l'État à Plouarzel, qui vend trois carburants, dont un sans prix (rupture définitive).
XML = """<?xml version="1.0" encoding="ISO-8859-1" standalone="yes"?>
<pdv_liste>
  <pdv id="29810002" latitude="4843200" longitude="-472100" cp="29810" pop="R">
    <adresse>RUE DE BREST</adresse>
    <ville>PLOUARZEL</ville>
    <prix nom="Gazole" id="1" maj="2026-11-07 08:00:00" valeur="1.689"/>
    <prix nom="E10" id="5" maj="2026-11-07 08:00:00" valeur="1.799"/>
    <rupture nom="GPLc" id="4" debut="2017-09-27 11:38:49" fin="" type="definitive"/>
  </pdv>
</pdv_liste>""".encode("iso-8859-1")

STATION_U = {"type": "node", "id": 42960018, "lat": 48.433395, "lon": -4.716160,
             "tags": {"amenity": "fuel", "ref:FR:prix-carburants": "29810002", "name": "Station U",
                      "brand": "Système U"}}
# Le Total de Portsall : connu d'OSM, absent du fichier de l'État.
TOTAL_PORTSALL = {"type": "way", "id": 7, "center": {"lat": 48.4300, "lon": -4.7050},
                  "tags": {"amenity": "fuel", "name": "Total", "brand": "TotalEnergies"}}


# Les villes telles que la chaîne des carburants les reçoit : leurs lignes de cities, avec numéro et position (#443).
PLOUARZEL = {"id": 7, "name": "Plouarzel", "latitude": 48.4300, "longitude": -4.7200}
LOCMARIA = {"id": 8, "name": "Locmaria-Plouzané", "latitude": 48.4300, "longitude": -4.7200}
BARCELONNETTE = {"id": 50, "name": "Barcelonnette", "latitude": 44.39, "longitude": 6.65}


def _store_osm_stations(monkeypatch, elements):
    """Ces stations OSM sont rangées en base par l'étape OSM (None : elle n'est pas encore passée sur la ville)."""
    stations = [osm_station(element) for element in elements or []]
    monkeypatch.setattr(etl_carburants, "osm_step_done", lambda city_id: elements is not None)
    monkeypatch.setattr(etl_carburants, "osm_fuel_stations_near", lambda latitude, longitude, distance_km: stations)


def _city_rows(monkeypatch, elements):
    """Les lignes à charger pour Plouarzel, avec ces stations OSM rangées par l'étape OSM (None : pas encore passée)."""
    _store_osm_stations(monkeypatch, elements)
    return etl_carburants.city_rows(PLOUARZEL, parse_state_file(XML))


def test_a_state_station_is_loaded_with_its_osm_name(monkeypatch):
    """La Station U de Plouarzel prend son nom dans les stations OSM rangées par l'étape OSM, reliée par l'identifiant."""
    rows, osm_only = _city_rows(monkeypatch, [STATION_U])
    assert len(rows) == 1
    assert rows[0]["poi"]["name"] == "Station U"
    assert rows[0]["station"]["lien_osm"] == "ref_osm"
    assert osm_only == []


def test_a_station_only_in_osm_is_never_loaded(monkeypatch):
    """Cas de Portsall : la station OSM seule est comptée à part, aucune ligne n'est faite pour elle."""
    rows, osm_only = _city_rows(monkeypatch, [STATION_U, TOTAL_PORTSALL])
    assert [row["station"]["pdv_id"] for row in rows] == ["29810002"]
    assert [osm["osm_element"] for osm in osm_only] == ["way/7"]


def test_a_state_station_without_osm_is_still_loaded(monkeypatch):
    """Le fichier de l'État suffit à prouver la station : sans OSM, elle est gardée sous le nom générique."""
    rows, osm_only = _city_rows(monkeypatch, [])
    assert len(rows) == 1
    assert (rows[0]["station"]["lien_osm"], rows[0]["station"]["marque"]) == ("aucun", None)


def test_nothing_is_loaded_before_the_osm_step(monkeypatch):
    """L'étape OSM pas encore passée sur la ville : rien n'est chargé, plutôt que des stations sans nom ni marque."""
    loads = []
    _store_osm_stations(monkeypatch, None)
    monkeypatch.setattr(etl_carburants, "load_stations", lambda rows, city: loads.append(city))
    with pytest.raises(etl_carburants.FuelStationsNotStored, match="Plouarzel"):
        etl_carburants.run_city_etl(PLOUARZEL, stations=parse_state_file(XML))
    assert loads == []


def test_an_unreadable_state_file_is_not_a_missing_osm_step(monkeypatch):
    """Le fichier de l'État illisible rend None, sans accuser OpenStreetMap, même si les stations ne sont pas rangées."""
    monkeypatch.setattr(etl_carburants, "download_state_file", lambda: None)
    _store_osm_stations(monkeypatch, None)
    assert etl_carburants.run_city_etl(PLOUARZEL) is None


def test_a_city_waiting_for_osm_does_not_stop_the_others(monkeypatch):
    """En ligne de commande (--toutes), une ville dont les stations ne sont pas rangées est sautée, la suivante passe."""
    loaded = []

    def load_city(city, dry_run, stations):
        """Plouarzel attend son OSM ; toute autre ville est chargée."""
        if city is PLOUARZEL:
            raise etl_carburants.FuelStationsNotStored("Plouarzel")
        loaded.append(city["name"])

    monkeypatch.setattr("sys.argv", ["etl_carburants", "--toutes"])
    monkeypatch.setattr(etl_carburants, "get_all_cities", lambda: [PLOUARZEL, BARCELONNETTE])
    monkeypatch.setattr(etl_carburants, "_read_state_file", lambda: [])
    monkeypatch.setattr(etl_carburants, "run_city_etl", load_city)
    etl_carburants.main()
    assert loaded == ["Barcelonnette"]


def test_each_fuel_has_its_line_and_a_missing_price_stays_empty(monkeypatch):
    """Chaque carburant de la station a sa ligne ; le GPLc en rupture définitive n'a pas de prix."""
    rows, _ = _city_rows(monkeypatch, [STATION_U])
    prices = {price["carburant"]: price for price in rows[0]["prix"]}
    assert sorted(prices) == ["E10", "GPLc", "Gazole"]
    assert (prices["Gazole"]["prix"], prices["E10"]["prix"]) == (1.689, 1.799)
    assert prices["GPLc"]["prix"] is None
    assert prices["GPLc"]["rupture_type"] == "definitive"


def test_prices_are_replaced_as_a_block_with_null_for_a_missing_price(monkeypatch):
    """Les prix d'une station sont effacés puis réécrits en bloc, un prix absent étant écrit vide."""
    rows, _ = _city_rows(monkeypatch, [STATION_U])
    cursor = MagicMock()
    load_carburants._replace_prices(cursor, 12, rows[0]["prix"])
    calls = cursor.execute.call_args_list
    assert calls[0].args == ("DELETE FROM prix_carburants WHERE poi_id = %s", (12,))
    inserted = {call.args[1][1]: call.args[1][2] for call in calls[1:]}
    assert inserted == {"E10": 1.799, "GPLc": None, "Gazole": 1.689}


# --- Le rafraîchissement national des prix (refresh_prices) et les corrections humaines ---

STORED = {"29810002": {"pdv_id": "29810002", "poi_id": 48534, "osm_element": "node/42960018", "lien_osm": "ref_osm",
                       "marque": "Système U", "name": "Station U", "latitude": 48.433395, "longitude": -4.716160}}


def _refresh(monkeypatch, state=True, dry_run=False):
    loads, marks = [], []
    monkeypatch.setattr(etl_carburants, "_read_state_file", lambda: parse_state_file(XML) if state else None)
    monkeypatch.setattr(etl_carburants, "known_stations", lambda: STORED)
    monkeypatch.setattr(etl_carburants, "get_all_cities", lambda: [PLOUARZEL])
    monkeypatch.setattr(etl_carburants, "load_stations", lambda rows, city: loads.append((rows, city)) or len(rows))
    monkeypatch.setattr(etl_carburants, "mark_prices_read", lambda read_at: marks.append(read_at))
    monkeypatch.setattr(etl_carburants, "load_missing_signals", lambda signals, known: None)
    monkeypatch.setattr(etl_carburants.poi_triage_service, "hide_doubtful_stations", lambda: None)
    return etl_carburants.refresh_prices(dry_run=dry_run), loads, marks


def test_refresh_prices_loads_known_stations_without_a_city_and_notes_the_date(monkeypatch):
    """Le rafraîchissement relit les prix des stations déjà en base, sans commune, garde leur lien OSM et note sa date."""
    loaded, loads, marks = _refresh(monkeypatch)
    assert loaded == 1
    rows, city = loads[0]
    assert city is None
    assert (rows[0]["poi"]["name"], rows[0]["station"]["lien_osm"]) == ("Station U", "ref_osm")
    assert len(marks) == 1


def test_refresh_prices_notes_nothing_when_the_state_file_is_missing(monkeypatch):
    """Le site de l'État muet : rien n'est chargé et la date n'est pas notée, le rafraîchissement sera retenté."""
    loaded, loads, marks = _refresh(monkeypatch, state=False)
    assert (loaded, loads, marks) == (None, [], [])


def test_a_trial_refresh_notes_nothing(monkeypatch):
    """L'essai (--prix --essai) n'écrit rien : ni prix, ni date de rafraîchissement."""
    _, loads, marks = _refresh(monkeypatch, dry_run=True)
    assert (loads, marks) == ([], [])


def test_stations_cancelled_for_deadlock_are_loaded_on_the_next_attempt(monkeypatch):
    """Les carburants d'une ville annulés une fois pour interblocage, pendant l'écriture des services d'une autre, sont rechargés."""
    import mysql.connector
    from utils import db_utils
    rows, _ = _city_rows(monkeypatch, [STATION_U])
    cursor = MagicMock()
    cursor.fetchone.return_value = (12,)
    cursor.fetchall.return_value = []
    cnx = MagicMock()
    cnx.cursor.return_value = cursor
    # Le premier commit est annulé par MySQL pour interblocage, le second passe.
    cnx.commit.side_effect = [mysql.connector.errors.InternalError(msg="Deadlock found", errno=1213), None]
    monkeypatch.setattr(load_carburants.MySQLUtils, "connect", lambda: cnx)
    monkeypatch.setattr(load_carburants.MySQLUtils, "disconnect", lambda c: None)
    monkeypatch.setattr(load_carburants, "get_or_create_source", lambda cursor, name: 3)
    monkeypatch.setattr(load_carburants, "insert_service_and_link", lambda cursor, poi_id, service: None)
    histories = []
    monkeypatch.setattr(load_carburants, "insert_histo_poi", lambda cursor, poi_id, city_id: histories.append(city_id))
    monkeypatch.setattr(db_utils.time, "sleep", lambda seconds: None)

    assert load_carburants.load_stations(rows, BARCELONNETTE) == 1
    assert histories == [50, 50]      # la station est réécrite au second essai, rattachée au numéro de la ville
    assert cnx.commit.call_count == 2 and cnx.rollback.call_count == 1


def test_a_refresh_without_city_writes_no_city_history(monkeypatch):
    """Le rafraîchissement (ville vide) remplace les prix sans écrire d'historique de commune (histo_poi)."""
    rows, _ = _city_rows(monkeypatch, [STATION_U])
    cursor = MagicMock()
    cursor.fetchone.return_value = (12,)
    cursor.fetchall.return_value = []
    cnx = MagicMock()
    cnx.cursor.return_value = cursor
    monkeypatch.setattr(load_carburants.MySQLUtils, "connect", lambda: cnx)
    monkeypatch.setattr(load_carburants.MySQLUtils, "disconnect", lambda c: None)
    monkeypatch.setattr(load_carburants, "get_or_create_source", lambda cursor, name: 3)
    monkeypatch.setattr(load_carburants, "insert_service_and_link", lambda cursor, poi_id, service: None)
    histories = []
    monkeypatch.setattr(load_carburants, "insert_histo_poi", lambda cursor, poi_id, city_id: histories.append(city_id))
    assert load_carburants.load_stations(rows, None) == 1
    assert histories == []
    statements = [call.args[0] for call in cursor.execute.call_args_list]
    assert "DELETE FROM prix_carburants WHERE poi_id = %s" in statements
    cnx.commit.assert_called_once()


def test_a_name_corrected_by_a_human_is_never_rewritten():
    """Cas du Carrefour Contact de Plouguerneau (11 nov. 2026) : renommé à la main, il ne redevient pas « Station-service »."""
    cursor = MagicMock()
    cursor.fetchone.return_value = (48527,)
    poi = {"name": "Station-service", "latitude": 48.607, "longitude": -4.511, "address": "1 rue saint exupery"}
    assert load_carburants._upsert_poi(cursor, 3, "29880006", poi, {48527: {"name"}}) == 48527
    update = cursor.execute.call_args_list[-1].args
    assert update[0] == "UPDATE poi SET latitude = %s, longitude = %s, address = %s WHERE id = %s"
    assert update[1] == (48.607, -4.511, "1 rue saint exupery", 48527)


def test_a_new_station_is_created_with_all_its_fields():
    """Une station de l'État encore inconnue est créée, vérifiée, avec le nom et la position d'OSM."""
    cursor = MagicMock()
    cursor.fetchone.return_value = None
    cursor.lastrowid = 99
    poi = {"name": "Station U", "latitude": 48.43, "longitude": -4.71, "address": None}
    assert load_carburants._upsert_poi(cursor, 3, "29810002", poi, {}) == 99
    assert cursor.execute.call_args_list[-1].args[0].strip().startswith("INSERT INTO poi")


def test_human_fields_reads_the_columns_changed_by_live_decisions():
    """Les colonnes protégées sont celles que garde detail.avant ; masque n'en fait pas partie, load ne le touche jamais."""
    cursor = MagicMock()
    cursor.fetchall.return_value = [
        (48527, '{"file": "modifier", "avant": {"name": "Station-service"}, "champs": ["name"]}'),
        (48528, '{"file": "modifier", "avant": {"masque": 0}}'),
        (48600, '{"avant": {"latitude": 48.1, "longitude": -4.2}}'),
        (48601, "pas du json"),
    ]
    assert load_carburants.human_fields(cursor, 3) == {48527: {"name"}, 48528: set(),
                                                     48600: {"latitude", "longitude"}}
    assert "annulee_at IS NULL" in cursor.execute.call_args.args[0]


# --- Les communes des adresses, cherchées avant de prendre le verrou d'écriture ---

STATE_ADDRESS = "Rue du Port, 29760 Penmarc'H"     # l'adresse telle que le fichier de l'État la donne
RIGHT_ADDRESS = "Rue du Port, 29760 Penmarch"


def _penmarch_row(street="Rue du Port") -> dict:
    """Une station de Penmarch, prête à charger, avec l'adresse de l'État."""
    return {"station": {"pdv_id": "29760001", "adresse_etat": street, "code_postal": "29760", "ville_etat": "PENMARC'H"},
            "poi": {"name": "Station U", "latitude": 47.81, "longitude": -4.34, "address": f"{street}, 29760 Penmarc'H"},
            "prix": [{"carburant": "Gazole", "prix": 1.689}]}


def _stored_penmarch(address) -> dict:
    """La même station déjà en base, avec cette adresse affichée."""
    return {"29760001": {"adresse_etat": "Rue du Port", "code_postal": "29760", "ville_etat": "PENMARC'H",
                         "address": address}}


def _state_site(monkeypatch, answers: bool) -> list:
    """geo.api.gouv.fr remplacé : il répond « Penmarch », ou reste muet. Rend les adresses qu'on lui a demandées."""
    asked = []

    def corrected(address, latitude, longitude):
        """L'adresse corrigée par le site."""
        asked.append(address)
        return address.replace("Penmarc'H", "Penmarch")

    monkeypatch.setattr(load_carburants, "load_communes", lambda: answers)
    monkeypatch.setattr(load_carburants, "address_with_commune", corrected)
    return asked


def _ready_address(row, known) -> str:
    """L'adresse prête à écrire pour cette station."""
    return load_carburants.rows_with_commune([row], known)[0]["poi"]["address"]


def test_an_unchanged_right_address_is_kept_without_asking(monkeypatch):
    """Une adresse déjà juste, que l'État donne toujours pareil, est gardée sans rien demander."""
    asked = _state_site(monkeypatch, answers=True)
    assert _ready_address(_penmarch_row(), _stored_penmarch(RIGHT_ADDRESS)) == RIGHT_ADDRESS
    assert asked == []


def test_a_right_address_stays_when_the_state_site_is_silent(monkeypatch):
    """geo.api.gouv.fr muet : l'adresse juste reste, au lieu de reprendre l'écriture de l'État (488 cas à l'essai)."""
    _state_site(monkeypatch, answers=False)
    assert _ready_address(_penmarch_row(), _stored_penmarch(RIGHT_ADDRESS)) == RIGHT_ADDRESS


def test_a_changed_address_is_checked_again(monkeypatch):
    """L'État change la rue d'une station : la nouvelle adresse est écrite, avec sa commune."""
    _state_site(monkeypatch, answers=True)
    assert _ready_address(_penmarch_row("Rue Neuve"), _stored_penmarch(RIGHT_ADDRESS)) == "Rue Neuve, 29760 Penmarch"


def test_a_changed_address_is_written_as_the_state_gives_it_when_the_site_is_silent(monkeypatch):
    """Site muet et adresse modifiée : l'écriture de l'État est gardée, et rien d'autre n'est demandé au site."""
    asked = _state_site(monkeypatch, answers=False)
    assert _ready_address(_penmarch_row("Rue Neuve"), _stored_penmarch(RIGHT_ADDRESS)) == "Rue Neuve, 29760 Penmarc'H"
    assert asked == []


def test_an_address_left_uncorrected_is_corrected_later(monkeypatch):
    """Cas de « Digne-Les-Bains » : une adresse écrite un jour de panne du site est corrigée au passage suivant."""
    _state_site(monkeypatch, answers=True)
    assert _ready_address(_penmarch_row(), _stored_penmarch(STATE_ADDRESS)) == RIGHT_ADDRESS


def test_another_write_succeeds_while_the_state_site_is_slow(monkeypatch):
    """Pendant que geo.api.gouv.fr tarde, des pépites s'enregistrent : le verrou n'est pris qu'après (30 décembre 2026)."""
    lock, steps = threading.Lock(), []

    @contextmanager
    def one_writer_at_a_time(label):
        """Le verrou commun, en mémoire : refusé tout de suite s'il est déjà pris, au lieu d'attendre 10 minutes."""
        assert lock.acquire(blocking=False), f"{label} : verrou déjà pris"
        try:
            yield
        finally:
            lock.release()

    def slow_site():
        """Le site tarde : une autre écriture passe avant sa réponse."""
        MySQLUtils.exclusive_write(lambda: steps.append("pépites"), "les pépites du Conquet")
        return True

    monkeypatch.setattr(MySQLUtils, "write_lock", staticmethod(one_writer_at_a_time))
    _state_site(monkeypatch, answers=True)
    monkeypatch.setattr(load_carburants, "load_communes", slow_site)
    monkeypatch.setattr(load_carburants, "known_stations", dict)
    monkeypatch.setattr(load_carburants, "_load_stations_once", lambda rows, city: steps.append(rows[0]["poi"]["address"]))
    load_carburants.load_stations([_penmarch_row()], None)
    assert steps == ["pépites", RIGHT_ADDRESS]


# --- Les signaux des stations douteuses ---

def test_signals_of_a_pass_replace_the_ones_still_to_review(monkeypatch):
    """Une station muette devenue doublon : le nouveau signal est écrit, l'ancien encore à relire est effacé."""
    saved = []
    monkeypatch.setattr(load_carburants, "save_signal", lambda cursor, *args: saved.append(args))
    cursor = MagicMock()
    load_carburants._replace_signals(cursor, 48528, "carburants_etat", [("doublon_station", {"autre_id": 48527})], set())
    assert saved == [(48528, "carburants_etat", "doublon_station", {"autre_id": 48527})]
    query, params = cursor.execute.call_args.args
    assert "statut = 'a_relire'" in query and "signal_type NOT IN (%s)" in query
    assert params == (48528, "carburants_etat", "doublon_station")


def test_a_station_that_speaks_again_loses_its_signals_to_review(monkeypatch):
    """La station déclare de nouveau : ses signaux encore à relire sont effacés ; ceux qu'un humain a relus restent."""
    monkeypatch.setattr(load_carburants, "save_signal", lambda *args: None)
    cursor = MagicMock()
    load_carburants._replace_signals(cursor, 48710, "carburants_etat", [], set())
    query, params = cursor.execute.call_args.args
    assert query == "DELETE FROM poi_signals WHERE poi_id = %s AND source = %s AND statut = 'a_relire'"
    assert params == (48710, "carburants_etat")


def test_a_station_removed_by_hand_is_not_sent_back_to_review(monkeypatch):
    """L'ancienne fiche de Plouguerneau, retirée à la main le 11 nov. : aucun signal ne la renvoie en supervision."""
    saved = []
    monkeypatch.setattr(load_carburants, "save_signal", lambda cursor, *args: saved.append(args))
    load_carburants._replace_signals(MagicMock(), 48528, "carburants_etat", [("doublon_station", {})], {48528})
    assert saved == []


def test_a_city_pass_signals_a_doubtful_link_and_hides_it(monkeypatch):
    """Au passage par ville, le Carrefour de Locmaria (même identifiant à 1 096 m) reçoit son signal, puis le tri masque."""
    xml = XML.replace(b'id="29810002"', b'id="29290003"')
    far = {**STATION_U, "lat": 48.4420, "tags": {**STATION_U["tags"], "ref:FR:prix-carburants": "29290003"}}
    _store_osm_stations(monkeypatch, [far])
    loads, sorted_out = [], []
    monkeypatch.setattr(etl_carburants, "load_stations", lambda rows, city: loads.append(rows) or len(rows))
    monkeypatch.setattr(etl_carburants.poi_triage_service, "hide_doubtful_stations", lambda: sorted_out.append(1))
    assert etl_carburants.run_city_etl(LOCMARIA, stations=parse_state_file(xml)) == 1
    [(signal, detail)] = loads[0][0]["signaux"]
    assert signal == "station_douteuse" and detail["distance_m"] > 1000
    assert sorted_out == [1]


def test_a_doubtful_link_outside_the_city_square_is_not_signaled(monkeypatch):
    """Le même identifiant à plus de 1 km, mais hors du carré de la ville : la station n'est ni signalée ni masquée."""
    # Le carré de Plouarzel (5 km) s'arrête à 48,4749 : l'État place la station dedans, OpenStreetMap 1,3 km plus au nord.
    xml = XML.replace(b'latitude="4843200"', b'latitude="4847000"')
    _store_osm_stations(monkeypatch, [{**STATION_U, "lat": 48.4820}])
    [row], osm_only = etl_carburants.city_rows(PLOUARZEL, parse_state_file(xml))
    assert (row["signaux"], osm_only) == ([], [])


def test_a_refresh_signals_missing_stations_then_sorts_them(monkeypatch):
    """Le rafraîchissement signale une station de la base absente du fichier, puis le tri des stations passe."""
    calls = []
    stored = {**STORED, "29000099": {**STORED["29810002"], "pdv_id": "29000099", "poi_id": 48999}}
    monkeypatch.setattr(etl_carburants, "_read_state_file", lambda: parse_state_file(XML))
    monkeypatch.setattr(etl_carburants, "get_all_cities", lambda: [PLOUARZEL])
    monkeypatch.setattr(etl_carburants, "known_stations", lambda: stored)
    monkeypatch.setattr(etl_carburants, "load_stations", lambda rows, city: len(rows))
    monkeypatch.setattr(etl_carburants, "load_missing_signals", lambda signals, known: calls.append(signals))
    monkeypatch.setattr(etl_carburants, "mark_prices_read", lambda read_at: None)
    monkeypatch.setattr(etl_carburants.poi_triage_service, "hide_doubtful_stations", lambda: calls.append("tri"))
    etl_carburants.refresh_prices()
    assert calls[0]["29000099"][0][0] == "station_absente" and calls[1] == "tri"


# --- Les stations OSM rangées par l'étape OSM (osm_fuel_stations), relues par l'étape des carburants ---

def _fake_database(monkeypatch, city, stations=()):
    """Une base où cities répond `city` (ou rien) et osm_fuel_stations répond `stations` ; rend le faux curseur."""
    cursor = MagicMock()
    cursor.fetchone.return_value = city
    cursor.fetchall.return_value = list(stations)
    cnx = MagicMock()
    cnx.cursor.return_value = cursor
    monkeypatch.setattr(load_carburants.MySQLUtils, "connect", lambda: cnx)
    monkeypatch.setattr(load_carburants.MySQLUtils, "disconnect", lambda c: None)
    return cursor


def test_the_osm_step_replaces_the_city_stations_and_notes_its_date(monkeypatch):
    """L'étape OSM remplace les stations OSM de Plouarzel, identifiant de l'État compris, et note la date du passage."""
    cursor = _fake_database(monkeypatch, None)
    read_at = datetime(2026, 11, 27, 10, 0)
    load_carburants.save_osm_fuel_stations(PLOUARZEL, [osm_station(STATION_U)], read_at)
    queries = [call.args for call in cursor.execute.call_args_list]
    assert queries[0] == ("DELETE FROM osm_fuel_stations WHERE city_id = %s", (7,))
    assert queries[1][1] == (7, "node/42960018", "Station U", "Système U", "29810002", None, 48.433395, -4.716160,
                             read_at)
    assert queries[2] == ("UPDATE cities SET osm_stations_read_at = %s WHERE id = %s", (read_at, 7))


@pytest.mark.parametrize(("city", "done"), [
    ((datetime(2026, 11, 27),), True),
    ((None,), False),
    (None, False),
], ids=["passée", "jamais passée", "ville inconnue"])
def test_a_city_knows_if_the_osm_step_ran(monkeypatch, city, done):
    """Une ville que l'étape OSM n'a pas encore passée se distingue d'une ville sans aucune station OSM."""
    _fake_database(monkeypatch, city)
    assert load_carburants.osm_step_done(PLOUARZEL["id"]) is done


def test_the_stored_osm_stations_are_read_back_like_overpass_gave_them(monkeypatch):
    """Les stations OSM rangées près de Plouarzel reviennent au format d'Overpass : la Station U garde son identifiant."""
    stored = {"osm_element": "node/42960018", "name": "Station U", "brand": "Système U", "state_ref": "29810002",
              "postcode": None, "latitude": 48.433395, "longitude": -4.716160}
    _fake_database(monkeypatch, None, [stored])
    assert load_carburants.osm_fuel_stations_near(48.43, -4.72, 6) == [osm_station(STATION_U)]


def test_osm_fuel_stations_cancelled_for_deadlock_are_saved_again(deadlocked_base, monkeypatch):
    """Les stations-service OSM d'une ville, annulées pour interblocage, sont rangées au second essai."""
    load_carburants.save_osm_fuel_stations({"id": 12, "name": "Le Conquet"}, [], datetime(2026, 11, 28))

    assert deadlocked_base.commit.call_count == 2
