"""
Spots et Services ont chacun « À trancher », « Tous », où l'on cherche et corrige n'importe quel lieu, et
« Décisions passées », où l'on relit et annule ce qui a été décidé.
« Tous » remplace l'ancien onglet « Modifier ». Les pages sont rendues par le vrai front Flask, comme
test_free_limit_page.py ; les scripts sont lus comme du texte (pas de Node dans la CI).
"""
import re
from pathlib import Path

import pytest
from test_free_limit_page import load_front

FRONT = Path(__file__).resolve().parents[3] / "frontend"
JS = FRONT / "static" / "js"
# Chaque page, son onglet dans le menu, et son bouton allumé.
VIEWS = [("/supervision", "Spots", "À trancher"), ("/supervision/spots/tous", "Spots", "Tous les spots"),
         ("/supervision/spots/decisions", "Spots", "Décisions passées"),
         ("/supervision/services", "Services", "À trancher"), ("/supervision/services/tous", "Services", "Tous les services"),
         ("/supervision/services/decisions", "Services", "Décisions passées")]
BUTTONS = {"Spots": ["À trancher", "Tous les spots", "Décisions passées"],
           "Services": ["À trancher", "Tous les services", "Décisions passées"]}


def html(address: str) -> str:
    """Le HTML d'une page de la supervision."""
    return load_front().test_client().get(address).get_data(as_text=True)


def view_buttons(page: str) -> str:
    """Le bloc des boutons d'une page."""
    return page.split('aria-label="Que montrer ?"')[1].split("</div>")[0]


def current_links(block: str) -> list:
    """Les liens marqués comme la page en cours dans un bloc."""
    return re.findall(r'<a [^>]*aria-current="page"[^>]*>([^<]+)</a>', block)


@pytest.mark.parametrize("address, tab, button", VIEWS)
def test_spots_and_services_have_their_buttons(address, tab, button):
    """Chaque page montre les boutons de sa section, allume le sien, et reste dans son onglet du menu."""
    page = html(address)
    buttons = view_buttons(page)
    assert re.findall(r">([^<>]+)</a>", buttons) == BUTTONS[tab]
    assert current_links(buttons) == [button]
    assert current_links(page.split('class="supervision-nav"')[1].split("</nav>")[0]) == [tab]


@pytest.mark.parametrize("address, tab", [view[:2] for view in VIEWS])
def test_the_chosen_city_follows_from_one_page_to_the_other(address, tab):
    """Les boutons et les onglets Villes, Spots, Services et Pépites emportent la ville choisie : le script complète leurs liens."""
    links = re.findall(r'<a href="([^"]+)" data-keep-place', html(address))
    assert links[:4] == ["/supervision/villes", "/supervision", "/supervision/services", "/supervision/pepites"]   # le menu
    assert len(links) == 4 + len(BUTTONS[tab])                     # puis les boutons de la section
    common = (JS / "supervision_common.js").read_text()
    assert common.count("    keepPlaceInLinks();") == 2             # à l'ouverture de la page, et au choix d'une ville


def test_the_modifier_tab_is_gone():
    """Plus aucune page ni aucun script ne propose l'onglet « Modifier » ou son adresse."""
    for address, _, _ in VIEWS:
        assert ">Modifier</a>" not in html(address)
    for file in [*JS.glob("*.js"), *(FRONT / "templates").rglob("*.html")]:
        text = file.read_text()
        assert "/supervision/modifier" not in text and "supervisionModifier" not in text, file.name


@pytest.mark.parametrize("query, kept", [
    ("", ""), ("?ville=26&lieu=Trézien", "?ville=26&lieu=Tr%C3%A9zien"),
    ("?commune=Guilvinec&lieu=Guilvinec", "?commune=Guilvinec&lieu=Guilvinec"),
    ("?ville=26&endpoint=chat&_external=1", "?ville=26")])
def test_the_old_modifier_address_opens_the_services_of_the_asked_city(query, kept):
    """Un ancien lien vers Modifier (favori) ouvre « Tous les services » sur sa ville ou sa commune ; le reste est ignoré."""
    answer = load_front().test_client().get(f"/supervision/modifier{query}")
    assert (answer.status_code, answer.headers["Location"]) == (302, f"/supervision/services/tous{kept}")


def test_only_the_services_have_a_category_menu():
    """« Tous les services » garde ses menus Catégorie et Sous-catégorie ; « Tous les spots » cherche par ville et par nom."""
    services, spots = html("/supervision/services/tous"), html("/supervision/spots/tous")
    for menu in ('id="filterService"', 'id="filterType"'):
        assert menu in services and menu not in spots
    for field in ('id="filterCitySearch"', 'id="filterName"'):
        assert field in services and field in spots
    assert 'data-section="services"' in services and 'data-section="spots"' in spots


@pytest.mark.parametrize("address", [view[0] for view in VIEWS])
def test_every_page_searches_by_name(address):
    """Le champ « Nom » est sur « À trancher » comme sur « Tous », une seule fois par page."""
    assert html(address).count('id="filterName"') == 1


@pytest.mark.parametrize("script", ["supervision.js", "supervision_services.js", "supervision_all.js", "supervision_decisions.js"])
def test_the_typed_name_filters_the_list(script):
    """Le nom tapé part à l'API avec les autres filtres, et la liste se recharge quand on arrête de taper."""
    text = (JS / script).read_text()
    assert "nom: document.getElementById('filterName').value.trim()" in text
    assert "    searchOnNameInput();" in text


def test_a_spot_seen_in_agents_opens_the_spots():
    """Dans le détail des appels d'Agents, un spot mène à « Tous les spots » ; avant, son lien ouvrait les services."""
    script = (JS / "supervision_agents_cost.js").read_text()
    assert "call.objet_type === 'spot' ? window.APP_URLS.supervisionAllSpots : window.APP_URLS.supervisionAllServices" in script
