"""
Le bandeau du séjour en haut des pages du parcours montre la boucle jour par jour, constat d'un test entre amis :
en mobile, une barre « Étape x/6 » faisait croire à un parcours unique, sans dire quel jour on composait.
Le serveur rend la trame (étape du jour, barre de 5 segments) ; le jour courant et les pastilles des jours viennent
du navigateur (common.js) : ils sont vérifiés à la main dans une vraie page.
"""
import re

import pytest

# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

# Les cinq étapes d'une journée, avec leur adresse et leur nom dans le bandeau mobile.
DAY_STEPS = [
    ("/step1", 1, "Ville"),
    ("/step2", 2, "Randonnée"),
    ("/step3", 3, "Spot"),
    ("/step4", 4, "Services"),
    ("/step5", 5, "Pépites"),
]


def page_html(path):
    """Le HTML d'une page du parcours."""
    return load_front().test_client().get(path).get_data(as_text=True)


def mobile_band(path):
    """Le bloc du bandeau mobile dans une page du parcours."""
    html = page_html(path)
    start = html.index('<div class="stepper-mobile"')
    return html[start:html.index("</header>", start)]


@pytest.mark.parametrize("path, step, name", DAY_STEPS)
def test_mobile_band_names_the_day_and_its_step(path, step, name):
    """À chaque étape, le bandeau mobile annonce le jour (réécrit par le navigateur) et l'étape sur cinq, pas sur six."""
    band = mobile_band(path)
    assert f"<span data-stepper-day>Jour 1</span> · Étape {step}/5 · {name}" in band


@pytest.mark.parametrize("path, step, name", DAY_STEPS)
def test_mobile_bar_counts_the_five_steps_of_the_day(path, step, name):
    """La barre mobile a cinq segments, ceux de la journée : le carnet n'en est plus un sixième."""
    band = mobile_band(path)
    assert len(re.findall(r'class="stepper-mobile__seg', band)) == 5
    assert len(re.findall(r'class="stepper-mobile__seg is-done"', band)) == step


def test_mobile_band_has_room_for_the_day_dots():
    """Le bandeau mobile porte l'emplacement des pastilles des jours et du carnet, que le navigateur remplit."""
    assert "data-stepper-days" in mobile_band("/step2")


def test_mobile_band_on_the_book_has_no_step_bar():
    """Sur le carnet, le bandeau mobile ne montre pas de barre d'étapes : il dit combien de jours sont composés."""
    band = mobile_band("/results")
    assert "<span data-stepper-book>Carnet</span>" in band
    assert "stepper-mobile__seg" not in band
    assert "data-stepper-day>" not in band


def test_mobile_band_is_readable_by_screen_readers():
    """Le bandeau mobile n'est plus caché aux lecteurs d'écran : il dit où en est le voyage."""
    band = mobile_band("/step3")
    assert 'aria-label="Progression du voyage"' in band
    assert 'aria-hidden="true"' not in band.split(">", 1)[0]
