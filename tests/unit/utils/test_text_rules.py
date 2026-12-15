"""
Les règles d'un texte avant qu'il entre en base (utils/text_rules.py, issue #190). Ni base ni réseau.
"""
import logging

import pytest

from utils import text_rules
from utils.text_rules import RefusedText


def test_a_name_with_a_tag_is_refused():
    """Un nom de service qui porte une balise HTML est refusé."""
    with pytest.raises(RefusedText):
        text_rules.check_name("<script>alert(1)</script>Le Neuf")


@pytest.mark.parametrize("name", ["Bar & Grill", "L'Escale", "Crêperie « Ty Breiz »"])
def test_a_real_name_with_ampersand_or_apostrophe_is_kept(name):
    """Un vrai nom avec & ou ' est accepté tel quel (« Bar & Grill », « L'Escale »)."""
    assert text_rules.check_name(name) == name


def test_a_name_longer_than_150_characters_is_refused():
    """Un nom de plus de 150 caractères est refusé ; le plus long en base fait 108 caractères (un spot)."""
    with pytest.raises(RefusedText):
        text_rules.check_name("a" * 151)


def test_a_one_letter_name_from_a_source_is_kept():
    """Un nom d'une lettre venu d'OSM est gardé : 8 services en base s'appellent ainsi (« B », « U »)."""
    assert text_rules.check_name("U") == "U"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "JAVASCRIPT:alert(1)", "data:text/html,<script>", "https://a b.fr",
                                 'https://x.fr/"><script>'])
def test_a_javascript_or_broken_link_is_refused(url):
    """Une adresse javascript: ou un lien qui n'est pas une adresse web complète sont refusés."""
    with pytest.raises(RefusedText):
        text_rules.check_link(url)


def test_a_web_link_is_kept():
    """Un lien en https:// est accepté tel quel."""
    assert text_rules.check_link("https://www.restaurant-la-cale.fr/") == "https://www.restaurant-la-cale.fr/"


def test_a_site_without_http_from_a_source_gets_https():
    """Un site écrit sans http par OSM (« www.kermoor.com », 7 services en base) reçoit https:// au lieu d'être perdu."""
    assert text_rules.kept_link("www.kermoor.com", "osm") == "https://www.kermoor.com"


def test_a_javascript_link_from_a_source_is_not_given_https():
    """Une adresse javascript: venue d'une source reste refusée : with_scheme ne la change pas en lien."""
    assert text_rules.kept_link("javascript:alert(1)", "osm") is None


@pytest.mark.parametrize("text", ["sens Nantes => Rennes", "-> 20 emplacements", "véhicules < 3,5 T", "petits gabarits (<6m)",
                                  "manger au <bistrot du port>", "manque <une douchette>"])
def test_an_arrow_in_a_description_is_kept(text):
    """Une flèche ou des chevrons en guise de guillemets (« manger au <bistrot du port> », vrai commentaire d'un spot)
    ne sont pas pris pour une balise."""
    assert text_rules.check_text(text) == text


@pytest.mark.parametrize("text", ['Belle vue <img src=x onerror="alert(1)">', "<SCRIPT>alert(1)</SCRIPT>",
                                  '< a href="javascript:alert(1)">ici</a>', "texte <!-- caché -->"])
def test_a_tag_in_a_description_is_refused(text):
    """Une description qui porte une vraie balise HTML (<img onerror=…>, <script>, <a href>) est refusée."""
    with pytest.raises(RefusedText):
        text_rules.check_text(text)


def test_a_too_long_description_is_refused():
    """Une description de plus de 5 000 caractères est refusée ; la plus longue en base en fait 4 092."""
    with pytest.raises(RefusedText):
        text_rules.check_text("a" * 5001)


def test_a_refused_text_from_a_source_is_logged_with_its_source(caplog):
    """Un nom refusé pendant un chargement rend None et laisse une ligne de journal qui nomme la source et le lieu."""
    caplog.set_level(logging.WARNING, logger="text_rules")
    assert text_rules.kept_name("<b>Piège</b>", "osm", ref="node/42") is None
    assert "source osm" in caplog.text and "node/42" in caplog.text


@pytest.mark.parametrize("value", [None, "", float("nan")])
def test_an_empty_value_is_given_back_unchanged(value):
    """Une valeur vide (None, chaîne vide, case vide de pandas) n'est pas contrôlée et n'est pas journalisée."""
    result = text_rules.kept_text(value, "osm")
    assert result is value


def test_refused_tells_a_refused_name_from_a_missing_one():
    """refused distingue un nom refusé (le lieu est écarté) d'un nom absent (le lieu est chargé comme avant)."""
    assert text_rules.refused("<b>x</b>", text_rules.kept_name("<b>x</b>", "osm")) is True
    assert text_rules.refused(None, text_rules.kept_name(None, "osm")) is False
    assert text_rules.refused("Le Neuf", text_rules.kept_name("Le Neuf", "osm")) is False


def test_a_place_with_a_refused_name_is_left_out():
    """Un lieu dont le nom porte une balise n'entre pas en base : checked_place rend None."""
    assert text_rules.checked_place({"name": "<script>x</script>", "address": "1 rue du Port"}, "finess") is None


def test_a_place_keeps_its_name_and_loses_only_its_bad_link():
    """Un lien javascript: est vidé, le nom « Bar & Grill » et l'adresse du lieu restent."""
    place = {"name": "Bar & Grill", "address": "1 rue du Port, 29217 Le Conquet", "url": "javascript:alert(1)"}
    assert text_rules.checked_place(place, "agent restaurants") == {**place, "url": None}


def test_a_refused_source_link_is_dropped_from_the_list():
    """Dans les sources d'un agent, un lien javascript: est retiré et les vrais liens restent."""
    links = ["https://www.ot-leconquet.fr/agenda", "javascript:alert(1)"]
    assert text_rules.kept_links(links, "agent pépites") == ["https://www.ot-leconquet.fr/agenda"]
