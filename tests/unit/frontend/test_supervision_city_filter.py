"""
Le filtre « Ville » de la supervision : deux villes du même nom s'y distinguent, et une erreur ne laisse pas à l'écran
la ville précédente. Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit les fichiers
JavaScript comme du texte, et le parcours est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"


def function_body(file: str, name: str) -> str:
    """Le texte d'une fonction d'un script, de sa déclaration à son accolade fermante."""
    source = (JS / file).read_text()
    return re.search(rf"^(?:async )?function {name}\(.*?^\}}", source, re.DOTALL | re.MULTILINE).group()


def test_every_page_filters_by_the_city_id():
    """Spots, Services, leurs listes complètes et le Bilan désignent la ville par son identifiant : son nom peut être porté par deux villes."""
    for page in ("supervision.js", "supervision_services.js", "supervision_bilan.js", "supervision_all.js"):
        assert "cityValue: city => city.id," in (JS / page).read_text(), page


def test_a_namesake_is_shown_with_its_department():
    """« Saint-Aignan (Morbihan) » dans la liste et dans le champ ; une ville seule de son nom reste écrite comme avant."""
    assert "city.departement ? `${city.name} (${city.departement})` : city.name" in function_body("supervision_ville.js", "cityLabel")
    assert 'data-label="${escapeHtml(cityLabel(city))}"' in function_body("supervision_ville.js", "citySearch")


def test_the_links_between_pages_carry_the_city_id():
    """« Tous les services » depuis « À trancher », et les liens du Bilan, ouvrent la ville par son identifiant."""
    assert "ville: place.id" in function_body("supervision_common.js", "placeParams")
    assert "placeParams(place)" in function_body("supervision_services.js", "renderEmptyNote")


def test_an_error_clears_the_services_of_the_previous_city():
    """Après une erreur, la page Services n'a plus ni service, ni décision à contrôler, ni nombre de la ville précédente (Saint-Aignan)."""
    assert re.search(r"catch \(error\) \{\s*clearReviews\(\);\s*showMessage\(error\.message\);",
                     function_body("supervision_services.js", "load"))
    body = function_body("supervision_services.js", "clearReviews")
    for step in ("currentCards = [];", "getElementById('cardsList').innerHTML = ''", "renderAudit([]);",
                 "getElementById('reviewsCount').style.display = 'none'"):
        assert step in body


def test_an_error_clears_the_spots_of_the_previous_city():
    """Après une erreur, la page Spots n'a plus ni spot à trancher, ni nombre de la ville précédente."""
    assert re.search(r"catch \(error\) \{\s*clearReviews\(\);\s*throw error;", function_body("supervision.js", "refresh"))
    body = function_body("supervision.js", "clearReviews")
    for step in ("getElementById('reviewsList').innerHTML = ''", "getElementById('reviewsCount').style.display = 'none'",
                 "hideMenuNumbers('filterCategory')", "hideMenuNumbers('filterProblem')"):
        assert step in body


def test_an_error_clears_the_list_and_the_open_sheet_of_the_full_list():
    """Après une erreur, « Tous » n'a plus ni liste, ni service ou spot ouvert, ni pages, ni nombre de la ville précédente."""
    assert re.search(r"catch \(error\) \{\s*clearResults\(\);\s*throw error;",
                     function_body("supervision_all.js", "refresh"))
    body = function_body("supervision_all.js", "clearResults")
    for step in ("openId = null;", "lastData = null;", "list.innerHTML = ''", "getElementById('moreNote').style.display = 'none'",
                 "getElementById('reviewsCount').style.display = 'none'", "hideMenuNumbers('filterService')"):
        assert step in body


def test_a_saved_correction_is_not_announced_as_lost():
    """Une fiche enregistrée dont la liste ne se recharge pas : la page dit « C'est enregistré », pas « rien n'a été enregistré »."""
    assert "await decisionGesture(`/services/${poiId}`" in function_body("supervision_all.js", "saveSheet")


def test_an_error_hides_every_block_of_the_summary():
    """Après une erreur, le Bilan cache tous ses blocs, dans ses deux vues : aucun nombre de la ville précédente n'y reste."""
    assert re.search(r"catch \(error\) \{\s*clearSummary\(\);\s*showMessage\(error\.message\);",
                     function_body("supervision_bilan.js", "load"))
    body = function_body("supervision_bilan.js", "clearSummary")
    page = (JS.parents[1] / "templates" / "pages" / "supervision_bilan.html").read_text()
    blocks = re.findall(r'class="bilan-block" id="(\w+)"', page)
    assert blocks
    for block in blocks:
        assert f"'{block}'" in body, block
    assert "getElementById('bilanTotals').innerHTML = ''" in body
    assert "getElementById('reviewsCount').style.display = 'none'" in body


def test_a_late_answer_is_ignored():
    """La réponse lente d'une ville ou d'un nom ne s'affiche pas après celle, ou l'erreur, du choix suivant."""
    assert "loadNumber === lastLoadNumber ? data : null" in function_body("supervision_common.js", "latestCall")
    for page, function in (("supervision.js", "refresh"), ("supervision_services.js", "refresh"),
                           ("supervision_all.js", "refresh"), ("supervision_bilan.js", "load")):
        assert "await latestCall(" in function_body(page, function), page


def test_the_summary_keeps_the_department_of_the_chosen_city():
    """Les liens du Bilan ouvrent les autres pages avec « Saint-Aignan (Gironde) » dans le champ, pas « Saint-Aignan » seul."""
    assert "departement: city.departement" in function_body("supervision_bilan.js", "choosePlace")


def test_a_long_list_of_postcodes_stays_readable():
    """Rennes montre ses trois codes ; Marseille, qui en a seize, montre « 13001 … 13016 (16 codes) » ; Genève montre son pays."""
    body = function_body("supervision_ville.js", "postcodesLabel")
    assert "if (!codes.length) return country || '';" in body
    assert "if (codes.length <= POSTCODES_SHOWN_MAX) return codes.join(', ');" in body
    assert "${codes[0]} … ${codes[codes.length - 1]} (${codes.length} codes)" in body


def test_every_postcode_finds_its_city():
    """La recherche par code regarde tous les codes de la ville, même ceux que la liste ne montre pas (13008 pour Marseille)."""
    assert "(codes || []).some(code => code.startsWith(typed))" in function_body("supervision_ville.js", "fitsCitySearch")


def test_a_full_postcode_shows_all_its_cities():
    """26400 est le code de 15 communes de la Drôme : toutes sont proposées, la liste ne s'arrête pas à 8."""
    body = function_body("supervision_ville.js", "citySearch")
    assert "const shownMax = byCode && typed.length === 5 ? Infinity : CITY_SEARCH_MAX;" in body
    assert ".slice(0, shownMax)" in body
