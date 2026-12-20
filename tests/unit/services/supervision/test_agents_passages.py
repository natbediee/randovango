"""
L'onglet Agents, vue « Passages » (issues #260, #504 et #546) : ce qui tourne et la file, toutes chaînes confondues, les
derniers passages de toutes les chaînes ou d'une seule, et la liste des villes où lancer un passage.
"""
from datetime import datetime

import pytest

from services.supervision import agents_passages


def test_cities_carry_their_integration_date_in_paris_time():
    """Chaque ville proposée au lancement porte sa date d'intégration, à l'heure de Paris ; une ville d'avant les passages n'en a pas."""
    rows = [{"id": 160, "name": "Quiberon", "integree_le": datetime(2026, 12, 6, 21, 52)},
            {"id": 7, "name": "Brest", "integree_le": None}]

    cities = agents_passages.city_rows(rows)

    assert [(city["id"], city["nom"]) for city in cities] == [(160, "Quiberon"), (7, "Brest")]
    assert cities[0]["integree_le"].hour == 22
    assert cities[1]["integree_le"] is None


def passage(passage_id, chain="services"):
    """Un passage minimal, tel que le lit passage_service."""
    return {"passage_id": passage_id, "chaine": chain}


def fake_store(monkeypatch, running, queued_ids, last_ids):
    """Remplace la base : les passages qui tournent, la file dans son ordre de départ, et les derniers des services."""
    monkeypatch.setattr(agents_passages.passage_service, "list_passages", lambda limit: {
        "en_cours": running, "en_file": [], "villes_en_attente": [], "derniers": []})
    monkeypatch.setattr(agents_passages.passage_store, "queued_next_parts",
                        lambda: [{"passage_id": passage_id} for passage_id in queued_ids])
    asked = []

    def read_rows(sql, params):
        asked.append((" ".join(sql.split()), params))
        return [{"passage_id": i} for i in last_ids]
    monkeypatch.setattr(agents_passages, "read_rows", read_rows)
    monkeypatch.setattr(agents_passages.passage_service, "read_passage", lambda passage_id, details: passage(passage_id))
    return asked


def ids(passages):
    """Les identifiants d'une liste de passages, dans leur ordre."""
    return [p["passage_id"] for p in passages]


def test_running_passages_of_every_chain_are_shown(monkeypatch):
    """« En cours » montre tout passage qui tourne, des services comme d'OSM : avant #504, seuls les services y étaient."""
    fake_store(monkeypatch, running=[passage("a"), passage("b", "osm")], queued_ids=[], last_ids=[])

    assert ids(agents_passages.list_service_passages(20)["en_cours"]) == ["a", "b"]


def test_queue_keeps_every_chain_in_departure_order(monkeypatch):
    """« En file » garde toutes les chaînes, dans l'ordre où la file les prendra, et pas du plus récent au plus ancien."""
    fake_store(monkeypatch, running=[], queued_ids=["spots-1", "services-2", "finess-3"], last_ids=[])

    assert ids(agents_passages.list_service_passages(20)["en_file"]) == ["spots-1", "services-2", "finess-3"]


def test_queue_stops_at_the_limit(monkeypatch):
    """La file montrée s'arrête à la limite demandée, en gardant les premiers à partir."""
    fake_store(monkeypatch, running=[], queued_ids=["q1", "q2", "q3"], last_ids=[])

    assert ids(agents_passages.list_service_passages(2)["en_file"]) == ["q1", "q2"]


def test_last_passages_skip_a_vanished_one(monkeypatch):
    """Les derniers passages viennent de leur requête ; un passage disparu entre-temps est sauté."""
    fake_store(monkeypatch, running=[], queued_ids=[], last_ids=["e", "gone"])
    monkeypatch.setattr(agents_passages.passage_service, "read_passage",
                        lambda passage_id, details: None if passage_id == "gone" else passage(passage_id))

    assert ids(agents_passages.list_service_passages(20)["derniers"]) == ["e"]


def test_last_passages_of_every_chain_are_shown(monkeypatch):
    """Sans filtre, les derniers passages viennent de toutes les chaînes : les pépites et les ouvertures des spots du 17 décembre 2026 n'apparaissaient nulle part."""
    asked = fake_store(monkeypatch, running=[], queued_ids=[], last_ids=["pepites-1", "spots-2", "services-3"])

    assert ids(agents_passages.list_service_passages(20)["derniers"]) == ["pepites-1", "spots-2", "services-3"]
    sql, params = asked[0]
    assert "chain" not in sql and "status IN ('fini', 'echec')" in sql and params == (20,)


def test_last_passages_can_be_filtered_on_one_chain(monkeypatch):
    """Le filtre « Chaîne » réduit les derniers passages à une seule chaîne, ici les pépites."""
    asked = fake_store(monkeypatch, running=[], queued_ids=[], last_ids=["pepites-1"])

    agents_passages.list_service_passages(20, "pepites")

    sql, params = asked[0]
    assert "chain = %s" in sql and params == ("pepites", 20)


def test_an_unknown_chain_filter_is_refused(monkeypatch):
    """Une chaîne inconnue dans le filtre est refusée, au lieu de rendre un historique vide trompeur."""
    fake_store(monkeypatch, running=[], queued_ids=[], last_ids=[])

    with pytest.raises(ValueError, match="Chaîne inconnue : boulangeries"):
        agents_passages.list_service_passages(20, "boulangeries")
