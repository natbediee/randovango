"""
Le pied de page du site voyageur (partials/footer.html), selon la maquette validée le 18 décembre 2026 (issue #549) :
le logo du site, les trois liens légaux et le ©, sans l'ancienne accroche. Page rendue par le vrai front Flask.
"""
# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front


def footer_of(path):
    """Le HTML du pied de page d'une page du front, de <footer à </footer>."""
    html = load_front().test_client().get(path).get_data(as_text=True)
    return html[html.index('<footer class="rvg-footer">'):html.index("</footer>")]


def test_footer_shows_the_site_logo():
    """Le pied de page montre le même logo que l'en-tête (chapeau de Vany sur le « n »), pas un nom en texte brut."""
    footer = footer_of("/duration")
    assert 'class="rvg-logo' in footer
    assert "images/logo/hat.png" in footer


def test_footer_has_legal_links_and_copyright_only():
    """Le pied de page tient en trois liens et le © : l'accroche « Planificateur van life + rando » a disparu."""
    footer = footer_of("/how-it-works")
    for label in ("Sources, crédits et IA", "Mentions légales", "Confidentialité"):
        assert label in footer
    assert "© 2026" in footer
    assert "Planificateur van life" not in footer
