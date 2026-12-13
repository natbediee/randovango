"""
docs/securite.md donne, pour chaque risque OWASP suivi, le test qui prouve la mesure prise. Ces tests vérifient que
chaque test et chaque fichier cités existent toujours : un test renommé ou déplacé rendrait la doc fausse sans bruit.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOC = ROOT / "docs" / "securite.md"


def cited_tests() -> list:
    """Les tests cités par la doc, sous la forme (fichier, nom du test), y compris ceux écrits sans leur fichier."""
    pairs = []
    for line in DOC.read_text().splitlines():
        # Sur une ligne, seul le premier test porte son fichier (`tests/….py::test_a`, `test_b`) :
        # les suivants sont dans le même fichier.
        test_file = None
        for path, name in re.findall(r"`(?:(tests/[\w/]+\.py)::)?(test_\w+)`", line):
            test_file = path or test_file
            pairs.append((test_file, name))
    return pairs


def cited_code_files() -> list:
    """Les fichiers de code cités par la doc (backend/… ou frontend/…)."""
    return re.findall(r"`((?:backend|frontend)/[\w/]+\.(?:py|js))`", DOC.read_text())


def test_the_doc_cites_tests():
    """La doc de sécurité cite bien des tests, pour la plupart des risques (garde-fou du test suivant)."""
    assert len(cited_tests()) >= 40


def test_every_cited_test_still_exists():
    """Chaque test cité dans docs/securite.md existe dans le fichier indiqué sur sa ligne."""
    missing = [f"{path}::{name}" for path, name in cited_tests()
               if path is None or f"def {name}(" not in (ROOT / path).read_text()]
    assert missing == []


def test_every_cited_code_file_exists():
    """Chaque fichier de code cité dans docs/securite.md existe toujours."""
    missing = [path for path in cited_code_files() if not (ROOT / path).exists()]
    assert missing == []
