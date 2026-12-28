"""
Le filtre « Ville » de la supervision : deux villes du même nom s'y distinguent, et une erreur ne laisse pas à l'écran les
services de la ville précédente. Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit les fichiers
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
    """Spots, Services, Bilan et Modifier désignent la ville par son identifiant : son nom peut être porté par deux villes."""
    for page in ("supervision.js", "supervision_services.js", "supervision_bilan.js", "supervision_modifier.js"):
        assert "cityValue: city => city.id," in (JS / page).read_text(), page


def test_a_namesake_is_shown_with_its_department():
    """« Saint-Aignan (Morbihan) » dans la liste et dans le champ ; une ville seule de son nom reste écrite comme avant."""
    assert "city.departement ? `${city.name} (${city.departement})` : city.name" in function_body("supervision_ville.js", "cityLabel")
    assert 'data-label="${escapeHtml(cityLabel(city))}"' in function_body("supervision_ville.js", "citySearch")


def test_the_links_between_pages_carry_the_city_id():
    """« Modifier » depuis Services, et les liens du Bilan, ouvrent la ville par son identifiant."""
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


def test_the_summary_keeps_the_department_of_the_chosen_city():
    """Les liens du Bilan ouvrent les autres pages avec « Saint-Aignan (Gironde) » dans le champ, pas « Saint-Aignan » seul."""
    assert "departement: city.departement" in function_body("supervision_bilan.js", "choosePlace")
