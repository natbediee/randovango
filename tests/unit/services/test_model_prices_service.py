"""
Les modèles des agents et leur tarif, montrés dans la supervision (services/model_prices_service.py, issue #364).

Aucun .env ni réseau : les réglages et le taux de la BCE sont posés par chaque test. Le taux par défaut, 1,20 $ pour un
euro, compense exactement la TVA de 20 % : un dollar fait un euro TTC.
"""
from datetime import date

import pytest

from agents import llm_config, llm_prices
from services import model_prices_service
from services.exchange_rate_service import RateUnavailable


@pytest.fixture
def env(monkeypatch):
    """La décision du 30 décembre 2026 : la base par l'API de Claude, les pépites d'un voyage par Perplexity."""
    monkeypatch.setattr(llm_config.ServiceUtil, "load_env", staticmethod(lambda: None))
    for name, value in {"LLM_ENGINE": "claude-api", "LLM_ENGINE_PEPITES": "perplexity",
                        "LLM_MODEL_QUALITE": "claude-opus-5-5", "LLM_MODEL_RAPIDE": "claude-sonnet-5-5",
                        "LLM_MODEL_PERPLEXITY": "openai/gpt-6-luna"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(model_prices_service.exchange_rate_service, "rate_for",
                        lambda day: {"usd_per_eur": 1.20, "rate_date": date(2026, 12, 7), "same_day": True})
    return monkeypatch


def test_each_usage_shows_its_provider_its_model_and_its_price(env):
    """La base est chez Claude (Opus, Sonnet), les pépites d'un voyage chez Perplexity, chacun avec son tarif en dollars et en euros."""
    state = model_prices_service.models_state()
    assert [(usage["fournisseur"], usage["modele"]) for usage in state["usages"]] == [
        ("Claude (API)", "claude-opus-5-5"), ("Claude (API)", "claude-sonnet-5-5"), ("Perplexity", "openai/gpt-6-luna")]
    qualite, _rapide, pepites = [usage["tarif_par_million"] for usage in state["usages"]]
    assert qualite["input"] == {"usd": 4.00, "eur": 4.00} and qualite["cache_write"]["usd"] == pytest.approx(5.00)
    assert pepites["output"]["usd"] == 0.50
    assert state["alertes"] == []


def test_every_agent_is_in_one_usage() -> None:
    """Chaque agent est dans un usage et un seul : la supervision montre le fournisseur et le modèle de tous."""
    shown = [agent for _name, _role, agents in model_prices_service.USAGES for agent in agents]
    assert sorted(shown) == sorted(llm_config.AGENTS)


def test_each_usage_has_its_web_searches_and_its_date(env):
    """Chaque usage donne le prix de 1 000 recherches web et la date du relevé de son fournisseur : Claude pour la base, Perplexity pour les pépites."""
    qualite, rapide, pepites = model_prices_service.models_state()["usages"]
    for claude in (qualite, rapide):
        assert claude["recherches_web_par_mille"] == {"usd": 10.00, "eur": 10.00}
        assert claude["releve_le"] == llm_prices.PRICES_DATE
    assert pepites["recherches_web_par_mille"] == {"usd": 2.50, "eur": 2.50}
    assert pepites["releve_le"] == llm_prices.PERPLEXITY_PRICES_DATE


def test_the_four_prices_of_claude_and_perplexity(env):
    """Entrée, sortie, cache lu et cache écrit : les quatre prix d'un modèle de Claude et de celui de Perplexity, en dollars."""
    qualite, _rapide, pepites = model_prices_service.models_state()["usages"]
    kinds = ("input", "output", "cache_read", "cache_write")
    assert [qualite["tarif_par_million"][kind]["usd"] for kind in kinds] == pytest.approx([4.00, 20.00, 0.20, 5.00])
    assert [pepites["tarif_par_million"][kind]["usd"] for kind in kinds] == pytest.approx([0.10, 0.50, 0.01, 0.125])


def test_a_perplexity_model_without_a_price_holds_nothing(env):
    """Un modèle de Perplexity sans tarif est signalé sans parler de l'abonnement, et ne retient rien : Perplexity donne le prix de chaque appel."""
    env.setenv("LLM_MODEL_PERPLEXITY", "openai/gpt-7")
    state = model_prices_service.models_state()
    assert state["usages"][2]["tarif_par_million"] is None
    assert "openai/gpt-7" in state["alertes"][0] and "Perplexity donne lui-même le prix" in state["alertes"][0]
    assert "à ajouter dans agents/llm_prices.py" in state["alertes"][0] and "abonnement" not in state["alertes"][0]
    assert model_prices_service.missing_price_reason() is None


def test_a_claude_model_without_a_price_is_named(env):
    """Par l'API de Claude, un modèle sans tarif est nommé et retient les dépenses ; par l'abonnement, il est seulement signalé."""
    env.setenv("LLM_MODEL_RAPIDE", "claude-sonnet-6-0")
    assert "claude-sonnet-6-0 (Base, niveau rapide)" in model_prices_service.missing_price_reason()
    alert = model_prices_service.models_state()["alertes"][0]
    assert "à ajouter dans agents/llm_prices.py" in alert and "les passages payants et Vany sont retenus" in alert
    env.setenv("LLM_ENGINE", "claude-code")
    assert model_prices_service.missing_price_reason() is None
    assert "abonnement" in model_prices_service.models_state()["alertes"][0]


def test_the_api_of_claude_for_the_pepites_alone_needs_their_price(env):
    """La base par l'abonnement, les pépites par l'API de Claude : seul le modèle des pépites doit avoir un tarif."""
    env.setenv("LLM_ENGINE", "claude-code")
    env.setenv("LLM_ENGINE_PEPITES", "claude-api")
    env.setenv("LLM_MODEL_RAPIDE", "claude-sonnet-6-0")
    assert model_prices_service.missing_price_reason() is None
    env.setenv("LLM_MODEL_QUALITE", "claude-opus-6-0")
    assert "claude-opus-6-0 (Pépites d'un voyage)" in model_prices_service.missing_price_reason()


def test_a_wrong_setting_is_said_on_the_page(env):
    """Un moteur inconnu ou un modèle absent du .env se lit dans Réglages, au lieu d'une page en erreur."""
    env.setenv("LLM_ENGINE_PEPITES", "claude")
    env.delenv("LLM_MODEL_QUALITE")
    state = model_prices_service.models_state()
    alerts, qualite, pepites = state["alertes"], state["usages"][0], state["usages"][2]
    assert "LLM_MODEL_QUALITE manque" in alerts[0] and "LLM_ENGINE_PEPITES inconnu : claude" in alerts[1]
    assert "LLM_MODEL_QUALITE" in model_prices_service.missing_price_reason()
    # Le fournisseur de la base reste connu, donc ses recherches web aussi ; celui des pépites ne l'est pas.
    assert qualite["modele"] is None and qualite["recherches_web_par_mille"]["usd"] == 10.00
    assert (pepites["fournisseur"], pepites["recherches_web_par_mille"], pepites["releve_le"]) == (None, None, None)


def test_without_any_rate_the_prices_stay_in_dollars(env):
    """Sans taux de la BCE connu, le tarif reste lisible en dollars, et la conversion en euros est vide."""
    def rate_for(day):
        raise RateUnavailable("aucun taux de la BCE connu")
    env.setattr(model_prices_service.exchange_rate_service, "rate_for", rate_for)
    state = model_prices_service.models_state()
    assert state["usages"][0]["tarif_par_million"]["input"] == {"usd": 4.00, "eur": None}
    assert state["usages"][0]["recherches_web_par_mille"] == {"usd": 10.00, "eur": None}
    assert state["taux"] is None
