"""
L'étape Wikidata d'une ville (etl/etl_wikidata.py, issue #316) : elle charge les lieux et repasse la règle des doublons,
et un refus de Wikidata remonte jusqu'à la chaîne OSM, qui le montre. Ni réseau ni base : l'extraction, la transformation et le chargement sont remplacés.
"""
from unittest.mock import MagicMock

import pandas as pd
import pytest

from etl import etl_wikidata
from etl.extract.api_wikidata import WikidataFailed
from services import poi_duplicates_service

# La ville telle que la chaîne OSM la reçoit : sa ligne de cities, avec son numéro et sa position (issue #443).
PLOUGONVELIN = {"id": 2, "name": "Plougonvelin", "latitude": 48.34, "longitude": -4.72}


def test_wikidata_loads_the_places_then_runs_the_duplicates_rule(monkeypatch):
    """Wikidata charge les lieux de la ville, puis repasse la règle des doublons (Fort Montbarey déjà venu d'OSM), et rend leur nombre."""
    loaded, rule = [], []
    monkeypatch.setattr(etl_wikidata, "extract_wikidata", lambda city: {"results": []})
    monkeypatch.setattr(etl_wikidata, "transform_wikidata", lambda wikidata_json, city_name: pd.DataFrame([{}, {}]))
    monkeypatch.setattr(etl_wikidata, "load_wikidata_poi", lambda df_wiki, city: loaded.append(city))
    monkeypatch.setattr(poi_duplicates_service, "after_load", lambda city_id: rule.append(city_id))
    assert etl_wikidata.run_wikidata_etl(PLOUGONVELIN) == 2
    assert loaded == [PLOUGONVELIN] and rule == [PLOUGONVELIN["id"]]


def test_a_refusal_of_wikidata_goes_up_to_the_osm_chain(monkeypatch):
    """Wikidata refuse la demande : rien n'est chargé, et l'échec remonte avec son code au lieu de passer pour 0 lieu."""
    loaded = MagicMock()
    monkeypatch.setattr(etl_wikidata, "extract_wikidata", MagicMock(side_effect=WikidataFailed("refus", 403)))
    monkeypatch.setattr(etl_wikidata, "load_wikidata_poi", loaded)
    with pytest.raises(WikidataFailed) as failure:
        etl_wikidata.run_wikidata_etl(PLOUGONVELIN)
    assert failure.value.http_code == 403
    loaded.assert_not_called()


def test_a_loading_failure_is_written_in_the_log_without_raising(monkeypatch):
    """Base injoignable au chargement : l'échec est écrit dans le journal et rend None, sans lever, pour ne pas faire échouer OSM."""
    monkeypatch.setattr(etl_wikidata, "extract_wikidata", lambda city: {"results": {"bindings": []}})
    monkeypatch.setattr(etl_wikidata, "load_wikidata_poi", MagicMock(side_effect=ConnectionError("MySQL injoignable")))
    monkeypatch.setattr(etl_wikidata, "logger", MagicMock())
    assert etl_wikidata.run_wikidata_etl(PLOUGONVELIN) is None
    assert "Wikidata en échec pour Plougonvelin (2)" in etl_wikidata.logger.error.call_args.args[0]


def test_wikidata_places_cancelled_for_deadlock_are_loaded_again(deadlocked_base):
    """Les lieux Wikidata d'une ville, annulés par MySQL pendant qu'une autre étape écrit, sont rechargés au second essai."""
    from etl.load import load_poi
    deadlocked_base.cursor.return_value.lastrowid = 5
    places = pd.DataFrame([{"wikidata_id": "Q1", "name": "Phare de Kermorvan", "lat": 48.36, "lon": -4.79, "type": "lighthouse"}])

    load_poi.load_wikidata_poi(places, {"id": 3, "name": "Le Conquet"})

    assert deadlocked_base.commit.call_count == 2
