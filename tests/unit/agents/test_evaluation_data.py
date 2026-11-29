"""
Tests du jeu d'évaluation versionné de la chaîne des services (tests/evaluation) : son format, ses champs, ses
doublons, la répartition de ses cas, et l'absence de donnée personnelle. Ils lisent les fichiers du dépôt, sans base ni
agent : un jeu abîmé à la main ou mal reconstruit fait échouer la CI avant toute évaluation.
"""
import json
import re
from collections import Counter
from functools import cache
from pathlib import Path

from agents import evaluation_set
from services import service_store

DATA_DIR = Path(__file__).resolve().parents[2] / "evaluation"
CASE_FIELDS = {"id", "categorie", "commune", "nom", "trace", "version_consignes", "vu_dans", "attendu", "source"}
CATEGORY_KEYS = {category.key for category in evaluation_set.CATEGORIES}
# Les minimums du jeu : assez de cas de chaque sorte pour qu'une mesure veuille dire quelque chose.
MIN_CASES = 25
MIN_PER_ANSWER = 5
MIN_DOUBTS = 3


@cache
def _cases() -> list:
    return json.loads((DATA_DIR / "cases.json").read_text())


@cache
def _trace(path: str) -> dict:
    return json.loads((DATA_DIR / "traces" / path).read_text())


def _terrain() -> list:
    return json.loads((DATA_DIR / "terrain.json").read_text())


def _agent_doubted(case: dict) -> bool:
    """La chaîne avait-elle envoyé ce lieu en relecture humaine (a_relire dans sa trace) ?"""
    return any(evaluation_set.same_place(row["nom"], case["nom"]) and row.get("a_relire")
               for row in _trace(case["trace"]).get("final") or [])


# --- Le format ---

def test_every_case_has_all_its_fields():
    """Chaque cas du jeu porte tous ses champs, et rien de plus."""
    for case in _cases():
        assert set(case) == CASE_FIELDS, case["id"]


def test_every_case_names_a_known_category():
    """Chaque cas appartient à une catégorie de la chaîne des services (restaurants, commerces, supermarchés, laveries)."""
    assert {case["categorie"] for case in _cases()} <= CATEGORY_KEYS


def test_every_expected_answer_says_whether_the_service_is_shown():
    """La réponse attendue dit toujours si le voyageur doit voir le service, et la saison seulement si on la connaît."""
    for case in _cases():
        expected = case["attendu"]
        assert isinstance(expected["visible"], bool), case["id"]
        assert set(expected) <= {"visible", "saisonnier"}, case["id"]


def test_every_case_says_where_it_comes_from():
    """Chaque cas dit sa source : un cas terrain avec sa raison, ou les décisions de la supervision qui l'ont tranché."""
    for case in _cases():
        source = case["source"]
        if source["type"] == "terrain":
            assert source["raison"], case["id"]
        else:
            assert source["type"] == "supervision" and source["decisions"], case["id"]


def test_every_trace_exists_and_went_to_the_end():
    """La trace de chaque cas est dans le jeu, et c'est celle d'un passage allé au bout (une liste de lieux rendus)."""
    for case in _cases():
        trace = _trace(case["trace"])
        assert trace["final"] is not None, case["id"]
        assert case["version_consignes"] == trace.get("version"), case["id"]


def test_where_the_place_was_seen_matches_its_trace():
    """« vu_dans » dit vrai : le lieu est bien parmi les rendus, les écartés, ou nulle part dans sa trace."""
    for case in _cases():
        assert case["vu_dans"] in ("final", "ecartes", None), case["id"]
        if case["source"]["type"] == "terrain":
            assert evaluation_set.place_in_trace(_trace(case["trace"]), case["nom"]) == case["vu_dans"], case["id"]


def test_traces_keep_no_raw_answer():
    """Les traces du jeu sont allégées : ni recherches, ni contrôle, ni analyse brute."""
    for path in {case["trace"] for case in _cases()}:
        assert not set(evaluation_set.HEAVY_KEYS) & set(_trace(path)), path


# --- Les doublons ---

def test_no_case_appears_twice():
    """Aucun identifiant de cas n'est en double."""
    ids = Counter(case["id"] for case in _cases())
    assert [case_id for case_id, count in ids.items() if count > 1] == []


def test_no_place_is_judged_twice():
    """Un même service n'est jugé qu'une fois, même sous deux noms de passage (Lochrist et Le Conquet)."""
    places = Counter((case["categorie"], service_store.compact_name(case["nom"])) for case in _cases())
    assert [place for place, count in places.items() if count > 1] == []


# --- La répartition ---

def test_the_set_is_big_enough():
    """Le jeu compte assez de cas pour qu'un accord mesuré veuille dire quelque chose."""
    assert len(_cases()) >= MIN_CASES


def test_the_set_holds_services_to_show_and_to_hide():
    """Le jeu a des services à montrer et des services à cacher : un agent qui montre tout n'y aurait pas un bon score."""
    answers = Counter(case["attendu"]["visible"] for case in _cases())
    assert answers[True] >= MIN_PER_ANSWER and answers[False] >= MIN_PER_ANSWER


def test_the_set_holds_doubts_of_the_agent():
    """Le jeu a des services que la chaîne avait envoyés en relecture : c'est là qu'on mesure les doutes."""
    assert sum(_agent_doubted(case) for case in _cases()) >= MIN_DOUBTS


def test_the_set_covers_restaurants_and_shops():
    """Les restaurants et les commerces ont chacun des cas à montrer et des cas à cacher."""
    for category in ("restaurants", "commerces"):
        answers = {case["attendu"]["visible"] for case in _cases() if case["categorie"] == category}
        assert answers == {True, False}, category


# --- Les cas terrain ---

def test_every_terrain_case_is_in_the_set_with_its_answer():
    """Chaque cas terrain du Conquet et de Plougonvelin est dans le jeu, avec la réponse donnée sur place."""
    by_id = {case["id"]: case for case in _cases()}
    for item in _terrain():
        case_id = evaluation_set.case_id(item["categorie"], item["commune"], item["nom"])
        assert by_id[case_id]["attendu"] == item["attendu"], case_id


def test_lagadec_is_expected_shown():
    """Lagadec, inscrit au registre à son nom, devait être montré : on le croyait fermé le 11 novembre 2026, il a ouvert la semaine suivante."""
    case = next(case for case in _cases() if case["id"] == "commerces/plougonvelin/lagadec_vins_et_boissons")
    assert case["attendu"] == {"visible": True}


# --- Aucune donnée personnelle ---

def test_no_case_names_who_decided():
    """Aucun cas ne dit qui a pris la décision, ni ne recopie ses notes."""
    text = (DATA_DIR / "cases.json").read_text()
    assert "decided_by" not in text and '"note"' not in text


def test_no_file_of_the_set_holds_an_email_address():
    """Aucun fichier du jeu, traces comprises, ne contient d'adresse électronique."""
    for path in DATA_DIR.rglob("*.json"):
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", path.read_text()), path.name
