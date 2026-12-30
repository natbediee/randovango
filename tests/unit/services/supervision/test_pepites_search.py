"""
L'onglet Pépites de la supervision : la ville d'une pépite, ses filtres et ce que montre une pépite ouverte.
Aucune base : les fonctions reçoivent des lignes comme MySQL les rend.
"""
from collections import Counter
from datetime import date, datetime

import pytest
from services.supervision import pepites_search

TODAY = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, 12, 0)
CONQUET = {"id": 33, "name": "Le Conquet", "commune": "Le Conquet", "insee": "29040", "latitude": 48.36, "longitude": -4.77}


def row(category: str = "lieu", end: date | None = None, commune: str = "Le Conquet") -> dict:
    """Une pépite avec ce qui sert à la filtrer : sa catégorie, sa date de fin et sa commune."""
    return {"categorie": category, "date_fin": end, "commune": commune, "latitude": 48.36, "longitude": -4.77}


def full_row(**changes) -> dict:
    """La traversée vers Ouessant (pépite 967), telle que la base la donne, avec les changements du test."""
    return {"id": 967, "nom": "Traversée vers Ouessant", "categorie": "activite", "description": "La compagnie relie l'île.",
            "commune": "Le Conquet", "lieu": "Gare maritime", "adresse": None, "latitude": 48.3605, "longitude": -4.77,
            "position_source": "agent", "date_debut": None, "date_fin": None, "jours_semaine": "[]", "horaires": None,
            "tarif": None, "permanent": 0, "sources": '["https://www.ferrygogo.fr/ouessant/"]',
            "verified_at": datetime(2026, 12, 20, 14, 0), **changes}


def card(**changes) -> dict:
    """Ce que reçoit la page pour cette pépite."""
    return pepites_search.pepite_card(full_row(**changes), TODAY, NOW)


@pytest.mark.parametrize("end, over", [(None, False), (date(2026, 12, 29), True), (TODAY, False), (date(2027, 1, 2), False)])
def test_a_pepite_is_over_the_day_after_its_end(end, over):
    """Une pépite est terminée le lendemain de sa date de fin ; un lieu sans date ne l'est jamais."""
    assert pepites_search.is_over(row(end=end), TODAY) is over


def test_a_commune_outside_the_app_has_its_own_pepites():
    """Une commune qui n'est pas une ville de l'appli (Honfleur) montre ses pépites, sans tenir compte de la casse."""
    rows = [row(commune="Honfleur"), row()]
    assert pepites_search.pepites_in_place(rows, None, "HONFLEUR", [CONQUET]) == [rows[0]]


def test_the_list_opens_on_the_pepites_that_are_not_over():
    """La liste sépare les pépites terminées des autres, et chaque menu compte ce que donnerait chacun de ses choix."""
    rows = [row(), row("marche"), row("evenement", date(2026, 12, 15))]
    chosen, categories, states = pepites_search.filter_pepites(rows, None, "en_cours", TODAY)
    assert chosen == rows[:2]
    assert categories == {"lieu": 1, "marche": 1}
    assert states == {"en_cours": 2, "terminees": 1}


def test_the_states_are_named_current_and_past():
    """Les deux choix du menu « À montrer » se lisent « D'actualité » et « Passées », comme dans la page."""
    assert pepites_search.STATES == {"en_cours": "D'actualité", "terminees": "Passées"}


def test_a_category_keeps_the_numbers_of_the_other_categories():
    """Choisir « Marché » ne garde que les marchés, et le menu montre encore le nombre des autres catégories."""
    rows = [row(), row("marche"), row("evenement", date(2026, 12, 15))]
    chosen, categories, states = pepites_search.filter_pepites(rows, "marche", "en_cours", TODAY)
    assert chosen == [rows[1]]
    assert categories == {"lieu": 1, "marche": 1}
    assert states == {"en_cours": 1}


def test_a_menu_always_offers_every_category():
    """Le menu propose les six catégories, dans le même ordre, même celles qui n'ont aucune pépite."""
    choices = pepites_search.menu(pepites_search.PEPITE_CATEGORY_LABELS, Counter({"marche": 2}))
    assert [choice["cle"] for choice in choices] == ["lieu", "point_de_vue", "activite", "evenement", "marche", "producteur"]
    assert [choice["n"] for choice in choices] == [0, 0, 0, 0, 2, 0]


def test_the_city_search_offers_the_communes_outside_the_app():
    """Honfleur est proposée une fois, avec le code postal de ses services ; Le Conquet est déjà une ville de l'appli."""
    towns = pepites_search.town_choices(["Honfleur", "HONFLEUR", "Le Conquet", "Plouha", None],
                                        [{"nom": "Honfleur", "codes": ["14600"]}], [CONQUET])
    assert [(town["nom"].lower(), town["codes"]) for town in towns] == [("honfleur", ["14600"]), ("plouha", [])]


@pytest.mark.parametrize("start, end, days, text", [
    (None, None, "[]", ""),
    (None, None, "[1]", "Chaque mardi"),
    (date(2026, 11, 16), date(2026, 11, 16), "[0]", "Le 16/11/2026"),
    (date(2026, 10, 31), date(2026, 12, 15), "[1, 2]", "Du 31/10/2026 au 15/12/2026 (mardi, mercredi)"),
    (None, date(2026, 12, 15), None, "Jusqu'au 15/12/2026"),
    (date(2027, 1, 2), None, None, "À partir du 02/01/2027")])
def test_the_dates_of_a_pepite_are_said_in_words(start, end, days, text):
    """Les dates d'une pépite se lisent en clair : un jour, une période, un jour de marché, ou rien pour un lieu."""
    assert pepites_search.dates_text({"date_debut": start, "date_fin": end, "jours_semaine": days}) == text


@pytest.mark.parametrize("source, precise", [("base", True), ("adresse", True), ("source", True), ("agent", False),
                                             ("base_partiel", False)])
def test_the_position_is_said_precise_or_approximate(source, precise):
    """La position est précise ou approximative avec la règle de l'étape 5 : une position estimée par l'agent est approximative."""
    assert card(position_source=source)["position_precise"] is precise


def test_an_open_pepite_shows_its_sources_and_its_last_check():
    """Une pépite ouverte donne ses sources, avec le nom du site, et la date de sa dernière vérification."""
    shown = card()
    assert shown["sources"] == [{"url": "https://www.ferrygogo.fr/ouessant/", "site": "ferrygogo.fr"}]
    assert shown["verifiee_le"] == "20/12/2026"
    assert card(sources="[]")["sources"] == []


def test_several_pages_of_one_site_are_numbered():
    """Deux pages d'un même site sont numérotées (« Iroise Sauvage », pépite 8931, semblait avoir des doublons) ; un site seul ne l'est pas."""
    links = pepites_search.source_links(["https://www.iroise-bretagne.bzh/agenda/exposition/", "https://plouarzel.fr/expo",
                                         "https://www.iroise-bretagne.bzh/lagenda/agenda/"])
    assert [link["site"] for link in links] == ["iroise-bretagne.bzh (p.1)", "plouarzel.fr", "iroise-bretagne.bzh (p.2)"]
    assert links[2]["url"] == "https://www.iroise-bretagne.bzh/lagenda/agenda/"


def test_an_old_check_is_flagged_except_for_a_permanent_place():
    """Une pépite vérifiée il y a plus de 30 jours est « à revérifier » ; un lieu permanent ne l'est jamais."""
    old = datetime(2026, 11, 7)
    assert card()["a_reverifier"] is False
    assert card(verified_at=old)["a_reverifier"] is True
    assert card(verified_at=old, permanent=1)["a_reverifier"] is False


def test_a_finished_pepite_only_says_when_it_ended():
    """Une exposition finie le 15 décembre porte sa date de fin, et pas l'étiquette « À revérifier »."""
    shown = card(date_fin=date(2026, 12, 15), verified_at=datetime(2026, 11, 1))
    assert (shown["terminee_le"], shown["a_reverifier"]) == ("15/12/2026", False)


@pytest.mark.parametrize("filters", [{"category": "restaurant"}, {"state": "demain"}])
def test_an_unknown_filter_is_refused(filters):
    """Une catégorie ou un état inconnus sont refusés, au lieu de rendre une liste vide."""
    with pytest.raises(ValueError):
        pepites_search.search(**filters)
