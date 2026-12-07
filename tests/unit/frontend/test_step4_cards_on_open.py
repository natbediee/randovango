"""
À l'étape 4, les cartes de la liste d'une catégorie de services ne sont construites qu'à l'ouverture de cette
catégorie. Construites toutes au chargement, elles mettaient plus de 1 000 éléments dans la page, et l'étape 4 avait D
à l'EcoIndex (mesure du 15 novembre 2026). Les marqueurs, eux, sont tous posés au chargement : la vue tuiles montre
tous les services sur la carte. Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier
JavaScript, et le parcours est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
STEP4_JS = FRONT / "static" / "js" / "step4_services.js"


def function_body(name: str) -> str:
    """Le texte d'une fonction de step4_services.js, de sa déclaration à la suivante."""
    source = STEP4_JS.read_text()
    start = source.index(f"function {name}(")
    following = re.search(r"\n(?:async )?function ", source[start + 1:])
    end = start + 1 + following.start() if following else len(source)
    return source[start:end]


def page_load_code() -> str:
    """Le code lancé au chargement de la page (le gestionnaire DOMContentLoaded)."""
    source = STEP4_JS.read_text()
    start = source.index("document.addEventListener('DOMContentLoaded'")
    end = source.index("\n});", start)
    return source[start:end]


def test_page_load_places_markers_but_no_cards():
    """Au chargement de l'étape 4, les marqueurs de toutes les catégories sont posés, mais aucune carte de liste."""
    code = page_load_code()
    assert "addCategoryMarkers(" in code
    assert "renderCategoryCards(" not in code


def test_cards_are_built_when_a_category_opens():
    """Ouvrir une catégorie construit ses cartes, avant d'afficher sa liste."""
    code = function_body("openCategory")
    assert code.index("renderCategoryCards(category)") < code.index("serviceSublistView")


def test_cards_are_built_only_once_per_category():
    """Rouvrir une catégorie ne reconstruit pas ses cartes : une marque sur la grille l'en empêche."""
    code = function_body("renderCategoryCards")
    assert "grid.dataset.built) return" in code
    assert "grid.dataset.built = 'true'" in code


def test_cards_are_only_built_from_open_category():
    """Seule l'ouverture d'une catégorie appelle la construction des cartes (le détail d'un marqueur passe par elle)."""
    source = STEP4_JS.read_text()
    calls = re.findall(r"renderCategoryCards\(category\)", source)
    assert len(calls) == 1
    assert "openCategory(md.category)" in function_body("showPoiDetail")


def test_each_card_stays_linked_to_its_marker():
    """Chaque carte construite est reliée à son marqueur (survol et clic sur la carte)."""
    assert "linkCardToMarker(card, poi.id)" in function_body("renderCategoryCards")
    link = function_body("linkCardToMarker")
    assert "mouseenter" in link and "click" in link
