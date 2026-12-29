"""
À l'étape 1, la carte s'ouvre directement au bon endroit : autour de la ville de la veille après « Changer de ville »,
sur la ville du jour quand on revient sur un jour, et sur toute la France pour un nouveau voyage. Le navigateur n'est
pas lancé ici (pas de Node dans la CI) : on lit les fichiers, et le parcours est essayé à la main dans une vraie page.
"""
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
STEP1_JS = (FRONT / "static" / "js" / "step1_city.js").read_text()
STEP1_HTML = (FRONT / "templates" / "pages" / "step1_city.html").read_text()
RESULTS_JS = (FRONT / "static" / "js" / "results.js").read_text()


def block(source: str, start_text: str, end_text: str) -> str:
    """Le texte d'un fichier entre deux repères, le premier compris."""
    start = source.index(start_text)
    return source[start:source.index(end_text, start)]


def test_map_is_framed_only_once():
    """La carte est cadrée sur la ville connue, sinon sur la France, jamais l'une après l'autre (cas du 28 décembre)."""
    body = block(STEP1_JS, "function frameOpeningView()", "// --- 5b.")
    assert "cityMarkers[previousCityId || savedCityId]" in body
    assert "} else if (Object.keys(cityMarkers).length > 0) {" in body
    assert "{ animate: false }" in body
    assert body.count("fitBounds(") == 1


def test_previous_city_is_read_in_a_new_tab():
    """La ville de la veille vient de localStorage, lisible dans un nouvel onglet, et pas de sessionStorage."""
    assert "const tripCityId = localStorage.getItem('selectedCityId');" in STEP1_JS
    assert "const previousCityId = changingCityForNextDay ? tripCityId : null;" in STEP1_JS


def test_previous_city_is_not_selected():
    """Après « Changer de ville », aucune ville n'est choisie d'avance : seule une ville déjà choisie l'est de nouveau."""
    assert "const savedCityId = changingCityForNextDay ? null" in STEP1_JS
    assert "if (savedCityId) selectCity(savedCityId);" in STEP1_JS
    assert "selectCity(previousCityId)" not in STEP1_JS


def test_previous_city_stands_out():
    """La ville de la veille a son épingle, jamais cachée dans un groupe de villes, et sa mention dans la liste."""
    assert "if (cityId == previousCityId) {" in block(STEP1_JS, "function buildCityDivIcon(", "// Initialiser la carte")
    assert "(city.id == previousCityId ? cityMap : clusterGroup).addLayer(marker);" in STEP1_JS
    assert "if (isPrevious) notes.push(`Ta ville du jour ${currentDay}`);" in STEP1_JS


def test_intro_follows_the_day():
    """La phrase d'introduction parle de la première journée dans la page, puis du jour composé à partir du jour 2."""
    assert 'id="cityIntro"' in STEP1_HTML
    assert "ta première journée." in STEP1_HTML
    assert "if (displayDay > 1) {" in STEP1_JS
    assert "ta ${displayDay}e journée." in STEP1_JS


def test_change_city_starts_from_the_last_day():
    """« Changer de ville » repart de la ville du dernier jour, même après avoir modifié un jour plus ancien."""
    body = block(RESULTS_JS, "function changeCityForNextDay()", "window.location.href")
    assert "planDaysByNumber[currentDay]" in body
    assert "localStorage.setItem('selectedCityId', lastDay.city_id)" in body
