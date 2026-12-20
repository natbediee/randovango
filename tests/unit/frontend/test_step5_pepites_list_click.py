"""
À l'étape 5, la liste des pépites suit la carte comme celle des services de l'étape 4 : au survol d'une idée, son nom
s'affiche sur la carte, qui se décale si l'idée est hors du cadre ; un clic sur l'idée, ou sur « Ajouter » / « Retirer »,
centre la carte sur elle au zoom 14. Le bouton « Voir » disparaît. Le navigateur n'est pas lancé ici (pas de Node dans
la CI) : on lit le fichier JavaScript, et le parcours est essayé à la main dans une vraie page.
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


def test_view_button_is_gone():
    """La fiche d'une pépite n'a plus de bouton « Voir » ; elle porte l'id de l'idée pour la relier à son marqueur."""
    card = function_body("ideaCard")
    assert "</i> Voir" not in card
    assert 'data-idea-id="${idea.id}"' in card


def test_idea_name_on_map_is_escaped():
    """Le nom d'une pépite affiché au survol sur la carte passe par escapeHtml : il vient du web."""
    assert "const tipHtml = `<span class=\"map-tip__name\">${escapeHtml(idea.nom)}</span>`;" in function_body("drawMap")


def test_cards_are_linked_after_each_render():
    """Après chaque affichage (liste et marqueurs refaits), les fiches sont reliées de nouveau à la carte."""
    body = function_body("renderPepites")
    assert body.index("drawMap(state, ideas);") < body.index("linkIdeaCardsToMap();")


def test_hover_and_click_follow_the_list():
    """Le survol d'une pépite montre son nom (carte décalée si besoin) ; le clic, hors boutons et liens, la centre."""
    body = function_body("linkIdeaCardsToMap")
    assert "showMarkerOnHover(pepitesMap, marker)" in body
    assert "if (event.target.closest('button, a')) return;" in body
    assert "showIdeaOnMap(ideaId)" in body
    assert "centerMapOnMarker(pepitesMap, marker);" in function_body("showIdeaOnMap")


def test_add_button_centers_map():
    """« Ajouter » ou « Retirer » centre la carte sur l'idée, une fois la liste et les marqueurs refaits."""
    body = function_body("setAdded")
    assert body.index("renderPepites(") < body.index("centerMapOnMarker(pepitesMap, marker);")
