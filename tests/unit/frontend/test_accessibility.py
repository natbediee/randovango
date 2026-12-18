"""
Accessibilité du front, vérifiée en lisant les fichiers comme du texte (issue #31) : le navigateur n'est pas lancé
ici (pas de Node dans la CI). L'essai avec un lecteur d'écran et au clavier se fait à la main dans une vraie page.
"""
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
STEP1_JS = FRONT / "static" / "js" / "step1_city.js"
APP_CSS = FRONT / "static" / "css" / "app.css"


def test_weather_picto_alt_is_the_french_label():
    """Le picto météo de l'étape 1 prend pour texte de remplacement son libellé français, pas le nom anglais du fichier."""
    script = STEP1_JS.read_text()
    assert 'alt="${forecast.picto_label}"' in script
    assert 'alt="${forecast.picto}"' not in script


def test_custom_duration_field_shows_its_keyboard_focus():
    """Sur l'accueil, le champ du nombre de jours, qui retire le contour du navigateur, en montre un teal quand on y arrive avec Tab."""
    css = APP_CSS.read_text()
    rule = css.split("input.duration-card__num:focus-visible {", 1)[1].split("}", 1)[0]
    assert "outline: 2px solid var(--teal)" in rule
