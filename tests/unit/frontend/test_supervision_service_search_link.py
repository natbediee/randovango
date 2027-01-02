"""
Dans « Tous les services », la fiche d'un service a le lien « Rechercher sur le web » : son nom et son adresse, ou sa commune.
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit les fichiers JavaScript comme du texte, et on vérifie
que l'API donne à la page de quoi faire le lien.
"""
import pytest
from test_supervision_views import JS

from services import service_commune
from services.supervision import services_edit

ALL_JS = (JS / "supervision_all.js").read_text()
SHEET_JS = (JS / "supervision_fiche.js").read_text()
PLACE = {"id": 31608, "name": "L'Hermine", "address": "2 rue de la Mairie, 29400 Bodilis", "commune": None,
         "latitude": 48.53, "longitude": -4.11, "searched_city": "Bodilis"}


def function_body(script: str, name: str) -> str:
    """Le texte d'une fonction JavaScript, de son nom à son accolade fermante."""
    return script.split(f"function {name}(")[1].split("\n}\n")[0]


def test_the_link_searches_the_name_and_the_address_or_the_commune():
    """Le lien cherche le nom avec l'adresse, ou avec la commune quand l'adresse manque, et s'ouvre dans un autre onglet."""
    links = function_body(SHEET_JS, "fichePreviewLinks")
    assert "['Rechercher sur le web', searchUrl(values.nom, values.adresse || values.commune)]" in links
    assert 'target="_blank"' in links


def test_the_link_is_next_to_google_maps_for_a_service_and_a_station():
    """Les deux boutons sont côte à côte sous l'aperçu, pour un service comme pour une station-service."""
    assert "'Voir sur Google Maps'" in function_body(SHEET_JS, "fichePreviewLinks")
    for preview in ("fichePreview", "ficheStationPreview"):
        assert "${fichePreviewLinks(values)}" in function_body(SHEET_JS, preview)


def test_the_link_does_not_depend_on_the_position():
    """Un service sans position a le lien aussi : seule la page le demande, la position n'est pas lue."""
    links = function_body(SHEET_JS, "fichePreviewLinks")
    assert "if (values.lien_recherche) links.push(" in links and "position" not in links


def test_a_masked_service_does_not_have_the_link_twice():
    """Un service masqué a déjà le lien dans son bandeau : sa fiche ne le répète pas."""
    assert "lien_recherche: !view.masque_pourquoi" in function_body(ALL_JS, "sheetBlock")


def test_only_the_list_of_all_services_asks_for_the_link():
    """« À trancher » a déjà son propre lien, et la fiche d'un spot n'en a pas : aucune des deux ne demande ce bouton."""
    assert "lien_recherche" not in (JS / "supervision_services.js").read_text()
    assert "lien_recherche" not in function_body(ALL_JS, "spotSheet")


@pytest.mark.parametrize("values, searched", [
    ({}, "2 rue de la Mairie, 29400 Bodilis"),
    ({"address": None, "commune": "Bodilis"}, "Bodilis"),
    ({"address": None, "latitude": None, "longitude": None}, "Bodilis"),
], ids=["avec adresse", "sans adresse", "sans adresse ni position"])
def test_the_page_receives_what_the_link_searches(values, searched):
    """L'API donne à la page le nom, et l'adresse ou la commune, même pour un service sans position."""
    place = {**PLACE, **values}
    commune = service_commune.shown_communes([place])[place["id"]]
    view = services_edit.sheet_view({**place, "commune": commune}, None, "Restaurant")
    assert view["nom"] == "L'Hermine"
    assert (view["adresse"] or view["commune"]) == searched
