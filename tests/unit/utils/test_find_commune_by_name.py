"""
Situer une commune d'après le nom tapé à l'étape 1 (geo_utils.find_commune_by_name). Aucun appel réseau : le géocodage
de l'État est remplacé par ses réponses réelles du 29 décembre 2026.
"""
import pytest

from utils import geo_utils


def feature(name: str, score: float, context: str, coordinates: list) -> dict:
    """Une commune, telle que le géocodage de l'État la rend."""
    return {"geometry": {"coordinates": coordinates}, "properties": {"name": name, "score": score, "context": context}}


COLLIOURE = feature("Collioure", 0.52, "66, Pyrénées-Orientales, Occitanie", [3.075905, 42.518575])
BOUELLES = feature("Bouelles", 0.32, "76, Seine-Maritime, Normandie", [1.496267, 49.716262])
CAYENNE = feature("Cayenne", 0.95, "973, Guyane", [-52.3009, 4.9346])


class FakeAnswer:
    """Une réponse du géocodage, avec ces communes."""

    def __init__(self, features):
        self.features = features

    def raise_for_status(self):
        pass

    def json(self):
        return {"features": self.features}


@pytest.fixture
def state_answers(monkeypatch):
    """Remplace le géocodage de l'État : il rend ces communes, et les demandes reçues sont gardées dans une liste."""
    calls = []

    def answer_with(*features):
        def get(url, params, timeout, headers):
            calls.append({"params": params, "timeout": timeout, "headers": headers})
            return FakeAnswer(list(features))
        monkeypatch.setattr(geo_utils.requests, "get", get)
        return calls
    return answer_with


def test_a_misspelled_commune_is_found(state_answers):
    """« coulioure » donne Collioure, avec son département et sa position, latitude et longitude dans le bon ordre."""
    state_answers(COLLIOURE)
    assert geo_utils.find_commune_by_name("coulioure") == {
        "name": "Collioure", "department": "Pyrénées-Orientales", "latitude": 42.518575, "longitude": 3.075905}


def test_a_name_too_different_is_not_a_commune(state_answers):
    """« bruxelles » n'est pas pris pour Bouelles, en Seine-Maritime."""
    state_answers(BOUELLES)
    assert geo_utils.find_commune_by_name("bruxelles") is None


def test_an_unknown_name_gives_no_commune(state_answers):
    """« bilbao » ne ressemble à aucune commune de France."""
    state_answers()
    assert geo_utils.find_commune_by_name("bilbao") is None


def test_an_overseas_commune_is_read(state_answers):
    """Cayenne, que l'État décrit sans région (« 973, Guyane »), est lue comme les autres."""
    state_answers(CAYENNE)
    assert geo_utils.find_commune_by_name("cayenne")["department"] == "Guyane"


def test_only_the_typed_name_leaves(state_answers):
    """Seul le nom tapé part vers l'État, rien sur le voyageur, avec 3 secondes d'attente au plus."""
    calls = state_answers(COLLIOURE)
    geo_utils.find_commune_by_name("coulioure")
    assert calls == [{"params": {"q": "coulioure", "type": "municipality", "limit": 1}, "timeout": 3,
                      "headers": {"User-Agent": "randovango"}}]


def test_a_silent_service_is_asked_only_once(monkeypatch):
    """Si le service de l'État ne répond pas, il n'y a pas de commune ni de deuxième essai : le voyageur attend."""
    calls = []

    def down(*args, **kwargs):
        calls.append(1)
        raise geo_utils.requests.Timeout("pas de réponse")
    monkeypatch.setattr(geo_utils.requests, "get", down)
    assert geo_utils.find_commune_by_name("collioure") is None
    assert len(calls) == 1
