"""
Le moteur Perplexity (agents/llm_service.py, PerplexityLLMService), le second fournisseur d'IA.

Aucun appel réel ni clé : chaque test pose la réponse HTTP que Perplexity rendrait, écrite d'après sa documentation.
"""
import json
from datetime import date, datetime

import pytest
import requests

from agents import choose_pepites, llm_service
from agents.llm_service import (LLMLimitReached, LLMTimeout, LLMTruncated, LLMUnavailable, PerplexityLLMService,
                                mesure_objet)

MODEL = "openai/gpt-6-luna"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
USAGE = {"input_tokens": 3000, "output_tokens": 1000,
         "input_tokens_details": {"cache_read_input_tokens": 1000, "cache_creation_input_tokens": 500},
         "tool_calls_details": {"search_web": {"invocation": 2}, "fetch_url": {"invocation": 1}},
         "cost": {"currency": "USD", "total_cost": 0.0062}}
SEARCH = {"type": "search_results", "queries": ["marché"], "results": []}
FETCH = {"type": "fetch_url_results", "contents": [{"url": "https://a.fr", "title": "A", "snippet": "a"},
                                                   {"url": "https://b.fr", "title": "B", "snippet": "b"}]}


class FakeResponse:
    """La réponse HTTP de Perplexity : un code, un contenu JSON et ses en-têtes."""

    def __init__(self, body: dict, status_code: int = 200, headers: dict = None):
        self.headers = headers or {}
        self.body, self.status_code, self.text = body, status_code, json.dumps(body)

    def json(self) -> dict:
        return self.body


def reply(text: str, status: str = "completed", **fields) -> FakeResponse:
    """Une réponse de Perplexity : deux recherches, deux pages lues, puis le message final avec ce texte."""
    message = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
    return FakeResponse({"status": status, "output": [SEARCH, SEARCH, FETCH, message], "usage": USAGE, **fields})


@pytest.fixture
def perplexity(monkeypatch):
    """
    Remplace l'envoi HTTP : le test pose la réponse (ou l'erreur) et relit ce qui a été envoyé. « refusals » : les refus
    rendus d'abord, avant la réponse. « pauses » : les secondes d'attente entre deux essais, sans attendre pour de vrai.
    """
    state = {"response": reply('{"ok": true}'), "sent": None, "refusals": [], "pauses": []}

    def post(url, **kwargs):
        state["sent"] = kwargs
        if state["refusals"]:
            return state["refusals"].pop(0)
        if isinstance(state["response"], Exception):
            raise state["response"]
        return state["response"]

    monkeypatch.setattr(llm_service.requests, "post", post)
    monkeypatch.setattr(llm_service.time, "sleep", state["pauses"].append)
    monkeypatch.setattr(llm_service.ServiceUtil, "load_env", staticmethod(lambda: None))
    return state


def service(**settings) -> PerplexityLLMService:
    return PerplexityLLMService(MODEL, api_key="cle-de-test", agent="find_pepites", timeout=120,
                                **settings)


def test_the_answer_comes_back_as_a_dict(perplexity) -> None:
    """La réponse finale revient en dict Python, sans les recherches ni les pages lues qui la précèdent."""
    assert service().complete_json("sys", "user", SCHEMA) == {"ok": True}


def test_the_request_imposes_the_schema(perplexity) -> None:
    """La requête impose le schéma JSON et porte les consignes et la question ; sans agent web, elle n'offre aucun outil."""
    service().complete_json("sys", "user", SCHEMA)
    body = perplexity["sent"]["json"]
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert (body["instructions"], body["input"]) == ("sys", "user")
    assert "tools" not in body


def test_a_web_agent_searches_without_the_excluded_sites(perplexity) -> None:
    """Un agent web peut chercher et lire des pages, avec un nombre de tours plafonné et sans les sites exclus."""
    service(web_max_steps=25, blocked_domains=["tripadvisor.fr"]).complete_json("sys", "user", SCHEMA)
    body = perplexity["sent"]["json"]
    search, fetch = body["tools"]
    assert search["filters"]["search_domain_filter"] == ["-tripadvisor.fr"]
    assert fetch["type"] == "fetch_url"
    assert body["max_steps"] == 25


def test_a_call_is_recorded_with_the_price_given_by_perplexity(perplexity, llm_calls) -> None:
    """Un appel laisse sa ligne dans llm_calls : coût donné par Perplexity, recherches, pages, et tokens du cache à part."""
    with mesure_objet("plan", 7):
        service().complete_json("sys", "user", SCHEMA)
    [row] = llm_calls
    assert (row["engine"], row["status"], row["objet_id"]) == ("perplexity", "reussi", 7)
    assert (row["input_tokens"], row["cache_read_tokens"], row["cache_write_tokens"]) == (1500, 1000, 500)
    assert (row["web_searches"], row["pages_read"], row["cost_usd"]) == (2, 2, 0.0062)


def test_a_truncated_answer_is_refused_but_paid(perplexity, llm_calls) -> None:
    """Une réponse coupée n'est jamais utilisée, mais son coût est compté : Perplexity la facture."""
    perplexity["response"] = reply('{"ok": tr', "incomplete", incomplete_details={"reason": "max_output_tokens"})
    with pytest.raises(LLMTruncated):
        service().complete_json("sys", "user", SCHEMA)
    assert (llm_calls[0]["status"], llm_calls[0]["cost_usd"]) == ("coupe", 0.0062)


def test_a_failed_run_says_why(perplexity) -> None:
    """Une recherche qui échoue chez Perplexity devient une erreur ordinaire, avec son explication."""
    perplexity["response"] = reply("", "failed", error={"message": "upstream structured output failed"})
    with pytest.raises(LLMUnavailable, match="upstream structured output failed"):
        service().complete_json("sys", "user", SCHEMA)


@pytest.mark.parametrize("code", [429, 503])
def test_a_busy_perplexity_is_a_passing_limit(perplexity, code) -> None:
    """Perplexity toujours saturé (429 ou 503) devient une limite passagère, après une attente bornée à 30 secondes."""
    perplexity["response"] = FakeResponse({"error": "Too many requests"}, code)
    with pytest.raises(LLMLimitReached) as raised:
        service().complete_json("sys", "user", SCHEMA)
    assert raised.value.until > datetime.now()
    assert len(perplexity["pauses"]) > 1 and sum(perplexity["pauses"]) <= 30


def test_a_refused_call_succeeds_once_spaced(perplexity, llm_calls) -> None:
    """Refusé deux fois pour trop d'appels, l'appel aboutit au troisième essai et ne laisse qu'une ligne, réussie (41 refus sur 44 à l'essai du 30 décembre 2026)."""
    perplexity["refusals"] = [FakeResponse({}, 429, {"Retry-After": "1"}) for _ in range(2)]
    assert service().complete_json("sys", "user", SCHEMA) == {"ok": True}
    assert len(perplexity["pauses"]) == 2 and all(pause >= 1 for pause in perplexity["pauses"])
    assert [(row["engine"], row["status"], row["cost_usd"]) for row in llm_calls] == [("perplexity", "reussi", 0.0062)]


def test_the_pause_follows_what_perplexity_asks(perplexity) -> None:
    """La pause dure au moins le délai demandé par Perplexity ; un délai illisible compte pour une seconde."""
    perplexity["refusals"] = [FakeResponse({}, 429, {"Retry-After": "12"}),
                              FakeResponse({}, 429, {"Retry-After": "Wed, 30 Dec 2026 12:00:00 GMT"})]
    service().complete_json("sys", "user", SCHEMA)
    assert 12 <= perplexity["pauses"][0] <= 13 and 1 <= perplexity["pauses"][1] <= 3


def test_a_long_delay_is_not_waited_for(perplexity) -> None:
    """Perplexity demande deux minutes : on n'attend pas, le voyageur ne doit pas rester bloqué."""
    perplexity["refusals"] = [FakeResponse({}, 429, {"Retry-After": "120"})]
    with pytest.raises(LLMLimitReached):
        service().complete_json("sys", "user", SCHEMA)
    assert perplexity["pauses"] == []


def test_the_key_never_shows_in_an_error(perplexity, llm_calls) -> None:
    """Si Perplexity répète la clé dans son refus, ni l'erreur ni la ligne de llm_calls ne la montrent."""
    perplexity["response"] = FakeResponse({"error": "Invalid API key: cle-de-test"}, 401)
    with pytest.raises(LLMUnavailable, match="Invalid API key") as raised:
        service().complete_json("sys", "user", SCHEMA)
    assert "cle-de-test" not in str(raised.value) + llm_calls[0]["error"]


def test_an_empty_credit_is_an_ordinary_error(perplexity, llm_calls) -> None:
    """Crédit épuisé : une erreur ordinaire, avec le message de Perplexity, car le crédit ne revient pas seul."""
    perplexity["response"] = FakeResponse({"error": "Insufficient credits"}, 402)
    with pytest.raises(LLMUnavailable, match="Insufficient credits") as raised:
        service().complete_json("sys", "user", SCHEMA)
    assert not isinstance(raised.value, LLMLimitReached)
    assert llm_calls[0]["status"] == "erreur"


def test_a_late_answer_has_an_unknown_cost(perplexity, llm_calls) -> None:
    """Sans réponse dans le délai de l'agent, l'appel finit en délai dépassé, et son coût reste inconnu plutôt que nul."""
    perplexity["response"] = requests.Timeout()
    with pytest.raises(LLMTimeout, match="120 secondes"):
        service().complete_json("sys", "user", SCHEMA)
    assert (llm_calls[0]["status"], llm_calls[0]["cost_usd"]) == ("delai", None)


def test_a_missing_key_is_said_clearly(perplexity, monkeypatch) -> None:
    """Sans clé dans le .env, le message nomme la variable à remplir, et rien n'est envoyé."""
    monkeypatch.delenv("PERPLEXITY_API_KEY", raising=False)
    with pytest.raises(LLMUnavailable, match="PERPLEXITY_API_KEY"):
        PerplexityLLMService(MODEL).complete_json("sys", "user", SCHEMA)
    assert perplexity["sent"] is None


def test_vany_chooses_with_perplexity_without_changing_the_agent(perplexity, monkeypatch) -> None:
    """LLM_ENGINE_PEPITES=perplexity : l'agent choose_pepites, inchangé, rend un choix nettoyé comme celui de Claude."""
    monkeypatch.setenv("LLM_ENGINE_PEPITES", "perplexity")
    monkeypatch.setenv("LLM_MODEL_PERPLEXITY", MODEL)
    monkeypatch.setenv("PERPLEXITY_API_KEY", "cle-de-test")
    monkeypatch.setattr(choose_pepites, "build_user_message", lambda *args: "la journée et ses idées")
    perplexity["response"] = reply(json.dumps({"choix": [{"id": 5, "pourquoi": "À l'abri du crachin.", "moment": "midi"}],
                                               "coup_de_coeur": 5}))
    choice = choose_pepites.choose_pepites({"day_date": date(2026, 12, 29), "plan_id": 7}, [{"id": 5}, {"id": 6}], 1)
    assert choice == {"ids": [5], "why": {5: "À l'abri du crachin."}, "moment": {5: "midi"}, "favorite": 5}
