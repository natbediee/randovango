"""
L'accueil prépare la bibliothèque des cartes pour l'étape 1, une fois affiché (partials/map_library_warmup.html).
Il ne la charge pas pour s'afficher : il télécharge ensuite les fichiers de la carte de l'étape 1 dans le cache du
navigateur, pour que sa carte s'affiche sans attendre le réseau. Ces tests lisent les gabarits, sans navigateur.
"""
import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[3] / "frontend" / "templates"
PAGES = TEMPLATES / "pages"
WARMUP = TEMPLATES / "partials" / "map_library_warmup.html"
INCLUDE = "partials/map_library_warmup.html"


def unpkg_urls(text: str) -> set[str]:
    """Les adresses des fichiers venus d'unpkg, le site qui sert la bibliothèque des cartes."""
    return set(re.findall(r"https://unpkg\.com/[^\"' ]+", text))


def test_home_page_warms_up_the_map_library():
    """L'accueil (choix de la durée) inclut la préparation de la bibliothèque des cartes."""
    assert INCLUDE in (PAGES / "step_duration.html").read_text()


def test_other_pages_do_not_warm_up_the_map_library():
    """Seul l'accueil prépare la bibliothèque : la supervision et « Comment ça marche » ne téléchargent rien de plus."""
    others = [page.name for page in PAGES.glob("*.html")
              if page.name != "step_duration.html" and INCLUDE in page.read_text()]
    assert others == []


def test_home_page_still_does_not_load_the_map_library_to_display():
    """L'accueil ne charge toujours pas la bibliothèque des cartes pour s'afficher : aucune balise de Leaflet."""
    home = (PAGES / "step_duration.html").read_text()
    assert "partials/leaflet.html" not in home
    assert "unpkg.com" not in home


def test_warmup_fetches_exactly_the_files_of_step1():
    """Les fichiers préparés sont, à la lettre, ceux que l'étape 1 charge : une autre adresse ne servirait pas le cache.

    Cas visé : une montée de version de Leaflet dans leaflet.html, oubliée ici, ferait préparer l'ancienne version.
    """
    step1_files = (unpkg_urls((TEMPLATES / "partials" / "leaflet.html").read_text())
                   | unpkg_urls((PAGES / "step1_city.html").read_text()))
    assert unpkg_urls(WARMUP.read_text()) == step1_files


def test_warmup_waits_until_the_home_page_is_displayed():
    """Le téléchargement attend que l'accueil soit affiché (événement load), puis un moment calme du navigateur."""
    warmup = WARMUP.read_text()
    assert "addEventListener('load'" in warmup
    assert "requestIdleCallback" in warmup


def test_warmup_does_not_use_prefetch():
    """La préparation passe par fetch, pas par un lien prefetch, que Safari ignore."""
    warmup = WARMUP.read_text()
    assert "fetch(url)" in warmup
    assert "prefetch" not in warmup.split("#}")[-1]
