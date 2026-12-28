"""
Chaque route de la doc de l'API (/docs) a une description : la docstring de sa fonction. Fin décembre 2026, quatre routes
n'en avaient pas (la lecture d'un voyage, et le choix d'un jour aux étapes 2, 3 et 4), et d'autres montraient à tous des
notes de travail, comme des numéros d'issue.
"""
import re

import pytest

# Un numéro d'issue dans un texte : « issue #384 », « carte #186 », « #275 ».
ISSUE_NUMBER = re.compile(r"#\d+")


@pytest.fixture(scope="module")
def docs() -> dict:
    """La doc OpenAPI de l'application entière, telle que la lance uvicorn (main.py)."""
    import main
    return main.app.openapi()


def written_description(route: dict) -> str:
    """La description écrite à la main : sans la première ligne, le niveau d'accès que api/access.py ajoute partout."""
    _access, _, written = route.get("description", "").partition("\n\n")
    return written.strip()


def test_each_route_has_a_description(docs):
    """Chaque route de /docs a une description écrite à la main, en plus de son niveau d'accès."""
    missing = [f"{method.upper()} {path}" for path, methods in docs["paths"].items()
               for method, route in methods.items() if not written_description(route)]
    assert missing == []


def test_no_issue_number_is_shown(docs):
    """Aucun texte de /docs (routes et modèles) ne montre de numéro d'issue : il ne dit rien à qui lit la documentation."""
    texts = {f"{method.upper()} {path}": f"{route['summary']} {route['description']}"
             for path, methods in docs["paths"].items() for method, route in methods.items()}
    texts |= {name: schema.get("description", "") for name, schema in docs["components"]["schemas"].items()}
    assert [name for name, text in texts.items() if ISSUE_NUMBER.search(text)] == []
