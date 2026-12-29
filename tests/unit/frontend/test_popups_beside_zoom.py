"""
Les bulles de la carte s'ouvrent à côté des boutons de zoom, aux étapes 1 à 5 et dans le carnet. Avant, les boutons
+ et − cachaient le début du nom, du type et de l'adresse. Le navigateur n'est pas lancé ici (pas de Node dans la CI) :
on lit les fichiers JavaScript, et l'affichage est essayé à la main dans une vraie page.
"""
from pathlib import Path

import pytest

JS_DIR = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"
MAP_HELPERS = (JS_DIR / "map-helpers.js").read_text()
MAP_PAGES = ["step1_city.js", "step2_hike.js", "step3_spot.js", "step4_services.js", "step5_pepites.js", "results.js"]


def helper_body(name: str) -> str:
    """Le texte d'une fonction de map-helpers.js, de sa déclaration à son accolade fermante en début de ligne."""
    start = MAP_HELPERS.index(f"function {name}(")
    return MAP_HELPERS[start:MAP_HELPERS.index("\n}", start)]


def test_popup_leaves_room_for_the_zoom_buttons():
    """Une bulle laisse 50 px à gauche pour les boutons de zoom, sur téléphone comme sur ordinateur."""
    assert "const POPUP_ROOM_FOR_ZOOM = { autoPanPaddingTopLeft: [50, 5] };" in MAP_HELPERS
    assert "const NARROW_POPUP = { ...POPUP_ROOM_FOR_ZOOM, maxWidth: 230 };" in MAP_HELPERS


def test_popup_is_narrower_on_phones_only():
    """La largeur n'est limitée que sur un petit écran ou un écran tactile : sur ordinateur, elle ne change pas."""
    assert "matchMedia('(max-width: 768px), (pointer: coarse)')" in helper_body("isPhoneScreen")
    body = helper_body("keepPopupsBesideZoom")
    assert "L.Popup.mergeOptions(isPhoneScreen() ? NARROW_POPUP : POPUP_ROOM_FOR_ZOOM);" in body


def test_map_can_move_far_enough_to_show_a_popup():
    """La carte peut se décaler assez pour montrer la bulle d'une ville du bord, comme Ouessant."""
    assert "function getCityBoundsOptions(padDegrees = 8)" in MAP_HELPERS


def test_setting_is_applied_before_the_map_is_created():
    """Le réglage est posé avant la carte : une bulle créée plus tôt garderait l'ancienne présentation."""
    body = helper_body("createStepMap")
    assert body.index("keepPopupsBesideZoom();") < body.index("L.map(")


@pytest.mark.parametrize("page", MAP_PAGES)
def test_every_page_uses_the_shared_map(page):
    """Chaque étape et le carnet créent leur carte avec createStepMap : leurs bulles ont donc le réglage commun."""
    source = (JS_DIR / page).read_text()
    assert "await createStepMap(" in source
    assert "L.map(" not in source
    assert "autoPanPaddingTopLeft" not in source
