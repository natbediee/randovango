"""
Les images de Vany affichées par les pages sont légères (issue #566) : l'accueil téléchargeait 406 Ko pour une image
montrée en 84 pixels de large. On lit les pages rendues par le vrai front Flask, puis le poids des fichiers cités.
"""
import re
from pathlib import Path

import pytest

# pytest met le dossier de ce test dans le chemin d'import (pas de __init__.py) : on importe le fichier voisin.
from test_free_limit_page import load_front

VANY_IMAGES = Path(__file__).parents[3] / "frontend" / "static" / "images" / "vany"
MAX_BYTES = 40_000  # « quelques dizaines de kilo-octets » : les images en font 4 à 22

# Toutes les pages qui montrent Vany, directement ou par son bandeau (partials/vany_banner.html).
PAGES_WITH_VANY = [
    "/duration", "/step5", "/results", "/chat", "/unlock-vany", "/limite-gratuite", "/how-it-works", "/contributor",
]


@pytest.mark.parametrize("path", PAGES_WITH_VANY)
def test_vany_images_are_light(path):
    """Chaque image de Vany citée par la page existe et pèse au plus 40 Ko."""
    html = load_front().test_client().get(path).get_data(as_text=True)
    names = set(re.findall(r"images/vany/([\w.-]+)", html))
    assert names, f"aucune image de Vany trouvée dans {path}"
    for name in names:
        weight = (VANY_IMAGES / name).stat().st_size
        assert weight <= MAX_BYTES, f"{name} pèse {weight} octets"
