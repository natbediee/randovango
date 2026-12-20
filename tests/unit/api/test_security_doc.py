"""
docs/securite.md donne, pour chaque risque OWASP suivi, le fichier de tests qui prouve la mesure prise. Ces tests
vérifient que chaque fichier de tests et chaque fichier de code cités existent toujours : un fichier renommé ou
déplacé rendrait la doc fausse sans bruit.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOC = ROOT / "docs" / "securite.md"


def cited_test_files() -> list:
    """Les fichiers de tests cités par la doc (`tests/….py`), sans doublon, dans l'ordre de la doc."""
    paths = re.findall(r"`(tests/[\w/]+\.py)`", DOC.read_text())
    return list(dict.fromkeys(paths))


def cited_code_files() -> list:
    """Les fichiers de code cités par la doc (backend/… ou frontend/…)."""
    return re.findall(r"`((?:backend|frontend)/[\w/]+\.(?:py|js))`", DOC.read_text())


def test_the_doc_cites_test_files():
    """La doc de sécurité cite bien des fichiers de tests, pour la plupart des risques (garde-fou du test suivant)."""
    assert len(cited_test_files()) >= 20


def test_every_cited_test_file_still_holds_tests():
    """Chaque fichier de tests cité dans docs/securite.md existe toujours et contient des tests."""
    missing = [path for path in cited_test_files()
               if not (ROOT / path).exists() or "def test_" not in (ROOT / path).read_text()]
    assert missing == []


def test_every_cited_code_file_exists():
    """Chaque fichier de code cité dans docs/securite.md existe toujours."""
    missing = [path for path in cited_code_files() if not (ROOT / path).exists()]
    assert missing == []
