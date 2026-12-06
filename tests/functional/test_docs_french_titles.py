"""
Les titres des routes et des sections de la doc de l'API (/docs) sont en français, comme tout ce qu'une personne lit
dans le projet. Avant l'issue #476, la plupart des titres étaient en anglais (« Login user: … », « Step 1 Cities »).

Le test reste simple : il cherche dans chaque titre quelques mots anglais courants qui n'existent pas en français.
"""
import re

import pytest

# Des mots anglais fréquents dans les anciens titres, absents du français.
ENGLISH_WORDS = {"the", "returns", "get", "update", "create", "delete", "upload", "download", "login", "logout",
                 "with", "for", "of", "and", "to", "by", "is", "an", "any", "how", "step", "cities", "hikes", "files", "authentication"}


@pytest.fixture(scope="module")
def routes():
    """Les routes de la doc OpenAPI de l'application entière, telle que la lance uvicorn (main.py)."""
    import main
    return [(path, route) for path, methods in main.app.openapi()["paths"].items() for route in methods.values()]


def english_words_in(title: str) -> set:
    """Les mots anglais de la liste qu'on trouve dans un titre (en minuscules, mot entier)."""
    return set(re.findall(r"[a-zà-ÿ]+", title.lower())) & ENGLISH_WORDS


def test_each_route_has_a_french_title(routes):
    """Chaque route de /docs a un titre écrit à la main (summary), sans mot anglais."""
    missing = [path for path, route in routes if "summary" not in route]
    english = {route["summary"]: english_words_in(route["summary"])
               for _, route in routes if english_words_in(route.get("summary", ""))}
    assert missing == []
    assert english == {}


def test_each_section_has_a_french_name(routes):
    """Chaque section de /docs (tags) porte un nom sans mot anglais : « Étape 1 · Villes », pas « Step 1 Cities »."""
    tags = {tag for _, route in routes for tag in route.get("tags", [])}
    assert {tag for tag in tags if english_words_in(tag)} == set()
