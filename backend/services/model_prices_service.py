"""
Les modèles des agents et leur tarif, tels que la supervision les montre (issue #364).

POURQUOI CE FICHIER
Le .env choisit le fournisseur et le modèle exact de chaque agent (agents/llm_config.py). Le prix d'un appel par l'API
de Claude se calcule avec le tarif de ce modèle (agents/llm_prices.py). L'administratrice ne change ni l'un ni l'autre
depuis la supervision : un modèle et son tarif changent ensemble, après un pilote (décision du 30 novembre 2026). Elle
les voit ici en lecture seule, pour comprendre ce que coûte un passage.

TROIS USAGES
Les agents d'un même usage ont le même fournisseur et le même modèle : ceux qui préparent la base, au niveau qualité ou
rapide (LLM_ENGINE), et ceux des pépites d'un voyage (LLM_ENGINE_PEPITES).

UN MODÈLE SANS TARIF
Par l'API de Claude, un modèle absent du tarif donne un coût inconnu, que le budget compterait pour zéro : les agents
pourraient dépenser sans que l'enveloppe les arrête. missing_price_reason dit alors lequel manque.
Avec l'abonnement, le programme `claude` donne lui-même le prix de chaque appel, et Perplexity aussi : un tarif
manquant n'empêche pas de compter, il est seulement signalé.
"""
from agents import llm_config, llm_prices
from agents.llm_config import LLMConfigError
from services import exchange_rate_service
from services.exchange_rate_service import RateUnavailable
from services.supervision.agents_cost import agent_label
from utils import paris_time


def base_agents(level: str) -> list:
    """Les agents de ce niveau qui préparent la base, par ordre alphabétique : tous, sauf ceux des pépites d'un voyage."""
    return sorted(name for name, config in llm_config.AGENTS.items()
                  if config.niveau == level and name not in llm_config.TRIP_PEPITE_AGENTS)


# Les usages, dans l'ordre de l'écran : le nom, ce que font ses agents, et leurs noms de code.
USAGES = [
    ("Base, niveau qualité", "jugement que rien ne vérifie derrière (spots, lieux, ouvertures)",
     base_agents(llm_config.QUALITE)),
    ("Base, niveau rapide", "résultat que le code contrôle ensuite (restaurants, commerces, laveries)",
     base_agents(llm_config.RAPIDE)),
    ("Pépites d'un voyage", "chercher l'agenda du séjour, puis choisir les idées de chaque journée",
     list(llm_config.TRIP_PEPITE_AGENTS)),
]

# Ce que change un tarif manquant, selon le moteur : la fin de l'alerte, après ce qu'il faut faire.
MISSING_PRICE_EFFECTS = {
    llm_config.ENGINE_API: "en attendant, les passages payants et Vany sont retenus",
    llm_config.ENGINE_CLAUDE_CODE: "rien n'attend : avec l'abonnement, le programme claude donne le prix de chaque appel",
    llm_config.ENGINE_PERPLEXITY: "rien n'attend : Perplexity donne lui-même le prix de chaque appel, "
                                  "et les dépenses restent comptées",
}


def agent_settings(agent: str) -> dict:
    """
    Le moteur et le modèle de cet agent, lus dans le .env. Un réglage inconnu ou absent ne lève pas d'erreur : ce qui
    manque vaut None, et « erreur » dit quoi corriger.
    """
    settings = {"moteur": None, "modele": None, "erreur": None}
    try:
        settings["moteur"] = llm_config.engine(agent)
        settings["modele"] = llm_config.model_of(agent, settings["moteur"])
    except LLMConfigError as error:
        settings["erreur"] = str(error)
    return settings


def euros(usd: float, rate: dict | None) -> float | None:
    """Un prix en dollars en euros TTC, au taux donné ; None sans taux connu."""
    return exchange_rate_service.usd_to_eur(usd, rate) if rate else None


def today_rate() -> dict | None:
    """Le taux de la BCE du jour (ou le dernier connu) ; None si aucun taux n'a encore pu être lu."""
    try:
        return exchange_rate_service.rate_for(paris_time.paris_today())
    except RateUnavailable:
        return None


def model_prices(model: str | None, rate: dict | None) -> dict | None:
    """Le tarif d'un modèle, en dollars par million de tokens et en euros TTC ; None quand il n'en a pas."""
    prices = llm_prices.PRICES_PER_MILLION.get(model)
    if prices is None:
        return None
    tarif = {kind: {"usd": price, "eur": euros(price, rate)} for kind, price in prices.items()}
    # L'écriture dans le cache n'a pas sa colonne : elle se paie 1,25 fois le prix d'entrée.
    cache_write = prices["input"] * llm_prices.CACHE_WRITE_FACTOR
    tarif["cache_write"] = {"usd": cache_write, "eur": euros(cache_write, rate)}
    return tarif


def provider_state(engine_name: str | None, rate: dict | None) -> dict:
    """
    Ce qui dépend du fournisseur et non du modèle : le prix de 1 000 de ses recherches web, et le jour où ses tarifs ont
    été lus. Les deux valent None quand le moteur est à corriger : on ne sait pas alors quel fournisseur est en service.
    """
    if engine_name is None:
        return {"recherches_web_par_mille": None, "releve_le": None}
    if llm_config.provider_of(engine_name) == "Perplexity":
        web, day = llm_prices.PERPLEXITY_SEARCH_PRICE_PER_THOUSAND, llm_prices.PERPLEXITY_PRICES_DATE
    else:
        web, day = llm_prices.WEB_SEARCH_PRICE_PER_THOUSAND, llm_prices.PRICES_DATE
    return {"recherches_web_par_mille": {"usd": web, "eur": euros(web, rate)}, "releve_le": day}


def usage_state(name: str, role: str, agents: list, rate: dict | None) -> dict:
    """
    Une ligne du tableau des tarifs : l'usage, ses agents en français, leur fournisseur, leur modèle et son tarif, le
    prix des recherches web et la date du relevé.
    """
    settings = agent_settings(agents[0])   # les agents d'un usage ont tous le même réglage
    return {"usage": name, "role": role, "agents": [agent_label(agent) for agent in agents], **settings,
            "fournisseur": llm_config.ENGINE_LABELS.get(settings["moteur"]),
            "tarif_par_million": model_prices(settings["modele"], rate),
            **provider_state(settings["moteur"], rate)}


def missing_price_reason() -> str | None:
    """
    La phrase qui dit quel modèle appelé par l'API de Claude n'a pas de tarif, ou n'est pas réglé dans le .env ; None
    si on sait compter tous les appels. Les deux autres moteurs donnent eux-mêmes leur prix : ils ne sont pas lus ici.
    """
    missing = []
    for name, _role, agents in USAGES:
        settings = agent_settings(agents[0])
        if settings["moteur"] != llm_config.ENGINE_API:
            continue
        if settings["erreur"]:
            missing.append(f"{settings['erreur']} ({name})")
        elif not llm_prices.has_price(settings["modele"]):
            missing.append(f"pas de tarif pour le modèle {settings['modele']} ({name}), à ajouter dans agents/llm_prices.py")
    return " ; ".join(missing) or None


def warnings(usages: list) -> list:
    """Les phrases d'alerte de l'écran, une par usage mal réglé ou sans tarif, avec ce qu'il faut faire."""
    messages = []
    for usage in usages:
        if usage["erreur"]:
            messages.append(f"{usage['usage']} : {usage['erreur']}")
        elif usage["tarif_par_million"] is None:
            messages.append(f"{usage['usage']} : pas de tarif pour le modèle {usage['modele']}, "
                            f"à ajouter dans agents/llm_prices.py ; "
                            f"{MISSING_PRICE_EFFECTS[usage['moteur']]}")
    return messages


def models_state() -> dict:
    """
    Ce que la supervision montre des modèles : une ligne par usage, le taux de la BCE de la conversion, et les alertes
    (aucune quand tous les réglages et tous les tarifs sont là).
    """
    rate = today_rate()
    usages = [usage_state(name, role, agents, rate) for name, role, agents in USAGES]
    return {"usages": usages,
            "taux": exchange_rate_service.rate_label(rate) if rate else None,
            "alertes": warnings(usages)}
