"""
L'onglet Agents, vue « Passages » (issues #260, #504 et #546) : ce qui tourne et la file, toutes chaînes confondues, les
derniers passages de toutes les chaînes ou d'une seule, dans toutes les villes ou dans une seule.
"""

import pytest

from services.supervision import agents_passages


def passage(passage_id, chain="services", city_id=1, state="en_cours"):
    """Un passage minimal, tel que le lit passage_service."""
    return {"passage_id": passage_id, "chaine": chain, "ville": {"id": city_id}, "etat": state}


def fake_store(monkeypatch, running, queued_ids, last_ids):
    """
    Remplace la base : les passages qui tournent, la file dans son ordre de départ, et les derniers. Dans la file,
    « spots-1@7 » est un passage de la ville 7 ; sans « @ », il est de la ville 1.
    """
    known = {row["passage_id"]: row for row in running}
    monkeypatch.setattr(agents_passages.passage_store, "passage_ids", lambda status, limit: list(known))
    monkeypatch.setattr(agents_passages.passage_store, "queued_next_parts", lambda: [
        {"passage_id": i, "city_id": int(i.partition("@")[2] or 1)} for i in queued_ids])
    monkeypatch.setattr(agents_passages.passage_service, "find_city", lambda city_id: {"id": city_id} if city_id != 999 else None)
    asked = []

    def read_rows(sql, params):
        asked.append((" ".join(sql.split()), params))
        return [{"passage_id": i} for i in last_ids]
    monkeypatch.setattr(agents_passages, "read_rows", read_rows)
    monkeypatch.setattr(agents_passages.passage_service, "read_passage",
                        lambda passage_id, details: known.get(passage_id) or passage(passage_id))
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


def test_a_cut_passage_is_not_shown_as_running(monkeypatch):
    """Un passage coupé par un redémarrage du serveur devient « en échec » quand on le lit : il n'est plus « En cours »."""
    fake_store(monkeypatch, running=[passage("cut", state="echec"), passage("ok")], queued_ids=[], last_ids=[])

    assert ids(agents_passages.list_service_passages(20)["en_cours"]) == ["ok"]


def test_a_city_only_shows_its_own_passages(monkeypatch):
    """L'onglet Villes ne montre que les passages de la ville ouverte : en cours, à venir et derniers."""
    asked = fake_store(monkeypatch, running=[passage("a", city_id=7), passage("b", city_id=8)],
                       queued_ids=["c@8", "d@7"], last_ids=["e"])

    shown = agents_passages.list_service_passages(20, city_id=7)

    assert ids(shown["en_cours"]) == ["a"] and ids(shown["en_file"]) == ["d@7"]
    sql, params = asked[0]
    assert "city_id = %s" in sql and params == (7, 20)


def test_only_a_city_shows_what_ran_before_the_passages(monkeypatch):
    """Les recherches d'avant les passages (« ancien ») se lisent dans leur ville, pas dans la liste générale."""
    asked = fake_store(monkeypatch, running=[], queued_ids=[], last_ids=[])

    agents_passages.list_service_passages(20)
    agents_passages.list_service_passages(20, city_id=7)

    assert "origin <> 'ancien'" in asked[0][0] and "ancien" not in asked[1][0]


def test_a_city_without_any_passage_shows_empty_lists(monkeypatch):
    """Une ville où rien n'a encore tourné rend trois listes vides, sans erreur."""
    fake_store(monkeypatch, running=[], queued_ids=[], last_ids=[])

    assert agents_passages.list_service_passages(20, city_id=7) == {"en_cours": [], "en_file": [], "derniers": []}


def test_the_passages_of_an_unknown_city_are_refused(monkeypatch):
    """Une ville qui n'existe pas est refusée, au lieu de passer pour une ville où rien n'a tourné."""
    fake_store(monkeypatch, running=[], queued_ids=[], last_ids=[])

    with pytest.raises(ValueError, match="Ville inconnue : 999"):
        agents_passages.list_service_passages(20, city_id=999)
