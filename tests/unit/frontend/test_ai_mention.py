"""
Le pied de page du site dit, en une phrase, quels contenus une IA a écrits ou créés (AI Act, article 50).
Pages rendues par le vrai front Flask, comme test_duration_page.py. Le carnet PDF porte la même phrase
(tests/unit/services/test_pdf_service.py).
"""
# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front


def page(path: str) -> str:
    """Le HTML d'une page du front."""
    return load_front().test_client().get(path).get_data(as_text=True)


def test_footer_says_what_an_ai_wrote():
    """Le pied de page dit en une phrase que les textes de Vany, les résumés et ses illustrations viennent d'une IA."""
    html = page("/duration")
    assert "Textes de Vany, résumés des spots et des services, et illustrations de Vany créés avec une IA." in html


def test_how_it_works_image_names_vany_as_an_ai():
    """« Comment ça marche » : le texte de l'image de Vany, lu par un lecteur d'écran, le dit assistant IA."""
    assert 'alt="Vany, l\'assistant IA de RandoVanGo" class="hiw-vany-img"' in page("/how-it-works")


def test_home_banner_presents_vany_as_an_ai():
    """À l'accueil (page « Durée »), le titre du bandeau présente Vany comme un assistant IA, là où il se présente."""
    assert "Laisse Vany, assistant IA, composer ton voyage" in page("/duration")
