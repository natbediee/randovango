"""La recherche web par le moteur api : relance après une pause, outils en erreur, mesures de l'appel (issue #131)."""
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from agents.llm_service import LLMService, LLMTimeout, LLMUnavailable, MAX_REQUESTS, sum_usage, tools_used, web_errors

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def block(kind, **fields):
    """Un bloc de réponse du SDK : un type et ses champs."""
    return SimpleNamespace(type=kind, **fields)


def usage(input_tokens=100, output_tokens=20, searches=0, pages=0):
    """Le bloc usage d'une réponse, avec ses recherches web et ses pages lues."""
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens, cache_read_input_tokens=0,
                           cache_creation_input_tokens=0,
                           server_tool_use=SimpleNamespace(web_search_requests=searches, web_fetch_requests=pages))


def reply(content, stop_reason="end_turn", searches=0, pages=0):
    """Une réponse complète du SDK."""
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=usage(searches=searches, pages=pages))


class ScriptedMessages:
    """Un faux client qui rend les réponses prévues, une par requête, et garde chaque requête reçue."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.replies.pop(0)


def web_service(replies, timeout=None):
    """Un service de l'agent find_pepites, par l'API, avec la recherche web et un faux client."""
    service = LLMService("claude-sonnet-5-5", api_key="test", agent="find_pepites", effort="medium",
                         timeout=timeout, web_max_uses=25, blocked_domains=["tripadvisor.com"])
    service.client = SimpleNamespace(messages=ScriptedMessages(replies))
    return service


SEARCH = block("server_tool_use", name="web_search", input={"query": "crêperie Le Conquet"})
FETCH = block("server_tool_use", name="web_fetch", input={"url": "https://example.fr"})
SEARCH_RESULT = block("web_search_tool_result", content=[block("web_search_result", url="https://example.fr")])
ANSWER = block("text", text='{"ok": true}')


def test_a_paused_answer_is_resumed_until_the_final_answer(llm_calls) -> None:
    """Une réponse en pause (pause_turn) est renvoyée telle quelle, sans message ajouté, jusqu'à la réponse finale."""
    paused = reply([SEARCH, SEARCH_RESULT], stop_reason="pause_turn", searches=1)
    service = web_service([paused, reply([FETCH, ANSWER], pages=1)])

    assert service.complete_json("sys", "question", SCHEMA) == {"ok": True}

    first, second = service.client.messages.requests
    assert first["messages"] == [{"role": "user", "content": "question"}]
    assert second["messages"] == [{"role": "user", "content": "question"},
                                  {"role": "assistant", "content": paused.content}]


def test_a_paused_call_adds_up_the_measures_of_its_requests(llm_calls) -> None:
    """Les mesures d'une question relancée additionnent ses requêtes, et se lisent comme celles du programme claude."""
    paused = reply([SEARCH, SEARCH_RESULT], stop_reason="pause_turn", searches=1)
    service = web_service([paused, reply([FETCH, ANSWER], pages=1)])
    service.complete_json("sys", "question", SCHEMA)

    run = service.last_run
    assert (run["input_tokens"], run["output_tokens"]) == (200, 40)
    assert (run["web_searches"], run["pages_read"], run["turns"]) == (1, 1, 2)
    assert run["tools"] == ["WebSearch", "WebFetch"]
    # 200 tokens envoyés à 2 $ et 40 écrits à 10 $ le million, plus une recherche à 0,01 $.
    assert run["cost_usd"] == 0.0108
    [row] = llm_calls
    assert (row["web_searches"], row["pages_read"], row["turns"], row["effort"]) == (1, 1, 2, "medium")


def test_a_call_paused_too_many_times_fails(llm_calls) -> None:
    """Une question encore en pause après toutes ses requêtes échoue, avec le coût de chacune."""
    paused = [reply([SEARCH, SEARCH_RESULT], stop_reason="pause_turn", searches=1) for _ in range(MAX_REQUESTS)]
    service = web_service(paused)

    with pytest.raises(LLMUnavailable, match="pas de réponse finale"):
        service.complete_json("sys", "question", SCHEMA)
    assert llm_calls[0]["status"] == "erreur"
    assert llm_calls[0]["web_searches"] == MAX_REQUESTS


def test_a_failed_search_is_detected_and_logged(llm_calls, caplog) -> None:
    """Une recherche en erreur arrive sans exception, dans son bloc de résultat : elle est repérée et notée au journal."""
    failed = block("web_search_tool_result", content=block("web_search_tool_result_error", error_code="max_uses_exceeded"))
    service = web_service([reply([SEARCH, failed, ANSWER])])

    assert service.complete_json("sys", "question", SCHEMA) == {"ok": True}
    assert service.last_run["web_errors"] == ["max_uses_exceeded"]
    assert "max_uses_exceeded" in caplog.text


def test_a_failed_page_is_detected() -> None:
    """Une page qui ne s'ouvre pas (web_fetch) est aussi repérée, à son code d'erreur."""
    failed = block("web_fetch_tool_result", content=block("web_fetch_tool_error", error_code="url_not_accessible"))
    assert web_errors([reply([FETCH, failed])]) == ["url_not_accessible"]


def test_a_successful_search_is_not_an_error() -> None:
    """Une recherche qui a trouvé des résultats n'est pas comptée comme une erreur."""
    assert web_errors([reply([SEARCH, SEARCH_RESULT])]) == []


def test_the_answer_is_the_text_after_the_last_tool() -> None:
    """Le texte écrit avant une recherche (« Je cherche… ») n'est pas la réponse : seul celui d'après le dernier outil l'est."""
    content = [block("text", text="Je cherche la crêperie."), SEARCH, SEARCH_RESULT,
               block("text", text='{"ok": '), block("text", text="true}")]
    assert LLMService._read_json(reply(content)) == {"ok": True}


def test_api_tool_names_are_those_of_the_program() -> None:
    """Les outils web de l'API sont notés WebSearch et WebFetch, comme ceux du programme claude."""
    assert tools_used([reply([SEARCH, SEARCH_RESULT, FETCH])]) == ["WebSearch", "WebFetch"]


def test_a_call_without_any_answer_has_unknown_tokens() -> None:
    """Sans aucune réponse de l'API, les tokens restent inconnus (et non zéro), et aucune recherche n'est comptée."""
    measures = sum_usage([])
    assert measures["input_tokens"] is None
    assert measures["web_searches"] == 0


def test_the_agent_timeout_is_sent_with_each_request(llm_calls) -> None:
    """Le délai de l'agent (llm_config.py) part avec chaque requête à l'API."""
    service = web_service([reply([ANSWER])], timeout=600)
    service.complete_json("sys", "question", SCHEMA)
    assert service.client.messages.requests[0]["timeout"] == 600


def test_an_api_timeout_becomes_a_delai(llm_calls) -> None:
    """L'API qui ne répond pas dans le délai lève LLMTimeout, enregistré au statut « delai »."""
    class Slow:
        def create(self, **kwargs):
            raise anthropic.APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    service = web_service([])
    service.client = SimpleNamespace(messages=Slow())

    with pytest.raises(LLMTimeout):
        service.complete_json("sys", "question", SCHEMA)
    assert llm_calls[0]["status"] == "delai"


TOOL_DEFINITION = {"name": "mcp__randovango__temoignages_commune", "input_schema": {"type": "object"}}


def tool_service(replies, function):
    """Un service de verify_spots, par l'API, avec notre outil des témoignages et un faux client."""
    service = LLMService("claude-opus-5-5", api_key="test", agent="verify_spots",
                         local_tools={TOOL_DEFINITION["name"]: (TOOL_DEFINITION, function)})
    service.client = SimpleNamespace(messages=ScriptedMessages(replies))
    return service


ASK_TESTIMONIES = block("tool_use", id="toolu_1", name="mcp__randovango__temoignages_commune", input={"spot_id": 85})


def test_our_tool_is_declared_run_and_answered(llm_calls) -> None:
    """Notre outil des témoignages est déclaré dans la requête, appelé par notre code, et son résultat rendu à Claude."""
    asked = reply([ASK_TESTIMONIES], stop_reason="tool_use")
    service = tool_service([asked, reply([ANSWER])], lambda spot_id: f"témoignages du spot {spot_id}")

    assert service.complete_json("sys", "question", SCHEMA) == {"ok": True}

    first, second = service.client.messages.requests
    assert first["tools"] == [TOOL_DEFINITION]
    assert second["messages"][1:] == [
        {"role": "assistant", "content": asked.content},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                      "content": "témoignages du spot 85"}]}]
    assert service.last_run["tools"] == ["mcp__randovango__temoignages_commune"]


def test_a_broken_tool_lets_claude_conclude_without_it(llm_calls) -> None:
    """Un outil en panne (base absente) ne fait pas échouer la vérification : Claude reçoit l'erreur et conclut sans lui."""
    def broken(spot_id):
        raise ConnectionError("base absente")
    service = tool_service([reply([ASK_TESTIMONIES], stop_reason="tool_use"), reply([ANSWER])], broken)

    assert service.complete_json("sys", "question", SCHEMA) == {"ok": True}
    [result] = service.client.messages.requests[1]["messages"][2]["content"]
    assert result["is_error"] is True and "base absente" in result["content"]
