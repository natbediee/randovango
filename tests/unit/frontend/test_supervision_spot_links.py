"""
Dans la supervision, page Modifier, la fiche d'un spot mène à sa source et à Google Maps. L'administratrice relit la
source avant de décider : « Fiche du spot » doit se voir autant que « Voir sur Google Maps ».
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier JavaScript comme du texte.
"""
import re
from pathlib import Path

MODIFIER_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "supervision_modifier.js"


def link_tag(label: str) -> str:
    """La balise <a …> qui précède ce libellé dans la fiche d'un spot."""
    match = re.search(r"(<a [^>]*>)" + re.escape(label), MODIFIER_JS.read_text())
    assert match, f"lien « {label} » introuvable"
    return match.group(1)


def test_spot_source_link_is_a_button_like_google_maps():
    """« Fiche du spot » est un bouton du même style que « Voir sur Google Maps » (avant : un petit lien peu visible)."""
    for label in ("Fiche du spot ↗", "Voir sur Google Maps ↗"):
        assert 'class="btn btn--outline btn--sm"' in link_tag(label)


def test_spot_without_a_valid_link_shows_no_source_button():
    """Un spot sans lien valable (safeLink rend null) ne montre pas le bouton « Fiche du spot »."""
    script = MODIFIER_JS.read_text()
    assert "const link = safeLink(card.url);" in script
    assert re.search(r"\$\{link \? `<a [^`]*Fiche du spot ↗</a>` : ''\}", script)
