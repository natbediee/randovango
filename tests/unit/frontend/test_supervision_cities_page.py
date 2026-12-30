"""
L'onglet Villes de la supervision : la liste des villes, et la ville ouverte. La page est rendue par le vrai front Flask,
comme test_free_limit_page.py ; ses scripts sont lus comme du texte (pas de Node dans la CI).
"""
import re
from pathlib import Path

from services.passage_service import CHAINS
from test_free_limit_page import load_front

JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"
CITIES_JS = (JS / "supervision_villes.js").read_text()


def cities_page() -> str:
    """Le HTML de l'onglet Villes."""
    return load_front().test_client().get("/supervision/villes").get_data(as_text=True)


def test_the_menu_offers_the_cities_after_the_home():
    """Le menu propose « Villes » avant Spots et Services, et le marque comme la page en cours."""
    nav = cities_page().split('class="supervision-nav"')[1].split("</nav>")[0]
    names = re.findall(r">([^<>]+)</a>", nav)
    assert names == ["Accueil", "Bilan", "Villes", "Spots", "Services", "Pépites", "Agents"]
    assert re.findall(r'aria-current="page">([^<]+)</a>', nav) == ["Villes"]


def test_the_open_city_shows_its_four_blocks_in_order():
    """La ville ouverte montre ce qu'il y a, ce qui est à trancher, ses services par type, puis ce qui a tourné."""
    detail = cities_page().split('id="cityDetail"')[1]
    assert detail.index('id="hereCards"') < detail.index("<h2 class=\"services-title\"")      # les cartes, sans titre
    assert re.findall(r'<h2 class="services-title"[^>]*>([^<]+)</h2>', detail) == [
        "À trancher", "Ses services, par type", "Ce qui a tourné"]


def test_without_an_open_city_the_page_invites_to_choose_one():
    """Sans ville ouverte, la page invite à en choisir une, et ne montre aucun bloc vide."""
    page = cities_page()
    assert "Choisis une ville dans la liste, ou cherche-la par son nom ou son code postal." in page
    assert 'id="cityDetail" class="stack" style="gap:18px;" hidden' in page


def test_the_shared_scripts_are_loaded_before_the_page_script():
    """Les tuiles, les mises en forme et la recherche de ville, communes à d'autres onglets, sont chargées avant le script de la page."""
    page = cities_page()
    shared = ("map-helpers", "supervision_common", "supervision_ville", "supervision_tuiles", "supervision_affichage")
    assert all(page.index(f"js/{name}.js") < page.index("js/supervision_villes.js") for name in shared)


def test_every_update_of_the_chains_has_its_line_once():
    """Chaque mise à jour des chaînes a sa ligne dans « Ce qui a tourné », une seule fois : une partie ajoutée à une chaîne ne peut pas y manquer."""
    blocks = CITIES_JS.split("const UPDATE_STEPS = [")[1].split("\n];")[0]
    shown = re.findall(r"\['(\w+)', '(\w+)'\]", blocks)
    assert sorted(shown) == sorted((key, part) for key, chain in CHAINS.items() for part in chain.parts)


def test_what_an_update_brought_is_said_in_a_few_words():
    """« Apporté » ne garde que le résultat (« 12 services enregistrés ») : la phrase entière du bilan était illisible."""
    assert "shortResult(update.bilan_texte)" in CITIES_JS and "text.split(' ; ')[0]" in CITIES_JS


def test_the_steps_of_a_city_are_numbered():
    """« Ce qui a tourné » sépare les étapes de la ville par un bandeau qui porte leur numéro."""
    assert "Étape ${index + 1}" in CITIES_JS and "UPDATE_STEPS.map((step, index)" in CITIES_JS


def test_a_city_is_opened_by_its_id_and_not_by_its_name():
    """La ville s'ouvre par l'identifiant de l'adresse : les deux Saillans (Drôme et Gironde) ne se confondent pas."""
    assert "String(item.id) === params.get('ville')" in CITIES_JS
    assert "escapeHtml(placeParams(city))" in CITIES_JS and "cityLabel(city)" in CITIES_JS


def test_the_address_follows_the_open_city():
    """L'adresse suit la ville ouverte, et le bouton Précédent du navigateur rouvre la ville d'avant."""
    assert "window.history.pushState(null, '', row.href)" in CITIES_JS
    assert "window.addEventListener('popstate', openFromUrl)" in CITIES_JS


def test_a_city_is_searched_by_name_or_postcode_like_elsewhere():
    """La liste se cherche par nom ou par code postal, avec la même règle que la recherche de ville des autres pages."""
    shared = (JS / "supervision_ville.js").read_text()
    assert "fitsCitySearch(cityLabel(city), city.codes, typed)" in CITIES_JS
    assert shared.count("fitsCitySearch(") == 3                    # la règle, puis les villes et les communes


def test_the_cards_open_the_lists_filtered_on_the_city():
    """Les cartes des spots, des services et des pépites ont un « Voir la liste » qui ouvre leur liste filtrée sur la ville."""
    assert "`${urls.supervisionAllSpots}?${place}`" in CITIES_JS
    assert "`${urls.supervisionAllServices}?${place}`" in CITIES_JS
    assert "hereCard(summary.pepites, 'Pépites', 'les trouvailles de Vany', `${urls.supervisionPepites}?${place}`)" in CITIES_JS
    assert "Voir la liste →</small></a>` :" in CITIES_JS


def test_a_type_of_service_opens_the_list_on_this_type():
    """Un type de service (Restauration…) ouvre « Tous les services » sur la ville et sur ce type, que la page lit dans son adresse."""
    assert "?${place}&service=${encodeURIComponent(type.onglet)}`" in CITIES_JS
    assert "bilan-row--link" in (JS / "supervision_affichage.js").read_text()      # toute la ligne, pas seulement le nom
    script = (JS / "supervision_all.js").read_text()
    chosen = script.index("get('service')")
    assert script.index("    renderCategoryMenu(null, false);") < chosen < script.rindex("    load();")


def test_the_tiles_to_decide_open_their_queue_on_the_city():
    """Une tuile « À trancher » d'une ville ouvre sa file filtrée sur cette ville, et une ville sans rien à trancher le dit."""
    assert "`${link}&${place}`" in (JS / "supervision_tuiles.js").read_text()
    assert "tile.n > 0), place)" in CITIES_JS and "Rien à trancher dans cette ville." in CITIES_JS


def test_only_the_passages_of_the_open_city_are_asked():
    """« Ce qui a tourné » demande à l'API les passages de la ville ouverte seulement."""
    assert CITIES_JS.count("supervisionCall(`/agents/passages") == 1
    assert "`/agents/passages?ville=${city.id}&limite=${PASSAGES_READ}`" in CITIES_JS


def test_a_late_answer_does_not_show_under_another_city():
    """La réponse en retard d'une ville quittée entre-temps est ignorée, bonne ou en erreur, pour le bilan comme pour les passages."""
    assert CITIES_JS.count("if (desk.openId !== city.id) return;") == 2          # bonne réponse : bilan, passages
    assert CITIES_JS.count("if (desk.openId === city.id) fill") == 2             # réponse en erreur : bilan, passages


def test_a_resumed_failure_is_not_the_last_try():
    """Un échec repris ne compte pas : sa reprise dit où en est la ville, même demandée à la même seconde (quatre villes, 29 décembre 2026)."""
    assert "(update.etat === 'echec' && !passage.repris_par)" in CITIES_JS


def test_a_failure_is_resumed_and_the_rest_is_launched():
    """Un échec se reprend (rien n'est repayé) ; une mise à jour finie ou jamais faite part dans un nouveau passage de la ville ouverte."""
    assert "launchButton('Reprendre', chain, update, found.passage.passage_id)" in CITIES_JS
    assert "`/passages/${encodeURIComponent(resume)}/resume`" in CITIES_JS
    assert "{ chaine: chain, ville_id: city.id, categories: [part] }" in CITIES_JS


def test_a_paid_update_asks_before_it_starts():
    """Une mise à jour payante demande une confirmation avant de partir ; refusée, rien n'est envoyé."""
    assert "if ('paid' in button.dataset && !window.confirm(question)) return;\n    launchUpdate(button, city);" in CITIES_JS


def test_a_refused_launch_is_shown_under_its_button():
    """Un refus (budget atteint, déjà demandé) s'affiche sous le bouton cliqué, et le bouton redevient utilisable."""
    refusal = CITIES_JS.split("async function launchUpdate")[1].split("catch (error) {")[1].split("return;")[0]
    assert "button.disabled = false" in refusal and "agents-refusal" in refusal and "error.message" in refusal
