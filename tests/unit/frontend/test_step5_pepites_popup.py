"""
À l'étape 5, la bulle d'une pépite sur la carte permet de l'ajouter à la journée ou de l'en retirer, et mène à elle dans
la liste (« Détail »), comme la bulle d'un service à l'étape 4. Avant, elle ne montrait que du texte. Le navigateur
n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier JavaScript, et le parcours est essayé à la main dans
une vraie page.
"""
import re
from pathlib import Path

STEP5_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "step5_pepites.js"


def function_body(name: str) -> str:
    """Le texte d'une fonction de step5_pepites.js, de sa déclaration à la fonction suivante."""
    source = STEP5_JS.read_text()
    start = source.index(f"function {name}(")
    following = re.search(r"\n(?:async )?function ", source[start + 1:])
    end = start + 1 + following.start() if following else len(source)
    return source[start:end]


def test_popup_offers_detail_and_add_or_remove():
    """La bulle d'une pépite a un bouton « Détail » et un bouton « Ajouter », qui devient « Retirer »."""
    popup = function_body("buildIdeaPopupContent")
    assert 'onclick="showIdeaDetail(${idea.id})">Détail</button>' in popup
    assert 'onclick="setAdded(${idea.id}, ${!idea.added})"' in popup
    assert "${idea.added ? 'Retirer' : 'Ajouter'}" in popup
    assert ".bindPopup(buildIdeaPopupContent(idea), POPUP_BESIDE_ZOOM)" in function_body("drawMap")


def test_popup_texts_are_escaped():
    """Le nom et les informations d'une pépite s'affichent en texte dans la bulle : ils viennent du web."""
    popup = function_body("buildIdeaPopupContent")
    assert "${escapeHtml(idea.nom)}" in popup
    assert "${escapeHtml(idea.meta_label)}" in popup
    assert "${idea.nom}" not in popup
    assert "${idea.meta_label}" not in popup


def test_open_popup_is_reopened_after_redraw():
    """La bulle ouverte est retenue avant que les marqueurs soient refaits, puis rouverte sur le nouveau marqueur."""
    body = function_body("renderPepites")
    remembered = body.index("const openIdeaId = ideaIdWithOpenPopup();")
    redrawn = body.index("drawMap(state, ideas);")
    reopened = body.index("markersByIdea[openIdeaId].openPopup();")
    assert remembered < redrawn < reopened


def test_map_stays_still_when_popup_is_open():
    """« Ajouter » dans la bulle ne déplace pas la carte : elle ne se centre que si la bulle de la pépite est fermée."""
    body = function_body("setAdded")
    assert body.index("!marker.isPopupOpen()") < body.index("centerMapOnMarker(pepitesMap, marker);")


def test_detail_shows_the_idea_in_the_list():
    """« Détail » fait défiler la page jusqu'à la pépite dans la liste et l'encadre."""
    body = function_body("showIdeaDetail")
    assert "card.scrollIntoView(" in body
    assert "card.classList.add('highlight-flash', 'highlight-frame');" in body


def test_trail_tips_have_no_button():
    """Les lieux « En chemin sur ta rando » restent de simples repères : leur bulle n'a pas de bouton."""
    trail_tips = function_body("drawMap").split("state.trail_tips")[1]
    assert "En chemin sur ta rando" in trail_tips
    assert "<button" not in trail_tips
    assert "buildIdeaPopupContent" not in trail_tips
