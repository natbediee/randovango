"""
À l'étape 1, la liste des villes de la zone suit la carte. Un 1er clic sur une ville la montre sur la carte (centrée,
bulle ouverte) sans la choisir : le voyageur veut d'abord voir où elle se trouve. Il la choisit ensuite par le bouton
« Choisir cette ville » de la bulle, ou par un 2e clic sur la même ville. Le navigateur n'est pas lancé ici (pas de
Node dans la CI) : on lit le fichier JavaScript, et le parcours est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

STEP1_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "step1_city.js"


def inner_function(name: str) -> str:
    """Le texte d'une fonction déclarée dans le bloc de la liste, de sa déclaration à la fonction suivante."""
    source = STEP1_JS.read_text()
    start = source.index(f"function {name}(")
    following = re.search(r"\n\s*(?:async )?function ", source[start + 1:])
    return source[start:start + 1 + following.start()]


def test_list_click_goes_through_show_then_choose():
    """Un clic sur une ville de la liste passe par onNearbyItemClick, et non plus directement par le choix."""
    source = STEP1_JS.read_text()
    assert "item.addEventListener('click', () => onNearbyItemClick(c));" in source
    assert "item.addEventListener('click', () => selectCity(c.id));" not in source


def test_first_click_shows_second_click_chooses():
    """Le 1er clic montre la ville sur la carte ; seul un 2e clic sur la même ville, pas encore choisie, la choisit."""
    body = inner_function("onNearbyItemClick")
    assert "city.id == shownCityId && city.id != selectedCityId" in body
    assert "selectCity(city.id)" in body
    assert "showCityOnMap(city)" in body


def test_show_city_centers_and_opens_its_bubble():
    """Montrer une ville centre la carte sur elle et ouvre sa bulle, qui porte le bouton « Choisir cette ville »."""
    body = inner_function("showCityOnMap")
    assert "centerMapOnMarker(cityMap, marker, CITY_CLICK_ZOOM)" in body
    assert "marker.openPopup()" in body
    assert "selectCity(" not in body
    assert "Choisir cette ville" in inner_function("buildCityPopupContent")


def test_bubble_listener_is_set_before_centering():
    """L'ouverture de la bulle attend l'arrivée de la carte, écoutée avant le centrage (grand saut de zoom immédiat)."""
    body = inner_function("showCityOnMap")
    assert body.index("cityMap.once('moveend'") < body.index("centerMapOnMarker(")


def test_list_has_no_extra_button():
    """Aucun bouton n'est ajouté aux lignes de la liste : la ville montrée porte seulement une indication en texte."""
    source = STEP1_JS.read_text()
    assert "Clique encore pour la choisir</span>" in source
    start = source.index("inView.slice(0, NEARBY_MAX).forEach")
    end = source.index("listEl.appendChild(item);", start)
    assert "<button" not in source[start:end]


def test_hovered_city_uses_shared_hover():
    """Au survol d'une ville de la liste, son nom s'affiche et la carte se décale si elle est hors du cadre."""
    assert "showMarkerOnHover(cityMap, marker);" in STEP1_JS.read_text()


def city_cluster_options() -> str:
    """Les options du regroupement des villes sur la carte de l'étape 1."""
    source = STEP1_JS.read_text()
    start = source.index("L.markerClusterGroup({")
    return source[start:source.index("});", start)]


def test_city_group_zooms_instead_of_star():
    """Un clic sur un groupe de villes zoome dessus au lieu de les ouvrir en étoile (cas Locmaria-Plouzané, 14 nov.)."""
    options = city_cluster_options()
    assert "spiderfyOnMaxZoom: false" in options
    assert "zoomToBoundsOnClick: true" in options


def test_city_groups_split_from_zoom_11():
    """Les villes ne se regroupent plus à partir du zoom 11, et dans un rayon réduit à 30 px avant."""
    options = city_cluster_options()
    assert "disableClusteringAtZoom: 11" in options
    assert "maxClusterRadius: 30" in options
