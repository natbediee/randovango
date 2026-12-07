"""
Les onglets de l'étape 4 : leur liste, leurs phrases d'en-tête, et les services qu'aucun onglet ne montre.
Ces cas fixent le comportement de get_poi avant son découpage (issue #208).
"""
from api.routers import step4
from test_step4_restaurants import _Cursor, _get_poi, _row

TABS = ["eau", "vidange", "gasoil", "supermarche", "commerce", "restauration", "cafe", "toilettes", "hygiene", "laverie",
        "culture", "urgence"]


class _UnknownCityCursor(_Cursor):
    """Un curseur qui ne trouve pas la ville demandée."""

    def fetchone(self):
        return None


def test_an_unknown_city_gives_every_tab_empty_with_its_sentence(monkeypatch):
    """Une ville inconnue renvoie tous les onglets vides, chacun avec sa phrase « Aucun… »."""
    cursor = _UnknownCityCursor([])
    connection = type("Connection", (), {"cursor": lambda self, dictionary=False: cursor})()
    monkeypatch.setattr(step4.MySQLUtils, "connect", staticmethod(lambda: connection))
    monkeypatch.setattr(step4.MySQLUtils, "disconnect", staticmethod(lambda connection: None))
    result = step4.get_poi(city_id=999, distance_km=5, spot_lat=None, spot_lon=None)
    assert list(result) == [*TABS, "subtitles"] and all(result[tab] == [] for tab in TABS)
    assert result["subtitles"]["tout"] == "Aucun service disponible pour cette journée"


def test_the_tabs_come_in_the_same_order_for_a_known_city(monkeypatch):
    """Une ville connue renvoie les mêmes onglets, dans le même ordre, puis les phrases."""
    result, _ = _get_poi(monkeypatch, [])
    assert list(result) == [*TABS, "subtitles"]


def test_the_sentences_count_the_services_actually_shown(monkeypatch):
    """La phrase d'un onglet compte les services affichés après la coupe à dix, et « tout » en fait la somme."""
    rows = [_row(number, f"Toilettes {number}", "toilets", None, "1 rue") for number in range(12)]
    rows.append(_row(50, "Point d'eau", "drinking_water", None, "Port"))
    result, _ = _get_poi(monkeypatch, rows)
    assert result["subtitles"]["toilettes"] == "10 points toilettes disponibles pour cette journée"
    assert result["subtitles"]["tout"] == "11 services disponibles pour cette journée"


def test_a_station_closed_for_good_is_not_shown(monkeypatch):
    """Une station que l'État dit fermée pour de bon (D) n'a pas de carte ; une fermeture temporaire (T) en garde une."""
    station = {**_row(1, "Total", "fuel", None, "Rue du Stade, 29217 Plougonvelin"), "source_name": "prix-carburants"}
    rows = [{**station, "station_fermeture_type": "D"}, {**station, "id": 2, "station_fermeture_type": "T"}]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["id"] for poi in result["gasoil"]] == [2]


def test_a_service_read_twice_in_a_tab_is_shown_once(monkeypatch):
    """Un lieu qui porte deux services du même onglet (eau potable et eau) n'y a qu'une carte."""
    rows = [_row(1, "Fontaine", "drinking_water", None, "Port"), _row(1, "Fontaine", "water", None, "Port")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["id"] for poi in result["eau"]] == [1]


def test_a_service_without_a_tab_is_left_aside(monkeypatch):
    """Un service dont la catégorie n'a pas d'onglet n'apparaît nulle part."""
    result, _ = _get_poi(monkeypatch, [_row(1, "Banc", "bench", None, "Port")])
    assert all(result[tab] == [] for tab in TABS)
