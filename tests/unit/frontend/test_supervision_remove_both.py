"""
« Retirer les deux lieux » dans la file « Doublons » de la page Services : visible dès l'ouverture, il montre ce qui va
se passer avant de valider. Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le JavaScript comme du
texte.
"""
import re
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "supervision_services.js").read_text()


def function_body(name: str) -> str:
    """Le texte d'une fonction du script, de sa déclaration à son accolade fermante."""
    return re.search(rf"^(?:async )?function {name}\(.*?^\}}", SCRIPT, re.DOTALL | re.MULTILINE).group()


def test_the_button_is_there_before_any_choice():
    """Sans rien cocher, la carte d'un doublon montre « Retirer les deux lieux » (« Ancien vendangeoir » demandait un détour)."""
    assert "if (!kept) return duplicateChoice(card);" in function_body("duplicateDecision")
    assert "Retirer les deux lieux</button>" in function_body("duplicateChoice")


def test_the_button_decides_nothing_by_itself():
    """Le premier clic redessine la carte sans rien enregistrer ; seul « Valider » envoie la décision."""
    assert "askRemoveBoth(" in function_body("duplicateChoice") and "decide(" not in function_body("duplicateChoice")
    assert "decide(" not in function_body("askRemoveBoth") and "redrawCard(key)" in function_body("askRemoveBoth")
    assert "'retirer_les_deux')\">Valider</button>" in function_body("removalDecision")


def test_both_places_are_announced_as_hidden_before_validating():
    """Avant de valider, une phrase et « Sera masqué » sur chaque lieu le disent, avec un retour possible au choix."""
    assert "Les deux lieux seront masqués" in function_body("removalDecision")
    assert "clearChoice(" in function_body("removalDecision")
    assert "Sera masqué" in function_body("placeColumn")


def test_unchecking_the_kept_place_does_not_ask_to_remove_both():
    """Décocher le seul lieu gardé ramène à l'ouverture : retirer les deux lieux passe toujours par son bouton."""
    assert "else delete keptPlaces[key];" in function_body("toggleKeptPlace")
    assert "retirer_les_deux" not in function_body("duplicateAction")


def test_an_unknown_commune_is_said():
    """Un lieu en mer ou à l'étranger affiche « Commune inconnue », sans ligne manquante ni commune voisine."""
    assert "'Commune inconnue'" in function_body("placeColumn")
