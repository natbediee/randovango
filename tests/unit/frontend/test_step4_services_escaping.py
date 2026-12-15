"""
À l'étape 4, le nom, l'adresse, le type et la distance d'un service s'affichent comme du texte : dans la liste, le
popup et l'infobulle de la carte, et parmi les services des jours précédents, ils passent par escapeHtml avant
d'entrer dans le HTML. Les boutons « Voir » et « Ajouter » ne reçoivent que l'id du service, jamais son nom.
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier JavaScript, et l'affichage d'un nom
piégé ou à apostrophe est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
STEP4_JS = FRONT / "static" / "js" / "step4_services.js"
STEP4_HTML = FRONT / "templates" / "pages" / "step4_services.html"

# Les textes d'un service qui viennent d'OSM ou d'un agent, et peuvent donc contenir n'importe quoi.
SERVICE_TEXTS = r"(?:name|address|service_type|service_type_label|reference_distance_label|distance_label)"


def service_text_insertions() -> list:
    """Chaque insertion d'un texte de service (`poi.…` ou `p.…`) dans un gabarit `${…}` de step4_services.js."""
    pattern = r"\$\{((?:escapeHtml\()?(?:poi|p)\." + SERVICE_TEXTS + r"\)?)\}"
    return re.findall(pattern, STEP4_JS.read_text())


def test_service_texts_are_always_escaped():
    """Le nom, l'adresse, le type et la distance d'un service ne sont jamais insérés bruts dans le HTML de l'étape 4."""
    raw = [text for text in service_text_insertions() if not text.startswith("escapeHtml(")]
    assert raw == []


def test_the_service_texts_are_found():
    """Le test trouve bien les insertions à vérifier (liste, popup, infobulle, jours précédents, bouton Voir)."""
    # Liste : distance, type, nom, adresse (4). Popup : nom, type, adresse (3). Infobulle : nom, type (2).
    # Jours précédents : nom (1). Bouton « Voir » : nom (1). La distance de l'infobulle est échappée hors gabarit.
    assert len(service_text_insertions()) == 11


def test_buttons_receive_only_the_service_id():
    """Les boutons « Voir » et « Ajouter » ne passent que l'id : un nom avec apostrophe ne casse plus leur onclick."""
    script = STEP4_JS.read_text()
    calls = re.findall(r"onclick=\"(?:toggleService|showPoiOnMap)\(([^)]*)\)\"", script)
    assert calls and all(args == "${poi.id}" for args in calls)
    assert "safeName" not in script


def test_step4_page_loads_escape_html_before_its_script():
    """La page de l'étape 4 charge map-helpers.js (où vit escapeHtml) avant step4_services.js."""
    page = STEP4_HTML.read_text()
    assert page.index("js/map-helpers.js") < page.index("js/step4_services.js")
