"""Tests du chargement des services d'OSM dans la table poi (etl/load/load_poi.py)."""
from collections import Counter
from contextlib import contextmanager
from unittest.mock import MagicMock

import pandas as pd

from etl.load import load_poi
from etl.load.load_poi import insert_service_and_link, save_public_access, unknown_types_label


def test_toilet_access_is_written_even_when_already_in_base() -> None:
    """Une toilette déjà en base reçoit son étiquette access par un UPDATE, que l'INSERT IGNORE ne ferait pas."""
    cursor = MagicMock()
    save_public_access(cursor, 42, {"type": "toilets", "access": "customers", "payant": 1.0})
    cursor.execute.assert_called_once_with("UPDATE poi SET acces_osm = %s, payant = %s WHERE id = %s",
                                           ("customers", 1, 42))


def test_removed_tags_go_back_to_null() -> None:
    """Une douche sans étiquette (case vide NaN du tableau pandas) revient à NULL, pas à NaN."""
    cursor = MagicMock()
    save_public_access(cursor, 7, {"type": "shower", "access": None, "payant": float("nan")})
    assert cursor.execute.call_args.args[1] == (None, None, 7)


def test_other_services_are_not_touched() -> None:
    """Un restaurant d'OSM ne reçoit pas d'étiquette access : rien n'est écrit."""
    cursor = MagicMock()
    save_public_access(cursor, 3, {"type": "restaurant"})
    cursor.execute.assert_not_called()


def test_known_type_is_linked_with_its_french_name() -> None:
    """Un lavoir d'OSM est lié au type « Lavoir », créé en français s'il n'existe pas encore."""
    cursor = MagicMock()
    cursor.fetchone.return_value = None
    cursor.lastrowid = 12

    assert insert_service_and_link(cursor, 5, "lavoir")

    insert = cursor.execute.call_args_list[1].args
    assert insert == ("INSERT INTO services (category, name) VALUES (%s, %s)", ("washing_place", "Lavoir"))
    assert cursor.execute.call_args_list[2].args[1] == (5, 12)


def test_unknown_type_writes_nothing() -> None:
    """Un lieu de type « yes » ne crée aucun type de service et n'est lié à rien (issue #288)."""
    cursor = MagicMock()

    assert not insert_service_and_link(cursor, 5, "yes")

    cursor.execute.assert_not_called()


def test_unknown_types_are_listed_in_the_report() -> None:
    """Le bilan de l'ETL cite les valeurs sans nom, la plus fréquente d'abord ; rien quand il n'y en a pas."""
    assert unknown_types_label(Counter({"hotel": 1, "yes": 3})) == \
        " Valeurs sans type de service (lieux chargés sans type) : yes ×3, hotel ×1."
    assert unknown_types_label(Counter()) == ""


def _osm_inserts(monkeypatch, rows: list) -> list:
    """Charge des lieux d'OSM sur un faux curseur et rend les paramètres de chaque INSERT dans poi."""
    cursor = MagicMock()
    cursor.fetchone.return_value = (1,)   # la source osm existe déjà
    cursor.lastrowid = 0                  # aucun lieu n'est vraiment créé : la suite du chargement est sautée

    @contextmanager
    def open_cursor(**options):
        yield MagicMock(), cursor

    monkeypatch.setattr(load_poi.MySQLUtils, "open_cursor", open_cursor)
    monkeypatch.setattr(load_poi, "address_with_commune", lambda address, lat, lon: address)
    load_poi._load_osm_poi_once(pd.DataFrame(rows), {"id": 3, "name": "Le Conquet"})
    return [call.args[1] for call in cursor.execute.call_args_list if "INSERT IGNORE INTO poi" in call.args[0]]


def test_an_osm_place_with_a_tag_in_its_name_is_left_out(monkeypatch) -> None:
    """Un lieu d'OSM dont le nom porte une balise n'entre pas en base ; le lieu suivant, « L'Escale », est chargé (issue #190)."""
    inserts = _osm_inserts(monkeypatch, [
        {"osm_id": "node/1", "name": "<img src=x onerror=alert(1)>", "lat": 48.36, "lon": -4.77},
        {"osm_id": "node/2", "name": "L'Escale", "lat": 48.36, "lon": -4.77}])
    assert [insert[1] for insert in inserts] == ["L'Escale"]


def test_an_osm_javascript_website_is_emptied_and_the_place_kept(monkeypatch) -> None:
    """Un site javascript: d'OSM est vidé, le lieu reste ; un site écrit sans http (« www.kermoor.com ») reçoit https://."""
    inserts = _osm_inserts(monkeypatch, [
        {"osm_id": "node/1", "name": "Bar & Grill", "website": "javascript:alert(1)", "lat": 48.36, "lon": -4.77},
        {"osm_id": "node/2", "name": "Kermoor", "website": "www.kermoor.com", "lat": 48.36, "lon": -4.77}])
    assert [(insert[1], insert[5]) for insert in inserts] == [("Bar & Grill", None), ("Kermoor", "https://www.kermoor.com")]
