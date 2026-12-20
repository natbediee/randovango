"""
La page « Durée » propose de reprendre le voyage en cours (issue #262), rendue par le vrai front Flask,
comme test_free_limit_page.py. Le choix lui-même (afficher l'encadré, oublier le voyage) se fait dans le
navigateur (step_duration.js, trip_resume.js) : il est vérifié à la main dans une vraie page.
"""
# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front


def duration_page():
    """Le HTML de la page « Durée »."""
    return load_front().test_client().get("/duration").get_data(as_text=True)


def test_duration_page_offers_to_resume_or_start_a_new_trip():
    """La page « Durée » porte les deux choix : reprendre le voyage en cours ou en commencer un nouveau."""
    page = duration_page()
    assert "Ton voyage est en cours" in page
    assert "Reprendre mon voyage" in page
    assert "Commencer un nouveau voyage" in page


def test_resume_box_is_hidden_until_a_trip_is_found():
    """L'encadré est caché au départ : un voyageur sans voyage en cours ne voit que le choix de la durée."""
    assert 'id="tripResume" hidden' in duration_page()


def test_duration_page_loads_the_trip_helpers_before_its_script():
    """trip_resume.js est chargé avant step_duration.js, qui s'en sert dès l'ouverture de la page."""
    page = duration_page()
    assert page.index("js/trip_resume.js") < page.index("js/step_duration.js")


def test_custom_duration_offers_seven_days_at_most():
    """La case « Personnalisée » propose de 1 à 7 jours, la durée d'un séjour gratuit (issue #263) ; avant, elle allait à 30."""
    page = duration_page()
    assert 'id="customDays" class="duration-card__num" min="1" max="7"' in page


def test_longer_trip_link_leads_to_the_offer():
    """Sous les durées, « Plus de 7 jours ? » mène à la page de l'offre qui annonce les séjours plus longs (issue #263)."""
    assert '<a href="/limite-gratuite?reason=duration">Plus de 7 jours ?</a>' in duration_page()


def test_fixed_durations_are_buttons_reached_with_tab():
    """Les durées 1, 2, 3 et 7 jours sont des boutons : Tab les atteint, Entrée ou Espace les choisit (issue #580, essai au clavier du 20 décembre)."""
    page = duration_page()
    for days in ("1", "2", "3", "7"):
        assert f'<button type="button" class="duration-card pick" data-days="{days}" aria-pressed="false">' in page
    assert '<div class="duration-card pick" data-days="1">' not in page


def test_durations_are_announced_as_one_named_group():
    """Le lecteur d'écran annonce les durées comme un groupe nommé par la question « Combien de jours pars-tu ? » (issue #580)."""
    page = duration_page()
    assert 'id="durationTitle">Combien de jours pars-tu ?</div>' in page
    assert 'class="duration-grid" role="group" aria-labelledby="durationTitle"' in page


def test_custom_duration_field_has_a_spoken_name():
    """Le champ « Personnalisée » porte un nom lu par le lecteur d'écran, son « ? » ne disant rien (issue #580)."""
    assert 'aria-label="Durée personnalisée, en jours"' in duration_page()
