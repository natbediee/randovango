"""
Tests de la trace des appels d'agents dans Langfuse (agents/llm_trace.py), branchée dans agents/llm_service.py.

Aucun test ne joint un vrai Langfuse ni n'appelle un agent payant : Claude et Langfuse sont remplacés par des faux.
"""
import json
import time
from types import SimpleNamespace

import pytest

from agents import llm_trace
from agents.llm_service import LLMService, LLMUnavailable, mesure_etape, mesure_objet, mesure_passage, new_passage_id
from tests.unit.agents.test_llm_calls import SCHEMA, api_service, cli_service, result_line, tool_line


class FakeStep:
    """Une fausse étape Langfuse : garde ce qu'on lui donne à l'ouverture, à la mise à jour et à la fermeture."""

    def __init__(self, **opened):
        self.opened, self.updated, self.ended = opened, {}, False

    def update(self, **fields):
        self.updated.update(fields)

    def end(self):
        self.ended = True


class FakeLangfuse:
    """Un faux client Langfuse : garde les étapes ouvertes, dans l'ordre."""

    def __init__(self):
        self.steps = []

    def start_observation(self, **opened):
        step = FakeStep(**opened)
        self.steps.append(step)
        return step


@pytest.fixture
def langfuse(monkeypatch):
    """Branche le faux client Langfuse à la place de celui que conftest coupe, hors de tout essai de Langfuse."""
    client = FakeLangfuse()
    monkeypatch.setattr(llm_trace, "langfuse_client", lambda: client)
    monkeypatch.setattr(llm_trace, "inside_open_trace", lambda: False)
    return client


# --- Ce que contient une trace ---------------------------------------------------

def test_an_api_call_is_a_step_of_the_trace_of_its_passage(langfuse, llm_calls) -> None:
    """Un appel d'agent par l'API devient une étape de la trace de son passage, avec consignes, question, réponse, jetons, étape et objet."""
    passage = new_passage_id()
    with mesure_passage(passage), mesure_etape("zone 1 / 4"), mesure_objet("commune", 7):
        api_service(model="claude-sonnet-5-5").complete_json("les consignes", "la question", SCHEMA)

    [step] = langfuse.steps
    assert step.opened["trace_context"] == {"trace_id": passage}
    assert (step.opened["name"], step.opened["as_type"], step.opened["model"]) == (
        "harmonize_spots", "generation", "claude-sonnet-5-5")
    assert step.opened["input"] == {"system": "les consignes", "user": "la question"}
    assert step.updated["output"] == {"ok": True}
    assert step.updated["usage_details"] == {"input": 120, "output": 30, "cache_read_input_tokens": 100,
                                             "cache_creation_input_tokens": 0}
    assert step.updated["level"] == "DEFAULT"
    metadata = step.updated["metadata"]
    assert (metadata["etape"], metadata["objet_type"], metadata["objet_id"], metadata["status"]) == (
        "zone 1 / 4", "commune", 7, "reussi")
    assert step.ended


def test_the_trace_shows_the_same_cost_as_llm_calls(langfuse, llm_calls) -> None:
    """Le coût d'une étape est celui de la ligne de llm_calls, recopié et non recalculé : le même chiffre des deux côtés."""
    api_service(model="claude-sonnet-5-5").complete_json("sys", "user", SCHEMA)

    [step], [row] = langfuse.steps, llm_calls
    assert step.updated["cost_details"] == {"total": row["cost_usd"]}


def test_a_cli_call_shows_its_tools_and_its_cost(monkeypatch, langfuse, llm_calls) -> None:
    """Un appel par le programme claude montre ses outils, ses tours et son coût équivalent API dans son étape."""
    stdout = "\n".join([tool_line("WebSearch", "WebFetch"), result_line()])
    cli_service(monkeypatch, stdout=stdout).complete_json("sys", "user", SCHEMA)

    [step] = langfuse.steps
    assert step.opened["name"] == "find_restaurants"
    assert step.updated["metadata"]["tools"] == ["WebSearch", "WebFetch"]
    assert (step.updated["metadata"]["engine"], step.updated["metadata"]["turns"]) == ("claude-code", 3)
    assert step.updated["cost_details"] == {"total": 0.42}


def test_a_call_outside_a_passage_has_its_own_trace(langfuse, llm_calls) -> None:
    """Un appel fait hors d'un passage ne force aucun identifiant de trace : Langfuse lui en donne une à lui."""
    api_service().complete_json("sys", "user", SCHEMA)
    assert langfuse.steps[0].opened["trace_context"] is None


def test_inside_an_experiment_the_step_joins_the_experiment_trace(monkeypatch, langfuse, llm_calls) -> None:
    """Dans un essai de Langfuse, qui a déjà ouvert la trace de la commune, l'étape s'y range au lieu d'aller dans celle du passage, qui reste dans ses métadonnées."""
    monkeypatch.setattr(llm_trace, "inside_open_trace", lambda: True)
    passage = new_passage_id()
    with mesure_passage(passage):
        api_service().complete_json("sys", "user", SCHEMA)

    [step] = langfuse.steps
    assert step.opened["trace_context"] is None
    assert step.updated["metadata"]["passage_id"] == passage


def test_no_trace_is_open_outside_an_experiment() -> None:
    """Hors d'un essai de Langfuse, aucune trace n'est ouverte autour d'un appel."""
    pytest.importorskip("opentelemetry")
    assert llm_trace.inside_open_trace() is False


def test_a_refused_call_is_a_step_in_error(langfuse, llm_calls) -> None:
    """Un appel refusé laisse une étape en erreur, sans réponse et avec son message, puis l'erreur remonte comme avant."""
    with pytest.raises(LLMUnavailable):
        api_service(stop_reason="refusal").complete_json("sys", "user", SCHEMA)

    [step] = langfuse.steps
    assert (step.updated["output"], step.updated["level"]) == (None, "ERROR")
    assert step.updated["status_message"] == "Claude a refusé de répondre."
    assert step.ended


def test_each_batch_answer_is_a_step(langfuse, llm_calls) -> None:
    """Chaque réponse d'un lot devient une étape, avec son étiquette et sa réponse."""
    ok = SimpleNamespace(type="succeeded", message=SimpleNamespace(
        content=[SimpleNamespace(type="text", text='{"ok": true}')], stop_reason="end_turn", usage=None))
    items = [SimpleNamespace(custom_id="spot-12", result=ok)]
    service = LLMService("modele-test", api_key="test", agent="harmonize_spots")
    service.client = SimpleNamespace(messages=SimpleNamespace(batches=SimpleNamespace(results=lambda batch_id: items)))

    service.fetch_batch_results("lot-1")

    [step] = langfuse.steps
    assert (step.opened["input"], step.updated["output"]) == ({"custom_id": "spot-12"}, {"ok": True})


# --- Langfuse est facultatif -----------------------------------------------------

def test_without_langfuse_no_step_is_opened(llm_calls) -> None:
    """Sans Langfuse (le cas de conftest), l'appel répond et s'enregistre dans llm_calls comme avant, sans aucune étape."""
    assert llm_trace.start_step("agent", "modele", "question", None) is None
    assert api_service().complete_json("sys", "user", SCHEMA) == {"ok": True}
    assert len(llm_calls) == 1


def test_a_broken_langfuse_never_breaks_the_call(monkeypatch, llm_calls) -> None:
    """Un Langfuse qui lève une erreur à l'ouverture d'une étape ne fait pas échouer l'appel, ni sa ligne dans llm_calls."""
    def broken(**opened):
        raise ConnectionError("Langfuse ne répond pas")

    monkeypatch.setattr(llm_trace, "langfuse_client", lambda: SimpleNamespace(start_observation=broken))
    assert api_service().complete_json("sys", "user", SCHEMA) == {"ok": True}
    assert llm_calls[0]["status"] == "reussi"


def test_a_step_that_cannot_close_never_breaks_the_call(monkeypatch, langfuse, llm_calls) -> None:
    """Une étape qui ne se ferme pas ne fait pas échouer l'appel."""
    def broken(**fields):
        raise ValueError("réponse impossible à envoyer")

    monkeypatch.setattr(FakeStep, "update", lambda self, **fields: broken(**fields))
    assert api_service().complete_json("sys", "user", SCHEMA) == {"ok": True}


# --- Le réglage du client --------------------------------------------------------

def clear_settings(monkeypatch, **settings):
    """L'environnement de test : aucune variable LANGFUSE_* sauf celles données, et aucun .env lu."""
    monkeypatch.setattr(llm_trace.ServiceUtil, "load_env", staticmethod(lambda: None))
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)


def test_no_client_without_settings(monkeypatch) -> None:
    """Sans réglage LANGFUSE_* dans l'environnement, aucun client n'est créé : Langfuse n'est pas branché."""
    clear_settings(monkeypatch)
    assert llm_trace._new_client() is None


def test_no_client_with_half_the_settings(monkeypatch) -> None:
    """Avec une clé mais sans adresse, aucun client n'est créé, et rien ne lève d'erreur."""
    clear_settings(monkeypatch, LANGFUSE_PUBLIC_KEY="pk-lf-test")
    assert llm_trace._new_client() is None


def test_no_client_without_the_package(monkeypatch) -> None:
    """Sans le paquet langfuse installé (une image pas encore reconstruite), aucun client n'est créé."""
    clear_settings(monkeypatch, LANGFUSE_PUBLIC_KEY="pk-lf-test", LANGFUSE_SECRET_KEY="sk-lf-test",
                   LANGFUSE_BASE_URL="http://127.0.0.1:9")
    monkeypatch.setitem(__import__("sys").modules, "langfuse", None)  # « import langfuse » lève ImportError
    assert llm_trace._new_client() is None


def test_a_stopped_langfuse_never_slows_the_call(monkeypatch, llm_calls) -> None:
    """Avec le vrai paquet et un Langfuse arrêté (rien n'écoute à l'adresse), l'appel répond tout de suite : l'envoi se fait à part et ne fait que noter son échec."""
    pytest.importorskip("langfuse")
    clear_settings(monkeypatch, LANGFUSE_PUBLIC_KEY="pk-lf-test", LANGFUSE_SECRET_KEY="sk-lf-test",
                   LANGFUSE_BASE_URL="http://127.0.0.1:9")
    client = llm_trace._new_client()
    assert client is not None
    monkeypatch.setattr(llm_trace, "langfuse_client", lambda: client)

    started = time.monotonic()
    assert api_service().complete_json("sys", "user", SCHEMA) == {"ok": True}
    assert time.monotonic() - started < 1
    assert llm_calls[0]["status"] == "reussi"


def test_the_metadata_reads_the_tools_back_as_a_list() -> None:
    """Les outils, gardés en texte JSON dans llm_calls, redeviennent une liste dans les métadonnées de l'étape."""
    row = {"agent": "find_pepites", "tools": json.dumps(["WebSearch"]), "status": "reussi"}
    assert llm_trace.step_metadata(row)["tools"] == ["WebSearch"]
    assert llm_trace.step_metadata({"tools": None})["tools"] == []

