"""
La carte suit la liste à toutes les étapes du parcours : au survol d'un élément de la liste (ville, rando, spot,
service, pépite), son nom s'affiche sur la carte et la carte se décale vers lui s'il est hors du cadre ; au clic, elle
se centre sur lui. Le survol et le centrage sont écrits une seule fois dans map-helpers.js et partagés par les étapes.
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit les fichiers JavaScript comme du texte, et le
parcours est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"


def read_js(name: str) -> str:
    """Le texte d'un fichier JavaScript du front."""
    return (JS / name).read_text()


def function_body(file_name: str, name: str) -> str:
    """Le texte d'une fonction (déclarée en tête de ligne), de sa déclaration à la fonction suivante."""
    source = read_js(file_name)
    start = source.index(f"function {name}(")
    following = re.search(r"\n(?:async )?function ", source[start + 1:])
    end = start + 1 + following.start() if following else len(source)
    return source[start:end]


def test_click_zoom_is_written_once():
    """Le zoom du clic dans la liste (14) n'est écrit qu'une fois, dans map-helpers.js, pour toutes les étapes."""
    assert "const LIST_CLICK_ZOOM = 14;" in read_js("map-helpers.js")
    for step in ["step1_city.js", "step2_hike.js", "step3_spot.js", "step4_services.js", "step5_pepites.js"]:
        assert "LIST_CLICK_ZOOM =" not in read_js(step), step


def test_hover_pans_only_when_marker_is_out_of_view():
    """Au survol, la carte ne se décale que si l'élément est hors du cadre, puis son nom s'affiche."""
    body = function_body("map-helpers.js", "showMarkerOnHover")
    assert "getBounds().contains(" in body
    assert "panTo(" in body
    assert "openTooltip()" in body


def test_click_stops_hover_pan_before_centering():
    """Au clic, le déplacement lancé par le survol est arrêté avant le centrage, qui sinon finissait ailleurs."""
    body = function_body("map-helpers.js", "centerMapOnMarker")
    assert body.index("stop()") < body.index("setView(")
    assert "LIST_CLICK_ZOOM" in body


def test_step4_uses_shared_hover_and_centering():
    """L'étape 4 (services) passe par le survol et le centrage partagés au lieu de les recopier."""
    assert "showMarkerOnHover(serviceMap" in function_body("step4_services.js", "linkCardToMarker")
    assert "centerMapOnMarker(serviceMap" in function_body("step4_services.js", "centerMapOnPoi")
