from utils import geo_utils
from utils.geo_utils import get_bounding_box


def test_get_bounding_box_orders_bounds() -> None:
    min_lat, min_lon, max_lat, max_lon = get_bounding_box(48.39, -4.49, 10)

    assert min_lat < max_lat
    assert min_lon < max_lon


def test_get_bounding_box_zero_distance_returns_same_point() -> None:
    min_lat, min_lon, max_lat, max_lon = get_bounding_box(48.39, -4.49, 0)

    assert min_lat == max_lat == 48.39
    assert min_lon == max_lon == -4.49


class FakeResponse:
    def __init__(self, features):
        self.features = features

    def raise_for_status(self):
        pass

    def json(self):
        return {"features": self.features}


def ban_feature(kind, score, lon=-4.704854, lat=48.345872):
    return {"properties": {"type": kind, "score": score}, "geometry": {"coordinates": [lon, lat]}}


def test_ban_returns_latitude_then_longitude_for_a_precise_address(monkeypatch) -> None:
    monkeypatch.setattr(geo_utils.requests, "get", lambda *a, **k: FakeResponse([ban_feature("housenumber", 0.95)]))
    assert geo_utils.geocode_address_ban("2 boulevard de la Mer, 29217 Plougonvelin") == (48.345872, -4.704854)


def test_ban_ignores_a_town_alone_or_a_doubtful_match(monkeypatch) -> None:
    monkeypatch.setattr(geo_utils.requests, "get", lambda *a, **k: FakeResponse([ban_feature("municipality", 0.9)]))
    assert geo_utils.geocode_address_ban("Plougonvelin") is None
    monkeypatch.setattr(geo_utils.requests, "get", lambda *a, **k: FakeResponse([ban_feature("street", 0.3)]))
    assert geo_utils.geocode_address_ban("rue inconnue") is None


def test_ban_down_never_blocks_the_caller(monkeypatch) -> None:
    def down(*args, **kwargs):
        raise geo_utils.requests.ConnectionError("injoignable")
    monkeypatch.setattr(geo_utils.requests, "get", down)
    assert geo_utils.geocode_address_ban("2 boulevard de la Mer") is None


def test_the_distance_to_a_trace_is_the_one_to_its_closest_point() -> None:
    from utils.geo_utils import distance_to_trace_km
    trace = [(48.30, -4.70), (48.31, -4.70), (48.32, -4.70)]
    assert distance_to_trace_km(48.31, -4.70, trace) == 0
    assert round(distance_to_trace_km(48.32, -4.69, trace), 2) == 0.74   # 0,01° de longitude
    assert distance_to_trace_km(48.31, -4.70, []) is None


class FakeCommunes:
    def __init__(self, rows):
        self.rows = rows

    def raise_for_status(self):
        pass

    def json(self):
        return self.rows


def test_the_commune_of_a_point_comes_with_its_insee_code(monkeypatch) -> None:
    monkeypatch.setattr(geo_utils.requests, "get", lambda *a, **k: FakeCommunes([{"nom": "Plouarzel", "code": "29177"}]))
    assert geo_utils.get_commune_from_coordinates(48.424, -4.76797) == ("Plouarzel", "29177")


def test_the_commune_of_a_point_comes_with_its_department_and_region(monkeypatch) -> None:
    """La commune du départ d'une rando arrive avec son département et sa région, en une seule demande à l'État."""
    row = {"nom": "Plouarzel", "code": "29177", "departement": {"code": "29", "nom": "Finistère"},
           "region": {"code": "53", "nom": "Bretagne"}}
    monkeypatch.setattr(geo_utils.requests, "get", lambda *a, **k: FakeCommunes([row]))
    assert geo_utils.get_commune_at(48.424, -4.76797) == {"name": "Plouarzel", "insee": "29177",
                                                          "department": "Finistère", "region": "Bretagne"}


def test_a_point_outside_france_has_no_commune(monkeypatch) -> None:
    monkeypatch.setattr(geo_utils.requests, "get", lambda *a, **k: FakeCommunes([]))
    assert geo_utils.get_commune_from_coordinates(50.0, -10.0) == (None, None)


def test_geo_api_down_never_blocks_the_caller(monkeypatch) -> None:
    def down(*args, **kwargs):
        raise geo_utils.requests.ConnectionError("injoignable")
    monkeypatch.setattr(geo_utils, "GEO_API_PAUSE_SECONDS", 0)
    monkeypatch.setattr(geo_utils.requests, "get", down)
    assert geo_utils.get_commune_from_coordinates(48.424, -4.76797) == (None, None)


def test_a_city_is_searched_as_its_commune_once_known() -> None:
    assert geo_utils.city_commune({"name": "Trézien", "commune": "Plouarzel"}) == "Plouarzel"
    assert geo_utils.city_commune({"name": "Trézien", "commune": None}) == "Trézien"


def test_the_commune_is_asked_again_when_the_state_does_not_answer_at_once(monkeypatch) -> None:
    """geo.api.gouv.fr muet une fois puis qui répond donne quand même la commune (La Jonchère, import du 23 novembre 2026)."""
    answers = [geo_utils.requests.Timeout("pas de réponse en 10 s"), FakeCommunes([{"nom": "La Jonchère", "code": "85116"}])]

    def answer_in_turn(*args, **kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(geo_utils, "GEO_API_PAUSE_SECONDS", 0)
    monkeypatch.setattr(geo_utils.requests, "get", answer_in_turn)
    assert geo_utils.get_commune_from_coordinates(46.4372, -1.37843) == ("La Jonchère", "85116")


def test_the_state_is_asked_three_times_at_most(monkeypatch) -> None:
    """Une API de l'État qui ne répond jamais est demandée trois fois, pas davantage, avant de laisser la commune inconnue."""
    calls = []

    def down(*args, **kwargs):
        calls.append(1)
        raise geo_utils.requests.ConnectionError("injoignable")
    monkeypatch.setattr(geo_utils, "GEO_API_PAUSE_SECONDS", 0)
    monkeypatch.setattr(geo_utils.requests, "get", down)
    assert geo_utils.get_commune_from_coordinates(46.4372, -1.37843) == (None, None)
    assert len(calls) == geo_utils.GEO_API_ATTEMPTS == 3


PLOUGUERNEAU_ROW = {"nom": "Plouguerneau", "code": "29195", "centre": {"type": "Point", "coordinates": [-4.5104, 48.6046]},
                    "departement": {"code": "29", "nom": "Finistère"}, "region": {"code": "53", "nom": "Bretagne"}}


def test_the_details_of_a_commune_put_the_latitude_first(monkeypatch) -> None:
    """Le centre de Plouguerneau, écrit longitude d'abord par geo.api.gouv.fr, est rangé en latitude et longitude."""
    monkeypatch.setattr(geo_utils.requests, "get", lambda *a, **k: FakeCommunes(PLOUGUERNEAU_ROW))
    assert geo_utils.get_commune_details("29195") == {
        "name": "Plouguerneau", "insee": "29195", "latitude": 48.6046, "longitude": -4.5104,
        "department": "Finistère", "region": "Bretagne"}


def test_geo_api_down_gives_no_commune_details(monkeypatch) -> None:
    """Sans réponse de geo.api.gouv.fr, aucun détail n'est rendu : la commune n'est jamais décrite à moitié."""
    def down(*args, **kwargs):
        raise geo_utils.requests.ConnectionError("injoignable")
    monkeypatch.setattr(geo_utils, "GEO_API_PAUSE_SECONDS", 0)
    monkeypatch.setattr(geo_utils.requests, "get", down)
    assert geo_utils.get_commune_details("29195") is None
