"""
À l'étape 3, la voyageuse peut revenir à « autre hébergement » après avoir choisi un spot (issue #245). Avant, choisir
un spot cachait le bouton « Autre hébergement » de la barre du bas, et il ne revenait pas en rouvrant l'étape : il
fallait recommencer le voyage (essai du 15 novembre 2026 à Plougonvelin). Le navigateur n'est pas lancé ici (pas de
Node dans la CI) : on lit le fichier JavaScript, et le parcours est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

STEP3_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "step3_spot.js"


def function_body(name: str) -> str:
    """Le texte d'une fonction de step3_spot.js, de sa déclaration à la suivante."""
    source = STEP3_JS.read_text()
    start = source.index(f"function {name}(")
    following = re.search(r"\n(?:async )?function ", source[start + 1:])
    end = start + 1 + following.start() if following else len(source)
    return source[start:end]


def page_load_code() -> str:
    """Le code lancé au chargement de la page (le gestionnaire DOMContentLoaded)."""
    source = STEP3_JS.read_text()
    start = source.index("document.addEventListener('DOMContentLoaded'")
    end = source.index("\n});", start)
    return source[start:end]


def test_choosing_a_spot_keeps_the_other_lodging_button():
    """Choisir un spot montre « Étape suivante » sans cacher « Autre hébergement » (cas de Plougonvelin, issue #245)."""
    code = function_body("revealNextStep")
    assert "showNextOrSkip(" not in code
    assert "nextStepBtn" in code


def test_the_page_never_hides_the_other_lodging_button():
    """Aucune fonction de l'étape 3 ne cache le bouton « Autre hébergement » : il reste choisissable à tout moment."""
    # showNextOrSkip (map-helpers.js) cache le bouton pour passer l'étape dès qu'un choix est fait.
    assert "showNextOrSkip(" not in STEP3_JS.read_text()


def test_choosing_other_lodging_clears_the_spot_of_the_day():
    """« Autre hébergement » retire « Sélectionné » sur la liste et la carte, et efface le spot du jour en base."""
    code = function_body("skipSpot")
    assert "updateSpotSelectionUI(null)" in code
    assert "spot_id: null" in code
    assert "localStorage.setItem('selectedSpot', 'autre_hebergement')" in code


def test_reopening_after_other_lodging_shows_that_choice():
    """Rouverte après « autre hébergement », l'étape 3 marque ce bouton choisi et laisse continuer vers les services."""
    assert "=== 'autre_hebergement') showOtherLodgingChosen()" in page_load_code()
    code = function_body("showOtherLodgingChosen")
    assert "markOtherLodgingButton(true)" in code
    assert "nextStepBtn" in code


def test_choosing_a_spot_unmarks_other_lodging():
    """Un spot choisi après « autre hébergement » retire la marque du bouton : la page ne montre qu'un seul choix."""
    assert "markOtherLodgingButton(false)" in function_body("revealNextStep")
    marking = function_body("markOtherLodgingButton")
    assert "classList.toggle('btn-selected', isChosen)" in marking
