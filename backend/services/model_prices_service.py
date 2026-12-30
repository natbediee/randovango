"""
Les modèles des agents et leur tarif, tels que la supervision les montre (issue #364).

POURQUOI CE FICHIER
Chaque agent a un niveau (qualité ou rapide, agents/llm_config.py), et chaque niveau un modèle exact choisi dans le
.env. Le prix d'un appel par l'API se calcule avec le tarif de ce modèle (agents/llm_prices.py). L'administratrice
ne change ni l'un ni l'autre depuis la supervision : un modèle et son tarif changent ensemble dans le code, après un
pilote (décision du 30 novembre 2026). Elle les voit ici en lecture seule, pour comprendre ce que coûte un passage.

UN MODÈLE SANS TARIF
Avec l'API, un modèle absent du tarif donne un coût inconnu, que le budget compterait pour zéro : les agents
pourraient dépenser sans que l'enveloppe les arrête. missing_price_reason dit alors lequel manque.
Avec l'abonnement (moteur claude-code), le programme `claude` donne lui-même le prix de chaque appel : un tarif
manquant n'empêche pas de compter, il est seulement signalé.
"""
from agents import llm_config, llm_prices
from agents.llm_config import LLMConfigError
from services import exchange_rate_service
from services.exchange_rate_service import RateUnavailable
from utils import paris_time

# Ce que fait chaque niveau, en une phrase, pour l'écran de la supervision.
LEVEL_ROLES = {
    llm_config.QUALITE: "jugement que rien ne vérifie derrière (spots, pépites, ouvertures)",
    llm_config.RAPIDE: "résultat que le code contrôle ensuite (restaurants, commerces, laveries)",
}


def level_model(level: str, engine: str = None) -> str | None:
    """
    Le modèle exact choisi dans le .env pour ce niveau ; None s'il n'y est pas réglé. `engine` force un moteur ; sinon,
    celui de LLM_ENGINE.
    """
    try:
        return llm_config.level_model(level, engine)
    except LLMConfigError:
        return None


def level_agents(level: str) -> list:
    """Les agents de ce niveau, par ordre alphabétique."""
    return sorted(name for name, config in llm_config.AGENTS.items() if config.niveau == level)


def euros(usd: float, rate: dict | None) -> float | None:
    """Un prix en dollars en euros TTC, au taux donné ; None sans taux connu."""
    return exchange_rate_service.usd_to_eur(usd, rate) if rate else None


def today_rate() -> dict | None:
    """Le taux de la BCE du jour (ou le dernier connu) ; None si aucun taux n'a encore pu être lu."""
    try:
        return exchange_rate_service.rate_for(paris_time.paris_today())
    except RateUnavailable:
        return None


def level_prices(level: str, rate: dict | None) -> dict:
    """
    Une ligne de l'écran des modèles : le niveau, ce qu'il fait, son modèle, ses agents, et son tarif en dollars par
    million de tokens avec sa conversion en euros TTC. Le tarif vaut None quand le modèle n'en a pas.
    """
    model = level_model(level)
    prices = llm_prices.PRICES_PER_MILLION.get(model)
    tarif = None
    if prices is not None:
        tarif = {kind: {"usd": price, "eur": euros(price, rate)} for kind, price in prices.items()}
        # L'écriture dans le cache n'a pas sa colonne : elle se paie 1,25 fois le prix d'entrée.
        cache_write = prices["input"] * llm_prices.CACHE_WRITE_FACTOR
        tarif["cache_write"] = {"usd": cache_write, "eur": euros(cache_write, rate)}
    return {"niveau": level, "role": LEVEL_ROLES[level], "modele": model, "agents": level_agents(level),
            "tarif_par_million": tarif}


def missing_price_reason(engine: str = None) -> str | None:
    """
    La phrase qui dit quel modèle n'a pas de tarif (ou quel niveau n'a pas de modèle dans le .env) ; None si tout
    modèle utilisé a son tarif. `engine` : les modèles de ce moteur ; sinon, ceux de LLM_ENGINE.
    """
    missing = []
    for level in llm_config.MODEL_VARS:
        model = level_model(level, engine)
        if model is None:
            missing.append(f"aucun modèle réglé pour le niveau {level} ({llm_config.MODEL_VARS[level]})")
        elif not llm_prices.has_price(model):
            missing.append(f"pas de tarif pour le modèle {model} (niveau {level})")
    if not missing:
        return None
    return " ; ".join(missing) + " : à ajouter dans agents/llm_prices.py avec le modèle"


def models_state() -> dict:
    """
    Ce que la supervision montre des modèles : une ligne par niveau, le prix des recherches web, la date du relevé,
    le taux de la BCE de la conversion, le moteur en service, et le modèle sans tarif s'il y en a un.
    """
    rate = today_rate()
    try:
        engine = llm_config.engine()
    except LLMConfigError:
        engine = None
    # Le prix d'une recherche web dépend du fournisseur, pas du modèle.
    web = (llm_prices.PERPLEXITY_SEARCH_PRICE_PER_THOUSAND if engine == llm_config.ENGINE_PERPLEXITY
           else llm_prices.WEB_SEARCH_PRICE_PER_THOUSAND)
    return {"niveaux": [level_prices(level, rate) for level in llm_config.MODEL_VARS],
            "recherches_web_par_mille": {"usd": web, "eur": euros(web, rate)},
            "releve_le": llm_prices.PRICES_DATE,
            "taux": exchange_rate_service.rate_label(rate) if rate else None,
            "moteur": engine,
            "tarif_manquant": missing_price_reason()}
