"""
Réglages des agents.

DEUX NIVEAUX DE MODÈLE
Une version exacte dans le .env, jamais un alias : une base traitée en plusieurs passes ne
doit pas mélanger deux modèles. Chaque résultat garde le modèle qui l'a produit.
    - "qualite" : l'agent exerce un jugement que rien ne vérifie derrière ;
    - "rapide"  : le code peut contrôler le résultat (lien qui répond, page qui nomme le lieu).
Passer un agent en "rapide" demande un pilote : comparer sur de vrais cas avant de changer.

TROIS MOTEURS
LLM_ENGINE, dans le .env, choisit comment appeler le modèle : "api" et "claude-code" appellent Claude, "perplexity" un
autre fournisseur. Avec "perplexity", le modèle est écrit ici (PERPLEXITY_MODEL) et non dans le .env : changer
LLM_ENGINE suffit. Les agents qui se servent de nos propres outils ne tournent pas sur ce moteur : message clair.

LA RECHERCHE WEB
Un agent réglé web=True cherche sur le web et lit des pages, quel que soit le moteur. Par l'API, chacun des deux outils
(recherche, lecture de page) est plafonné à max_uses appels par question : sans plafond, un agent qui tourne autour d'un
lieu introuvable ferait monter la facture. Les plafonds viennent des appels du moteur claude-code depuis le
30 novembre 2026 (llm_calls) : un peu au-dessus du plus grand nombre de recherches ou de pages vu pour cet agent.
"""
from dataclasses import dataclass

from agents.llm_service import ClaudeCodeLLMService, LLMService, PerplexityLLMService
from utils.service_utils import ServiceUtil

QUALITE = "qualite"
RAPIDE = "rapide"
MODEL_VARS = {QUALITE: "LLM_MODEL_QUALITE", RAPIDE: "LLM_MODEL_RAPIDE"}

ENGINE_API = "api"
ENGINE_CLAUDE_CODE = "claude-code"
ENGINE_PERPLEXITY = "perplexity"
ENGINES = (ENGINE_API, ENGINE_CLAUDE_CODE, ENGINE_PERPLEXITY)

# Le modèle appelé par Perplexity, le même pour les deux niveaux : un petit modèle d'OpenAI, choisi pour son prix. Son
# tarif est dans llm_prices.py.
PERPLEXITY_MODEL = "openai/gpt-6-luna"

WEB_TOOLS = ["WebSearch", "WebFetch"]


class LLMConfigError(RuntimeError):
    """Réglage absent ou impossible : mieux vaut échouer tout de suite qu'à mi-passage."""


@dataclass(frozen=True)
class AgentConfig:
    niveau: str
    effort: str
    timeout: int
    web: bool = False     # l'agent cherche sur le web et lit des pages
    max_uses: int = 0     # plafond de recherches, et de pages lues, par question au moteur api (agents web seulement)


AGENTS = {
    # Opus : essayé sur 3 villes, Sonnet coûte deux fois moins de quota mais tasse les notes,
    # retient des lieux quelconques et a laissé passer un doublon. La base des lieux sert tous
    # les voyageurs pendant un an : on accepte de relancer le rattrapage si le quota est épuisé.
    "discover_places": AgentConfig(QUALITE, "medium", 600, web=True, max_uses=30),
    # step5_pepites.js attend un peu plus longtemps que ce délai (PEPITES_MAX_POLLS).
    "find_pepites": AgentConfig(QUALITE, "medium", 600, web=True, max_uses=25),
    # Un choix parmi une dizaine d'idées, sans recherche web : un effort bas garde l'appel court.
    "choose_pepites": AgentConfig(QUALITE, "low", 120),
    "locate_pepites": AgentConfig(QUALITE, "medium", 900, web=True, max_uses=35),
    # En "low", l'agent répondait sans vraiment chercher ; il ne traite que les spots marqués.
    "verify_spots": AgentConfig(QUALITE, "high", 400, web=True, max_uses=10),
    "find_service_links": AgentConfig(QUALITE, "medium", 900, web=True, max_uses=20),
    # Restaurants en Sonnet depuis le 12 novembre 2026, pour le coût, comme les commerces : en Opus, Brest (10 zones) a
    # coûté 45 $ en équivalent API, et Marseille (20 zones) en aurait coûté le double. Les 131 communes du 6 novembre
    # ont été faites en Opus ; le modèle de chaque fiche reste dans restaurants.model. Qualité à comparer au pilote.
    "find_restaurants": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=15),
    "analyze_restaurants": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=35),
    # La preuve d'un lot de 5 lieux prend au plus 148 s sur les 134 communes du 6 novembre 2026. Au-delà, l'agent tourne
    # autour d'un lieu introuvable (Ploudalmézeau) : find_proofs relance alors le lot lieu par lieu.
    "prove_restaurants": AgentConfig(RAPIDE, "medium", 300, web=True, max_uses=20),
    # Commerces en Sonnet depuis le 8 novembre 2026, pour le coût : les 36 premières communes ont été faites
    # en Opus (environ 4,75 $ par commune). Le modèle de chaque fiche reste dans commerces.model.
    "find_commerces": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=15),
    "analyze_commerces": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=20),
    "prove_commerces": AgentConfig(RAPIDE, "medium", 300, web=True, max_uses=20),
    # Supermarchés (11 novembre 2026) : les réglages des commerces, à revoir après le pilote. Aucun passage lancé.
    "find_supermarches": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=15),
    "analyze_supermarches": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=10),
    "prove_supermarches": AgentConfig(RAPIDE, "medium", 300, web=True, max_uses=20),
    # Laveries (14 novembre 2026, carte #195) : les réglages des supermarchés, une seule recherche par commune.
    "find_laveries": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=15),
    "analyze_laveries": AgentConfig(RAPIDE, "medium", 900, web=True, max_uses=10),
    "prove_laveries": AgentConfig(RAPIDE, "medium", 300, web=True, max_uses=20),
    # Opus plutôt que Sonnet : comparaison sur 10 spots (rapport/comparaison_modeles.md).
    "harmonize_spots": AgentConfig(QUALITE, "low", 180),
    "dedupe_spots": AgentConfig(QUALITE, "low", 180),
    "read_openings": AgentConfig(QUALITE, "low", 120),
    # Relit les pages déjà gardées d'un restaurant pour choisir sa catégorie, sans recherche web (8 novembre 2026).
    "classify_restaurants": AgentConfig(QUALITE, "low", 180),
}


def _setting(name: str) -> str:
    ServiceUtil.load_env()
    value = ServiceUtil.get_env(name).strip()
    if not value:
        raise LLMConfigError(f"{name} manque dans le .env (voir .env.example)")
    return value


def engine() -> str:
    """Le moteur choisi dans le .env : l'API d'Anthropic, le programme `claude` et l'abonnement, ou l'API de Perplexity."""
    value = _setting("LLM_ENGINE")
    if value not in ENGINES:
        raise LLMConfigError(f"LLM_ENGINE inconnu : {value}")
    return value


def level_model(level: str, chosen_engine: str = None) -> str:
    """
    La version exacte du modèle d'un niveau (qualite ou rapide) : lue dans le .env pour Claude, écrite dans ce fichier
    pour Perplexity. `chosen_engine` force un moteur ; sinon, celui du .env.
    """
    ServiceUtil.load_env()
    if (chosen_engine or ServiceUtil.get_env("LLM_ENGINE").strip()) == ENGINE_PERPLEXITY:
        return PERPLEXITY_MODEL
    return _setting(MODEL_VARS[level])


def model_of(agent: str, chosen_engine: str = None) -> str:
    """La version exacte du modèle de cet agent, selon son niveau et le moteur."""
    return level_model(AGENTS[agent].niveau, chosen_engine)


def blocked_domains() -> list:
    """
    Les domaines que le moteur api refuse d'ouvrir ou de montrer dans les résultats (blocked_domains), tirés de la liste
    des sites exclus. Importée ici et non en haut du fichier : pepite_common importe déjà ce fichier.
    """
    from agents.pepite_common import excluded_domains
    return excluded_domains()


def api_tools(agent: str, mcp_tools: list) -> dict:
    """
    Nos outils MCP demandés par l'agent, sous la forme que le moteur api déclare dans la requête :
    {nom: (définition, fonction)}. Un outil que le moteur api ne connaît pas fait échouer tout de suite, avant tout appel.
    Importé ici : le serveur MCP n'est chargé que par les agents qui en ont besoin.
    """
    if not mcp_tools:
        return {}
    from agents.mcp_randovango import API_TOOLS
    unknown = [name for name in mcp_tools if name not in API_TOOLS]
    if unknown:
        raise LLMConfigError(f"{agent} demande des outils inconnus du moteur api : {', '.join(unknown)}")
    return {name: API_TOOLS[name] for name in mcp_tools}


def make_perplexity_service(agent: str, model: str, mcp_tools: list) -> PerplexityLLMService:
    """
    Le service Perplexity d'un agent. Un agent qui se sert de nos propres outils est refusé tout de suite : sans eux,
    il répondrait sans avoir tout lu. max_uses y plafonne les tours de recherche, un tour pouvant lancer plusieurs
    recherches.
    """
    config = AGENTS[agent]
    if mcp_tools:
        raise LLMConfigError(f"{agent} a besoin d'outils que le moteur perplexity n'a pas : le lancer avec Claude "
                             f"(LLM_ENGINE={ENGINE_API} ou {ENGINE_CLAUDE_CODE})")
    return PerplexityLLMService(model=model, agent=agent, effort=config.effort, timeout=config.timeout,
                                web_max_steps=config.max_uses if config.web else 0, blocked_domains=blocked_domains())


def make_llm_service(agent: str, chosen_engine: str = None, model: str = None,
                     mcp_servers: dict = None, mcp_tools: list = None):
    """
    Le service qui appelle le modèle d'un agent. `chosen_engine` et `model` forcent un choix à la main
    (options --engine et --model) ; sinon, ceux du .env.
    """
    config = AGENTS[agent]
    chosen_engine = chosen_engine or engine()
    model = model or model_of(agent, chosen_engine)
    if chosen_engine == ENGINE_PERPLEXITY:
        return make_perplexity_service(agent, model, mcp_tools)
    if chosen_engine == ENGINE_API:
        return LLMService(model=model, agent=agent, effort=config.effort, timeout=config.timeout,
                          web_max_uses=config.max_uses if config.web else 0, blocked_domains=blocked_domains(),
                          local_tools=api_tools(agent, mcp_tools or []))
    return ClaudeCodeLLMService(model=model, effort=config.effort, timeout=config.timeout,
                                tools=WEB_TOOLS if config.web else None,
                                mcp_servers=mcp_servers, mcp_tools=mcp_tools, agent=agent)
