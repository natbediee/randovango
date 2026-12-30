"""
Les pharmacies de FINESS sur une ville entière (etl_pharmacies.city_rows) et au chargement : seules les pharmacies
ouvertes et proches sont chargées, une pharmacie fermée est masquée, une correction humaine n'est jamais réécrite.
"""
from datetime import date
from unittest.mock import MagicMock

import pytest

from etl import etl_pharmacies
from etl.load import load_pharmacies
from services import poi_duplicates_service


@pytest.fixture(autouse=True)
def duplicates(monkeypatch):
    """La règle des doublons remplacée par un faux qui note ses appels : aucun test ne touche MySQL par elle."""
    calls = []
    monkeypatch.setattr(poi_duplicates_service, "after_load", calls.append)
    return calls


def _pharmacy(finess, name, latitude, longitude, etat="A", fermeture=None, postcode="29217"):
    return {"finess": finess, "nom_finess": name, "address": "Rue, 29217 Plougonvelin", "code_postal": postcode,
            "latitude": latitude, "longitude": longitude, "etat": etat, "fermeture": fermeture}


RIVOALEN = _pharmacy("290011048", "PHARMACIE RIVOALEN-COUSIN", 48.341576, -4.719367)
# Fermée le 31 octobre 2026, comme la Pharmacie Fresneau de Kérinou à Brest.
CLOSED = _pharmacy("290013226", "PHARMACIE FRESNEAU", 48.3420, -4.7190, etat="I", fermeture=date(2026, 10, 31))
# Une pharmacie de Quimper, bien au-delà des 5 km de Plougonvelin.
FAR = _pharmacy("290000001", "PHARMACIE DE LA GARE", 47.9950, -4.1020, postcode="29000")
# Une pharmacie de Plougonvelin hors de la zone de 5 km : son code postal est touché, elle est chargée aussi.
SAME_POSTCODE = _pharmacy("290000002", "PHARMACIE DU TREZ HIR", 48.4200, -4.7200)
# Une pharmacie d'outre-mer sans position.
NO_POSITION = _pharmacy("970000001", "PHARMACIE DU PORT", None, None)


# Plougonvelin telle que la chaîne FINESS la reçoit : sa ligne de cities, avec son numéro et sa position (issue #443).
PLOUGONVELIN = {"id": 2, "name": "Plougonvelin", "latitude": 48.3400, "longitude": -4.7200}


def _city_rows(monkeypatch, pharmacies):
    """Les lignes à charger pour Plougonvelin, sans pharmacie OSM autour."""
    monkeypatch.setattr(etl_pharmacies, "osm_pharmacies_near", lambda *args: [])
    return etl_pharmacies.city_rows(PLOUGONVELIN, pharmacies, date(2026, 11, 14))


def test_only_open_and_nearby_pharmacies_are_loaded(monkeypatch):
    """Plougonvelin : la Rivoalen-Cousin est chargée ; ni la fermée, ni celle de Quimper, ni celle sans position."""
    rows = _city_rows(monkeypatch, [RIVOALEN, CLOSED, FAR, NO_POSITION])
    assert [row["finess"] for row in rows] == ["290011048"]
    assert rows[0]["poi"]["name"] == "Pharmacie Rivoalen-Cousin"


def test_every_pharmacy_of_a_postcode_in_the_zone_is_loaded(monkeypatch):
    """Brest : 20 des 33 pharmacies dans la zone. Un code postal touché est chargé en entier, sinon l'étape 4 cacherait
    des pharmacies d'OSM dont la pharmacie FINESS manque."""
    rows = _city_rows(monkeypatch, [RIVOALEN, SAME_POSTCODE, FAR])
    assert sorted(row["finess"] for row in rows) == ["290000002", "290011048"]


def test_two_cities_of_the_same_name_each_get_their_own_pass(monkeypatch):
    """La relecture du jour passe Beaumont (Haute-Savoie) et Beaumont (Puy-de-Dôme) chacune à sa position, sans confondre les deux (#443)."""
    haute_savoie = {"id": 512, "name": "Beaumont", "latitude": 46.10, "longitude": 6.13}
    puy_de_dome = {"id": 574, "name": "Beaumont", "latitude": 45.75, "longitude": 3.08}
    passed = []
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: [RIVOALEN])
    monkeypatch.setattr(etl_pharmacies, "get_all_cities", lambda: [haute_savoie, puy_de_dome])
    monkeypatch.setattr(etl_pharmacies, "run_city_etl", lambda city, pharmacies, communes_known, dry_run=False: passed.append(city) or 0)
    monkeypatch.setattr(etl_pharmacies, "hide_closed_pharmacies", lambda pharmacies, dry_run=False: 0)
    monkeypatch.setattr(etl_pharmacies, "mark_pharmacies_read", lambda read_at: None)
    etl_pharmacies.refresh_pharmacies()
    assert passed == [haute_savoie, puy_de_dome]


def _connection(monkeypatch, cursor):
    cnx = MagicMock()
    cnx.cursor.return_value = cursor
    monkeypatch.setattr(load_pharmacies.MySQLUtils, "connect", lambda: cnx)
    monkeypatch.setattr(load_pharmacies.MySQLUtils, "disconnect", lambda c: None)
    return cnx


def test_a_pharmacy_is_loaded_as_a_pharmacy_of_the_finess_source(monkeypatch):
    """Une pharmacie devient un service « pharmacy » de la source finess, rattaché à sa ville, son numéro FINESS gardé."""
    rows = _city_rows(monkeypatch, [RIVOALEN])
    cursor = MagicMock()
    cursor.fetchone.return_value = None
    cursor.fetchall.return_value = []
    cursor.lastrowid = 90
    cnx = _connection(monkeypatch, cursor)
    sources, services, histories = [], [], []
    monkeypatch.setattr(load_pharmacies, "get_or_create_source", lambda cur, name: sources.append(name) or 7)
    monkeypatch.setattr(load_pharmacies, "insert_service_and_link", lambda cur, poi_id, s: services.append((poi_id, s)))
    monkeypatch.setattr(load_pharmacies, "insert_histo_poi", lambda cur, poi_id, city_id: histories.append((poi_id, city_id)))
    assert load_pharmacies.load_pharmacy_rows(rows, PLOUGONVELIN, True) == 1
    assert sources == ["finess"]
    assert services == [(90, "pharmacy")]
    assert histories == [(90, PLOUGONVELIN["id"])]
    insert = cursor.execute.call_args_list[-1].args
    assert insert[0].strip().startswith("INSERT INTO poi") and insert[1][0] == "290011048"
    cnx.commit.assert_called_once()


def test_a_name_corrected_by_a_human_is_never_rewritten():
    """Un nom corrigé dans /supervision reste : le passage suivant ne remet que l'adresse et la position."""
    cursor = MagicMock()
    cursor.fetchone.return_value = (90,)
    poi = {"name": "Pharmacie Rivoalen-Cousin", "latitude": 48.34, "longitude": -4.72, "address": "Place, 29217 Plougonvelin"}
    assert load_pharmacies._upsert_poi(cursor, 7, "290011048", poi, {90: {"name"}}) == 90
    update = cursor.execute.call_args_list[-1].args
    assert update[0] == "UPDATE poi SET latitude = %s, longitude = %s, address = %s WHERE id = %s"


def test_a_closed_pharmacy_is_hidden(monkeypatch):
    """La Pharmacie Fresneau de Kérinou, fermée le 31 octobre 2026 : son service est masqué."""
    cursor = MagicMock()
    cursor.rowcount = 1
    cnx = _connection(monkeypatch, cursor)
    assert load_pharmacies.hide_closed({"290013226": date(2026, 10, 31)}, {"290013226": 55}) == 1
    calls = [call.args for call in cursor.execute.call_args_list]
    assert calls == [("UPDATE poi SET masque = 1 WHERE id = %s AND masque = 0", (55,))]
    cnx.commit.assert_called_once()


def test_a_trial_run_writes_nothing(monkeypatch):
    """L'essai (--essai) affiche ce qui serait chargé et masqué, sans rien écrire."""
    writes = []
    monkeypatch.setattr(etl_pharmacies, "osm_pharmacies_near", lambda *args: [])
    monkeypatch.setattr(etl_pharmacies, "load_pharmacy_rows", lambda rows, city, communes_known: writes.append(rows))
    monkeypatch.setattr(etl_pharmacies, "hide_closed", lambda closed, known: writes.append(closed))
    monkeypatch.setattr(etl_pharmacies, "known_pharmacies", lambda: {"290013226": 55})
    assert etl_pharmacies.run_city_etl(PLOUGONVELIN, [RIVOALEN, CLOSED], True, dry_run=True) == 1
    assert etl_pharmacies.hide_closed_pharmacies([RIVOALEN, CLOSED], dry_run=True) == 1
    assert writes == []


def test_a_new_city_reads_finess_then_loads_its_pharmacies(monkeypatch):
    """Une ville ajoutée : FINESS est lu, puis ses pharmacies sont chargées ; sans fichier, rien n'est écrit."""
    loaded = []
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: [RIVOALEN])
    monkeypatch.setattr(etl_pharmacies, "run_city_etl", lambda city, pharmacies, communes_known: loaded.append((city, pharmacies)) or 1)
    assert etl_pharmacies.run_new_city_etl(PLOUGONVELIN) == 1
    assert loaded == [(PLOUGONVELIN, [RIVOALEN])]
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: None)
    assert etl_pharmacies.run_new_city_etl(PLOUGONVELIN) is None
    assert len(loaded) == 1


def test_the_daily_reading_repasses_every_city_hides_closures_and_notes_the_date(monkeypatch):
    """La relecture du jour : toutes les villes repassées, la Fresneau fermée masquée, la date de lecture notée."""
    cities, hidden, marks = [], [], []
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: [RIVOALEN, CLOSED])
    brest = {"id": 1, "name": "Brest", "latitude": 48.39, "longitude": -4.49}
    monkeypatch.setattr(etl_pharmacies, "get_all_cities", lambda: [PLOUGONVELIN, brest])
    monkeypatch.setattr(etl_pharmacies, "run_city_etl", lambda city, pharmacies, communes_known, dry_run=False: cities.append(city) or 1)
    monkeypatch.setattr(etl_pharmacies, "known_pharmacies", lambda: {"290011048": 54, "290013226": 55})
    monkeypatch.setattr(etl_pharmacies, "hide_closed", lambda closed, known: hidden.append(closed) or len(closed))
    monkeypatch.setattr(etl_pharmacies, "mark_pharmacies_read", lambda read_at: marks.append(read_at))
    assert etl_pharmacies.refresh_pharmacies() == 2
    assert cities == [PLOUGONVELIN, brest]
    assert list(hidden[0]) == ["290013226"]
    assert len(marks) == 1


def test_a_new_city_gets_the_duplicates_rule_after_its_pharmacies(monkeypatch, duplicates):
    """Une ville ajoutée : après ses pharmacies, la règle des doublons passe sur elle, comme après OSM (353 paires
    pharmacie du registre / pharmacie d'OSM jamais vues le 6 décembre 2026)."""
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: [RIVOALEN])
    monkeypatch.setattr(etl_pharmacies, "run_city_etl", lambda city, pharmacies, communes_known: 1)
    etl_pharmacies.run_new_city_etl(PLOUGONVELIN)
    assert duplicates == [PLOUGONVELIN["id"]]


def test_the_daily_reading_runs_the_duplicates_rule_once_for_every_city(monkeypatch, duplicates):
    """La relecture du jour : un seul passage de la règle des doublons sur toute la base, pas un par ville."""
    brest = {"id": 1, "name": "Brest", "latitude": 48.39, "longitude": -4.49}
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: [RIVOALEN])
    monkeypatch.setattr(etl_pharmacies, "get_all_cities", lambda: [PLOUGONVELIN, brest])
    monkeypatch.setattr(etl_pharmacies, "run_city_etl", lambda city, pharmacies, communes_known, dry_run=False: 1)
    monkeypatch.setattr(etl_pharmacies, "hide_closed_pharmacies", lambda pharmacies, dry_run=False: 0)
    monkeypatch.setattr(etl_pharmacies, "mark_pharmacies_read", lambda read_at: None)
    etl_pharmacies.refresh_pharmacies()
    assert duplicates == [None]


def test_a_trial_run_does_not_run_the_duplicates_rule(monkeypatch, duplicates):
    """L'essai (--essai) sur Plougonvelin ne lance pas la règle des doublons : il n'écrit rien."""
    monkeypatch.setattr(etl_pharmacies, "run_city_etl", lambda city, pharmacies, communes_known, dry_run=False: 1)
    monkeypatch.setattr(etl_pharmacies, "hide_closed_pharmacies", lambda pharmacies, dry_run=False: 0)
    etl_pharmacies.run_cities([PLOUGONVELIN], [RIVOALEN], dry_run=True)
    assert duplicates == []


def test_a_missing_finess_file_writes_nothing_and_notes_no_date(monkeypatch):
    """Le fichier FINESS manque : aucune ville n'est repassée, et la date n'est pas notée, pour réessayer plus tard."""
    writes = []
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: None)
    monkeypatch.setattr(etl_pharmacies, "run_city_etl", lambda *args, **kwargs: writes.append(args))
    monkeypatch.setattr(etl_pharmacies, "mark_pharmacies_read", lambda read_at: writes.append(read_at))
    assert etl_pharmacies.refresh_pharmacies() is None
    assert writes == []


def test_the_last_reading_date_is_kept_on_the_finess_source(monkeypatch):
    """La date de relecture est écrite dans sources.lu_le de la source finess, et relue de la même ligne."""
    cursor = MagicMock()
    cursor.fetchone.return_value = (date(2026, 11, 15),)
    _connection(monkeypatch, cursor)
    monkeypatch.setattr(load_pharmacies, "get_or_create_source", lambda cur, name: 7 if name == "finess" else None)
    load_pharmacies.mark_pharmacies_read("2026-11-15 08:00:00")
    assert cursor.execute.call_args_list[0].args == ("UPDATE sources SET lu_le = %s WHERE id = %s",
                                                     ("2026-11-15 08:00:00", 7))
    assert load_pharmacies.pharmacies_read_at() == date(2026, 11, 15)
    assert cursor.execute.call_args_list[-1].args == ("SELECT lu_le FROM sources WHERE name = %s", ("finess",))


def test_a_pharmacy_opening_in_finess_is_added_by_the_daily_reading(monkeypatch):
    """Une pharmacie qui ouvre dans FINESS à Plougonvelin, ville déjà présente : la relecture du jour la charge."""
    opened = _pharmacy("290099998", "PHARMACIE DU BOURG", 48.3410, -4.7180)
    loaded = []
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: [RIVOALEN, opened])
    monkeypatch.setattr(etl_pharmacies, "get_all_cities", lambda: [PLOUGONVELIN])
    monkeypatch.setattr(etl_pharmacies, "osm_pharmacies_near", lambda *args: [])
    monkeypatch.setattr(etl_pharmacies, "load_pharmacy_rows", lambda rows, city, communes_known: loaded.extend(rows) or len(rows))
    # Avant cette relecture, seule la Rivoalen-Cousin était en base.
    monkeypatch.setattr(etl_pharmacies, "known_pharmacies", lambda: {"290011048": 54})
    monkeypatch.setattr(etl_pharmacies, "hide_closed", lambda closed, known: len(closed))
    monkeypatch.setattr(etl_pharmacies, "mark_pharmacies_read", lambda read_at: None)
    assert etl_pharmacies.refresh_pharmacies() == 2
    assert sorted(row["finess"] for row in loaded) == ["290011048", "290099998"]
    assert [row["poi"]["name"] for row in loaded if row["finess"] == "290099998"] == ["Pharmacie du Bourg"]


def _row_in(town):
    return {"poi": {"address": f"Rue, 29217 {town}"}}


def test_the_report_counts_the_pharmacies_of_the_commune_apart():
    """Plougonvelin n'a qu'une pharmacie : les 6 autres de la zone sont comptées « autour », commune par commune."""
    rows = [_row_in("Plougonvelin"), _row_in("Le Conquet"), _row_in("Plouzane"), _row_in("Plouzané")]
    assert etl_pharmacies.towns_summary("Plougonvelin", rows) == (
        "Plougonvelin : 1 pharmacie dans la commune, 3 autour (Le Conquet 1, Plouzane 2)")


def test_finess_penmarch_counts_in_the_commune_written_with_an_apostrophe():
    """Les pharmacies que FINESS range à « Penmarch » sont comptées dans la commune, même appelée « Penmarc'h » (#194)."""
    rows = [_row_in("PENMARCH"), _row_in("Penmarch"), _row_in("Plomeur")]
    assert etl_pharmacies.towns_summary("Penmarc'h", rows) == (
        "Penmarc'h : 2 pharmacies dans la commune, 1 autour (Plomeur 1)")


def test_pharmacies_cancelled_for_deadlock_are_loaded_again(deadlocked_base, monkeypatch):
    """Les pharmacies d'une ville, annulées par MySQL pendant qu'une autre étape écrit, sont rechargées au second essai."""
    rows = _city_rows(monkeypatch, [RIVOALEN])
    deadlocked_base.cursor.return_value.fetchone.return_value = None
    deadlocked_base.cursor.return_value.fetchall.return_value = []
    deadlocked_base.cursor.return_value.lastrowid = 90
    histories = []
    monkeypatch.setattr(load_pharmacies, "get_or_create_source", lambda cur, name: 7)
    monkeypatch.setattr(load_pharmacies, "insert_service_and_link", lambda cur, poi_id, s: None)
    monkeypatch.setattr(load_pharmacies, "insert_histo_poi", lambda cur, poi_id, city_id: histories.append(city_id))

    assert load_pharmacies.load_pharmacy_rows(rows, PLOUGONVELIN, True) == 1
    assert histories == [2, 2]       # la pharmacie est réécrite au second essai, rattachée au numéro de la ville
    assert deadlocked_base.commit.call_count == 2


def test_a_pharmacy_with_a_tag_in_its_name_is_not_written():
    """Une pharmacie dont le nom porte une balise n'est pas écrite en base : _upsert_poi rend None (issue #190)."""
    cursor = MagicMock()
    poi = {"name": "<script>x</script>", "latitude": 48.34, "longitude": -4.72, "address": "Place, 29217 Plougonvelin"}
    assert load_pharmacies._upsert_poi(cursor, 7, "290011048", poi, {}) is None
    cursor.execute.assert_not_called()


# --- Les adresses préparées avant de prendre le verrou d'écriture (rows_with_commune) ---

def _address_row(address):
    """Une ligne à charger : la pharmacie 290000009, à l'adresse que FINESS donne."""
    return {"finess": "290000009", "poi": {"name": "Pharmacie", "latitude": 48.42, "longitude": -4.73, "address": address}}


def _ready_address(address, stored, communes_known):
    """L'adresse prête à écrire, d'après celle de FINESS et celle déjà en base (None : pharmacie nouvelle)."""
    known = {"290000009": stored} if stored else {}
    [ready] = load_pharmacies.rows_with_commune([_address_row(address)], known, communes_known)
    return ready["poi"]["address"]


@pytest.fixture
def asked(monkeypatch):
    """La recherche de la commune remplacée par une fausse, qui note les adresses demandées et corrige Plouzané."""
    addresses = []

    def fake(address, latitude, longitude):
        """Note l'adresse, et rend son accent à Plouzané."""
        addresses.append(address)
        return address.replace("Plouzane", "Plouzané")

    monkeypatch.setattr(load_pharmacies, "address_with_commune", fake)
    return addresses


@pytest.mark.parametrize("finess_address, stored", [
    ("Rue du Bourg, 29280 Plouzane", "Rue du Bourg, 29280 Plouzané"),
    ("Bourg de Lampaul, 29242 Ile d Ouessant", "Bourg de Lampaul, Ile d Ouessant, 29242 Ouessant"),
    ("29280 Plouzane", "29280 Plouzané"),
])
@pytest.mark.parametrize("communes_known", [True, False])
def test_an_address_already_corrected_is_kept_without_asking(asked, finess_address, stored, communes_known):
    """FINESS donne toujours la même adresse, déjà corrigée en base : elle est gardée sans rien demander, site muet ou non."""
    assert _ready_address(finess_address, stored, communes_known) == stored
    assert asked == []


def test_a_pharmacy_that_moved_takes_its_new_address(asked):
    """FINESS donne une autre rue : la nouvelle adresse remplace celle de la base, sa commune corrigée."""
    assert _ready_address("Rue du Port, 29280 Plouzane", "Rue du Bourg, 29280 Plouzané", True) == "Rue du Port, 29280 Plouzané"


def test_a_new_address_is_written_as_finess_gives_it_when_the_state_site_is_silent(asked):
    """Site muet : l'adresse d'une pharmacie nouvelle ou déplacée garde l'écriture de FINESS, sans une demande de plus."""
    assert _ready_address("Rue du Port, 29280 Plouzane", None, False) == "Rue du Port, 29280 Plouzane"
    assert _ready_address("Rue du Port, 29280 Plouzane", "Rue du Bourg, 29280 Plouzané", False) == "Rue du Port, 29280 Plouzane"
    assert asked == []


def test_an_address_left_as_finess_writes_it_is_checked_again(asked):
    """« Plouzane », écrit un jour où le site était muet, devient « Plouzané » au passage suivant."""
    assert _ready_address("29280 Plouzane", "29280 Plouzane", True) == "29280 Plouzané"


def test_the_list_of_communes_is_asked_once_for_every_city(monkeypatch):
    """Site muet : une seule demande pour toutes les villes, pas dix secondes d'attente pour chacune."""
    demands, passed = [], []
    monkeypatch.setattr(etl_pharmacies, "load_communes", lambda: demands.append("communes") or False)
    monkeypatch.setattr(etl_pharmacies, "run_city_etl",
                        lambda city, pharmacies, communes_known, dry_run=False: passed.append(communes_known) or 1)
    monkeypatch.setattr(etl_pharmacies, "hide_closed_pharmacies", lambda pharmacies, dry_run=False: 0)
    etl_pharmacies.run_cities([PLOUGONVELIN, {**PLOUGONVELIN, "id": 3}], [RIVOALEN])
    assert demands == ["communes"] and passed == [False, False]
