"""
L'entrée de la supervision mène à l'Accueil (issue #394) : il dit ce qui est à relancer, à décider, et ce qui a
tourné. Avant lui, on entrait par le Bilan (carte #186). Rendu par le vrai front Flask, comme test_free_limit_page.py.
"""
from tests.unit.frontend.test_free_limit_page import load_front


def test_the_supervision_button_opens_the_home():
    """Le bouton « Supervision » du tableau de bord contributeur ouvre l'Accueil de la supervision."""
    page = load_front().test_client().get("/contributor").get_data(as_text=True)
    assert 'href="/supervision/accueil" class="btn btn--dark btn--sm" data-admin-only' in page


def test_the_supervision_address_of_the_app_is_the_home():
    """L'adresse « supervision » que connaissent les scripts de l'appli (APP_URLS) est celle de l'Accueil."""
    page = load_front().test_client().get("/contributor").get_data(as_text=True)
    assert 'supervision: "/supervision/accueil"' in page


def test_the_spots_page_keeps_its_own_address():
    """La page des spots à trancher garde son adresse dans APP_URLS, pour les tuiles et les liens qui y mènent."""
    page = load_front().test_client().get("/contributor").get_data(as_text=True)
    assert 'supervisionSpots: "/supervision"' in page
