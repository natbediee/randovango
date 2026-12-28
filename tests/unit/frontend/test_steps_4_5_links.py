"""
Aux étapes 4 et 5, un lien n'est proposé au voyageur que s'il est en http ou https : il passe par safeLink
(map-helpers.js), qui refuse « javascript: ». Et à l'étape 4, les bulles du spot du jour et des services des jours
précédents montrent leurs textes tels quels, par escapeHtml.
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit les fichiers JavaScript, et un lien piégé est
essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[3] / "frontend"
JS = FRONT / "static" / "js"
PAGES = FRONT / "templates" / "pages"


def links_written(script: str) -> list:
    """Ce que la page écrit dans chaque href="${…}"."""
    return re.findall(r'href="\$\{(.*?)\}"', script)


def test_step4_links_go_through_safe_link():
    """À l'étape 4, le site d'un service et son lien Google Maps passent par safeLink."""
    script = (JS / "step4_services.js").read_text()
    assert "const siteLink = safeLink(poi.url);" in script
    assert "const mapsLink = safeLink(poi.maps_url);" in script
    assert sorted(links_written(script)) == ["mapsLink", "siteLink"]


def test_step4_refused_link_is_not_shown():
    """Un lien refusé n'est pas montré : pas de ligne « Site », et « Voir » ouvre la carte à la place de Google Maps."""
    script = (JS / "step4_services.js").read_text()
    assert "${siteLink ? `" in script
    assert "${mapsLink ? `" in script
    # Sans Google Maps, l'adresse du service revient sur la carte.
    assert "${poi.address && !mapsLink ? `" in script


def test_step5_source_goes_through_safe_link():
    """À l'étape 5, la source d'une pépite passe par safeLink, et n'est pas montrée si elle est refusée."""
    script = (JS / "step5_pepites.js").read_text()
    assert "const sourceLink = safeLink(idea.source_url);" in script
    assert "const source = sourceLink\n" in script
    assert links_written(script) == ["sourceLink"]


def test_previous_days_services_are_escaped_on_the_map():
    """À l'étape 4, la bulle d'un service des jours précédents montre son nom et son type en texte."""
    script = (JS / "map-helpers.js").read_text()
    assert "`<b>${escapeHtml(poi.name)}</b><br>${escapeHtml(poi.service_type)}<br>" in script


def test_chosen_spot_is_escaped_on_the_step4_map():
    """À l'étape 4, la bulle du spot du jour montre son nom et son type en texte."""
    script = (JS / "step4_services.js").read_text()
    assert "`<b>${escapeHtml(chosenSpot.name)}</b><br>${escapeHtml(chosenSpot.type)}`" in script


def test_pages_load_safe_link_before_their_script():
    """Les pages des étapes 4 et 5 chargent map-helpers.js (escapeHtml, safeLink) avant leur propre script."""
    for name in ("step4_services", "step5_pepites"):
        page = (PAGES / f"{name}.html").read_text()
        assert page.index("js/map-helpers.js") < page.index(f"js/{name}.js")
