"""
Dans le carnet en ligne, les textes venus de la base s'affichent comme du texte : la ville du tableau et les bulles de
la carte passent par escapeHtml dans la page. Les cellules Rando, Spot et Services arrivent déjà échappées de l'API
(result_day_display, testée dans test_display_utils.py).
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier JavaScript, et l'affichage d'un nom
piégé est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
RESULTS_JS = FRONT / "static" / "js" / "results.js"
RESULTS_HTML = FRONT / "templates" / "pages" / "results.html"

# Les textes qui viennent de la base, et peuvent donc contenir n'importe quoi.
DATABASE_TEXTS = r"(?:day\.(?:city_name|hike_name|spot_name|spot_address)|poi\.(?:name|service_type|address)|pepite\.nom)"


def test_database_texts_are_always_escaped_in_the_booklet_page():
    """Dans le carnet, la ville et les noms et adresses des bulles ne sont jamais insérés bruts dans la page."""
    # (?! \?) écarte « ${poi.address ? … : ''} » : c'est une condition, elle n'écrit pas l'adresse elle-même.
    insertions = re.findall(r"\$\{((?:\w+\()?" + DATABASE_TEXTS + r"\b(?! \?)[^}]*)\}", RESULTS_JS.read_text())
    # Tableau : la ville (1). Bulles : rando (1), spot (2), pépite (1), service (3).
    assert len(insertions) == 8
    assert [text for text in insertions if not text.startswith("escapeHtml(")] == []


def test_table_cells_prepared_by_the_api_are_not_escaped_twice():
    """Les cellules mises en forme par l'API sont insérées telles quelles : sinon le voyageur lirait « <br> »."""
    script = RESULTS_JS.read_text()
    for field in ("activity_html", "accommodation_html", "services_html"):
        assert "${day.display." + field + "}" in script


def test_booklet_page_loads_escape_html_before_its_script():
    """La page du carnet charge map-helpers.js (où vit escapeHtml) avant results.js."""
    page = RESULTS_HTML.read_text()
    assert page.index("js/map-helpers.js") < page.index("js/results.js")
