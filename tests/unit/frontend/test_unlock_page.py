"""
La page d'accès à Vany (frontend/templates/pages/unlock_vany.html). Le code contributeur est vérifié par l'API
(issue #23) ; le paiement n'existe pas encore (issue #197). Page rendue par le vrai front Flask, comme
test_free_limit_page.py ; ce que fait unlock_vany.js dans le navigateur est vérifié à la main.
"""
from pathlib import Path

# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

UNLOCK_SCRIPT = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "unlock_vany.js"


def unlock_page():
    """Le HTML de la page d'accès à Vany."""
    return load_front().test_client().get("/unlock-vany").get_data(as_text=True)


def test_payment_stays_announced_as_coming_soon():
    """Le paiement reste désactivé et le dit : il ne débloque rien tant que le vrai paiement n'existe pas."""
    page = unlock_page()
    assert "disabled>Paiement bientôt disponible</button>" in page
    assert "Le paiement n'est pas encore en service" in page
    assert "js/unlock.js" not in page


def test_code_form_is_sent_to_the_server():
    """Le champ du code est actif, et le script de la page l'envoie à l'API, qui seule décide : avant, tout texte passait."""
    page = unlock_page()
    assert "Codes bientôt disponibles" not in page
    assert "data-unlock-input" in page and "js/unlock_vany.js" in page
    script = UNLOCK_SCRIPT.read_text(encoding="utf-8")
    assert "/api/vany/redeem" in script and "/api/auth/me" in script
    assert "localStorage" not in script


def test_guest_is_asked_to_log_in_before_unlocking():
    """Un visiteur sans compte voit qu'il faut un compte pour débloquer Vany, avec le lien de connexion."""
    page = unlock_page()
    assert "Il faut un compte pour débloquer Vany" in page
    assert 'href="/contributor/login" class="btn btn--outline btn--block">Me connecter</a>' in page


def test_unlock_page_no_longer_opens_the_chat_to_everyone():
    """Le lien « Voir l'aperçu du chat », ouvert à tous, a disparu : seul un compte qui a Vany voit « Ouvrir le chat »."""
    page = unlock_page()
    assert "Voir l'aperçu du chat" not in page
    assert "data-unlock-done hidden" in page
