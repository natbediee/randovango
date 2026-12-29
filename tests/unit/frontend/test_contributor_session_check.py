"""
L'espace contributeur et « Ajouter une randonnée » vérifient la connexion du compte dès l'ouverture (issue #602).
Avant, ils regardaient seulement si un nom était noté dans le navigateur, et ce nom y reste quand la connexion a
pris fin. Le bandeau lui-même s'affiche dans le navigateur : il est vérifié à la main dans une vraie page. Ici, on
s'assure que les deux pages portent le repère et le script qui font la vérification, et que le script la demande.
"""
from pathlib import Path

import pytest

# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

SCRIPTS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"


def function_body(script, name):
    """Le texte d'une fonction d'un script : de son nom jusqu'à l'accolade qui la ferme, au même retrait."""
    text = (SCRIPTS / script).read_text(encoding="utf-8")
    start = text.index(f"function {name}(")
    return text[start:text.index("\n  }\n", start)]


@pytest.mark.parametrize("path, marker", [
    ("/contributor", "data-contrib-dashboard"),
    ("/contributor/add-hike", "data-add-hike"),
])
def test_contributor_pages_load_the_session_check(path, marker):
    """Les deux pages du contributeur portent leur repère et chargent le script qui vérifie la connexion."""
    page = load_front().test_client().get(path).get_data(as_text=True)
    assert marker in page
    assert "js/contrib.js" in page


@pytest.mark.parametrize("function", ["initDashboardGuard", "initAddHike"])
def test_both_pages_check_the_session_when_they_open(function):
    """À l'ouverture, les deux pages passent par la même garde, qui demande à l'API si la connexion tient toujours."""
    assert "guardContributorPage()" in function_body("contrib.js", function)
    assert "window.RVG.checkAccountSession()" in function_body("contrib.js", "guardContributorPage")


def test_session_check_does_not_take_a_guest_for_an_account():
    """Une réponse 200 donnée à un invité ne vaut pas connexion : la page tente le renouvellement, sinon elle dit que la connexion a pris fin."""
    check = function_body("common.js", "checkAccountSession")
    assert "/api/auth/me" in check
    assert ".account" in check
    assert "if (!await refreshAccountSession()) endAccountSession();" in check
