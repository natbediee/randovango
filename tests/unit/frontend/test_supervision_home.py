"""
L'accueil de la supervision (issue #394) : ce qui est à relancer, à décider, et ce qui a tourné.
La page est rendue par le vrai front Flask, comme test_free_limit_page.py ; ses tuiles sont celles du bilan
(services/supervision/summary.home_tiles), lues dans son script (supervision_accueil.js) et dans celui des tuiles (supervision_tuiles.js).
"""
import re
from pathlib import Path

from services.passage_store import PAST
from services.supervision import summary
from test_free_limit_page import load_front

HOME_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "supervision_accueil.js"
TILES_JS = HOME_JS.with_name("supervision_tuiles.js")
BILAN_JS = HOME_JS.with_name("supervision_bilan.js")
SUPERVISION_PAGES = ("/supervision/accueil", "/supervision", "/supervision/spots/tous", "/supervision/services",
                     "/supervision/services/tous", "/supervision/bilan", "/supervision/agents")


def home_page() -> str:
    """Le HTML de l'accueil de la supervision."""
    return load_front().test_client().get("/supervision/accueil").get_data(as_text=True)


def bilan_tile_keys() -> list:
    """Les codes des tuiles « À décider » que donne le bilan, tous comptes à zéro."""
    data = {"spots": {"a_relire": 0, "non_verifies": 0},
            "services": {"files": [{"tab": tab, "n": 0} for tab in summary.SERVICE_TABS]}}
    return [tile["key"] for tile in summary.home_tiles(data, {})]


def script_keys(name: str) -> set:
    """Les codes d'une liste ou d'un objet du script des tuiles : TILE_LINKS, SPOT_TILES…"""
    block = re.search(rf"const {name} = [\[{{](.*?)[\]}}];", TILES_JS.read_text(), re.S).group(1)
    return set(re.findall(r"^\s*(\w+):", block, re.M)) | set(re.findall(r"'(\w+)'", block))


def test_the_home_page_shows_its_three_blocks():
    """L'accueil montre « À relancer », « À décider » et « Ce qui a tourné », et charge son script."""
    page = home_page()
    for title in ("À relancer", "À décider", "Ce qui a tourné"):
        assert f'<h2 class="services-title">{title}</h2>' in page
    assert "js/supervision_accueil.js" in page


def test_every_supervision_page_offers_the_home_first():
    """Chaque page de la supervision a « Accueil » en premier dans son menu, pour y revenir d'où qu'on soit."""
    client = load_front().test_client()
    for address in SUPERVISION_PAGES:
        nav = client.get(address).get_data(as_text=True).split('class="supervision-nav"')[1]
        assert re.search(r'<a href="([^"]+)"', nav).group(1) == "/supervision/accueil"


def test_every_tile_of_the_bilan_is_known_to_the_home():
    """Chaque tuile du bilan mène à sa file : depuis que « Sans preuve » n'est plus à décider, aucune tuile n'est sans lien."""
    assert set(bilan_tile_keys()) <= script_keys("TILE_LINKS")


def test_waiting_unproven_services_are_shown_with_what_is_left_to_run():
    """Les supermarchés et les laveries sans preuve qui attendent leur agent se lisent dans « À relancer », par catégorie."""
    page = home_page()
    relaunch = page.split("À relancer</h2>")[1].split("</section>")[0]
    assert 'id="waitingAgentNote"' in relaunch
    script = HOME_JS.read_text()
    assert "summary.sans_preuve" in script and "unproven.en_attente" in script


def test_unproven_services_outside_the_app_cities_are_counted_apart():
    """Les supermarchés et les laveries sans preuve hors des villes de l'appli se lisent à part, à l'accueil et au Bilan : aucun passage ne peut les régler."""
    relaunch = home_page().split("À relancer</h2>")[1].split("</section>")[0]
    assert 'id="outsideAppNote"' in relaunch
    assert "unproven.hors_villes" in HOME_JS.read_text()
    assert "unproven.hors_villes" in BILAN_JS.read_text()


def test_the_spot_tiles_are_tiles_of_the_bilan():
    """Les tuiles rangées dans le groupe Spots existent dans le bilan : le groupe ne peut pas rester vide par une faute de nom."""
    assert script_keys("SPOT_TILES") <= set(bilan_tile_keys())


def test_past_passages_are_left_out_of_the_home():
    """Les passages relevés après coup (origine « ancien ») sont reconnus par l'accueil, qui les écarte des deux tableaux."""
    assert f"const PAST_ORIGIN = '{PAST}';" in HOME_JS.read_text()


def test_the_bilan_says_unproven_services_were_discarded_by_the_agent():
    """Le bilan dit « écartés par l'agent » les lieux sans preuve d'une commune où l'agent est passé sans les retenir."""
    script = BILAN_JS.read_text()
    assert "écartés par l\\'agent" in script
    assert "renderPlace(data.ville, data.sans_preuve, " in script


def test_the_bilan_shows_approximate_pepites_as_information():
    """Le bilan montre le nombre de pépites à position approximative dans « Ce qu'il y a », hors de ce qui est à trancher."""
    script = BILAN_JS.read_text()
    assert "renderPlace(data.ville, data.sans_preuve, data.pepites_approximatives)" in script
    assert "placePepitesRows" in script


def test_the_home_only_counts_what_is_to_relaunch():
    """L'accueil n'est qu'un tableau de bord : « À relancer » y est un compte en tuiles qui mène à l'onglet Agents, où se font les reprises."""
    page = home_page()
    assert 'id="relaunchTiles"' in page and 'id="relaunchRows"' not in page
    script = HOME_JS.read_text()
    assert "supervisionAgents}?vue=passages" in script and "method: 'POST'" not in script


def test_the_home_counts_running_passages_and_not_the_queue():
    """L'accueil compte les passages en cours, pas la file : Loqueffret y était « En file » alors qu'il tournait déjà."""
    script = HOME_JS.read_text()
    assert "{ label: 'En cours', n: passages.en_cours.length }" in script
    assert "label: 'En file'" not in script
