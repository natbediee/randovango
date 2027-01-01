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


def test_every_decision_on_a_service_proposes_to_cancel_it():
    """Après une décision, « C'est enregistré » propose d'annuler, depuis « À trancher » comme depuis « Tous les services »."""
    services, common = (JS / "supervision_services.js").read_text(), (JS / "supervision_common.js").read_text()
    assert "proposeUndo([...savedIds, ...answer.decision_ids]);" in services      # une décision sur une carte
    assert "proposeUndo(await saveSheets(card, sheets));" in services             # une fiche corrigée sur une carte
    assert "proposeUndo(answer.decision_ids);" in common                          # « Tous les services »


def test_the_old_lists_of_decisions_are_gone():
    """« À trancher » n'a plus « Décidé récemment » ni le contrôle par tirage au sort, et « Tous les services » plus « Corrigé récemment »."""
    for address in ("/supervision/services", "/supervision/services/tous"):
        page = html(address)
        assert "récemment" not in page and "Contrôle des décisions automatiques" not in page
