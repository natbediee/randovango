"""
Aux étapes 2 et 3, les textes des randos et des spots s'affichent comme du texte : dans la liste, les bulles et les
infobulles de la carte, ils passent par escapeHtml avant d'entrer dans le HTML, et le lien d'un spot par safeLink.
Un spot peut être saisi par un voyageur : son nom ne doit pas pouvoir s'exécuter dans la page.
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit les fichiers JavaScript, et l'affichage d'un nom
piégé est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
JS = FRONT / "static" / "js"
PAGES = FRONT / "templates" / "pages"

# Les textes qui viennent de la base, et peuvent donc contenir n'importe quoi. description_html n'y est pas :
# l'API l'a déjà échappée (spot_description_html, testée dans test_display_utils.py).
HIKE_TEXTS = r"(?:hike|selectedCity)\.(?:name|description_label|summary_label|difficulty_label|difficulty_css)"
SPOT_TEXTS = r"(?:spot\.(?:name_label|address|type|type_label|url)|s\.name)"
# Sur la carte des étapes 2 et 3 : la rando du jour et les choix des jours précédents.
MAP_TEXTS = r"(?:chosenHike\.(?:name|summary_label)|day\.(?:hike_name|spot_name))"


def read_js(name: str) -> str:
    """Le contenu d'un fichier JavaScript des pages."""
    return (JS / name).read_text()


def insertions(script: str, texts: str) -> list:
    """Chaque gabarit `${…}` qui écrit un de ces textes dans la page, avec ou sans escapeHtml."""
    # (?! \?) écarte « ${spot.address ? … : ''} » : c'est une condition, elle n'écrit pas l'adresse elle-même.
    return re.findall(r"\$\{((?:\w+\()?" + texts + r"\b(?! \?)[^}]*)\}", script)


def raw_insertions(script: str, texts: str) -> list:
    """Parmi ces gabarits, ceux qui écrivent le texte sans escapeHtml."""
    return [text for text in insertions(script, texts) if not text.startswith("escapeHtml(")]


def js_function(script: str, name: str) -> str:
    """Le code d'une fonction, jusqu'à son accolade fermante en début de ligne."""
    match = re.search(r"function " + name + r"\(.*?\n\}", script, re.DOTALL)
    assert match, f"{name} introuvable"
    return match.group(0)


def test_hike_texts_are_always_escaped_in_step2():
    """À l'étape 2, le nom, la description et les libellés d'une rando ne sont jamais insérés bruts dans la page."""
    script = read_js("step2_hike.js")
    # Le nom d'une rando : infobulle du marqueur, infobulle du tracé, liste et bulle.
    assert script.count("${escapeHtml(hike.name)}") == 4
    assert raw_insertions(script, HIKE_TEXTS) == []


def test_spot_texts_are_always_escaped_in_step3():
    """À l'étape 3, le nom, l'adresse, le type et les services d'un spot ne sont jamais insérés bruts dans la page."""
    script = read_js("step3_spot.js")
    # Le nom d'un spot : infobulle, liste et bulle ; son adresse : liste et bulle.
    assert script.count("${escapeHtml(spot.name_label)}") == 3
    assert script.count("${escapeHtml(spot.address)}") == 2
    assert raw_insertions(script, SPOT_TEXTS) == []


def test_hikes_and_spots_already_on_the_map_are_escaped():
    """La rando du jour et les choix des jours précédents, montrés sur la carte, ont aussi leur nom échappé."""
    script = read_js("map-helpers.js")
    assert len(insertions(script, MAP_TEXTS)) == 4
    assert raw_insertions(script, MAP_TEXTS) == []


def test_spot_link_goes_through_safe_link():
    """Le lien « Voir plus de détails » d'un spot passe par safeLink, et n'est pas montré s'il est refusé."""
    script = read_js("step3_spot.js")
    assert "const sourceLink = safeLink(spot.url);" in script
    assert re.findall(r'href="\$\{(.*?)\}"', script) == ["sourceLink"]


def test_safe_link_only_accepts_web_links():
    """safeLink n'accepte qu'un lien en http ou https, qu'elle échappe : « javascript: » ne devient jamais un lien."""
    body = js_function(read_js("map-helpers.js"), "safeLink")
    assert r"/^https?:\/\//.test(url || '') ? escapeHtml(url) : null" in body


def test_escape_html_also_escapes_quotes():
    """escapeHtml échappe aussi guillemets et apostrophes : sans cela, un lien avec un guillemet sortait de son href."""
    body = js_function(read_js("map-helpers.js"), "escapeHtml")
    assert """.replace(/"/g, '&quot;')""" in body
    assert """.replace(/'/g, '&#39;')""" in body


def test_pages_load_escape_html_before_their_script():
    """Les pages des étapes 2 et 3 chargent map-helpers.js (escapeHtml, safeLink) avant leur propre script."""
    for page_name, script in (("step2_hike.html", "js/step2_hike.js"), ("step3_spot.html", "js/step3_spot.js")):
        page = (PAGES / page_name).read_text()
        assert page.index("js/map-helpers.js") < page.index(script)
