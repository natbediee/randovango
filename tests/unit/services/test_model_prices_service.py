"""
Les modèles des agents et leur tarif, montrés dans la supervision (services/model_prices_service.py, issue #364).

Aucun .env ni réseau : le modèle de chaque niveau, le moteur et le taux de la BCE sont posés par chaque test. Le taux
par défaut, 1,20 $ pour un euro, compense exactement la TVA de 20 % : un dollar fait un euro TTC.
"""
from datetime import date

import pytest

from agents.llm_config import LLMConfigError
from services import model_prices_service
from services.exchange_rate_service import RateUnavailable


@pytest.fixture
def env(monkeypatch):
    """Le modèle de chaque niveau (None : absent du .env), le moteur, et le taux du jour (None : aucun taux connu)."""
    state = {"models": {"qualite": "claude-opus-5-5", "rapide": "claude-sonnet-5-5"}, "engine": "api",
             "rate": {"usd_per_eur": 1.20, "rate_date": date(2026, 12, 7), "same_day": True}}

    def level_model(level, engine=None):
        if state["models"][level] is None:
            raise LLMConfigError(f"LLM_MODEL_{level.upper()} manque dans le .env")
        return state["models"][level]

    def rate_for(day):
        if state["rate"] is None:
            raise RateUnavailable("aucun taux de la BCE connu")
        return state["rate"]

    config = model_prices_service.llm_config
    monkeypatch.setattr(config, "level_model", level_model)
    monkeypatch.setattr(config, "engine", lambda: state["engine"])
    monkeypatch.setattr(model_prices_service.exchange_rate_service, "rate_for", rate_for)
    return state


def test_each_level_shows_its_model_its_agents_and_its_price_in_dollars_and_euros(env):
    """Le niveau qualité montre Opus 5.5, ses agents (dont verify_spots) et son tarif : 4 $ l'entrée, soit 4 € TTC au taux du test."""
    state = model_prices_service.models_state()
    qualite, rapide = state["niveaux"]
    assert qualite["modele"] == "claude-opus-5-5" and "verify_spots" in qualite["agents"]
    assert qualite["tarif_par_million"]["input"] == {"usd": 4.00, "eur": 4.00}
    assert qualite["tarif_par_million"]["cache_write"]["usd"] == pytest.approx(5.00)
    assert rapide["modele"] == "claude-sonnet-5-5" and "find_restaurants" in rapide["agents"]


def test_the_web_searches_and_the_date_of_the_prices_are_shown(env):
    """Les recherches web (10 $ les 1 000) et la date du relevé des prix accompagnent le tarif des modèles."""
    state = model_prices_service.models_state()
    assert state["recherches_web_par_mille"] == {"usd": 10.00, "eur": 10.00}
    assert state["releve_le"] == model_prices_service.llm_prices.PRICES_DATE
    assert state["tarif_manquant"] is None


def test_the_price_of_a_web_search_follows_the_engine(env):
    """Avec Perplexity, la supervision montre le prix de sa recherche web (2,50 $ les 1 000), pas celui d'Anthropic."""
    env["engine"] = "perplexity"
    assert model_prices_service.models_state()["recherches_web_par_mille"]["usd"] == 2.50


def test_a_model_without_a_price_is_named(env):
    """Un modèle du .env absent du tarif est nommé, avec son niveau, et sa ligne n'a pas de tarif."""
    env["models"]["rapide"] = "claude-sonnet-6-0"
    state = model_prices_service.models_state()
    assert state["niveaux"][1]["tarif_par_million"] is None
    assert "claude-sonnet-6-0 (niveau rapide)" in state["tarif_manquant"]


def test_a_level_without_a_model_in_the_env_is_named(env):
    """Un niveau sans modèle dans le .env est signalé comme un tarif manquant : on ne saurait pas compter ses appels."""
    env["models"]["qualite"] = None
    assert "aucun modèle réglé pour le niveau qualite" in model_prices_service.missing_price_reason()


def test_without_any_rate_the_prices_stay_in_dollars(env):
    """Sans taux de la BCE connu, le tarif reste lisible en dollars, et la conversion en euros est vide."""
    env["rate"] = None
    state = model_prices_service.models_state()
    assert state["niveaux"][0]["tarif_par_million"]["input"] == {"usd": 4.00, "eur": None}
    assert state["taux"] is None

