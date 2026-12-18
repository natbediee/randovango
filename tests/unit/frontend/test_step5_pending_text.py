"""
À l'étape 5, l'encadré d'attente sous les pépites dit que Vany cherche d'autres idées en plus quand des idées sont déjà
affichées, et où il cherche : autour du spot, ou autour du centre de la commune sans spot (issue #253). Avant, sous des
idées déjà affichées, « Vany cherche ce qui se passe pendant ton séjour… » laissait croire que Vany n'avait encore rien
trouvé (essai du 15 novembre 2026). Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier
JavaScript, et l'encadré est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

STEP5_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "step5_pepites.js"


def function_body(name: str) -> str:
    """Le texte d'une fonction de step5_pepites.js, de sa déclaration à la suivante."""
    source = STEP5_JS.read_text()
    start = source.index(f"function {name}(")
    following = re.search(r"\n(?:async )?function ", source[start + 1:])
    end = start + 1 + following.start() if following else len(source)
    return source[start:end]


def test_pending_box_counts_every_shown_idea():
    """L'encadré compte toutes les idées affichées, pas seulement celles du séjour : une idée « en toute saison » suffit."""
    code = function_body("renderPepites")
    assert "sejourPendingHtml(ideas.length, state.reference)" in code


def test_pending_box_says_more_ideas_where_vany_searches():
    """Avec des idées affichées, l'encadré dit que Vany cherche encore d'autres idées, suivi de l'endroit où il cherche."""
    code = function_body("sejourPendingHtml")
    assert "Vany cherche encore d'autres idées${escapeHtml(around)}…" in code
    # Le libellé vient de l'API : « autour du spot … » ou « autour du centre de … » (issue #231).
    assert "reference.label" in code


def test_pending_box_keeps_the_waiting_text_without_ideas():
    """Sans aucune idée affichée, l'encadré garde le texte d'attente d'origine."""
    code = function_body("sejourPendingHtml")
    assert "shownCount === 0" in code
    assert "'Vany cherche ce qui se passe pendant ton séjour…'" in code
