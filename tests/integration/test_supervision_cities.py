"""
L'onglet Villes de la supervision, avec une vraie base : les passages d'une seule ville, et les pastilles de la liste.
"""
from datetime import datetime

import pytest


@pytest.fixture
def saillans(base) -> dict:
    """Les deux Saillans : {département : identifiant de la ville}."""
    places = [("Drôme", "26289", 44.69, 5.19), ("Gironde", "33364", 44.97, -0.28)]
    return {department: base.insert("cities", name="Saillans", commune="Saillans", insee=insee, department=department,
                                    latitude=latitude, longitude=longitude)
            for department, insee, latitude, longitude in places}


def add_passage(base, passage_id: str, city_id: int, status: str, day: int, chain: str = "osm", origin: str = "etl",
                resumed_from: str | None = None) -> None:
    """Un passage d'une seule partie, demandé le `day` décembre 2026, dans l'état `status`."""
    base.insert("passages", passage_id=passage_id, chain=chain, city_id=city_id, origin=origin, status=status,
                requested_at=datetime(2026, 12, day), resumed_from=resumed_from)
    base.insert("passage_parts", passage_id=passage_id, part=chain, position=1, status=status)


def flags(admin_api) -> dict:
    """Les pastilles de la liste : {identifiant de ville : (à trancher, échecs)}."""
    response = admin_api.get("/api/supervision/reviews/cities")
    assert response.status_code == 200, response.text
    return {row["id"]: (row["a_trancher"], row["echecs"]) for row in response.json()}


def test_what_ran_only_shows_the_open_city(base, saillans, admin_api):
    """« Ce qui a tourné » d'un Saillans ne montre pas les passages de l'autre, et garde ceux d'avant les passages."""
    add_passage(base, "drome-1", saillans["Drôme"], "fini", 1, origin="ancien")
    add_passage(base, "drome-2", saillans["Drôme"], "fini", 2)
    add_passage(base, "gironde-1", saillans["Gironde"], "fini", 3)
    data = admin_api.get("/api/supervision/agents/passages", params={"ville": saillans["Drôme"]}).json()
    assert [passage["passage_id"] for passage in data["derniers"]] == ["drome-2", "drome-1"]


def test_an_unknown_city_is_refused(admin_api):
    """Les passages d'une ville qui n'existe pas sont refusés (422), avec le motif."""
    response = admin_api.get("/api/supervision/agents/passages", params={"ville": 999999})
    assert (response.status_code, response.json()["detail"]) == (422, "Ville inconnue : 999999")


def test_a_city_in_failure_is_flagged_until_it_is_redone(base, saillans, admin_api):
    """Une ville dont OSM a échoué a sa pastille ; un essai réussi depuis l'enlève, et l'autre Saillans n'en a jamais."""
    add_passage(base, "failed", saillans["Drôme"], "echec", 1)
    assert flags(admin_api) == {saillans["Drôme"]: (0, 1)}
    add_passage(base, "redone", saillans["Drôme"], "fini", 2)
    assert flags(admin_api) == {}


def test_a_failure_resumed_in_the_same_second_is_not_flagged(base, saillans, admin_api):
    """Une reprise datée de la même seconde que son échec l'efface quand même (quatre villes le 29 décembre 2026)."""
    add_passage(base, "failed", saillans["Drôme"], "echec", 1)
    add_passage(base, "resumed", saillans["Drôme"], "fini", 1, resumed_from="failed")
    assert flags(admin_api) == {}


def test_two_failures_in_a_row_count_once(base, saillans, admin_api):
    """OSM relancé et de nouveau en échec : une seule mise à jour est en échec."""
    add_passage(base, "first", saillans["Drôme"], "echec", 1)
    add_passage(base, "second", saillans["Drôme"], "echec", 2)
    assert flags(admin_api) == {saillans["Drôme"]: (0, 1)}


def left_to_relaunch(admin_api) -> list:
    """Les passages en échec de « À relancer », du plus récent au plus ancien, en ne demandant qu'un passage par liste."""
    data = admin_api.get("/api/supervision/passages", params={"limite": 1}).json()
    return [passage["passage_id"] for passage in data["villes_en_attente"]]


def test_an_old_failure_stays_to_relaunch(base, saillans, admin_api):
    """Un vieil échec jamais repris reste dans « À relancer », même après des échecs plus récents (Marans, en échec depuis le 23 novembre 2026)."""
    add_passage(base, "old", saillans["Drôme"], "echec", 1)
    add_passage(base, "recent", saillans["Gironde"], "echec", 2)
    assert left_to_relaunch(admin_api) == ["recent", "old"]


def test_a_failure_redone_since_is_no_longer_to_relaunch(base, saillans, admin_api):
    """OSM relancé depuis avec succès, ou un échec repris, quitte « À relancer » ; de deux échecs de suite, seul le dernier y reste."""
    add_passage(base, "redone", saillans["Drôme"], "echec", 1)
    add_passage(base, "success", saillans["Drôme"], "fini", 2)
    add_passage(base, "resumed", saillans["Drôme"], "echec", 3, chain="finess")
    add_passage(base, "resumption", saillans["Drôme"], "fini", 3, chain="finess", resumed_from="resumed")
    add_passage(base, "first", saillans["Gironde"], "echec", 4)
    add_passage(base, "second", saillans["Gironde"], "echec", 5)
    assert left_to_relaunch(admin_api) == ["second"]


def test_the_flag_says_the_total_of_the_open_city(base, saillans, admin_api):
    """« 1 à trancher » dans la liste est le total du bilan de la ville ouverte."""
    source = base.insert("sources", name="osm")
    poi = base.insert("poi", name="Le Bistrot", address="26340 Saillans", latitude=44.69, longitude=5.19, source_id=source)
    base.insert("histo_poi", poi_id=poi, city_id=saillans["Drôme"])
    base.insert("poi_signals", poi_id=poi, source="agent", signal_type="a_confirmer", statut="a_relire",
                detected_at=datetime.now(), detail="{}")
    total = admin_api.get("/api/supervision/reviews/summary", params={"ville": saillans["Drôme"]}).json()["total"]
    assert flags(admin_api) == {saillans["Drôme"]: (total, 0)} == {saillans["Drôme"]: (1, 0)}
