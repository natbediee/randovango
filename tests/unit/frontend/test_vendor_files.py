"""
Les bibliothèques gardées sur le site (frontend/static/vendor/) : cartes, icônes et polices.
Avant, chaque page les demandait à des serveurs extérieurs (unpkg, cdnjs, Google Fonts) : si l'un d'eux tombait, les
cartes ou leurs marqueurs ne s'affichaient plus, et chacun voyait l'adresse IP des visiteurs.
"""
import base64
import hashlib
import re
from pathlib import Path

# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

FRONTEND = Path(__file__).resolve().parents[3] / "frontend"
VENDOR = FRONTEND / "static" / "vendor"

# L'empreinte publiée de chaque fichier (sha256), celle que donnait unpkg pour la même version.
PUBLISHED_SHA256 = {
    "archivo-6.0.1/LICENSE": "EItOV8nHltPTjQQoyn7jneR62TGHMCcY2bLYhkubcWs=",
    "archivo-6.0.1/archivo-latin-ext-wght-normal.woff2": "CN/vDFeYNnHfwHVy73zRVR/IRtK28IH6rX8PHiWioQk=",
    "archivo-6.0.1/archivo-latin-wght-normal.woff2": "/gagf6XWrRqzbQX1Op7qlO8AtPjpNqVuj44VVsAObDE=",
    "fontawesome-free-6.4.0/LICENSE": "Cqj4ZSUnOy76T0D0JyoYjhh3BCUhcOl53AaHmt9o1Dw=",
    "fontawesome-free-6.4.0/css/all.min.css": "HtsXJanqjKTc8vVQjO4YMhiqFoXkfBsjBWcX91T1jr8=",
    "fontawesome-free-6.4.0/webfonts/fa-regular-400.woff2": "jn5eobFfYqsU29QXaOj7zSHMhZpOpdqBJFfucUKZ+zU=",
    "fontawesome-free-6.4.0/webfonts/fa-solid-900.woff2": "cVKmkz7j1pDsKvPQnanXAXI9Fqo0EKbYDyj/iGbzuIA=",
    "leaflet-1.9.4/LICENSE": "U+jcJYYgFOQyR0HKGPvjYR4R1C72n1n4bqjFOJZH1Ms=",
    "leaflet-1.9.4/images/layers-2x.png": "Bm2sqFDY/77wB68AsG6sABVyje4nnFHzy2xxbffELt8=",
    "leaflet-1.9.4/images/layers.png": "Hbvp0CjikvNvy6j4s6KNXokydU/CIVuaxp5M3s9RB8Y=",
    "leaflet-1.9.4/images/marker-icon-2x.png": "ABecTB7oMNOhCEEq4NKU9Vd2z+sIXGASmjmqb8SuJSg=",
    "leaflet-1.9.4/images/marker-icon.png": "V0w6XMqF9BFAhbaEFZbWLwDXyJLHsD8oy/owHesdxDc=",
    "leaflet-1.9.4/images/marker-shadow.png": "Jk9cZAM58ELdcpBiz8BMF/jqDymIK1OOOEjtjxDttNo=",
    "leaflet-1.9.4/leaflet.css": "p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=",
    "leaflet-1.9.4/leaflet.js": "20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=",
    "leaflet.markercluster-1.5.3/LICENSE": "MTPazTglC9H1JNgWbMYKAWo4JSLgYvzhQ2kcZb9eSz0=",
    "leaflet.markercluster-1.5.3/MarkerCluster.Default.css": "YSWCMtmNZNwqex4CEw1nQhvFub2lmU7vcCKP+XVwwXA=",
    "leaflet.markercluster-1.5.3/MarkerCluster.css": "YU3qCpj/P06tdPBJGPax0bm6Q1wltfwjsho5TR4+TYc=",
    "leaflet.markercluster-1.5.3/leaflet.markercluster.js": "Hk4dIpcqOSb0hZjgyvFOP+cEmDXUKKNE/tT542ZbNQg=",
    "public-sans-6.0.1/LICENSE": "FXqed/dYAkbpfHaUkOLpd66UOZ+dMPRVYBXEH+jCi6w=",
    "public-sans-6.0.1/public-sans-latin-ext-wght-normal.woff2": "oglM+KFhO1vSYJ7LZwb2s22yIPzmvRj2/eUHrYdRXGo=",
    "public-sans-6.0.1/public-sans-latin-wght-normal.woff2": "4e2GyccmZ2ELI4251A/j7a3o0XkvVLOnAmrwVfl2vdI=",
}

# Une balise qui fait télécharger un fichier à la page : <script src>, <link href>, <img src>.
LOADED_FILE = re.compile(r"<(?:script|link|img)\b[^>]*?\b(?:src|href)=\"([^\"]+)\"")
# Une feuille de style appelle ses polices et ses images par url(...).
CSS_URL = re.compile(r"url\(['\"]?([^'\")]+)")


def page_paths() -> list[str]:
    """Les adresses de toutes les pages du front (sans les fichiers de static/)."""
    return [rule.rule for rule in load_front().url_map.iter_rules() if rule.endpoint != "static"]


def files_loaded_by(path: str) -> list[str]:
    """Les adresses des fichiers que la page demande par ses balises."""
    page = load_front().test_client().get(path, follow_redirects=True).get_data(as_text=True)
    return LOADED_FILE.findall(page)


def test_vendor_files_are_the_published_ones():
    """Chaque fichier des bibliothèques est, à l'octet près, celui qui a été publié : rien de modifié, rien en trop."""
    found = {}
    for file in VENDOR.rglob("*"):
        if file.is_file() and file.name != ".DS_Store":
            digest = hashlib.sha256(file.read_bytes()).digest()
            found[file.relative_to(VENDOR).as_posix()] = base64.b64encode(digest).decode()
    assert found == PUBLISHED_SHA256


def test_each_library_keeps_its_licence():
    """Chaque bibliothèque gardée sur le site est accompagnée de sa licence, qui demande de la joindre aux fichiers."""
    folders = [folder for folder in VENDOR.iterdir() if folder.is_dir()]
    assert folders
    assert [folder.name for folder in folders if not (folder / "LICENSE").is_file()] == []


def test_no_page_loads_a_file_from_another_server():
    """Aucune page ne demande de fichier à un serveur extérieur : scripts, styles, icônes et images sont du site."""
    external = {(path, url) for path in page_paths() for url in files_loaded_by(path)
                if url.startswith(("http:", "https:", "//"))}
    assert external == set()


def test_every_file_asked_by_a_page_exists():
    """Chaque fichier demandé par une page existe sur le site : une faute dans une adresse laisserait la carte vide."""
    client = load_front().test_client()
    urls = {url for path in page_paths() for url in files_loaded_by(path)}
    assert any("vendor/leaflet-" in url for url in urls)
    assert [url for url in sorted(urls) if client.get(url).status_code != 200] == []


def test_site_stylesheets_only_use_files_of_the_site():
    """Les polices et les images appelées par les feuilles de style du site existent dans le dossier du site."""
    missing = []
    for stylesheet in (FRONTEND / "static" / "css").glob("*.css"):
        for url in CSS_URL.findall(stylesheet.read_text()):
            if not url.startswith("data:") and not (stylesheet.parent / url).is_file():
                missing.append((stylesheet.name, url))
    assert missing == []
