"""
Le haut de l'accueil de la supervision (issue #646) : la recherche de ville et « Ce qu'il y a dans la base », qui
remplacent l'onglet Bilan. Le navigateur n'est pas lancé ici : la page est rendue par le vrai front Flask, et ses
scripts sont lus comme du texte (voir test_supervision_city_filter.py).
"""
import re

from test_free_limit_page import load_front
from test_supervision_city_filter import function_body
from test_supervision_home import HOME_JS, home_page


def test_the_old_bilan_address_leads_to_the_home():
    """L'ancienne adresse du Bilan (favoris, anciens liens) mène à l'accueil."""
    response = load_front().test_client().get("/supervision/bilan")
    assert (response.status_code, response.headers["Location"]) == (302, "/supervision/accueil")


def test_the_home_opens_with_the_city_search_then_the_base():
    """La recherche de ville vient en premier, puis « Ce qu'il y a dans la base », avant « À relancer »."""
    page = home_page()
    places = [page.index(text) for text in ('id="homeCitySearch"', "Ce qu'il y a dans la base", "À relancer</h2>")]
    assert places == sorted(places)


def test_the_home_search_knows_every_city_and_opens_it():
    """La recherche lit toutes les villes de l'appli, pas seulement celles à trancher, et ouvre la ville par son identifiant, au clic ou avec Entrée."""
    assert "supervisionCall('/search/spots')" in function_body("supervision_accueil.js", "loadCities")
    assert "supervisionCities}?${placeParams(city)}" in function_body("supervision_accueil.js", "openCity")
    keys = function_body("supervision_accueil.js", "searchKeys")
    assert "event.key === 'Enter'" in keys and "first.click()" in keys and "event.key === 'Escape'" in keys
    assert 'supervisionCities: "/supervision/villes"' in home_page()


def test_the_search_ignores_accents_and_puts_the_closest_names_first():
    """« evian » trouve Évian-les-Bains, et « oust » propose Oust avant Moustiers-Sainte-Marie."""
    assert "cityKey(name).includes(cityKey(typed))" in function_body("supervision_ville.js", "fitsCitySearch")
    assert "startsWithTyped(b[0]) - startsWithTyped(a[0])" in function_body("supervision_ville.js", "citySearch")


def test_every_page_with_the_city_search_loads_the_name_comparison():
    """Chaque page qui cherche une ville charge city_names.js avant supervision_ville.js, qui en a besoin."""
    client = load_front().test_client()
    for address in ("/supervision/accueil", "/supervision/villes", "/supervision", "/supervision/spots/tous",
                    "/supervision/services", "/supervision/services/tous", "/supervision/pepites"):
        page = client.get(address).get_data(as_text=True)
        assert 0 < page.index("js/city_names.js") < page.index("js/supervision_ville.js"), address


def test_the_services_card_leaves_out_the_types_without_tab():
    """La carte Services et son détail par type ne comptent que les types qu'un onglet de l'étape 4 montre au voyageur."""
    body = function_body("supervision_accueil.js", "renderBase")
    assert "const services = summary.ville.services.etape4;" in body
    assert "baseCard(services.affiches, 'Services affichés'" in body and "barRows(services.par_type)" in body


def test_each_block_waits_for_its_own_figures():
    """Chaque bloc dit « Lecture… » et se lit à part : les chiffres de la base, plus lents, ne retiennent pas les passages."""
    assert home_page().count("Lecture…</") == 4
    script = HOME_JS.read_text()
    blocks = re.findall(r"loadBlocks\((\w+), \[(.*?)\]\);", script)
    assert blocks == [("loadCities", ""), ("loadPassages", "'relaunchTiles', 'recentRows'"),
                      ("loadSummary", "'baseCards', 'decideGroups'")]
