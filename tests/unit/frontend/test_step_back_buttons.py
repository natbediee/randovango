"""
Les boutons de retour des étapes du voyage, rendus par le vrai front Flask : chacun dit vers quelle étape
il mène, à l'écran (en desktop) comme pour un lecteur d'écran (aria-label).
"""
import pytest

# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

# Page de l'étape -> (adresse de l'étape d'avant, nom de cette étape d'avant).
STEP_BACK_TARGETS = {
    "/step1": ("/duration", "Accueil"),
    "/step2": ("/step1", "Ville"),
    "/step3": ("/step2", "Randonnée"),
    "/step4": ("/step3", "Spot"),
    "/step5": ("/step4", "Services"),
    "/results": ("/step5", "Pépites"),
}


def back_button_of(path):
    """Le lien de retour de la barre du bas d'une étape, de son <a> à son </a>."""
    page = load_front().test_client().get(path).get_data(as_text=True)
    end = page.index('class="mobile-nav__back step-nav__back"')
    start = page.rindex("<a ", 0, end)
    return page[start:page.index("</a>", end) + len("</a>")]


@pytest.mark.parametrize("path, target", STEP_BACK_TARGETS.items())
def test_step_back_button_names_its_destination(path, target):
    """Le bouton de retour d'une étape affiche le nom de l'étape d'avant, et y mène (avant : une flèche seule)."""
    url, name = target
    button = back_button_of(path)
    assert f'href="{url}"' in button
    assert f'<span class="step-nav__back-label">{name}</span>' in button


@pytest.mark.parametrize("path, target", STEP_BACK_TARGETS.items())
def test_step_back_button_tells_screen_readers_where_it_goes(path, target):
    """Un lecteur d'écran entend vers quelle étape mène le retour, plus seulement « Étape précédente »."""
    _, name = target
    button = back_button_of(path)
    assert "Étape précédente" not in button
    expected = "Retour à l'accueil" if name == "Accueil" else f"Retour à l'étape {name}"
    assert f'aria-label="{expected}"' in button
