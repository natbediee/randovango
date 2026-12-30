"""
L'onglet Pépites de la supervision. La page est rendue par le vrai front Flask, comme test_free_limit_page.py ; son script
est lu comme du texte (pas de Node dans la CI).
"""
import re
from pathlib import Path

from test_free_limit_page import load_front

JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"
PEPITES_JS = (JS / "supervision_pepites.js").read_text()


def pepites_page() -> str:
    """Le HTML de l'onglet Pépites."""
    return load_front().test_client().get("/supervision/pepites").get_data(as_text=True)


def test_the_menu_offers_the_pepites_after_the_services():
    """Le menu propose « Pépites » juste après Services, et le marque comme la page en cours."""
    nav = pepites_page().split('class="supervision-nav"')[1].split("</nav>")[0]
    names = re.findall(r">([^<>]+)</a>", nav)
    assert names[names.index("Services") + 1] == "Pépites"
    assert re.findall(r'aria-current="page">([^<]+)</a>', nav) == ["Pépites"]


def test_the_list_is_filtered_by_city_name_category_and_state():
    """La liste se filtre par ville, par nom, par catégorie, et entre pépites terminées ou non ; les quatre partent à l'API."""
    page = pepites_page()
    for field in ("filterCitySearch", "filterName", "filterCategory", "filterState"):
        assert f'id="{field}"' in page
    query = PEPITES_JS.split("function filterQuery()")[1].split("\n}")[0]
    assert re.findall(r"(\w+): (?:document|currentPage)", query) == ["ville", "commune", "categorie", "etat", "nom", "page"]


def test_the_state_menu_offers_current_and_past_pepites():
    """Le menu « À montrer » propose « D'actualité » et « Passées » ; les codes envoyés à l'API n'ont pas changé."""
    assert ('<option value="en_cours">D\'actualité</option><option value="terminees">Passées</option>'
            in pepites_page())


def test_the_page_says_the_order_of_the_list():
    """La page dit que les dernières trouvées viennent en premier : aucune date de découverte ne le montre dans la liste."""
    assert "Les dernières trouvées en premier</p>" in pepites_page()
    assert "getElementById('orderNote').style.display = data.cards.length ? '' : 'none';" in PEPITES_JS


def test_the_chosen_city_is_kept_from_one_tab_to_the_other():
    """La ville choisie dans Spots ou Services filtre la liste dès l'ouverture, et suit vers les autres onglets."""
    links = re.findall(r'<a href="([^"]+)" data-keep-place', pepites_page())
    assert links == ["/supervision/villes", "/supervision", "/supervision/services", "/supervision/pepites"]
    assert PEPITES_JS.index("    placeFromUrl();") < PEPITES_JS.rindex("    load();")
    assert "cityValue: city => city.id," in PEPITES_JS and "onChoose: chooseCity," in PEPITES_JS


def test_the_tab_only_reads():
    """L'onglet sert à consulter : son seul appel à l'API est la lecture de la liste."""
    assert re.findall(r"(?:latestCall|supervisionCall|postDecision|decisionGesture)\((.*)\)", PEPITES_JS) == [
        "`/search/pepites?${filterQuery()}`"]
    assert "method:" not in PEPITES_JS


def test_an_open_pepite_shows_what_the_administrator_needs():
    """Une pépite ouverte montre sa description, ses dates, sa position, ses sources et sa dernière vérification."""
    sheet = PEPITES_JS.split("function sheetHtml(card)")[1].split("\n}")[0]
    for field in ("card.description", "card.dates", "card.position_precise ? 'précise' : 'approximative'",
                  "sourcesHtml(card.sources)", "card.verifiee_le"):
        assert field in sheet, field


def test_a_source_is_only_a_link_when_it_is_a_web_address():
    """Une source écrite par l'agent n'est un lien que si c'est une adresse web ; les textes des pépites sont protégés."""
    assert 'href="${safeLink(source.url)}"' in PEPITES_JS and "safeLink(source.url)\n        ?" in PEPITES_JS
    for text in ("card.nom", "card.commune", "source.site", "when", "where"):
        assert f"escapeHtml({text})" in PEPITES_JS, text


def test_an_error_clears_the_pepites_of_the_previous_city():
    """Après une erreur, la page n'a plus ni pépite, ni pages, ni nombre de la ville précédente."""
    assert re.search(r"catch \(error\) \{\s*clearResults\(\);\s*showMessage\(error\.message\);", PEPITES_JS)
    body = PEPITES_JS.split("function clearResults()")[1].split("\n}")[0]
    for step in ("openId = null;", "list.innerHTML = '';", "'moreNote', 'reviewsCount'", "hideMenuNumbers('filterCategory')",
                 "hideMenuNumbers('filterState')"):
        assert step in body
