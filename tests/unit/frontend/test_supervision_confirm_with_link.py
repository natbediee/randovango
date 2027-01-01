"""
« Confirmer et afficher le lieu » dans la page Services : les corrections de la carte partent avec la confirmation.
Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le JavaScript comme du texte.
"""
import re
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "supervision_services.js").read_text()


def function_body(name: str) -> str:
    """Le texte d'une fonction du script, de sa déclaration à son accolade fermante."""
    return re.search(rf"^(?:async )?function {name}\(.*?^\}}", SCRIPT, re.DOTALL | re.MULTILINE).group()


def test_the_confirmation_carries_the_corrections():
    """Le lien Google Maps collé part dans la même demande que la confirmation, qui n'est donc plus refusée."""
    assert "confirmedSheet = sheets[0].changes;" in function_body("decide")
    assert "cardNote(card), months, confirmedSheet, savedIds)" in function_body("decide")
    assert "mois: months, fiche," in function_body("send")


def test_the_page_says_that_saving_a_link_keeps_the_service_hidden():
    """La phrase sous les boutons dit que « Enregistrer mes corrections » garde le service caché, même avec un lien Google Maps."""
    assert ("« Enregistrer mes corrections » garde le lieu à confirmer, caché au voyageur, même avec un lien Google Maps."
            in SCRIPT)


def test_the_confirmation_does_not_save_the_sheet_first():
    """Confirmer n'est plus parmi les décisions qui enregistrent la fiche dans une première demande."""
    [actions] = re.findall(r"const SAVE_FIRST_ACTIONS = \[(.*?)\];", SCRIPT)
    assert "valider_pepite" not in actions and "CONFIRM_ACTION" not in actions
