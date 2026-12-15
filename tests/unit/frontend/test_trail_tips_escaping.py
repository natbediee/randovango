"""
À l'étape 2, les lieux recommandés par Vany « En chemin » portent son chapeau sur la carte et montrent leur nom dans
une infobulle au survol. Ce nom vient du web : il n'entre jamais brut dans le HTML. Dans l'infobulle il passe par
escapeHtml ; sur la pastille il est posé avec setAttribute, que le navigateur ne lit pas comme du HTML.
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit les fichiers JavaScript comme du texte.
"""
import re
from pathlib import Path

JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"
STEP2_JS = JS / "step2_hike.js"
MAP_HELPERS_JS = JS / "map-helpers.js"


def trail_tip_icon_function() -> str:
    """Le corps de la fonction buildTrailTipIcon de map-helpers.js, jusqu'à l'accolade fermante en début de ligne."""
    match = re.search(r"function buildTrailTipIcon\(.*?\n\}", MAP_HELPERS_JS.read_text(), re.DOTALL)
    assert match, "buildTrailTipIcon introuvable dans map-helpers.js"
    return match.group(0)


def test_trail_tip_name_is_always_escaped_in_step2():
    """Le nom d'un lieu en chemin n'est jamais inséré brut dans le HTML de l'étape 2 (infobulle et encadré)."""
    insertions = re.findall(r"\$\{([^}]*tip\.nom\)?)\}", STEP2_JS.read_text())
    assert insertions, "aucune insertion du nom trouvée : le test ne vérifie plus rien"
    raw = [text for text in insertions if not text.startswith("escapeHtml(")]
    assert raw == []


def test_trail_tip_name_is_shown_on_hover_not_on_click():
    """Les lieux en chemin de l'étape 2 montrent leur nom au survol (infobulle), sans popup à cliquer."""
    body = re.search(r"function showTipsOnMap\(.*?\n    \}", STEP2_JS.read_text(), re.DOTALL).group(0)
    assert ".bindTooltip(" in body
    assert ".bindPopup(" not in body


def test_trail_tip_icon_shows_vany_hat_without_number():
    """La pastille d'un lieu en chemin montre le chapeau de Vany et plus de numéro."""
    body = trail_tip_icon_function()
    assert "pepite-icon" in body
    assert "number" not in body


def test_trail_tip_icon_sets_name_through_the_dom():
    """Le nom lu par le lecteur d'écran est posé avec setAttribute, jamais glissé dans un gabarit HTML."""
    body = trail_tip_icon_function()
    assert "setAttribute('aria-label', name)" in body
    assert "${" not in body
