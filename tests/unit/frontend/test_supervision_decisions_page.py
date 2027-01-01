"""
La page « Décisions passées » des services et des spots : ses filtres, son tableau et ses liens. Elle est rendue par le vrai front Flask,
comme test_supervision_views.py ; les scripts sont lus comme du texte (pas de Node dans la CI).
"""
from test_supervision_views import JS, html

PAGE = "/supervision/services/decisions"
SPOTS_PAGE = "/supervision/spots/decisions"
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
    """Le nom d'une ligne ouvre ce service, ou ce spot, dans sa liste complète, par son numéro ; la page l'ouvre aussitôt."""
    assert "section === 'spots' ? window.APP_URLS.supervisionAllSpots : window.APP_URLS.supervisionAllServices" in SCRIPT
    assert "${all}?numero=${decision.objet_id}" in SCRIPT
    assert "if (numero) openAsked(numero);" in (JS / "supervision_all.js").read_text()


def test_the_page_asks_for_its_own_section():
    """La page des spots demande les décisions des spots, celle des services celles des services, avec le bon titre de colonne."""
    services, spots = html(PAGE), html(SPOTS_PAGE)
    assert 'data-section="services"' in services and "<th>Service</th>" in services
    assert 'data-section="spots"' in spots and "<th>Spot</th>" in spots
    assert "objet: section" in SCRIPT


def test_a_changed_opening_text_is_shown():
    """Une ouverture fixée par l'administratrice, dont le texte a changé depuis, est signalée sur sa ligne et dans les nombres."""
    assert "le texte d'ouverture du spot a changé" in SCRIPT and "counts.textes_changes" in SCRIPT


def test_every_decision_on_a_service_proposes_to_cancel_it():
    """Après une décision, « C'est enregistré » propose d'annuler, depuis « À trancher » comme depuis « Tous les services »."""
    services, common = (JS / "supervision_services.js").read_text(), (JS / "supervision_common.js").read_text()
    assert "proposeUndo([...savedIds, ...answer.decision_ids]);" in services      # une décision sur une carte
    assert "proposeUndo(await saveSheets(card, sheets));" in services             # une fiche corrigée sur une carte
    assert "proposeUndo(answer.decision_ids);" in common                          # « Tous les services »


def test_the_old_lists_of_decisions_are_gone():
    """« À trancher » et « Tous » n'ont plus de liste de décisions : ni récentes, ni ouvertures décidées, ni tirage au sort."""
    for address in ("/supervision", "/supervision/spots/tous", "/supervision/services", "/supervision/services/tous"):
        page = html(address)
        for title in ("récemment", "Ouvertures décidées", "Contrôle des décisions automatiques"):
            assert title not in page


def test_the_text_to_know_is_saved_in_one_way():
    """« À savoir » s'enregistre avec « Garder » ou « Retirer », et un texte déjà corrigé repart avec la décision suivante."""
    script = (JS / "supervision_all.js").read_text()
    assert "corriger seulement le texte" not in script
    assert "text.value !== text.defaultValue || text.dataset.corrected === 'true'" in script


def test_an_open_spot_says_who_decided_and_when():
    """Un spot décidé le dit en une phrase : gardé ou retiré, par l'administratrice ou par la règle, et la date."""
    script = (JS / "supervision_all.js").read_text()
    assert "return `${what} par ${who} le ${fmtMoment(card.decision_le)}.${note}`;" in script


def test_a_masked_service_gives_its_reason_and_three_links():
    """Un service masqué dit pourquoi, avec trois liens pour vérifier soi-même : le web, Google Maps et son lien actuel."""
    sheet = (JS / "supervision_fiche.js").read_text()
    for text in ("Masqué sans décision ni signal.", "un signal attend ta relecture", "'Rechercher sur le web'",
                 "'Google Maps'", "'Lien actuel'"):
        assert text in sheet
    assert "view.masque_pourquoi ? ficheMaskedBanner(view)" in (JS / "supervision_all.js").read_text()
    # La phrase donne une date : le script qui l'écrit doit être chargé par la page.
    assert "js/supervision_affichage.js" in html("/supervision/services/tous")


def test_the_open_service_comes_to_the_screen():
    """Le service ouvert vient en haut de l'écran, à l'ouverture et après chaque geste (les deux passent par showSheet)."""
    script = (JS / "supervision_all.js").read_text()
    assert "    showOpenPlace();" in script.split("async function showSheet(poiId)")[1].split("// Amène le service")[0]
