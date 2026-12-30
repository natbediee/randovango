import pytest

from agents import llm_config
from agents.llm_prices import has_price
from agents.llm_service import ClaudeCodeLLMService, LLMService, PerplexityLLMService


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setattr(llm_config.ServiceUtil, "load_env", staticmethod(lambda: None))
    monkeypatch.setenv("LLM_ENGINE", "claude-code")
    monkeypatch.setenv("LLM_MODEL_QUALITE", "opus-x")
    monkeypatch.setenv("LLM_MODEL_RAPIDE", "sonnet-x")
    monkeypatch.setenv("LLM_MODEL_PERPLEXITY", "luna-x")
    monkeypatch.delenv("LLM_ENGINE_PEPITES", raising=False)


def test_an_agent_gets_the_model_of_its_level(settings, monkeypatch) -> None:
    assert llm_config.model_of("discover_places") == "opus-x"
    monkeypatch.setitem(llm_config.AGENTS, "discover_places", llm_config.AgentConfig(llm_config.RAPIDE, "low", 60))
    assert llm_config.model_of("discover_places") == "sonnet-x"


def test_the_service_carries_the_settings_of_the_agent(settings) -> None:
    service = llm_config.make_llm_service("verify_spots")
    assert isinstance(service, ClaudeCodeLLMService)
    assert (service.model, service.effort, service.timeout) == ("opus-x", "high", 400)
    assert service.tools == llm_config.WEB_TOOLS
    assert llm_config.make_llm_service("choose_pepites").tools == []


def test_a_missing_setting_fails_right_away(settings, monkeypatch) -> None:
    monkeypatch.delenv("LLM_MODEL_QUALITE")
    with pytest.raises(llm_config.LLMConfigError, match="LLM_MODEL_QUALITE"):
        llm_config.make_llm_service("choose_pepites")


def test_an_unknown_engine_is_refused(settings, monkeypatch) -> None:
    monkeypatch.setenv("LLM_ENGINE", "autre")
    with pytest.raises(llm_config.LLMConfigError, match="LLM_ENGINE"):
        llm_config.engine()


def test_the_api_engine_serves_a_web_agent_with_its_cap(settings, monkeypatch) -> None:
    """Par l'API, un agent web reçoit la recherche web avec son plafond, son effort et les sites exclus bloqués."""
    monkeypatch.setenv("LLM_ENGINE", "api")
    service = llm_config.make_llm_service("find_pepites")
    assert isinstance(service, LLMService)
    assert (service.effort, service.timeout, service.web_max_uses) == ("medium", 600, 25)
    assert "tripadvisor.com" in service.blocked_domains


def test_the_api_engine_gives_no_web_to_an_agent_without_it(settings, monkeypatch) -> None:
    """Par l'API, un agent sans recherche web (choose_pepites) ne reçoit aucun outil."""
    monkeypatch.setenv("LLM_ENGINE", "api")
    assert llm_config.make_llm_service("choose_pepites").web_max_uses == 0


def test_the_api_engine_declares_our_mcp_tools_in_the_request(settings, monkeypatch) -> None:
    """Par l'API, l'outil des témoignages de verify_spots devient un outil déclaré dans la requête, que notre code exécute."""
    from agents import verify_spots
    monkeypatch.setenv("LLM_ENGINE", "api")
    service = llm_config.make_llm_service("verify_spots", mcp_servers=verify_spots.MCP_SERVERS,
                                          mcp_tools=verify_spots.MCP_TOOLS)
    assert list(service.local_tools) == ["mcp__randovango__temoignages_commune"]


def test_an_unknown_mcp_tool_is_refused_before_any_call(settings, monkeypatch) -> None:
    """Par l'API, un outil MCP que le moteur ne sait pas déclarer est refusé tout de suite, avant tout appel."""
    monkeypatch.setenv("LLM_ENGINE", "api")
    with pytest.raises(llm_config.LLMConfigError, match="mcp__autre__outil"):
        llm_config.make_llm_service("verify_spots", mcp_servers={"autre": {}}, mcp_tools=["mcp__autre__outil"])


def test_every_web_agent_has_a_cap() -> None:
    """Chaque agent web a un plafond de recherches : sans lui, l'API le laisserait chercher sans limite."""
    assert all(config.max_uses > 0 for config in llm_config.AGENTS.values() if config.web)


def test_an_option_forces_the_engine_and_the_model(settings) -> None:
    service = llm_config.make_llm_service("harmonize_spots", chosen_engine="api", model="autre")
    assert isinstance(service, LLMService) and service.model == "autre"


def test_the_perplexity_engine_serves_an_agent_without_web(settings, monkeypatch) -> None:
    """LLM_ENGINE=perplexity suffit pour que choose_pepites change de fournisseur : autre modèle, réglages de l'agent, pas de web."""
    monkeypatch.setenv("LLM_ENGINE", "perplexity")
    service = llm_config.make_llm_service("choose_pepites")
    assert isinstance(service, PerplexityLLMService)
    assert (service.model, service.effort, service.timeout) == ("luna-x", "low", 120)
    assert service.web_max_steps == 0


def test_the_perplexity_engine_searches_the_web_without_the_excluded_sites(settings, monkeypatch) -> None:
    """find_pepites, qui cherche sur le web, tourne aussi avec Perplexity : tours plafonnés, sites exclus transmis."""
    monkeypatch.setenv("LLM_ENGINE", "perplexity")
    service = llm_config.make_llm_service("find_pepites")
    assert service.web_max_steps == llm_config.AGENTS["find_pepites"].max_uses
    assert "tripadvisor.fr" in service.blocked_domains


def test_the_perplexity_engine_refuses_an_agent_with_our_tools(settings, monkeypatch) -> None:
    """Un agent qui se sert de nos propres outils est refusé avec Perplexity : il répondrait sans avoir tout lu."""
    monkeypatch.setenv("LLM_ENGINE", "perplexity")
    with pytest.raises(llm_config.LLMConfigError, match="find_restaurants"):
        llm_config.make_llm_service("find_restaurants", mcp_tools=["mcp__randovango__temoignages_commune"])


def test_a_forced_engine_brings_its_own_model(settings) -> None:
    """Forcer Perplexity à la main, avec Claude dans le .env, ne lui envoie pas le nom du modèle réglé pour Claude."""
    assert llm_config.make_llm_service("choose_pepites", chosen_engine="perplexity").model == "luna-x"


def test_the_perplexity_model_has_a_price() -> None:
    """Le modèle de Perplexity donné dans .env.example a son tarif : la supervision le montre, sans annoncer de tarif manquant."""
    assert has_price("openai/gpt-6-luna")


def test_the_pepites_of_a_trip_change_engine_alone(settings, monkeypatch) -> None:
    """LLM_ENGINE_PEPITES=perplexity : chercher et choisir les pépites passent par Perplexity, la base reste sur Claude (décision du 30 décembre 2026)."""
    monkeypatch.setenv("LLM_ENGINE_PEPITES", "perplexity")
    for agent in ("find_pepites", "choose_pepites"):
        service = llm_config.make_llm_service(agent)
        assert isinstance(service, PerplexityLLMService) and service.model == "luna-x"
    for agent in llm_config.AGENTS.keys() - {"find_pepites", "choose_pepites"}:
        assert isinstance(llm_config.make_llm_service(agent), ClaudeCodeLLMService)
    assert (llm_config.model_of("find_pepites"), llm_config.model_of("discover_places")) == ("luna-x", "opus-x")


@pytest.mark.parametrize("value", ["", "  "])
def test_without_its_own_setting_the_pepites_follow_the_general_engine(settings, monkeypatch, value) -> None:
    """LLM_ENGINE_PEPITES absent ou laissé vide : les pépites gardent le moteur de tous les agents."""
    assert llm_config.engine("find_pepites") == "claude-code"
    monkeypatch.setenv("LLM_ENGINE_PEPITES", value)
    assert llm_config.engine("find_pepites") == "claude-code"


@pytest.mark.parametrize("written, engine", [("claude-abonnement", "claude-code"), ("claude-api", "api"),
                                             ("claude-code", "claude-code"), ("api", "api"),
                                             ("perplexity", "perplexity")])
def test_the_names_of_the_env_give_the_engine(settings, monkeypatch, written, engine) -> None:
    """Le .env nomme le fournisseur (claude-abonnement, claude-api, perplexity) ; les anciens noms, lus par les autres branches, marchent encore."""
    monkeypatch.setenv("LLM_ENGINE", written)
    assert llm_config.engine() == engine


def test_an_unknown_engine_for_the_pepites_names_its_setting(settings, monkeypatch) -> None:
    """Un moteur inconnu pour les pépites : le message nomme LLM_ENGINE_PEPITES et les valeurs possibles, et la base n'est pas gênée."""
    monkeypatch.setenv("LLM_ENGINE_PEPITES", "claude")
    with pytest.raises(llm_config.LLMConfigError, match="LLM_ENGINE_PEPITES inconnu : claude .*claude-api"):
        llm_config.make_llm_service("find_pepites")
    assert llm_config.engine("find_restaurants") == "claude-code"


def test_a_missing_perplexity_model_is_said_clearly(settings, monkeypatch) -> None:
    """Sans modèle pour Perplexity dans le .env, le message nomme la variable à remplir ; Claude, lui, ne la demande pas."""
    monkeypatch.delenv("LLM_MODEL_PERPLEXITY")
    assert llm_config.make_llm_service("find_pepites").model == "opus-x"
    monkeypatch.setenv("LLM_ENGINE_PEPITES", "perplexity")
    with pytest.raises(llm_config.LLMConfigError, match="LLM_MODEL_PERPLEXITY manque"):
        llm_config.make_llm_service("find_pepites")


def test_the_model_of_a_service_is_known_without_an_engine(settings, monkeypatch) -> None:
    """Sans LLM_ENGINE, le modèle d'un agent des services reste connu : l'évaluation, dans la CI, ne règle que les modèles."""
    monkeypatch.delenv("LLM_ENGINE")
    assert llm_config.model_of("find_restaurants") == "sonnet-x"


def test_every_agent_has_a_known_level() -> None:
    assert all(config.niveau in llm_config.MODEL_VARS for config in llm_config.AGENTS.values())
