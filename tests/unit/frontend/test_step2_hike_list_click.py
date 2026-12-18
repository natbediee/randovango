"""
À l'étape 2, un clic sur une randonnée de la liste centre la carte sur son départ au zoom 14 et ouvre sa bulle, comme
pour les services de l'étape 4 : le bouton « Voir » disparaît. Les lieux en chemin de Vany (son chapeau sur la carte,
leur nom au survol) restent montrés pour la rando cliquée. Le navigateur n'est pas lancé ici (pas de Node dans la CI) :
on lit le fichier JavaScript, et le parcours est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

STEP2_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "step2_hike.js"


def inner_function(name: str) -> str:
    """Le texte d'une fonction de step2_hike.js, de sa déclaration à la fonction suivante."""
    source = STEP2_JS.read_text()
    start = source.index(f"function {name}(")
    following = re.search(r"\n\s*(?:window\.\w+ = )?(?:async )?function ", source[start + 1:])
    return source[start:start + 1 + following.start()]


def test_view_button_is_gone():
    """La liste des randos n'a plus de bouton « Voir » : le clic sur la rando le remplace."""
    source = STEP2_JS.read_text()
    assert "</i> Voir" not in source
    assert "window.showHikingMap" not in source


def test_click_on_hike_centers_map():
    """Un clic sur la rando, hors de ses boutons et liens, centre la carte sur elle."""
    source = STEP2_JS.read_text()
    assert "if (event.target.closest('button, a, summary')) return;" in source
    assert "showHikingMap(hike.id);" in source


def test_shown_hike_keeps_vany_tips_and_opens_bubble():
    """La rando cliquée garde ses lieux en chemin sur la carte, est centrée au zoom partagé et ouvre sa bulle."""
    body = inner_function("showHikingMap")
    assert "viewedHikeId = hikeId;" in body
    assert "showTipsOnMap(hikeId);" in body
    assert "centerMapOnMarker(hikeMap, markerData.marker);" in body
    assert "openPopup()" in body


def test_choose_button_centers_with_shared_zoom():
    """Le bouton « Choisir » centre la carte sur la rando choisie avec le centrage partagé (zoom 14)."""
    source = STEP2_JS.read_text()
    start = source.index("window.selectHiking = function")
    end = source.index("window.skipHike", start)
    assert "centerMapOnMarker(hikeMap, selectedMarkerData.marker);" in source[start:end]


def test_hovered_hike_uses_shared_hover():
    """Au survol d'une rando de la liste, son aperçu s'affiche et la carte se décale si elle est hors du cadre."""
    assert "showMarkerOnHover(hikeMap, marker);" in STEP2_JS.read_text()
