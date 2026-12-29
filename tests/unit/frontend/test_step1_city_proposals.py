"""
À l'étape 1, une ville introuvable fait proposer d'autres villes : celles au nom voisin (« quibron » : Quiberon), et
celles qui entourent une commune absente de l'application (Collioure : Argelès-sur-Mer). Le navigateur n'est pas lancé
ici (pas de Node dans la CI) : on lit les fichiers comme du texte, et le parcours est essayé à la main dans la page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
STEP1_JS = (FRONT / "static" / "js" / "step1_city.js").read_text()
STEP1_HTML = (FRONT / "templates" / "pages" / "step1_city.html").read_text()


def function_body(name: str) -> str:
    """Le texte d'une fonction de step1_city.js, de sa déclaration à son accolade fermante."""
    return re.search(rf"\n    (?:async )?function {name}\(.*?\n    \}}", STEP1_JS, re.DOTALL).group()


def test_accents_and_hyphens_do_not_matter():
    """Le nom tapé et ceux des villes sont comparés sans accents ni tirets : « saint aignan » trouve Saint-Aignan."""
    assert "return cityKey(citySearch.value);" in function_body("typedText")
    assert "c.key === text" in function_body("findExactCities")
    assert "c.key.includes(text) || c.deptKey.includes(text)" in function_body("findCities")
    assert STEP1_HTML.index("js/city_names.js") < STEP1_HTML.index("js/step1_city.js")


def test_a_misspelled_name_offers_close_names():
    """« quibron » propose les villes au nom voisin sous « Tu voulais dire… ? », la plus ressemblante d'abord."""
    assert "isCloseName(text, c.key)" in function_body("citiesWithCloseName")
    assert "proposalList('Tu voulais dire… ?', closeCities" in function_body("showProposals")


def test_the_nearest_cities_come_with_their_distance():
    """Autour d'une commune absente, les villes à 30 km au plus sont rangées de la plus proche à la plus loin, 5 au plus."""
    assert "const MAX_NEIGHBOUR_KM = 30;" in STEP1_JS
    assert "const MAX_PROPOSALS = 5;" in STEP1_JS
    body = function_body("neighboursOf")
    assert "neighbour.km <= MAX_NEIGHBOUR_KM" in body and ".sort((a, b) => a.km - b.km)" in body
    assert "Math.round(n.km))} km de ${escapeHtml(commune.name)}`" in function_body("showProposals")


def test_nothing_is_chosen_for_the_traveller():
    """Proposer des villes n'en choisit jamais une, et un premier clic la montre sur la carte avant de la choisir."""
    for name in ("showProposals", "proposeCities", "showFoundCities"):
        assert "selectCity(" not in function_body(name) and "chooseFoundCity(" not in function_body(name)
    click = STEP1_JS[STEP1_JS.index("cityProposals.addEventListener('click'"):]
    assert click.index("city.id == shownCityId") < click.index("chooseClickedCity(city.id);") < click.index("showProposalOnMap(city);")


def test_the_proposed_cities_are_shown_on_the_map():
    """La carte se cadre sur les villes proposées et sur la commune absente : on ne choisit pas une ville sans la situer."""
    assert "besideMap.prepend(cityNotFound);" in function_body("showProposals")
    assert "frameProposals(missingCommune);" in function_body("proposeCities")
    body = function_body("frameProposals")
    assert "cityMap.fitBounds(points" in body and "commune.latitude, commune.longitude" in body


def test_proposed_cities_look_like_the_cities_of_the_area():
    """Les villes proposées et celles de la zone ont la même présentation : la même fonction écrit les deux."""
    assert "cityCardContent(city, notes)" in function_body("proposalButton")
    assert "item.innerHTML = cityCardContent(c, notes);" in STEP1_JS
    assert "Clique encore pour la choisir" in function_body("markShownProposal")


def test_the_traveller_can_search_another_city():
    """Si « quibron » n'était pas Quiberon, un bouton vide le champ, ramène la carte au départ et rend la liste des villes."""
    assert "Chercher une autre ville</button>" in function_body("showProposals")
    assert "if (e.target.closest('#cityRetryBtn')) { restartSearch(); return; }" in STEP1_JS
    body = function_body("restartSearch")
    for step in ("citySearch.value = '';", "clearSearchResults();", "frameOpeningView();", "citySearch.focus();"):
        assert step in body
    assert "nearbyPanel.style.display = '';" in function_body("clearSearchResults")


def test_the_contributor_invitation_stays_under_the_proposals():
    """Les propositions s'affichent dans le bloc « Ville introuvable », au-dessus de l'invitation à contribuer."""
    order = [STEP1_HTML.index(text) for text in ('id="cityNotFound"', 'id="cityProposals"', "Ville introuvable",
                                                 "en devenant contributeur")]
    assert order == sorted(order)


def test_a_failed_search_keeps_the_usual_message():
    """Si la commune n'est pas située (service en panne, ville hors de France), la page garde « Ville introuvable »."""
    assert re.search(r"catch \(err\) \{.*?return null;", function_body("askCommune"), re.DOTALL)
    assert "if (!commune) { frameProposals(null); return; }" in function_body("proposeCities")


def test_the_commune_is_not_asked_at_each_letter():
    """La page attend une pause dans la saisie avant de demander une commune, et oublie la demande de la lettre d'avant."""
    body = function_body("suggestCities")
    assert "clearTimeout(proposalTimer);" in body
    assert "setTimeout(() => proposeCities(text, cities), TYPING_PAUSE_MS)" in body
