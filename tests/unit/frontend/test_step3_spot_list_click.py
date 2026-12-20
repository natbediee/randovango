"""
À l'étape 3, un clic sur un spot de la liste, ou sur son bouton « Choisir », centre la carte sur lui au zoom 14,
comme pour les services de l'étape 4. Le lien « Voir plus de détails ↗ » vers la source du spot reste ; le bouton
« Carte » prévu pour un spot sans lien est retiré (aucun spot sans lien, 0 sur 1469 le 14 novembre 2026). Le
navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier JavaScript, et le parcours est essayé à la
main dans une vraie page.
"""
import re
from pathlib import Path

STEP3_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "step3_spot.js"


def function_body(name: str) -> str:
    """Le texte d'une fonction de step3_spot.js, de sa déclaration à la fonction suivante."""
    source = STEP3_JS.read_text()
    start = source.index(f"function {name}(")
    following = re.search(r"\n(?:async )?function ", source[start + 1:])
    end = start + 1 + following.start() if following else len(source)
    return source[start:end]


def test_map_button_is_gone_and_source_link_stays():
    """Le bouton « Carte » a disparu de la carte d'un spot ; le lien « Voir plus de détails ↗ » reste."""
    card = function_body("createSpotCard")
    assert "</i> Carte" not in card
    assert "Voir plus de détails ↗" in card


def test_click_on_spot_centers_map():
    """Un clic sur le spot, hors de ses boutons et liens, centre la carte sur lui et ouvre sa bulle."""
    card = function_body("createSpotCard")
    assert "if (event.target.closest('button, a')) return;" in card
    assert "showSpotOnMap(spot.id);" in card
    body = function_body("showSpotOnMap")
    assert "centerMapOnMarker(spotMap, markerData.marker);" in body
    assert "openPopup()" in body


def test_choose_button_centers_map():
    """Le bouton « Choisir » d'un spot centre aussi la carte sur lui, avant de fermer sa bulle."""
    body = function_body("selectSpot")
    assert "centerMapOnMarker(spotMap, markerData.marker);" in body


def test_hovered_spot_uses_shared_hover():
    """Au survol d'un spot de la liste, son aperçu s'affiche et la carte se décale s'il est hors du cadre."""
    assert "showMarkerOnHover(spotMap, markerData.marker);" in function_body("createSpotCard")
