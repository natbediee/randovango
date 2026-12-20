"""
L'en-tête des pages hors du parcours du voyage (connexion contributeur, accès à Vany, limite de l'offre
gratuite), rendu par le vrai front Flask : plus de « ← Retour » sans destination, le logo suffit.
"""
import pytest

# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

PAGES_OUTSIDE_THE_TRIP = ["/contributor/login", "/unlock-vany", "/limite-gratuite"]


def header_of(path):
    """Le HTML de l'en-tête d'une page du front, sans le contenu de la page."""
    page = load_front().test_client().get(path).get_data(as_text=True)
    start = page.index('<header class="rvg-header')
    return page[start:page.index("</header>", start)]


@pytest.mark.parametrize("path", PAGES_OUTSIDE_THE_TRIP)
def test_header_has_no_back_link_without_destination(path):
    """L'en-tête n'affiche plus « ← Retour », qui ne disait pas où il menait (constat sur la connexion contributeur)."""
    header = header_of(path)
    assert "Retour" not in header
    assert "rvg-back" not in header


@pytest.mark.parametrize("path", PAGES_OUTSIDE_THE_TRIP)
def test_header_logo_still_leads_home(path):
    """Sans le « Retour », le logo de l'en-tête ramène toujours le visiteur à l'accueil."""
    assert 'href="/duration" class="rvg-logo' in header_of(path)
