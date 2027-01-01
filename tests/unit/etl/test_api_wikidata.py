"""
L'appel à Wikidata : il dit qui nous sommes, il a un délai maximal pour ne pas figer l'étape OSM de la file des
passages, et un refus ou une absence de réponse se distingue d'une ville sans lieu.

Ni réseau ni base : l'appel HTTP et la règle des doublons sont remplacés.
"""
import json
from unittest.mock import MagicMock

import pytest
import requests

from etl import etl_wikidata
from etl.extract import api_wikidata
from services import poi_duplicates_service

# La ville telle que la chaîne OSM la reçoit : sa ligne de cities, avec sa position (issue #443).
CONQUET = {"id": 3, "name": "Le Conquet", "latitude": 48.36, "longitude": -4.77}


def silent_wikidata(*args, **kwargs):
    """Un Wikidata qui ne répond pas : requests lève Timeout une fois le délai passé."""
    raise requests.exceptions.ReadTimeout("Wikidata n'a pas répondu")


def test_the_wikidata_call_has_a_time_limit(monkeypatch) -> None:
    """L'appel à Wikidata donne à requests un délai de quelques secondes, jamais une attente sans fin."""
    http_get = MagicMock(side_effect=silent_wikidata)
    monkeypatch.setattr(api_wikidata.requests, "get", http_get)

    with pytest.raises(api_wikidata.WikidataFailed):
        api_wikidata.extract_wikidata(CONQUET)

    assert 0 < http_get.call_args.kwargs["timeout"] <= 30


def test_a_silent_wikidata_is_asked_only_once(monkeypatch) -> None:
    """Sans réponse de Wikidata dans le délai, l'extraction s'arrête tout de suite, sans nouvel essai qui doublerait l'attente."""
    http_get = MagicMock(side_effect=silent_wikidata)
    monkeypatch.setattr(api_wikidata.requests, "get", http_get)

    with pytest.raises(api_wikidata.WikidataFailed) as failure:
        api_wikidata.extract_wikidata(CONQUET)
    assert failure.value.http_code == 0
    assert http_get.call_count == 1


def answer(status_code: int, places: list = ()) -> requests.Response:
    """Une réponse HTTP de Wikidata avec ce code, et ces lieux."""
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps({"results": {"bindings": list(places)}}).encode()
    return response


def test_wikidata_receives_the_address_of_the_repository(monkeypatch) -> None:
    """La demande donne l'adresse du dépôt : Wikidata refusait l'adresse fictive d'avant (Florac Trois Rivières, 30 décembre 2026)."""
    http_get = MagicMock(return_value=answer(200))
    monkeypatch.setattr(api_wikidata.requests, "get", http_get)

    api_wikidata.extract_wikidata(CONQUET)

    user_agent = http_get.call_args.kwargs["headers"]["User-Agent"]
    assert "https://github.com/natbediee/randovango" in user_agent
    assert "example.com" not in user_agent


def test_a_refusal_keeps_its_error_code_and_is_not_asked_again(monkeypatch) -> None:
    """Wikidata refuse la demande (403, Marans, 1er janvier 2027) : l'extraction lève l'échec avec son code, sans insister."""
    http_get = MagicMock(return_value=answer(403))
    monkeypatch.setattr(api_wikidata.requests, "get", http_get)

    with pytest.raises(api_wikidata.WikidataFailed) as failure:
        api_wikidata.extract_wikidata(CONQUET)
    assert failure.value.http_code == 403
    assert http_get.call_count == 1


def test_a_broken_wikidata_is_asked_three_times_then_fails(monkeypatch) -> None:
    """Wikidata en panne (503) : trois essais, puis l'échec avec son code."""
    http_get = MagicMock(return_value=answer(503))
    monkeypatch.setattr(api_wikidata.requests, "get", http_get)
    monkeypatch.setattr(api_wikidata.time, "sleep", lambda seconds: None)

    with pytest.raises(api_wikidata.WikidataFailed) as failure:
        api_wikidata.extract_wikidata(CONQUET)
    assert failure.value.http_code == 503
    assert http_get.call_count == 3


def test_a_city_without_any_place_is_not_a_failure(monkeypatch) -> None:
    """Wikidata répond qu'il ne connaît aucun lieu autour de la ville : l'étape finit avec 0 lieu, sans échec."""
    monkeypatch.setattr(api_wikidata.requests, "get", MagicMock(return_value=answer(200)))
    monkeypatch.setattr(poi_duplicates_service, "after_load", lambda city_id: None)

    assert etl_wikidata.run_wikidata_etl(CONQUET) == 0
