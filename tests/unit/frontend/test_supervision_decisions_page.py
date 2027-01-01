"""
La page « Décisions passées » des services : ses filtres, son tableau et ses liens. Elle est rendue par le vrai front Flask,
comme test_supervision_views.py ; les scripts sont lus comme du texte (pas de Node dans la CI).
"""
from test_supervision_views import JS, html

PAGE = "/supervision/services/decisions"
SCRIPT = (JS / "supervision_decisions.js").read_text()


def test_the_page_has_its_five_filters():
    """On filtre par ville, période, auteur, décision et nom, et chaque filtre part à l'API."""
    page = html(PAGE)
    for field in ("filterCitySearch", "filterPeriod", "filterAuthor", "filterDecision", "filterName"):
        assert page.count(f'id="{field}"') == 1
    for parameter in ("ville:", "commune:", "periode:", "auteur:", "decision:", "nom:"):
        assert parameter in SCRIPT


def test_the_choices_are_the_ones_the_api_knows():
    """Les périodes et les auteurs des menus sont ceux que l'API accepte ; une autre valeur serait refusée (422)."""
    from services.supervision import past_decisions
    page = html(PAGE)
    for value in (*past_decisions.PERIOD_DAYS, *past_decisions.AUTHOR_LABELS):
        assert f'<option value="{value}">' in page


def test_the_name_opens_the_service_by_its_number():
    """Le nom d'une ligne ouvre ce service dans « Tous les services », par son numéro, et la page l'ouvre aussitôt."""
    assert "supervisionAllServices}?numero=${decision.objet_id}" in SCRIPT
    assert "openAsked(numero)" in (JS / "supervision_all.js").read_text()
