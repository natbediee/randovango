"""
À l'étape 2, les conseils « En chemin » de Vany se demandent par paquets de 7 randos, le maximum accepté par l'API.
Avant, la page demandait toutes les randos d'un coup : à Kaysersberg (12 randos), l'API refusait la demande et aucun
conseil ne s'affichait. Le navigateur n'est pas lancé ici (pas de Node dans la CI) : on lit le fichier JavaScript,
et l'affichage est essayé à la main dans une vraie page.
"""
import re
from pathlib import Path

from api.trip_limits import MAX_TRAIL_TIPS_HIKES

STEP2_JS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js" / "step2_hike.js"


def load_trail_tips_code() -> str:
    """Le texte de la fonction loadTrailTips, de sa déclaration à son accolade fermante."""
    return re.search(r"async function loadTrailTips\(.*?\n    \}\n", STEP2_JS.read_text(), re.DOTALL).group()


def test_batch_size_is_the_api_limit():
    """La page demande les conseils par paquets de la taille exacte que l'API accepte : si l'un change, l'autre aussi."""
    size = re.search(r"const TRAIL_TIPS_BATCH_SIZE = (\d+);", STEP2_JS.read_text())
    assert int(size.group(1)) == MAX_TRAIL_TIPS_HIKES


def test_trail_tips_are_only_asked_by_batches():
    """Le seul appel aux conseils de Vany porte sur un paquet de randos, jamais sur toutes les randos de la ville."""
    assert STEP2_JS.read_text().count("/api/pepites/trail-tips") == 1
    code = load_trail_tips_code()
    assert "hikes.slice(start, start + TRAIL_TIPS_BATCH_SIZE)" in code
    assert "batch.map(hike => hike.id)" in code


def test_a_failed_batch_keeps_the_other_tips():
    """Un paquet refusé ou en panne ne fait pas disparaître les conseils des autres randos : l'erreur est attrapée par paquet."""
    code = load_trail_tips_code()
    assert code.index("batches.map(async batch") < code.index("try {") < code.index("catch (err)")
