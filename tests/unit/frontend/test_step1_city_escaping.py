"""
À l'étape 1, le nom et le département d'une ville s'affichent comme du texte (issue #368) : dans l'infobulle de la
carte, la liste des villes proches et les suggestions de la recherche, ils passent par escapeHtml avant d'entrer dans
le HTML. Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier JavaScript, et l'affichage
d'un nom piégé est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
STEP1_JS = FRONT / "static" / "js" / "step1_city.js"
STEP1_HTML = FRONT / "templates" / "pages" / "step1_city.html"


def city_text_insertions() -> list:
    """Chaque insertion du nom ou du département d'une ville dans un gabarit `${…}` de step1_city.js."""
    return re.findall(r"\$\{([^}]*\.(?:name|dept)\)?)\}", STEP1_JS.read_text())


def test_city_name_and_department_are_always_escaped():
    """Le nom et le département d'une ville ne sont jamais insérés bruts dans le HTML de l'étape 1."""
    insertions = city_text_insertions()
    raw = [text for text in insertions if not text.startswith("escapeHtml(")]
    assert raw == []


def test_the_four_places_are_escaped():
    """Les trois endroits de l'issue (infobulle et popup de la carte, villes à côté de la carte, suggestions) échappent nom et département."""
    # 4 gabarits (infobulle, popup, villes à côté de la carte, suggestions) × 2 textes (nom,
    # département), plus le nom de la commune absente de l'application, dans la phrase des villes voisines et
    # dans leur distance (« à 4 km de Collioure »).
    assert len(city_text_insertions()) == 10


def test_step1_page_loads_escape_html_before_its_script():
    """La page de l'étape 1 charge map-helpers.js (où vit escapeHtml) avant step1_city.js."""
    page = STEP1_HTML.read_text()
    assert page.index("js/map-helpers.js") < page.index("js/step1_city.js")
