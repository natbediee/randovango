"""
Tests de l'évaluation de la chaîne des services (agents/evaluate_services.py) : ce que devient un cas, les mesures, le
seuil de validation, et l'évaluation réelle qui n'appelle aucun agent sans confirmation. Le dernier groupe rejoue le
jeu versionné : si une règle du code fait passer l'agent sous le seuil, la CI échoue.
"""
import json
from pathlib import Path

import pytest

from agents import evaluate_services
from agents.find_commerces import COMMERCES
from agents.find_restaurants import RESTAURANTS
from utils.db_utils import MySQLUtils

DATA_DIR = Path(__file__).resolve().parents[2] / "evaluation"
SHOWN, REVIEW, TO_PROVE, ABSENT = (evaluate_services.SHOWN, evaluate_services.REVIEW, evaluate_services.TO_PROVE,
                                   evaluate_services.ABSENT)


def _result(case_id, visible, outcome, verified=False):
    """Un cas évalué, réduit à ce que les mesures lisent."""
    return {"id": case_id, "attendu": {"visible": visible},
            "obtenu": {"resultat": outcome, "verifie": verified, "saisonnier": None}}


# --- Ce que devient un cas ---

def test_a_place_on_the_register_is_shown():
    """Un service inscrit au registre à son nom est montré au voyageur, même sans page (Lagadec, à Plougonvelin)."""
    row = {"nom": "Lagadec, Vins et Boissons", "pages": [], "au_registre": True}
    assert evaluate_services.outcome(COMMERCES, row, "Plougonvelin")["resultat"] == SHOWN


def test_a_place_without_any_proof_is_not_shown():
    """Un lieu rendu sans page acceptée ni registre n'est pas montré : la chaîne l'écarte au moment d'écrire."""
    row = {"nom": "Le Neuf", "pages": [{"url": "https://exemple.fr", "type_page": "agregateur", "verdict": "page_illisible"}]}
    assert evaluate_services.outcome(RESTAURANTS, row, "Ploudalmézeau")["resultat"] == ABSENT


def test_a_place_to_reread_waits_for_a_human():
    """Un lieu que la chaîne n'a pas tranché attend une relecture humaine (Le Galion, bar au registre qui dit servir des repas)."""
    row = {"nom": "Le Galion", "pages": [], "au_registre": True, "a_relire": "registre : débit de boissons"}
    assert evaluate_services.outcome(RESTAURANTS, row, "Ploudalmézeau")["resultat"] == REVIEW


def test_a_liquidated_place_is_not_shown():
    """Un lieu en liquidation judiciaire au registre n'est pas montré, sans relecture."""
    row = {"nom": "Le Marmaris", "pages": [], "au_registre": True, "alerte_registre": "Liquidation judiciaire en 2026"}
    assert evaluate_services.outcome(RESTAURANTS, row, "Brest")["resultat"] == ABSENT


def test_a_place_the_chain_lost_is_absent():
    """Un lieu que la chaîne n'a pas rendu est absent (La Balise, perdue au passage de Plougonvelin)."""
    assert evaluate_services.outcome(RESTAURANTS, None, "Plougonvelin")["resultat"] == ABSENT


# --- Les mesures ---

def test_agreement_counts_shown_and_hidden_answers():
    """L'accord compte les services montrés comme attendu et ceux cachés comme attendu ; un doute n'en est pas un."""
    metrics = evaluate_services.score([_result("a", True, SHOWN), _result("b", False, ABSENT),
                                       _result("c", True, REVIEW), _result("d", True, ABSENT)])
    assert metrics["accord"] == 0.5
    assert metrics["doutes"] == 0.25
    assert metrics["oublis"] == ["d"]


def test_a_place_shown_wrongly_with_the_badge_is_a_false_verified():
    """Un lieu montré à tort avec le badge « Vérifié » compte deux fois : montré à tort, et faux « Vérifié » (Aux Vieux Gréements)."""
    metrics = evaluate_services.score([_result("vieux_greements", False, SHOWN, verified=True), _result("x", False, SHOWN)])
    assert metrics["montres_a_tort"] == ["vieux_greements", "x"]
    assert metrics["faux_verifies"] == ["vieux_greements"]


def test_a_place_left_to_prove_counts_as_a_doubt():
    """Un lieu qui demanderait une preuve payante compte parmi les doutes, pas parmi les erreurs (Leonetti, à Plougonvelin)."""
    metrics = evaluate_services.score([_result("leonetti", False, TO_PROVE)])
    assert (metrics["accord"], metrics["doutes"], metrics["montres_a_tort"]) == (0, 1, [])


def test_the_season_is_scored_only_on_places_shown():
    """La saison n'est comptée que sur les lieux montrés dont on connaît la saison (L'Armen, d'avril à septembre)."""
    armen = {"id": "armen", "attendu": {"visible": True, "saisonnier": True},
             "obtenu": {"resultat": SHOWN, "verifie": True, "saisonnier": False}}
    assert evaluate_services.score([armen, _result("b", True, SHOWN)])["saison"] == "0 / 1"


# --- Le seuil de validation ---

def test_below_the_threshold_the_evaluation_fails():
    """Sous le seuil d'accord, ou avec trop de lieux montrés à tort, l'évaluation échoue et dit pourquoi."""
    metrics = {"accord": 0.5, "montres_a_tort": ["a", "b"], "faux_verifies": ["a", "b"]}
    assert len(evaluate_services.failures(metrics)) == 3


def test_at_the_threshold_the_evaluation_passes():
    """Au seuil, l'évaluation passe : il interdit de faire pire que la mesure du 29 novembre 2026, pas de faire pareil."""
    metrics = {"accord": evaluate_services.MIN_AGREEMENT, "montres_a_tort": ["a"] * evaluate_services.MAX_WRONGLY_SHOWN,
               "faux_verifies": ["a"] * evaluate_services.MAX_FALSE_VERIFIED}
    assert evaluate_services.failures(metrics) == []


# --- L'évaluation réelle, payante ---

class _Cursor:
    """Un faux curseur MySQL : le coût moyen d'un passage dans llm_calls, ou la ville dans cities."""
    def __init__(self, cost=1.25, city=None):
        self.cost, self.city, self.sql = cost, city, ""

    def execute(self, sql, params):
        self.sql = sql

    def fetchone(self):
        return {"moyenne": self.cost} if "llm_calls" in self.sql else self.city


def _fake_database(monkeypatch, cursor):
    from contextlib import contextmanager

    @contextmanager
    def open_cursor(dictionary=False, buffered=False):
        yield None, cursor
    monkeypatch.setattr(MySQLUtils, "open_cursor", open_cursor)


def test_without_confirmation_the_real_evaluation_only_announces_its_cost(monkeypatch):
    """Sans --oui, l'évaluation réelle annonce son coût et n'appelle aucun agent."""
    city = {"id": 2, "name": "Plougonvelin", "commune": "Plougonvelin"}
    _fake_database(monkeypatch, _Cursor(city=city))
    monkeypatch.setattr(evaluate_services.service_chain, "search_commune",
                        lambda *args: pytest.fail("un agent a été appelé sans confirmation"))
    result = evaluate_services.evaluate_real(DATA_DIR, "Plougonvelin", confirmed=False)
    assert result["lance"] is False
    assert result["plan"]["cout_estime_usd"] > 0 and result["plan"]["cas"] > 0


def test_with_confirmation_the_real_answers_are_scored(monkeypatch):
    """Avec --oui, les réponses des agents sont notées comme au rejeu : ici, une chaîne qui ne trouve rien oublie tout."""
    city = {"id": 2, "name": "Plougonvelin", "commune": "Plougonvelin"}
    _fake_database(monkeypatch, _Cursor(city=city))
    monkeypatch.setattr(evaluate_services.service_chain, "search_commune",
                        lambda category, chosen_city: {category.key: [], "ecartes": []})
    result = evaluate_services.evaluate_real(DATA_DIR, "Plougonvelin", confirmed=True)
    assert result["lance"] is True
    assert result["mesures"]["montres_a_tort"] == []
    assert "restaurants/plougonvelin/riboul" in result["mesures"]["oublis"]


def test_a_result_is_kept_with_the_prompt_version_and_the_models(monkeypatch, tmp_path):
    """Un résultat est gardé avec la version des consignes, le niveau, l'effort et le modèle de chaque agent."""
    monkeypatch.setattr(evaluate_services, "RESULTS_DIR", tmp_path)
    # Le modèle de chaque agent se lit dans le .env, que la CI n'a pas : on le donne ici.
    monkeypatch.setattr(evaluate_services, "model_of", lambda agent: "modele-de-test")
    path = evaluate_services.save_result({"mesures": {}}, "hors_ligne")
    restaurants = json.loads(path.read_text())["reglage"]["restaurants"]
    assert restaurants["prompt_version"] == RESTAURANTS.prompt_version
    assert restaurants["agents"]["find_restaurants"] == {"niveau": "rapide", "effort": "medium",
                                                         "modele": "modele-de-test"}


def test_the_prompt_versions_fit_on_one_line_for_the_image():
    """Les versions des consignes des quatre catégories tiennent en une ligne, celle écrite sur l'image du backend."""
    line = evaluate_services.prompt_versions()
    assert line.startswith(f"restaurants-{RESTAURANTS.prompt_version}.commerces-{COMMERCES.prompt_version}.")
    assert " " not in line


# --- Le jeu versionné, rejoué hors ligne ---

def test_the_offline_evaluation_calls_no_agent_and_no_database(monkeypatch):
    """L'évaluation hors ligne n'appelle ni agent ni base : la CI la lance sans rien payer."""
    monkeypatch.setattr(MySQLUtils, "connect", lambda: pytest.fail("la base a été appelée"))
    monkeypatch.setattr(evaluate_services.service_chain, "search_commune",
                        lambda *args: pytest.fail("un agent a été appelé"))
    assert evaluate_services.evaluate_offline(DATA_DIR)["mesures"]["cas"] > 0


def test_the_chain_holds_its_validation_threshold():
    """La chaîne des services tient son seuil de validation sur le jeu de cas réels : sinon une règle l'a dégradée."""
    metrics = evaluate_services.evaluate_offline(DATA_DIR)["mesures"]
    print(metrics)
    assert evaluate_services.failures(metrics) == []


def test_the_terrain_cases_get_their_expected_answer():
    """Les lieux du Conquet et de Plougonvelin connus sur place sont montrés ou cachés comme attendu, sauf La Balise, déjà perdue."""
    terrain = {case["id"] for case, _ in evaluate_services.load_set(DATA_DIR) if case["source"]["type"] == "terrain"}
    results = evaluate_services.evaluate_offline(DATA_DIR)["cas"]
    wrong = [item["id"] for item in results if item["id"] in terrain
             and not evaluate_services.is_agreement(item["attendu"], item["obtenu"])]
    assert wrong == ["restaurants/plougonvelin/la_balise"]


# --- La commande, telle que la lance la chaîne de livraison ---

def _run_command(monkeypatch, tmp_path):
    """Lance la commande hors ligne sur le jeu versionné, comme la CI."""
    monkeypatch.setattr("sys.argv", ["evaluate_services", "--jeu", str(DATA_DIR), "--sortie", str(tmp_path)])
    monkeypatch.setattr(evaluate_services, "model_of", lambda agent: "modele-de-test")
    evaluate_services.main()


def test_the_command_succeeds_and_keeps_its_result_when_the_thresholds_hold(monkeypatch, tmp_path):
    """La commande de la CI réussit quand la chaîne tient ses seuils, et garde son résultat dans le dossier demandé."""
    _run_command(monkeypatch, tmp_path)
    assert len(list(tmp_path.glob("*_hors_ligne.json"))) == 1


def test_the_command_fails_below_the_threshold(monkeypatch, tmp_path):
    """Sous le seuil de validation, la commande s'arrête avec le code 1 : la chaîne de livraison ne publie aucune image."""
    monkeypatch.setattr(evaluate_services, "MIN_AGREEMENT", 1.01)
    with pytest.raises(SystemExit) as stop:
        _run_command(monkeypatch, tmp_path)
    assert stop.value.code == 1
