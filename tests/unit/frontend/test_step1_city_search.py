"""
À l'étape 1, le bouton « Rechercher » et la touche Entrée valident la ville tapée (issue #563) : avant, le bouton
n'était relié à rien et fermait même la liste. Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit
les fichiers comme du texte, et le parcours est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
STEP1_JS = FRONT / "static" / "js" / "step1_city.js"
STEP1_HTML = FRONT / "templates" / "pages" / "step1_city.html"
APP_CSS = FRONT / "static" / "css" / "app.css"


def function_body(name: str) -> str:
    """Le texte d'une fonction de step1_city.js, de sa déclaration à son accolade fermante."""
    source = STEP1_JS.read_text()
    return re.search(rf"\n    (?:async )?function {name}\(.*?\n    \}}", source, re.DOTALL).group()


def test_button_and_enter_validate_the_typed_city():
    """« Rechercher » et la touche Entrée lancent la même validation du nom tapé (« MANSAC » ne donnait rien)."""
    source = STEP1_JS.read_text()
    assert "citySearchBtn.addEventListener('click', validateSearch);" in source
    assert "if (e.key === 'Enter') validateSearch();" in source


def test_only_a_single_exact_name_is_chosen():
    """Une ville est choisie seulement si elle est seule à porter le nom tapé : il y a deux Beaumont, le voyageur choisit."""
    body = function_body("validateSearch")
    assert "if (exact.length === 1) {" in body
    assert body.count("chooseFoundCity(") == 1
    assert "showFoundCities(text, cities);" in body


def test_exact_names_come_first_in_the_suggestions():
    """Les villes au nom exact sont en tête des suggestions, pour ne pas disparaître quand la liste est coupée à 8."""
    assert "return [...exact, ...others];" in function_body("findCities")


def test_search_button_click_keeps_the_list_open():
    """Un clic sur « Rechercher » ne compte pas comme un clic ailleurs dans la page, qui ferme la liste."""
    assert "!e.target.closest('#citySearch, #citySearchBtn, #citySuggestions')" in STEP1_JS.read_text()


def test_button_waits_for_the_cities():
    """« Rechercher » est désactivé pendant le chargement des villes (environ 4 s), puis un nom déjà tapé ouvre sa liste."""
    assert re.search(r'id="citySearchBtn"[^>]* disabled>', STEP1_HTML.read_text())
    source = STEP1_JS.read_text()
    assert source.index("allCities = Array.from(") < source.index("citySearchBtn.disabled = false;\n    suggestCities();")


def test_unknown_city_shows_the_not_found_message():
    """Sans aucune ville trouvée, le message « Ville introuvable » s'affiche."""
    assert "else showProposals(citiesWithCloseName(text), null);" in function_body("showFoundCities")
    assert "cityNotFound.style.display = 'block';" in function_body("showProposals")
    assert "Ville introuvable" in STEP1_HTML.read_text()


def test_search_works_with_keyboard_and_screen_reader():
    """« Rechercher » et chaque ville proposée s'atteignent avec Tab ; le champ a un nom et les messages sont lus tout seuls."""
    page = STEP1_HTML.read_text()
    button = re.search(r'<button[^>]*id="citySearchBtn"[^>]*>', page).group()
    assert "tabindex" not in button
    assert 'aria-label="Nom de la ville"' in page
    assert page.index('aria-live="polite"') < page.index('id="citySearchStatus"') < page.index('id="cityNotFound"')
    assert '<button type="button" class="city-suggestion-item"' in function_body("showSearchResults")


def test_search_field_fits_the_phone_screen():
    """Sur un téléphone, le champ s'étire à la largeur de l'écran : « Rechercher » sortait à droite à 375 pixels de large."""
    css = APP_CSS.read_text()
    computer_rule = ".step-head > .search-wrap { align-self: flex-start; }"
    phone_rule = "  .step-head > .search-wrap { align-self: stretch; }"
    assert computer_rule in css and phone_rule in css
    # À poids égal, la dernière règle écrite gagne : celle du téléphone vient après, dans un bloc réservé aux petits écrans.
    before_phone_rule = css[css.index(computer_rule):css.index(phone_rule)]
    phone_block = before_phone_rule[before_phone_rule.rindex("@media"):]
    assert phone_block.startswith("@media (max-width: 768px) {") and "\n}" not in phone_block
