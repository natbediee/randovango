"""
La bibliothèque des cartes (Leaflet) n'est chargée que par les pages qui ont une carte. Avant, base.html la chargeait
partout, accueil compris : 2 requêtes et environ 45 Ko pour rien, qui comptent dans la note EcoIndex. Une page a une
carte quand elle charge map-helpers.js, les outils de carte communs : c'est elle qui doit inclure la bibliothèque.
"""
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[3] / "frontend" / "templates"
PAGES = sorted((TEMPLATES / "pages").glob("*.html"))
INCLUDE = "{% block map_library %}{% include 'partials/leaflet.html' %}{% endblock %}"


def has_map(page: Path) -> bool:
    """Une page a une carte quand elle charge les outils de carte communs (map-helpers.js)."""
    return "js/map-helpers.js" in page.read_text()


def test_base_template_no_longer_loads_leaflet():
    """La page commune (base.html) ne charge plus Leaflet elle-même : elle laisse la place à un bloc vide."""
    base = (TEMPLATES / "base.html").read_text()
    assert "unpkg.com/leaflet" not in base
    assert "{% block map_library %}{% endblock %}" in base


def test_every_map_page_loads_leaflet():
    """Chaque page avec une carte (étapes du voyage, carnet, supervision) inclut la bibliothèque des cartes."""
    missing = [page.name for page in PAGES if has_map(page) and INCLUDE not in page.read_text()]
    assert missing == []


def test_pages_without_map_do_not_load_leaflet():
    """L'accueil et les autres pages sans carte ne téléchargent pas la bibliothèque des cartes."""
    loaded = [page.name for page in PAGES if not has_map(page) and "partials/leaflet.html" in page.read_text()]
    assert loaded == []
    assert not has_map(TEMPLATES / "pages" / "step_duration.html")


def test_leaflet_loads_before_the_page_scripts():
    """La bibliothèque est chargée avant les scripts de la page, qui s'en servent pour dessiner la carte."""
    base = (TEMPLATES / "base.html").read_text()
    assert base.index("{% block map_library %}") < base.index("{% block scripts %}")


def test_leaflet_keeps_its_integrity_check_and_3d_setting():
    """Le morceau inclus garde l'empreinte de vérification des fichiers et le réglage 3D posé avant le script."""
    partial = (TEMPLATES / "partials" / "leaflet.html").read_text()
    assert partial.count('integrity="sha256-') == 2
    assert partial.index("window.L_DISABLE_3D") < partial.index("dist/leaflet.js")
