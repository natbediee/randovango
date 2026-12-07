"""
L'onglet Agents, vue « Passages des services » (issue #260) : les passages de la seule chaîne des services, et la liste
des villes où lancer un passage.
"""
from datetime import datetime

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


def test_only_service_passages_are_kept(monkeypatch):
    """La vue ne garde que les passages de la chaîne des services : un passage OSM ou des spots en cours n'y est pas."""
    monkeypatch.setattr(agents_passages.passage_service, "list_passages", lambda limit: {
        "en_cours": [passage("a"), passage("b", "osm")], "en_file": [passage("c", "spots")],
        "villes_en_attente": [], "derniers": []})
    monkeypatch.setattr(agents_passages, "read_rows", lambda sql, params: [{"passage_id": "e"}])
    monkeypatch.setattr(agents_passages.passage_service, "read_passage", lambda passage_id, details: passage(passage_id))

    view = agents_passages.list_service_passages(20)

    assert [[p["passage_id"] for p in view[key]] for key in ("en_cours", "en_file", "derniers")] == [["a"], [], ["e"]]
