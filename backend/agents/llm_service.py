"""
Service d'accès aux modèles d'IA : Claude (Anthropic), et ceux d'autres fournisseurs par Perplexity.

Les agents (harmonize_spots.py, verify_spots.py, dedupe_spots.py) ne parlent jamais au
modèle directement : ils passent par ce fichier. Ainsi, si on change de modèle ou de
fournisseur, les agents ne changent pas.

Ce fichier propose TROIS façons d'appeler un modèle. Elles ont la même méthode
`complete_json(system, user, schema)` et renvoient le même résultat :

  1. LLMService           -> passe par l'API Anthropic (clé ANTHROPIC_API_KEY,
                             payée à l'usage). Permet aussi les "lots" (Batch API).
  2. ClaudeCodeLLMService -> passe par le programme `claude` installé sur la
                             machine (abonnement Claude, jeton CLAUDE_CODE_OAUTH_TOKEN).
  3. PerplexityLLMService -> passe par l'API de Perplexity, un autre fournisseur (clé PERPLEXITY_API_KEY,
                             payée à l'usage), avec sa propre recherche web. Sans lots ni nos outils.

Dans tous les cas, on donne au modèle un "schéma JSON" : la description exacte
du JSON qu'on attend en retour. Le modèle est obligé de le respecter, donc on
reçoit toujours un JSON propre, directement utilisable.

Chaque appel, réussi ou non, laisse une ligne dans la table llm_calls (voir record_call) :
durée, tokens, coût, statut, l'objet traité quand l'agent l'a annoncé avec mesure_objet, et le passage
et l'étape quand la chaîne des services les a annoncés avec mesure_passage et mesure_etape.

Chaque appel laisse aussi, si Langfuse est branché, une étape dans la trace de son passage (voir llm_trace.py) : les
consignes, la question et la réponse, que llm_calls ne garde pas. Sans Langfuse, l'appel se passe de la même façon.
"""
import contextvars
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

from agents.llm_prices import api_cost_usd
from agents.llm_trace import end_step, start_step
from utils.logger_util import LoggerUtil
from utils.service_utils import ServiceUtil

logger = LoggerUtil.get_logger("llm_service")


# --- Réglages ----------------------------------------------------------------

# Niveau de réflexion du modèle. "low" suffit : extraire quelques infos d'un
# texte court est simple, et on le fait pour environ 1700 spots, donc on économise.
EFFORT = "low"

# Nombre maximum de "tokens" (morceaux de mots) que Claude peut écrire.
# Sa réflexion compte dedans : on prend une bonne marge au-dessus des ~250
# tokens du JSON attendu, sinon la réponse serait coupée.
MAX_TOKENS = 4000

# Avec la recherche web, Claude écrit aussi entre deux recherches et réfléchit plus longtemps : 4000 tokens couperaient
# la réponse. 16 000 reste sous la limite d'un appel sans flux (au-delà, le SDK refuse de peur d'un délai trop long).
MAX_TOKENS_WEB = 16000

# Les deux outils web de l'API, exécutés chez Anthropic : Claude cherche et lit lui-même, sans code de notre côté.
# Ces versions filtrent les résultats avant de les lire (moins de tokens) ; elles demandent un modèle récent
# (Opus 4.6, Sonnet 4.6 et suivants), ce que sont nos deux niveaux.
WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search"}
WEB_FETCH_TOOL = {"type": "web_fetch_20260209", "name": "web_fetch"}


class LLMUnavailable(RuntimeError):
    """Erreur levée quand on ne peut pas obtenir de réponse exploitable de Claude."""


class LLMTimeout(LLMUnavailable):
    """Claude n'a pas répondu dans le délai : l'appelant peut réessayer autrement, une limite de quota reste un LLMUnavailable."""


class LLMRefused(LLMUnavailable):
    """Claude a refusé de répondre."""


class LLMTruncated(LLMUnavailable):
    """La réponse a été coupée avant la fin (MAX_TOKENS atteint)."""


class LLMLimitReached(LLMUnavailable):
    """
    Le fournisseur des agents refuse pour un temps : quota de l'abonnement atteint, ou trop d'appels à la fois.
    `until` dit à partir de quand réessayer, `reason` le dit en phrase lisible, sans nommer le fournisseur : le reste
    de l'application (la file des passages) attend sans savoir quel modèle tourne derrière (issue #332).
    Elle hérite de LLMUnavailable : un agent qui passe un spot raté continue comme avant.
    """
    def __init__(self, message: str, until: datetime, reason: str):
        super().__init__(message)
        self.until, self.reason = until, reason


# --- Les limites du fournisseur (issue #332) -------------------------------------
# Seul ce fichier connaît les messages de Claude : il les traduit en LLMLimitReached, avec l'heure de retour.
# Le quota de l'abonnement : « You've hit your session limit · resets 1:40pm (UTC) » (journal des agents,
# 9 octobre 2026). Trop d'appels, ou API surchargée : erreurs 429 et 529, revenues en quelques minutes.
SUBSCRIPTION_QUOTA = re.compile(r"hit your .*limit|usage limit", re.IGNORECASE)
API_BUSY = re.compile(r"rate.?limit|overloaded|Error code: (429|529)", re.IGNORECASE)
RESET_TIME = re.compile(r"resets (\d{1,2})(?::(\d{2}))?\s*(am|pm)(?: \(([^)]+)\))?", re.IGNORECASE)
QUOTA_WAIT = timedelta(minutes=30)      # un quota sans heure de retour lisible : on réessaie dans une demi-heure
BUSY_WAIT = timedelta(minutes=5)        # trop d'appels : revient en quelques minutes
RESET_MARGIN = timedelta(minutes=2)     # un peu après l'heure dite, pour ne pas buter sur une horloge en avance
QUOTA_REASON = "quota des agents atteint"
BUSY_REASON = "trop d'appels aux agents en même temps"


def reset_time(message: str, now: datetime) -> datetime | None:
    """
    L'heure de retour lue dans le message du fournisseur, en heure locale du serveur (sans fuseau) ; None si elle n'y
    est pas. `now` porte son fuseau. L'heure est donnée sans date : déjà passée aujourd'hui, c'est celle de demain.
    """
    found = RESET_TIME.search(message)
    if not found:
        return None
    hour, minute, half, zone = int(found.group(1)) % 12, int(found.group(2) or 0), found.group(3).lower(), found.group(4)
    if half == "pm":
        hour += 12
    try:
        tz = ZoneInfo(zone) if zone else None
    except (ZoneInfoNotFoundError, ValueError):
        tz = None
    # On calcule dans le fuseau donné par le message, puis on revient à l'heure locale du serveur, sans fuseau.
    here = now.astimezone(tz) if tz else now
    reset = here.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if reset <= here:
        reset += timedelta(days=1)
    return reset.astimezone().replace(tzinfo=None)


def limit_reached(message: str, now: datetime | None = None) -> LLMLimitReached | None:
    """
    L'erreur LLMLimitReached à lever si ce message du fournisseur dit une limite passagère ; None sinon (une vraie
    panne, ou le crédit de l'API épuisé, qui ne revient pas seul et reste une erreur ordinaire).
    """
    now = now or datetime.now()
    if SUBSCRIPTION_QUOTA.search(message):
        reset = reset_time(message, now.astimezone())
        return LLMLimitReached(message, reset + RESET_MARGIN if reset else now + QUOTA_WAIT, QUOTA_REASON)
    if API_BUSY.search(message):
        return LLMLimitReached(message, now + BUSY_WAIT, BUSY_REASON)
    return None


def unavailable(message: str) -> LLMUnavailable:
    """L'erreur à lever pour ce message : une limite passagère (LLMLimitReached) ou une erreur ordinaire."""
    return limit_reached(message) or LLMUnavailable(message)


# --- Mesure de chaque appel ----------------------------------------------------

ENGINE_API = "api"
ENGINE_API_BATCH = "api-batch"
ENGINE_CLAUDE_CODE = "claude-code"
ENGINE_PERPLEXITY = "perplexity"

# Statuts d'un appel dans llm_calls.
REUSSI, REFUS, COUPE, DELAI, ERREUR = "reussi", "refus", "coupe", "delai", "erreur"

# L'objet traité par l'appel en cours : (type, id), par exemple ("commune", 12).
# Une ContextVar est une variable propre à chaque fil d'exécution : deux agents lancés
# en parallèle (find_restaurants interroge plusieurs zones à la fois) ne se mélangent pas.
_current_object = contextvars.ContextVar("llm_object", default=(None, None))

CALL_COLUMNS = ("called_at", "agent", "engine", "model", "effort", "duration_ms",
                "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
                "web_searches", "cost_usd", "turns", "tools", "status", "error", "objet_type", "objet_id",
                "passage_id", "etape", "pages_read")
INSERT_CALL = (f"INSERT INTO llm_calls ({', '.join(CALL_COLUMNS)}) "
               f"VALUES ({', '.join(['%s'] * len(CALL_COLUMNS))})")


@contextmanager
def mesure_objet(objet_type: str, objet_id: int):
    """
    Annonce l'objet traité par les appels faits à l'intérieur du bloc :

        with mesure_objet("commune", city["id"]):
            service.complete_json(...)

    objet_type vaut "commune" (cities.id), "spot" (spots.id) ou "plan" (trip_plans.id).
    """
    token = _current_object.set((objet_type, objet_id))
    try:
        yield
    finally:
        _current_object.reset(token)


# Le passage en cours et l'étape de l'appel dans ce passage. Un passage est une commune traitée par la chaîne des
# services (agents/find_services.py) : toutes ses catégories et tous ses appels portent le même identifiant, ce qui
# permet de relire en base l'enchaînement des agents (services/llm_calls_service.passage_calls).
_current_passage = contextvars.ContextVar("llm_passage", default=None)
_current_step = contextvars.ContextVar("llm_step", default="")
STEP_LENGTH = 80        # la longueur de llm_calls.etape


def new_passage_id() -> str:
    """
    Un identifiant de passage : 32 caractères hexadécimaux. C'est aussi la forme d'un identifiant de trace de Langfuse :
    il sert tel quel de trace au passage (llm_trace.start_step).
    """
    return uuid.uuid4().hex


@contextmanager
def mesure_passage(passage_id: str):
    """Annonce le passage auquel appartiennent les appels faits à l'intérieur du bloc."""
    token = _current_passage.set(passage_id)
    try:
        yield
    finally:
        _current_passage.reset(token)


def passage_courant() -> str | None:
    return _current_passage.get()


@contextmanager
def mesure_etape(name: str):
    """
    Annonce l'étape des appels faits à l'intérieur du bloc. Les étapes s'emboîtent : « zone 3 / 10, » puis « année 2 »
    donnent « zone 3 / 10, année 2 ».
    """
    token = _current_step.set(_current_step.get() + name)
    try:
        yield
    finally:
        _current_step.reset(token)


def etape_courante() -> str:
    return _current_step.get()


# POURQUOI PRÉVENIR AU DÉBUT D'UN APPEL (issue #416)
# La supervision montre l'étape où en est une catégorie : recherches, analyse, preuves. llm_calls ne voit un appel
# qu'une fois fini : pendant les premières preuves, le dernier appel fini est encore celui de l'analyse. Le passage en
# cours écoute donc le début de chaque appel (listen_to_calls) et écrit lui-même l'étape en base
# (services/passage_service.py). Ce fichier ne sait rien des passages : il appelle seulement la fonction qu'on lui a
# donnée, avec le nom de l'agent.
_call_listener = contextvars.ContextVar("llm_call_listener", default=None)


@contextmanager
def listen_to_calls(listener):
    """
    Pendant le bloc, `listener(agent)` est appelé au début de chaque appel d'agent, avec le nom de l'agent. Les appels
    faits en parallèle le gardent aussi (map_in_context copie le contexte).
    """
    token = _call_listener.set(listener)
    try:
        yield
    finally:
        _call_listener.reset(token)


def announce_call(agent: str | None) -> None:
    """
    Prévient celui qui écoute (listen_to_calls) qu'un appel de cet agent commence. Ne lève jamais d'exception : une
    étape qui n'a pas pu s'écrire ne doit pas faire échouer l'appel, seulement laisser un avertissement.
    """
    listener = _call_listener.get()
    if listener is None:
        return
    try:
        listener(agent)
    except Exception as error:
        logger.warning(f"[llm] début de l'appel de {agent} non signalé : {error}")


def map_in_context(pool, function, items) -> list:
    """
    pool.map, en donnant à chaque fil le contexte de celui qui le lance. Un fil d'un ThreadPoolExecutor démarre avec un
    contexte vide : sans cela, les appels faits en parallèle (les recherches d'une commune, les lots de preuves) perdraient
    leur passage et leur étape. Chaque fil reçoit sa propre copie, prise ici, avant le lancement.
    """
    items = list(items)
    contexts = [contextvars.copy_context() for _ in items]
    return list(pool.map(lambda pair: pair[0].run(function, pair[1]), zip(contexts, items)))


def call_status(error: Exception | None) -> str:
    """Le statut d'un appel d'après l'erreur levée (None : réussi)."""
    if error is None:
        return REUSSI
    if isinstance(error, LLMRefused):
        return REFUS
    if isinstance(error, LLMTruncated):
        return COUPE
    if isinstance(error, LLMTimeout):
        return DELAI
    return ERREUR


def _field(source, name: str):
    """Lit un champ d'un dict (sortie de la CLI) ou d'un objet (réponse du SDK)."""
    if source is None:
        return None
    if isinstance(source, dict):
        return source.get(name)
    return getattr(source, name, None)


def usage_measures(usage) -> dict:
    """
    Les tokens, recherches web et pages lues d'un bloc "usage" : mêmes noms dans l'API et dans la CLI. Les recherches
    et les pages ne sont comptées là que pour les outils web propres à l'API (server_tool_use) ; sans ce bloc, l'appel
    n'en a fait aucune, d'où 0 plutôt que vide (#273).
    """
    server_tools = _field(usage, "server_tool_use")
    return {
        "input_tokens": _field(usage, "input_tokens"),
        "output_tokens": _field(usage, "output_tokens"),
        "cache_read_tokens": _field(usage, "cache_read_input_tokens"),
        "cache_write_tokens": _field(usage, "cache_creation_input_tokens"),
        "web_searches": _field(server_tools, "web_search_requests") or 0,
        "pages_read": _field(server_tools, "web_fetch_requests") or 0,
    }


# POURQUOI COMPTER LES OUTILS (issue #273)
# Avec le programme `claude`, chercher sur le web et lire une page sont des outils de l'agent, WebSearch et WebFetch :
# ils ne paraissent que dans la liste des outils appelés, et le bloc "usage" laisse ses recherches web à zéro (vérifié
# sur les 36 718 appels en base le 30 novembre 2026). On compte donc les outils. On garde le plus grand des deux
# nombres : si un jour le programme remplit aussi "usage", la même recherche ne sera pas comptée deux fois.
SEARCH_TOOL = "WebSearch"
FETCH_TOOL = "WebFetch"


def web_measures(measures: dict, tools: list) -> dict:
    """
    Les recherches web et les pages lues d'un appel : celles du bloc "usage" (measures) ou, si elles sont plus
    nombreuses, les appels des outils WebSearch et WebFetch (tools, la liste des noms d'outils appelés).
    """
    return {
        "web_searches": max(measures["web_searches"], tools.count(SEARCH_TOOL)),
        "pages_read": max(measures["pages_read"], tools.count(FETCH_TOOL)),
    }


# --- Les outils web du moteur api (issue #131) ----------------------------------

# Requêtes au plus pour une question (voir LLMService._ask) : la première, puis une par relance après une pause et une
# par réponse de nos propres outils. Chaque pause laisse déjà une dizaine de tours d'outils web : au-delà, l'agent
# tourne en rond et l'appel coûte sans rien rendre.
MAX_REQUESTS = 10

# Les outils web de l'API portent d'autres noms que ceux du programme `claude`. On note les noms du programme
# (WebSearch, WebFetch) : les deux moteurs se lisent de la même façon dans llm_calls.tools et dans le journal.
API_TOOL_NAMES = {"web_search": SEARCH_TOOL, "web_fetch": FETCH_TOOL}


def sum_usage(responses: list) -> dict:
    """
    Les mesures (tokens, recherches, pages) de toutes les réponses d'une question, additionnées. Sans aucune réponse
    (l'API n'a pas répondu), les mesures d'une réponse vide : des tokens inconnus, aucune recherche.
    """
    if not responses:
        return usage_measures(None)
    total = {}
    for response in responses:
        for name, value in usage_measures(_field(response, "usage")).items():
            total[name] = (total.get(name) or 0) + (value or 0)
    return total


def tools_used(responses: list) -> list:
    """
    Les outils appelés par Claude, dans l'ordre, avec les noms du programme `claude` : ceux d'Anthropic (blocs
    server_tool_use) et les nôtres (blocs tool_use).
    """
    names = []
    for response in responses:
        for block in _field(response, "content") or []:
            if _field(block, "type") in ("server_tool_use", "tool_use"):
                name = _field(block, "name")
                names.append(API_TOOL_NAMES.get(name, name))
    return names


def web_errors(responses: list) -> list:
    """
    Les codes d'erreur des outils web (max_uses_exceeded, too_many_requests, url_not_accessible...). Une erreur ne
    lève pas d'exception : le bloc de résultat arrive normalement, mais son contenu est un objet avec un code d'erreur
    au lieu de la liste des résultats (recherche) ou du document (page).
    """
    codes = []
    for response in responses:
        for block in _field(response, "content") or []:
            if _field(block, "type") in ("web_search_tool_result", "web_fetch_tool_result"):
                code = _field(_field(block, "content"), "error_code")
                if code:
                    codes.append(code)
    return codes


def api_error(raised: Exception) -> Exception:
    """
    L'erreur à lever pour une exception de l'API : un délai dépassé devient LLMTimeout, trop d'appels (429) ou une API
    surchargée (529) deviennent une limite passagère, que la file sait attendre. Les autres restent telles quelles.
    """
    if isinstance(raised, LLMUnavailable):
        return raised
    import anthropic  # importé ici, comme dans LLMService._get_client
    if isinstance(raised, anthropic.APITimeoutError):
        return LLMTimeout(f"l'API n'a pas répondu dans le délai ({raised})")
    return limit_reached(str(raised)) or raised


def build_call_row(agent: str | None, engine: str, model: str, effort: str | None, run: dict,
                   error: Exception | None, called_at: datetime, objet: tuple | None = None) -> dict:
    """La ligne de llm_calls d'un appel. `objet` force l'objet (lots) ; sinon, celui de mesure_objet."""
    objet_type, objet_id = objet or _current_object.get()
    tools = run.get("tools")
    return {
        "called_at": called_at, "agent": agent, "engine": engine, "model": model, "effort": effort,
        "duration_ms": run.get("duration_ms"),
        **{name: run.get(name) for name in ("input_tokens", "output_tokens", "cache_read_tokens",
                                             "cache_write_tokens", "web_searches", "pages_read", "cost_usd", "turns")},
        "tools": json.dumps(tools) if tools is not None else None,
        "status": call_status(error),
        "error": str(error)[:255] if error is not None else None,
        "objet_type": objet_type, "objet_id": objet_id,
        "passage_id": _current_passage.get(), "etape": _current_step.get()[:STEP_LENGTH] or None,
    }


def record_call(row: dict) -> None:
    """
    Écrit la mesure d'un appel dans llm_calls. Ne lève jamais d'exception : une base
    absente ou en panne ne doit pas faire échouer l'appel, seulement laisser un avertissement.
    """
    try:
        from utils.db_utils import MySQLUtils  # importé ici : le service reste utilisable sans MySQL
        connection = MySQLUtils.connect()
        try:
            cursor = connection.cursor()
            cursor.execute(INSERT_CALL, tuple(row.get(column) for column in CALL_COLUMNS))
            connection.commit()
            cursor.close()
        finally:
            MySQLUtils.disconnect(connection)
    except Exception as error:
        logger.warning(f"[llm] mesure de l'appel non enregistrée ({row.get('agent')}) : {error}")


# --- 1. Appel via l'API Anthropic ---------------------------------------------

class LLMService:
    """Appelle Claude via l'API Anthropic (clé ANTHROPIC_API_KEY dans le .env)."""

    def __init__(self, model: str, api_key: str = None, agent: str = None, effort: str = EFFORT,
                 timeout: int = None, web_max_uses: int = 0, blocked_domains: list = None,
                 local_tools: dict = None):
        self.model = model
        self.api_key = api_key
        self.agent = agent  # nom de l'agent, noté dans llm_calls
        self.effort = effort
        self.timeout = timeout  # temps maximum d'attente d'une réponse, en secondes (None : celui du SDK, 10 minutes)
        # Recherche web : 0 = aucun outil ; sinon, le plafond de recherches et de pages lues par question.
        self.web_max_uses = web_max_uses
        self.blocked_domains = blocked_domains or []  # les sites exclus, que l'agent ne voit pas (llm_config.py)
        # Nos propres outils, exécutés par notre code : {nom: (définition envoyée à l'API, fonction à appeler)}.
        self.local_tools = local_tools or {}
        self.client = None  # créé seulement au premier appel (voir _get_client)
        # Mesures du dernier appel (durée, tokens, coût).
        self.last_run = {}

    def _get_client(self):
        """
        Crée le client Anthropic la première fois, puis réutilise le même.

        On ne le crée pas dès le début : ainsi, le reste de l'application peut
        démarrer même si la clé d'API n'est pas configurée.
        """
        if self.client is not None:
            return self.client

        try:
            import anthropic
        except ImportError:
            raise LLMUnavailable("Le paquet 'anthropic' n'est pas installé (requirements.backend.txt).")

        # Charge le fichier .env dans les variables d'environnement.
        ServiceUtil.load_env()
        api_key = self.api_key or os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise LLMUnavailable("ANTHROPIC_API_KEY absente du fichier .env.")

        self.client = anthropic.Anthropic(api_key=api_key)
        return self.client

    def _build_params(self, system: str, user: str, schema: dict) -> dict:
        """
        Prépare les paramètres d'une requête à Claude.

        - system : les consignes générales (identiques pour tous les spots)
        - user   : le texte propre à un spot
        - schema : la forme du JSON attendu en réponse
        """
        params = {
            "model": self.model,
            "max_tokens": MAX_TOKENS_WEB if self.web_max_uses else MAX_TOKENS,
            # "cache_control" : les consignes sont les mêmes à chaque appel, donc
            # Anthropic les garde en cache et les facture moins cher dès le 2e appel.
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "output_config": {
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": schema},
            },
            "messages": [{"role": "user", "content": user}],
        }
        tools = self._web_tools() if self.web_max_uses else []
        tools += [definition for definition, _ in self.local_tools.values()]
        if tools:
            params["tools"] = tools
        return params

    def _web_tools(self) -> list:
        """
        Les outils de recherche et de lecture de page, plafonnés à web_max_uses appels chacun. Les sites exclus sont
        bloqués à la source : ils ne sortent pas des recherches et leurs pages ne s'ouvrent pas.
        """
        settings = {"max_uses": self.web_max_uses}
        if self.blocked_domains:
            settings["blocked_domains"] = self.blocked_domains
        return [{**WEB_SEARCH_TOOL, **settings}, {**WEB_FETCH_TOOL, **settings}]

    @staticmethod
    def _read_json(response) -> dict:
        """
        Récupère le JSON contenu dans la réponse de Claude.

        Si Claude a refusé ou si sa réponse a été coupée, on lève une erreur :
        mieux vaut ne rien écrire en base qu'écrire un résultat incomplet.
        """
        if response.stop_reason == "refusal":
            raise LLMRefused("Claude a refusé de répondre.")
        if response.stop_reason == "max_tokens":
            raise LLMTruncated("Réponse coupée (MAX_TOKENS atteint).")

        # La réponse est une liste de blocs : réflexion, texte, recherche web, résultat... Avec la recherche web,
        # Claude écrit parfois une phrase avant de chercher (« Je cherche les horaires ») : seul le texte écrit après
        # le dernier outil est la réponse. Le JSON peut y être coupé en plusieurs blocs : on les recolle.
        texts = []
        for block in response.content:
            if block.type == "text":
                texts.append(block.text)
            else:
                texts = []    # un autre bloc (outil, réflexion) : le texte d'avant n'était pas la réponse
        if not texts:
            raise LLMUnavailable("Réponse sans texte.")
        return json.loads("".join(texts))

    # Appel simple : une question, une réponse

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        """Envoie une requête à Claude et renvoie sa réponse sous forme de dict Python."""
        client = self._get_client()
        announce_call(self.agent)
        step = start_step(self.agent, self.model, {"system": system, "user": user}, passage_courant())
        called_at, started = datetime.now(), time.monotonic()
        responses, answer, error = [], None, None
        try:
            response = self._ask(client, self._build_params(system, user, schema), responses)
            answer = self._read_json(response)
            return answer
        except Exception as raised:
            error = api_error(raised)
            if error is raised:
                raise
            raise error from raised
        finally:
            # finally : exécuté que l'appel réussisse ou lève une erreur. Une question relancée après une pause a
            # fait plusieurs requêtes : on additionne leurs mesures.
            measures = sum_usage(responses)
            tools, errors = tools_used(responses), web_errors(responses)
            for code in errors:
                logger.warning(f"[llm] {self.agent} : un outil web a échoué ({code})")
            # L'API ne donne pas de prix : on le calcule avec le tarif du modèle (llm_prices.py, #275).
            # "engine" dit, dans le journal des agents, si ce coût est une dépense réelle (llm_calls_service.run_cost_text).
            # "turns" compte les requêtes envoyées : 1, plus une par relance après une pause ou après un de nos outils.
            self.last_run = {"duration_ms": round((time.monotonic() - started) * 1000), **measures,
                             "cost_usd": api_cost_usd(self.model, measures), "turns": len(responses),
                             "tools": tools, "web_errors": errors, "engine": ENGINE_API}
            row = build_call_row(self.agent, ENGINE_API, self.model, self.effort, self.last_run, error, called_at)
            record_call(row)
            end_step(step, answer, row)  # la trace reprend les mesures de la ligne : le même coût des deux côtés

    def _ask(self, client, params: dict, responses: list):
        """
        Pose la question et renvoie la réponse finale. Chaque réponse reçue est ajoutée à `responses`, même si une
        relance échoue ensuite : l'appel compte ce qu'il a déjà consommé.

        POURQUOI RELANCER (pause_turn)
        Les outils web tournent chez Anthropic, dans une boucle limitée à quelques tours. Quand elle atteint sa limite
        avant la fin, l'API rend une réponse « en pause » (stop_reason = "pause_turn"). On renvoie alors la question et
        cette réponse telles quelles, sans rien ajouter : l'API reprend là où elle s'était arrêtée.

        NOS PROPRES OUTILS (tool_use)
        Un outil de notre code (local_tools, par exemple les témoignages de la commune) tourne chez nous : l'API s'arrête
        (stop_reason = "tool_use") et attend son résultat. On appelle la fonction, puis on renvoie la réponse et le
        résultat, et Claude continue.
        """
        messages = list(params["messages"])
        options = {"timeout": self.timeout} if self.timeout else {}   # sans délai : celui du SDK
        for _ in range(MAX_REQUESTS):
            response = client.messages.create(**{**params, "messages": messages}, **options)
            responses.append(response)
            if response.stop_reason == "pause_turn":
                messages = messages + [{"role": "assistant", "content": response.content}]
            elif response.stop_reason == "tool_use":
                messages = messages + [{"role": "assistant", "content": response.content},
                                       {"role": "user", "content": self._run_local_tools(response)}]
            else:
                return response
        raise LLMUnavailable(f"pas de réponse finale après {MAX_REQUESTS} requêtes")

    def _run_local_tools(self, response) -> list:
        """Les résultats de nos outils demandés dans cette réponse, un par demande, dans l'ordre."""
        return [self._run_local_tool(block) for block in response.content if block.type == "tool_use"]

    def _run_local_tool(self, block) -> dict:
        """
        Appelle un de nos outils et rend son résultat à Claude. Un outil inconnu ou en panne ne fait pas échouer la
        question : Claude reçoit l'erreur (is_error) et peut conclure sans lui, comme avec le programme `claude`.
        """
        try:
            _, function = self.local_tools[block.name]
            content = function(**block.input)
            return {"type": "tool_result", "tool_use_id": block.id, "content": content}
        except Exception as error:
            logger.warning(f"[llm] {self.agent} : l'outil {block.name} a échoué ({error})")
            return {"type": "tool_result", "tool_use_id": block.id, "content": f"échec de l'outil : {error}",
                    "is_error": True}

    # Appels groupés (Batch API)
    # On envoie toutes les requêtes d'un coup, Anthropic les traite en arrière-plan
    # (jusqu'à quelques heures) et c'est 50 % moins cher. Fonctionnement en 3 temps :
    #   1. submit_batch()        -> envoie le lot, renvoie son identifiant
    #   2. batch_finished()      -> demande si le lot est terminé
    #   3. fetch_batch_results() -> récupère les réponses

    def build_batch_request(self, custom_id: str, system: str, user: str, schema: dict) -> dict:
        """
        Prépare UNE requête du lot.

        `custom_id` est une étiquette (ex : "spot-42") : les réponses reviennent
        dans le désordre, cette étiquette permet de savoir à quel spot chacune correspond.
        """
        return {"custom_id": custom_id, "params": self._build_params(system, user, schema)}

    def submit_batch(self, requests: list) -> str:
        """Envoie le lot de requêtes et renvoie son identifiant (à noter pour la suite)."""
        announce_call(self.agent)
        batch = self._get_client().messages.batches.create(requests=requests)
        logger.info(f"[llm] Lot {batch.id} envoyé ({len(requests)} requête(s))")
        return batch.id

    def batch_finished(self, batch_id: str) -> bool:
        """Renvoie True si Anthropic a fini de traiter le lot."""
        batch = self._get_client().messages.batches.retrieve(batch_id)
        return batch.processing_status == "ended"

    def fetch_batch_results(self, batch_id: str) -> dict:
        """
        Récupère les réponses d'un lot terminé.

        Renvoie un dict {custom_id: JSON de la réponse}. Les requêtes en échec
        sont seulement signalées dans les logs : le spot concerné n'est pas
        traité et sera retenté au prochain passage.
        """
        results = {}
        for item in self._get_client().messages.batches.results(batch_id):
            message, error = None, None
            if item.result.type != "succeeded":
                logger.warning(f"[llm] {item.custom_id} : échec ({item.result.type})")
                error = LLMUnavailable(f"lot : {item.result.type}")
            else:
                message = item.result.message
                try:
                    results[item.custom_id] = self._read_json(message)
                except (LLMUnavailable, json.JSONDecodeError) as raised:
                    logger.warning(f"[llm] {item.custom_id} : réponse inutilisable ({raised})")
                    error = raised
            # Une ligne par réponse du lot ; l'objet vient de l'étiquette ("spot-12").
            measures = usage_measures(_field(message, "usage"))
            measures["cost_usd"] = api_cost_usd(self.model, measures, batch=True)
            row = build_call_row(self.agent, ENGINE_API_BATCH, self.model, self.effort, measures, error, datetime.now(),
                                 objet=object_of_label(item.custom_id))
            record_call(row)
            # Dans un lot, la question est partie bien avant : l'étape ne garde que l'étiquette et la réponse.
            step = start_step(self.agent, self.model, {"custom_id": item.custom_id}, passage_courant())
            end_step(step, results.get(item.custom_id), row)

        logger.info(f"[llm] Lot {batch_id} : {len(results)} réponse(s) exploitable(s)")
        return results


def object_of_label(custom_id: str) -> tuple:
    """("spot", 12) pour l'étiquette "spot-12" ; (None, None) si elle n'a pas cette forme."""
    kind, _, number = (custom_id or "").rpartition("-")
    return (kind, int(number)) if kind and number.isdigit() else (None, None)


# --- 2. Appel via le programme `claude` (abonnement) -------------------------

class ClaudeCodeLLMService:
    """
    Appelle Claude en lançant le programme `claude` en ligne de commande,
    comme si on tapait dans un terminal :  claude -p "question"

    C'est l'abonnement Claude (Pro/Max) qui est utilisé, pas une clé d'API.
    Dans Docker, le programme s'authentifie avec la variable
    CLAUDE_CODE_OAUTH_TOKEN du .env (jeton créé avec `claude setup-token`).

    Limites :
      - pas d'envoi par lot : les spots sont traités un par un (plus lent) ;
      - on consomme le quota de l'abonnement.
    À réserver aux mises à jour lancées à la main.
    """

    def __init__(self, model: str, effort: str = EFFORT, timeout: int = 180,
                 tools: list = None, mcp_servers: dict = None, mcp_tools: list = None, agent: str = None):
        self.model = model
        self.agent = agent  # nom de l'agent, noté dans llm_calls
        self.effort = effort
        self.timeout = timeout  # temps maximum d'attente d'une réponse, en secondes
        # Outils intégrés à Claude Code autorisés, par exemple ["WebSearch", "WebFetch"]
        # pour l'agent de vérification. Par défaut : aucun outil, Claude ne fait que
        # lire le texte reçu.
        self.tools = tools or []
        # Serveurs MCP à brancher (nos propres outils), au format attendu par la CLI :
        # {"randovango": {"command": "python", "args": [...]}}, et les noms des outils
        # MCP autorisés, par exemple ["mcp__randovango__temoignages_commune"].
        self.mcp_servers = mcp_servers or {}
        self.mcp_tools = mcp_tools or []
        # Mesures du dernier appel (modèle, durée, coût, outils appelés).
        self.last_run = {}

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        """Lance `claude -p` et renvoie sa réponse sous forme de dict Python."""
        # 1. Vérifier que le programme `claude` est bien installé.
        if shutil.which("claude") is None:
            raise LLMUnavailable("Programme 'claude' introuvable (voir Dockerfile.backend).")

        # 2. Charger le .env : le jeton CLAUDE_CODE_OAUTH_TOKEN devient une variable
        #    d'environnement, que le programme `claude` lancé juste après pourra lire.
        ServiceUtil.load_env()

        # 3. Construire la commande, un élément de la liste par mot. La question n'y
        #    figure pas : elle part par l'entrée standard (étape 4), car Linux refuse
        #    un argument de plus de 128 Ko (« Argument list too long », vu sur Brest).
        command = [
            "claude",
            "-p",                                # -p : lit la question, affiche la réponse, quitte
            "--system-prompt", system,           # les consignes générales
            "--json-schema", json.dumps(schema), # la forme du JSON attendu
            # stream-json : une ligne JSON par étape (réflexion, appel d'outil...) puis
            # le résultat final. Permet de savoir quels outils l'agent a utilisés.
            # --verbose est obligatoire avec ce format.
            "--output-format", "stream-json", "--verbose",
            "--model", self.model,
            "--effort", self.effort,
            # Options qui isolent l'appel : pas de fichiers, pas de réglages du
            # projet, et seulement les outils explicitement autorisés.
            "--tools", ",".join(self.tools),     # "" = aucun outil
            "--setting-sources", "",             # ignore les réglages et CLAUDE.md du projet
            "--strict-mcp-config",               # seulement les serveurs MCP donnés ci-dessous
            "--no-session-persistence",          # n'enregistre pas la conversation sur le disque
        ]
        if self.mcp_servers:
            command += ["--mcp-config", json.dumps({"mcpServers": self.mcp_servers})]
        allowed = self.tools + self.mcp_tools
        if allowed:
            # Sans cette autorisation, la CLI demanderait une confirmation à chaque
            # appel d'outil, impossible en mode non interactif.
            command += ["--allowedTools", ",".join(allowed)]

        # 4 à 6 : l'appel lui-même, mesuré dans llm_calls quoi qu'il arrive.
        announce_call(self.agent)
        step = start_step(self.agent, self.model, {"system": system, "user": user}, passage_courant())
        called_at, started = datetime.now(), time.monotonic()
        self.last_run, answer, error = {}, None, None
        try:
            answer = self._run(command, user)
            return answer
        except Exception as raised:
            error = raised
            raise
        finally:
            self.last_run.setdefault("duration_ms", round((time.monotonic() - started) * 1000))
            self.last_run["engine"] = ENGINE_CLAUDE_CODE  # son coût n'est qu'un équivalent API (llm_calls_service.py)
            row = build_call_row(self.agent, ENGINE_CLAUDE_CODE, self.model, self.effort, self.last_run, error, called_at)
            record_call(row)
            end_step(step, answer, row)

    def _run(self, command: list, user: str) -> dict:
        """Lance la commande, remplit self.last_run et renvoie la réponse (étapes 4 à 6)."""
        # 4. Lancer la commande et attendre la fin. On la lance depuis le dossier
        #    temporaire pour qu'elle ne voie pas les fichiers du projet.
        try:
            process = subprocess.run(
                command,
                input=user,           # la question, envoyée par l'entrée standard
                capture_output=True,  # récupère ce que le programme affiche
                text=True,            # ... sous forme de texte (str) et non d'octets
                timeout=self.timeout,
                cwd=tempfile.gettempdir(),
            )
        except subprocess.TimeoutExpired:
            raise LLMTimeout(f"claude -p n'a pas répondu en {self.timeout} secondes.")

        # 5. Lire la réponse : une ligne JSON par étape. On note les outils appelés
        #    (StructuredOutput est l'étape interne qui produit le JSON final, on
        #    l'ignore), et la dernière ligne, de type "result", contient la réponse :
        #    {"type": "result", "is_error": false, "structured_output": {...}, ...}
        answer, tools_used = None, []
        for line in process.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use" and block.get("name") != "StructuredOutput":
                        tools_used.append(block.get("name"))
            elif event.get("type") == "result":
                answer = event
        if answer is None:
            message = (process.stderr or process.stdout).strip()[:300]
            raise unavailable(f"claude -p a échoué (code {process.returncode}) : {message}")

        # 6. Garder quelques mesures de l'appel, avant de juger la réponse : un appel
        #    raté a aussi consommé. "total_cost_usd" est le prix qu'aurait coûté l'appel
        #    via l'API : avec l'abonnement, rien n'est facturé.
        measures = usage_measures(answer.get("usage"))
        self.last_run = {
            "models": list(answer.get("modelUsage", {}).keys()),
            "duration_ms": answer.get("duration_ms"),
            "cost_usd": answer.get("total_cost_usd"),
            "turns": answer.get("num_turns"),
            "tools": tools_used,
            **measures,
            **web_measures(measures, tools_used),   # recherches et pages : comptées sur les outils (#273)
        }

        if answer.get("is_error") or answer.get("structured_output") is None:
            raise unavailable(f"claude -p : réponse inutilisable ({str(answer.get('result'))[:300]})")
        return answer["structured_output"]


# --- 3. Appel via l'API de Perplexity --------------------------------------------

# Perplexity héberge les modèles de plusieurs fournisseurs, et leur ajoute sa recherche web et sa lecture de page.
PERPLEXITY_URL = "https://api.perplexity.ai/v1/agent"

# Les codes HTTP d'un service saturé : trop d'appels (429) ou service indisponible (503). Ça revient seul.
PERPLEXITY_BUSY_CODES = (429, 503)

# POURQUOI RÉESSAYER UN APPEL REFUSÉ
# Un compte neuf n'a droit qu'à une requête par seconde, pour toute l'application : pendant l'essai du 30 décembre 2026,
# 41 appels sur 44 ont d'abord été refusés, puis ont réussi une fois espacés. Un refus ne coûte rien et revient tout de
# suite. On attend donc le délai que Perplexity demande, plus un temps tiré au hasard : sans lui, deux voyageurs refusés
# ensemble reviendraient ensemble. Chaque appel attend de son côté : cela marche aussi entre plusieurs processus.
PERPLEXITY_MAX_WAIT = 30        # secondes d'attente au plus, en tout, pour une question
PERPLEXITY_DEFAULT_PAUSE = 1    # secondes à attendre quand Perplexity ne dit pas combien
PERPLEXITY_MAX_JITTER = 8       # secondes tirées au hasard, au plus : le plafond double à chaque refus (1, 2, 4, 8)

# Longueur maximale de tout ce que le modèle écrit pour une question, réflexion et tours de recherche compris (chez
# Claude, MAX_TOKENS_WEB ne compte qu'une réponse à la fois).
PERPLEXITY_MAX_TOKENS_WEB = 32000


def busy_pause(response, refusals: int) -> float:
    """
    Les secondes à attendre après un refus : le délai demandé par Perplexity (en-tête Retry-After), plus un temps au
    hasard, plus long à chaque refus. `refusals` : les refus déjà reçus avant celui-ci.
    """
    try:
        asked = float(response.headers.get("Retry-After", PERPLEXITY_DEFAULT_PAUSE))
    except ValueError:   # une date au lieu d'un nombre de secondes
        asked = PERPLEXITY_DEFAULT_PAUSE
    return asked + random.uniform(0, min(2 ** refusals, PERPLEXITY_MAX_JITTER))


def perplexity_measures(reply: dict) -> dict:
    """
    Les mesures d'une réponse de Perplexity, sous les noms de llm_calls. Perplexity compte les tokens du cache (relus
    et écrits) parmi les tokens envoyés, alors que llm_calls, comme Claude, les range à part : on les retire. Le coût
    est celui que Perplexity donne lui-même, recherches et pages comprises : rien à recalculer.
    """
    usage = reply.get("usage") or {}
    details = usage.get("input_tokens_details") or {}
    read, written = details.get("cache_read_input_tokens") or 0, details.get("cache_creation_input_tokens") or 0
    sent = usage.get("input_tokens")
    # Une recherche rend un bloc "search_results" ; une lecture, un bloc "fetch_url_results", avec une ou plusieurs pages.
    blocks = reply.get("output") or []
    pages = sum(len(block["contents"]) for block in blocks if block["type"] == "fetch_url_results")
    searches = ((usage.get("tool_calls_details") or {}).get("search_web") or {}).get("invocation") or 0
    return {
        "input_tokens": sent - read - written if sent is not None else None,
        "output_tokens": usage.get("output_tokens"),
        "cache_read_tokens": read,
        "cache_write_tokens": written,
        "web_searches": searches,
        "pages_read": pages,
        "tools": [SEARCH_TOOL] * searches + [FETCH_TOOL] * pages,
        "cost_usd": (usage.get("cost") or {}).get("total_cost"),
    }


class PerplexityLLMService:
    """
    Appelle un modèle par l'API de Perplexity (clé PERPLEXITY_API_KEY dans le .env).

    Un seul appel HTTP, fait avec `requests`, déjà installé. Quand l'agent cherche sur le web, Perplexity enchaîne
    lui-même les recherches et les lectures de page, puis rend la réponse finale.
    """

    def __init__(self, model: str, api_key: str = None, agent: str = None, effort: str = EFFORT, timeout: int = 180,
                 web_max_steps: int = 0, blocked_domains: list = None):
        self.model = model
        self.api_key = api_key
        self.agent = agent  # nom de l'agent, noté dans llm_calls
        self.effort = effort
        self.timeout = timeout  # temps maximum d'attente d'une réponse, en secondes
        self.web_max_steps = web_max_steps  # tours de recherche au plus ; 0 = pas de recherche web
        self.blocked_domains = blocked_domains or []  # sites que la recherche ne doit pas montrer
        # Mesures du dernier appel (durée, tokens, coût, outils).
        self.last_run = {}

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        """Envoie une requête à Perplexity et renvoie sa réponse sous forme de dict Python."""
        api_key = self._get_api_key()
        announce_call(self.agent)
        step = start_step(self.agent, self.model, {"system": system, "user": user}, passage_courant())
        called_at, started = datetime.now(), time.monotonic()
        reply, answer, error = {}, None, None
        try:
            reply = self._post(api_key, self._build_body(system, user, schema))
            answer = self._read_json(reply)
            return answer
        except Exception as raised:
            error = raised
            raise
        finally:
            # Comme pour les deux autres moteurs : l'appel laisse sa mesure, qu'il ait réussi ou non.
            self.last_run = {"duration_ms": round((time.monotonic() - started) * 1000), **perplexity_measures(reply),
                             "turns": 1, "engine": ENGINE_PERPLEXITY}
            row = build_call_row(self.agent, ENGINE_PERPLEXITY, self.model, self.effort, self.last_run, error, called_at)
            record_call(row)
            end_step(step, answer, row)

    def _get_api_key(self) -> str:
        """La clé de Perplexity, donnée à la création du service ou lue dans le .env."""
        ServiceUtil.load_env()
        api_key = self.api_key or os.getenv("PERPLEXITY_API_KEY")
        if not api_key:
            raise LLMUnavailable("PERPLEXITY_API_KEY absente du fichier .env.")
        return api_key

    def _build_body(self, system: str, user: str, schema: dict) -> dict:
        """Le contenu de la requête : les consignes, la question, la forme du JSON attendu, et les outils web."""
        body = {
            "model": self.model,
            "instructions": system,
            "input": user,
            "max_output_tokens": PERPLEXITY_MAX_TOKENS_WEB if self.web_max_steps else MAX_TOKENS,
            "reasoning": {"effort": self.effort},
            # "strict" : la réponse doit suivre exactement le schéma.
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "reponse", "schema": schema, "strict": True}},
            "store": False,  # la réponse ne pourra pas être relue plus tard chez Perplexity
        }
        if self.web_max_steps:
            body["tools"] = self._web_tools()
            body["max_steps"] = self.web_max_steps
        return body

    def _web_tools(self) -> list:
        """
        La recherche, depuis la France et sans les sites exclus (un « - » devant un domaine l'écarte), et la lecture de
        page. Celle-ci ne sait pas écarter un site : le code juge les adresses rendues, comme pour les autres moteurs.
        """
        return [
            {"type": "web_search", "user_location": {"country": "FR"},
             "filters": {"search_domain_filter": [f"-{domain}" for domain in self.blocked_domains]}},
            {"type": "fetch_url"},
        ]

    def _post(self, api_key: str, body: dict) -> dict:
        """
        Envoie la requête et renvoie la réponse de Perplexity. Un refus devient une de nos erreurs : un service encore
        saturé après nos essais est une limite passagère, que la file des passages sait attendre ; le reste (clé fausse,
        crédit épuisé, modèle inconnu) est une erreur ordinaire, avec le message de Perplexity.
        """
        response = self._send_until_accepted(api_key, body)
        if response.status_code in PERPLEXITY_BUSY_CODES:
            raise LLMLimitReached(f"Perplexity est saturé (code {response.status_code})", datetime.now() + BUSY_WAIT,
                                  BUSY_REASON)
        if response.status_code != 200:
            # Le message va dans le journal et dans llm_calls : la clé en est retirée, au cas où Perplexity la répéterait.
            message = response.text.replace(api_key, "***")[:300]
            raise LLMUnavailable(f"Perplexity a refusé la requête (code {response.status_code}) : {message}")
        return response.json()

    def _send_until_accepted(self, api_key: str, body: dict):
        """
        Envoie la requête, et la renvoie après une pause tant que Perplexity est saturé, sans attendre plus de
        PERPLEXITY_MAX_WAIT secondes en tout. Rend la dernière réponse reçue, qui peut donc être encore un refus.
        """
        waited, refusals = 0.0, 0
        while True:
            response = self._send(api_key, body)
            if response.status_code not in PERPLEXITY_BUSY_CODES:
                return response
            pause = busy_pause(response, refusals)
            if waited + pause > PERPLEXITY_MAX_WAIT:
                return response
            logger.info(f"[llm] {self.agent} : Perplexity est saturé (code {response.status_code}), "
                        f"nouvel essai dans {pause:.1f} s")
            time.sleep(pause)
            waited, refusals = waited + pause, refusals + 1

    def _send(self, api_key: str, body: dict):
        """Un seul envoi HTTP. Sans réponse, l'erreur dit si le délai est dépassé ou si Perplexity est injoignable."""
        try:
            return requests.post(PERPLEXITY_URL, json=body, timeout=self.timeout,
                                 headers={"Authorization": f"Bearer {api_key}"})
        except requests.Timeout:
            raise LLMTimeout(f"Perplexity n'a pas répondu en {self.timeout} secondes.")
        except requests.RequestException as error:
            raise LLMUnavailable(f"Perplexity est injoignable ({error})")

    @staticmethod
    def _read_json(reply: dict) -> dict:
        """
        Récupère le JSON de la réponse finale : le texte du dernier message. Les blocs d'avant sont les recherches et
        les pages lues. Une réponse coupée ou en échec n'est jamais utilisée.
        """
        if reply["status"] == "incomplete":
            raise LLMTruncated(f"Réponse coupée ({(reply.get('incomplete_details') or {}).get('reason')}).")
        if reply["status"] != "completed":
            message = (reply.get("error") or {}).get("message") or "sans explication"
            raise LLMUnavailable(f"Perplexity n'a pas fini ({reply['status']}) : {message}")
        messages = [block for block in reply["output"] if block["type"] == "message"]
        text = "".join(part["text"] for part in messages[-1]["content"]) if messages else ""
        if not text:
            raise LLMUnavailable("Réponse sans texte.")
        return json.loads(text)
