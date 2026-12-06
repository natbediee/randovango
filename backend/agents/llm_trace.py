"""
La trace des appels d'agents dans Langfuse, l'outil auto-hébergé qui permet de relire chaque appel et l'enchaînement
d'un passage (docker-compose.langfuse.yml, docs/langfuse.md).

Seul llm_service.py appelle ce fichier, au même endroit que record_call : aucun agent n'a à s'en occuper.
  - un passage = une trace : son identifiant (llm_service.new_passage_id, 32 caractères hexadécimaux) est celui de
    la trace ;
  - un appel d'agent = une étape de cette trace (une « generation » pour Langfuse), avec les consignes, la question,
    la réponse, les outils, la durée, les jetons, le coût et le statut.

Langfuse est FACULTATIF, et la règle est celle de record_call : une trace ratée ne fait jamais échouer l'appel.
  - Sans les trois réglages LANGFUSE_* (voir .env.example), ou sans le paquet langfuse, rien n'est envoyé.
  - Si Langfuse est arrêté, l'appel ne l'attend pas : le paquet envoie les traces par paquets, depuis un fil à part,
    et ne fait que noter son échec dans le journal.
  - Toute erreur levée ici est attrapée et devient un simple avertissement.

Le coût n'est pas recalculé : c'est celui de la ligne de llm_calls, recopié tel quel. llm_calls reste la source du
coût et du bilan ; Langfuse ajoute le détail de chaque appel et l'enchaînement.
"""
import json
import os
import threading

from utils.logger_util import LoggerUtil
from utils.service_utils import ServiceUtil

logger = LoggerUtil.get_logger("llm_trace")

# Le client Langfuse, créé au premier appel puis gardé. _client_read dit que la configuration a déjà été lue : sans
# elle, on relirait l'environnement à chaque appel pour rien. Le verrou évite que deux appels lancés en parallèle
# créent chacun leur client.
_client = None
_client_read = False
_client_lock = threading.Lock()

# Les jetons de la ligne de llm_calls, sous les noms que Langfuse reconnaît.
USAGE_NAMES = {
    "input_tokens": "input",
    "output_tokens": "output",
    "cache_read_tokens": "cache_read_input_tokens",
    "cache_write_tokens": "cache_creation_input_tokens",
}
# Les autres champs de la ligne de llm_calls, recopiés dans les métadonnées de l'étape : on y filtre et on y compare
# les appels dans l'interface de Langfuse.
METADATA_FIELDS = ("agent", "engine", "effort", "status", "duration_ms", "turns", "web_searches", "pages_read",
                   "objet_type", "objet_id", "passage_id", "etape")


def langfuse_client():
    """
    Le client Langfuse, créé une seule fois ; None si Langfuse n'est pas configuré (il manque une des trois valeurs
    LANGFUSE_* du .env) ou si le paquet langfuse n'est pas installé.
    """
    global _client, _client_read
    with _client_lock:
        if not _client_read:
            _client_read = True
            _client = _new_client()
        return _client


def _new_client():
    """Crée le client à partir de l'environnement ; None, avec un avertissement si la configuration est incomplète."""
    ServiceUtil.load_env()
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    base_url = os.getenv("LANGFUSE_BASE_URL")
    if not (public_key or secret_key):
        return None  # Langfuse n'est pas branché : le cas normal, rien à signaler
    if not (public_key and secret_key and base_url):
        logger.warning("[llm] Langfuse à moitié configuré (LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_BASE_URL) : "
                       "aucune trace envoyée")
        return None
    try:
        from langfuse import Langfuse  # importé ici : l'application tourne aussi sans le paquet
        # environment : les traces d'un backend de branche (ENV=branche) se séparent de celles de main (ENV=dev).
        client = Langfuse(public_key=public_key, secret_key=secret_key, base_url=base_url, timeout=5,
                          environment=os.getenv("ENV") or None)
    except Exception as error:
        logger.warning(f"[llm] Langfuse indisponible, aucune trace envoyée : {error}")
        return None
    logger.info(f"[llm] traces des appels envoyées à Langfuse ({base_url})")
    return client


def start_step(agent: str | None, model: str, prompt, passage_id: str | None):
    """
    Ouvre l'étape d'un appel d'agent, juste avant l'appel : Langfuse en tire l'heure de début. `prompt` est ce que
    l'agent envoie (consignes et question). L'étape va dans la trace du passage ; hors d'un passage, elle a sa propre
    trace. Renvoie l'étape à fermer avec end_step, ou None si Langfuse n'est pas branché.

    Un essai de Langfuse (run_experiment, pour comparer deux réglages sur un jeu de communes) ouvre lui-même une trace
    par commune, autour du passage : l'étape s'y range alors, pour que l'essai montre tous ses appels. Le passage reste
    lisible dans les métadonnées de l'étape (passage_id).
    """
    client = langfuse_client()
    if client is None:
        return None
    try:
        trace = {"trace_id": passage_id} if passage_id and not inside_open_trace() else None
        return client.start_observation(trace_context=trace, name=agent or "agent", as_type="generation",
                                        model=model, input=prompt)
    except Exception as error:
        logger.warning(f"[llm] trace de l'appel de {agent} non ouverte : {error}")
        return None


def inside_open_trace() -> bool:
    """
    Vrai si l'appel se fait à l'intérieur d'une trace déjà ouverte, celle d'un essai de Langfuse. Langfuse s'appuie sur
    OpenTelemetry, qui garde l'étape en cours dans le contexte du fil : une étape valide veut dire une trace ouverte.
    """
    from opentelemetry import trace  # installé avec le paquet langfuse
    return trace.get_current_span().get_span_context().is_valid


def end_step(step, answer, row: dict) -> None:
    """
    Ferme l'étape ouverte par start_step, avec la réponse de l'agent (None si l'appel a échoué) et la ligne de
    llm_calls de cet appel (build_call_row) : jetons, coût et statut sont ceux de la base. Ne lève jamais d'exception.
    """
    if step is None:
        return
    try:
        failed = row.get("status") != "reussi"
        step.update(
            output=answer,
            usage_details=step_usage(row),
            cost_details=step_cost(row),
            level="ERROR" if failed else "DEFAULT",
            status_message=row.get("error"),
            metadata=step_metadata(row),
        )
        step.end()
    except Exception as error:
        logger.warning(f"[llm] trace de l'appel de {row.get('agent')} non fermée : {error}")


def step_usage(row: dict) -> dict:
    """Les jetons de l'appel, sous les noms de Langfuse ; un compte absent n'est pas envoyé."""
    return {name: int(row[column]) for column, name in USAGE_NAMES.items() if row.get(column) is not None}


def step_cost(row: dict) -> dict | None:
    """Le coût de l'appel en dollars, le même que dans llm_calls ; None s'il n'est pas connu."""
    cost = row.get("cost_usd")
    return {"total": float(cost)} if cost is not None else None


def step_metadata(row: dict) -> dict:
    """Les autres mesures de l'appel, et la liste des outils appelés (gardée en texte JSON dans llm_calls)."""
    metadata = {field: row.get(field) for field in METADATA_FIELDS}
    metadata["tools"] = json.loads(row["tools"]) if row.get("tools") else []
    return metadata


def flush() -> None:
    """
    Envoie tout de suite les traces encore en attente. Utile à la fin d'un script court : un service qui tourne
    longtemps (passage_worker) les envoie de lui-même, toutes les quelques secondes.
    """
    client = langfuse_client()
    if client is None:
        return
    try:
        client.flush()
    except Exception as error:
        logger.warning(f"[llm] traces en attente non envoyées : {error}")
