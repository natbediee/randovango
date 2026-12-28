"""
Les pages légales (mentions légales, confidentialité) et la page des sources, rendues par le vrai front Flask
(issue #214), comme test_how_it_works_sources.py.
"""
# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

AI_NOTICE = "Textes de Vany, résumés des spots et des services, et illustrations de Vany créés avec une IA."


def render(path):
    """Le HTML d'une page du front, et son code de réponse."""
    response = load_front().test_client().get(path)
    return response.status_code, response.get_data(as_text=True)


def test_footer_links_to_legal_pages():
    """Le pied de page de chaque page mène aux sources, aux mentions légales et à la confidentialité."""
    _, page = render("/how-it-works")
    assert 'href="/sources"' in page
    assert 'href="/mentions-legales"' in page
    assert 'href="/confidentialite"' in page


def test_legal_notice_names_publisher_and_host():
    """Les mentions légales ont leurs rubriques éditrice et hébergement, et renvoient à la confidentialité."""
    status, page = render("/mentions-legales")
    assert status == 200
    assert "Éditrice du site" in page
    assert "Hébergement" in page
    assert 'href="/confidentialite"' in page


def test_privacy_page_lists_kept_data_and_deletion():
    """La confidentialité dit ce qui est gardé (cookie invité de 30 jours, voyage, adresse IP) et comment le supprimer."""
    status, page = render("/confidentialite")
    assert status == 200
    assert "Il dure 30 jours." in page
    assert "Ton voyage." in page
    assert "Ton adresse IP." in page
    assert "jamais ton identité" in page
    assert "supprimer ce qui te concerne" in page


def test_privacy_page_lists_the_only_outside_server():
    """La confidentialité ne cite plus qu'un serveur extérieur, celui du fond de carte (OpenStreetMap France) : les
    polices, les icônes et la bibliothèque des cartes viennent du site."""
    _, page = render("/confidentialite")
    assert "OpenStreetMap France" in page
    for former_server in ("Google Fonts", "cdnjs", "unpkg"):
        assert former_server not in page


def test_sources_page_credits_open_data():
    """La page des sources cite OpenStreetMap (ODbL), Wikidata, la Licence Ouverte de l'État et ses trois jeux."""
    status, page = render("/sources")
    assert status == 200
    assert "© les contributeurs d'OpenStreetMap" in page
    assert "Wikidata" in page
    assert "Licence Ouverte" in page
    for state_data in ("Prix des carburants", "FINESS", "Registre des entreprises"):
        assert state_data in page


def test_sources_page_carries_ai_notice_once():
    """La page des sources porte une fois la phrase sur l'IA et les illustrations de Vany : le pied de page ne l'a plus."""
    _, page = render("/sources")
    assert page.count(AI_NOTICE) == 1


def test_sources_page_has_a_date_slot_for_each_state_file():
    """Les prix des carburants et FINESS ont chacun leur emplacement de date, rempli par js/sources.js depuis l'API."""
    _, page = render("/sources")
    assert 'data-source-date="prix_carburants"' in page
    assert 'data-source-date="finess"' in page
    assert "js/sources.js" in page


def test_legal_pages_give_the_contact_mail():
    """Les mentions légales et la confidentialité donnent l'adresse mail du projet, plus le dépôt GitHub : écrire par
    le dépôt demandait un compte et rendait publique une demande de suppression (date et ville du voyage)."""
    for path in ("/mentions-legales", "/confidentialite"):
        _, page = render(path)
        assert 'href="mailto:randovango.contact@gmail.com"' in page
        assert "https://github.com/natbediee/randovango" not in page


def test_privacy_page_says_chat_messages_are_not_sent():
    """La confidentialité dit que les messages écrits à Vany ne partent nulle part : le chat est un aperçu scripté,
    chat.js n'appelle aucune route (phrase fausse « transmis tel quel » relevée par le registre RGPD)."""
    _, page = render("/confidentialite")
    assert "transmis tel quel" not in page
    assert "n'est envoyé" in page
