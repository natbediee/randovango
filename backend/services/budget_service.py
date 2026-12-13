"""
Le réglage des agents et le budget qui limite leurs passages (issues #211 et #275).

LE RÉGLAGE
L'administratrice décide depuis la supervision :
    - si la chaîne des services se lance seule à la fin de l'ETL d'une nouvelle ville (services_after_etl) ;
    - l'enveloppe du mois, le plafond du jour, et la part de l'enveloppe gardée pour Vany.
Le réglage est relu en base à chaque décision : un changement vaut tout de suite, sans redémarrer l'application.
Tant que personne n'a rien réglé, DEFAULTS s'applique.

LE BUDGET, EN EUROS
L'admin règle les montants en euros TTC. Le fournisseur facture en dollars : llm_calls garde le prix de chaque appel en
dollars (réel pour l'API, équivalent API pour l'abonnement), et la dépense est convertie en euros TTC jour par jour, au
taux de la BCE de chaque jour (exchange_rate_service.py). Le plafond ne bouge donc pas quand le dollar varie.
Les colonnes en dollars d'agent_settings restent remplies, converties au taux du jour du réglage, pour les branches
qui les lisent encore. Une ligne d'avant les euros n'a que des dollars : on la convertit au taux du jour où elle a été
écrite.
Un passage d'une chaîne d'agents ne part que si les deux conditions tiennent :
    - ce que les chaînes ont dépensé depuis le 1er du mois reste sous ce qui leur est permis : l'enveloppe, moins la
      part de Vany ;
    - ce que les chaînes ont dépensé depuis minuit reste sous le plafond du jour.
Les voyages de Vany (recherche et choix des pépites d'un voyage) ne comptent pas dans la dépense des chaînes (#438) :
sinon ils pèseraient deux fois, une fois dans la dépense et une fois dans la part retirée de l'enveloppe. Ils ne
comptent pas non plus dans le plafond du jour : un voyageur qui prépare son voyage ne doit pas bloquer une ville.
Quand Vany dépasse sa part, ce qu'elle dépense en plus est pris sur l'enveloppe des chaînes : les chaînes ont droit à
l'enveloppe moins le plus grand des deux, la part de Vany ou ce qu'elle a déjà dépensé ce mois-ci. Choix de
l'administratrice du 8 décembre 2026.
Le jour et le mois sont ceux de Paris (#299) : le plafond du jour repart à minuit à Paris, l'enveloppe le 1er du mois
à minuit à Paris, été comme hiver. Les heures de llm_calls sont en UTC (utils/paris_time.py) : on compare donc à
l'heure UTC de ce minuit-là.
Le passage en cours n'est jamais coupé : on peut dépasser d'un passage, soit une ville (2 à 4 €).
Sans aucun taux connu (site de la BCE jamais lu), la dépense ne peut pas se compter en euros : les passages attendent.
Un modèle sans tarif (issue #364) : avec le moteur API, ses appels auraient un coût inconnu, compté pour zéro ; les
passages payants attendent donc qu'un tarif lui soit ajouté dans le code (missing_price_block).
Vany elle-même n'est pas bloquée ici : sa part la protège des chaînes, son propre plafond viendra avec #198.

LE BUDGET COUPÉ, SUR LE POSTE DE DÉVELOPPEMENT (issue #324)
En local, les agents passent par l'abonnement : la dépense comptée n'est qu'un équivalent API, pas une facture.
AGENT_BUDGET_ENABLED=0 dans le .env coupe alors le plafond du jour et l'enveloppe du mois : la file ne retient plus
aucun passage à cause du budget. Les dépenses restent comptées et affichées, et budget_actif le dit à la supervision.
Sans ce réglage, le budget est actif (préprod, prod), comme les plafonds de RATE_LIMIT_ENABLED.
"""
import os
from datetime import date, datetime, timedelta

from agents import llm_config
from agents.llm_config import LLMConfigError
from services import agent_settings_store, exchange_rate_service, model_prices_service
from services.exchange_rate_service import RateUnavailable
from utils import paris_time

# Les montants réglables, sans leur monnaie : chacun a une colonne _eur et une colonne _usd dans agent_settings.
AMOUNTS = ("monthly_budget", "daily_budget", "vany_reserve")

# Les réglages de la phase de test, en euros TTC, quand personne n'a encore rien réglé : une enveloppe large, deux à
# trois villes par jour, et à peu près la part que Vany a dépensée en novembre 2026.
DEFAULTS = {"services_after_etl": True, "monthly_budget_eur": 100.0, "daily_budget_eur": 10.0,
            "vany_reserve_eur": 25.0}


def amounts_in_euros(row: dict) -> dict:
    """
    Les montants d'une ligne d'agent_settings en euros. Une ligne d'avant les euros n'a que des dollars : ils sont
    convertis au taux du jour où l'admin les a réglés. Lève RateUnavailable si aucun taux n'est connu.
    """
    amounts = {}
    for name in AMOUNTS:
        if row[f"{name}_eur"] is not None:
            amounts[f"{name}_eur"] = float(row[f"{name}_eur"])
        else:
            rate = exchange_rate_service.rate_for(row["changed_at"].date())
            amounts[f"{name}_eur"] = exchange_rate_service.usd_to_eur(float(row[f"{name}_usd"]), rate)
    return amounts


def budget_enabled() -> bool:
    """
    Le budget retient-il les passages ? Oui par défaut (préprod, prod) ; AGENT_BUDGET_ENABLED=0 le coupe sur le poste
    de développement. Relu à chaque décision, mais une valeur changée dans le .env n'arrive dans l'API qu'au
    redémarrage de son conteneur : on la règle avant un gros envoi, pas pendant un passage.
    """
    return os.getenv("AGENT_BUDGET_ENABLED", "1") != "0"


def load_settings() -> dict:
    """
    Le réglage en vigueur, avec qui l'a fait et quand ; les valeurs par défaut si personne n'a encore rien réglé.
    Si une ligne en dollars ne peut pas être convertie (aucun taux connu), ses montants en euros valent None :
    services_after_etl reste lisible, pour que la fin de l'ETL ne casse pas.
    """
    row = agent_settings_store.load_latest()
    if row is None:
        return {**DEFAULTS, "changed_at": None, "changed_by": None, "reason": None}
    try:
        amounts = amounts_in_euros(row)
    except RateUnavailable:
        amounts = {f"{name}_eur": None for name in AMOUNTS}
    return {"services_after_etl": bool(row["services_after_etl"]), **amounts,
            "changed_at": row["changed_at"], "changed_by": row["changed_by"], "reason": row["reason"]}


def check_amounts(settings: dict) -> None:
    """Lève ValueError, avec une phrase qui dit quoi corriger, si les montants ne vont pas ensemble."""
    if settings["daily_budget_eur"] > settings["monthly_budget_eur"]:
        raise ValueError("Le plafond du jour ne peut pas dépasser l'enveloppe du mois.")
    if settings["vany_reserve_eur"] > settings["monthly_budget_eur"]:
        raise ValueError("La part gardée pour Vany ne peut pas dépasser l'enveloppe du mois.")


def check_reason(changes: dict, reason: str | None) -> None:
    """
    Lève ValueError si le changement met l'enveloppe du mois à 0 sans raison écrite. Une enveloppe à 0 bloque tous
    les passages payants : le 20 novembre 2026, un exemple de /docs envoyé tel quel l'a fait sans le vouloir (#308).
    Une raison faite seulement d'espaces ne compte pas.
    """
    if changes.get("monthly_budget_eur") == 0 and not (reason or "").strip():
        raise ValueError("Mettre l'enveloppe du mois à 0 bloque tous les passages payants : écrivez la raison du changement.")


def save_settings(changes: dict, changed_by: str, reason: str | None = None) -> dict:
    """
    Change le réglage : `changes` ne donne que ce qui change (montants en euros), le reste garde sa valeur. Écrit une
    nouvelle ligne, avec la raison du changement si l'admin en donne une, et rend le nouvel état du budget.
    Les montants sont aussi écrits en dollars, au taux du jour. Lève ValueError si les montants ne vont pas ensemble
    ou si l'enveloppe du mois passe à 0 sans raison, RateUnavailable si aucun taux n'est connu.
    """
    check_reason(changes, reason)
    current = load_settings()
    settings = {key: changes.get(key, current[key]) for key in DEFAULTS}
    check_amounts(settings)
    rate = exchange_rate_service.rate_for(paris_time.paris_today())
    for name in AMOUNTS:
        settings[f"{name}_usd"] = exchange_rate_service.eur_to_usd(settings[f"{name}_eur"], rate)
    agent_settings_store.insert(settings, changed_by, reason)
    return budget_state()


def period_starts(now: datetime) -> tuple:
    """
    Le début du jour et du mois qu'on compte : minuit à Paris aujourd'hui, et le 1er du mois à minuit à Paris, en heure
    UTC de la base. `now` est une heure de la base (UTC, sans fuseau).
    """
    today = paris_time.paris_today(now)
    return paris_time.paris_midnight(today), paris_time.paris_midnight(today.replace(day=1))


def next_month(day: date) -> date:
    """Le 1er du mois suivant : le jour où l'enveloppe du mois repart. `day` est un jour de Paris."""
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def euros_of(by_day: dict) -> float:
    """Une dépense jour par jour en dollars, en euros TTC, chaque jour à son propre taux. Lève RateUnavailable."""
    euros = sum(exchange_rate_service.usd_to_eur(usd, exchange_rate_service.rate_for(day)) for day, usd in by_day.items())
    return round(euros, 2)


def to_euros(by_day: dict, billed_by_day: dict) -> dict:
    """
    Une dépense jour par jour en dollars ({jour: dollars}), et sa part facturée (billed_by_day), en un compte :
    {"eur": euros TTC, "usd": dollars, "billed_eur": la part facturée par l'API, "equivalent_eur": la part de
    l'abonnement, un équivalent API non facturé}. Le budget compte les deux ensemble, la supervision les montre à part
    (issue #364). Lève RateUnavailable si aucun taux n'est connu.
    """
    euros, billed = euros_of(by_day), euros_of(billed_by_day)
    return {"eur": euros, "usd": round(sum(by_day.values()), 2), "billed_eur": billed,
            "equivalent_eur": round(max(0.0, euros - billed), 2)}


def merge_days(first: dict, second: dict) -> dict:
    """Additionne deux dépenses jour par jour ({jour: dollars}) en une seule."""
    merged = dict(first)
    for day, usd in second.items():
        merged[day] = merged.get(day, 0.0) + usd
    return merged


def spent_since(start: datetime) -> dict:
    """
    Ce qu'ont coûté les appels d'agents depuis `start`, en trois comptes : les chaînes d'agents (chains), les voyages
    de Vany (vany) et le tout (total). Chacun est un compte de to_euros, avec sa part facturée et son équivalent API.
    Lève RateUnavailable si aucun taux n'est connu.
    """
    by_day = agent_settings_store.spent_by_day(start)
    billed = agent_settings_store.spent_by_day(start, billed_only=True)
    # Le tout se convertit jour par jour lui aussi, plutôt que d'additionner deux montants déjà arrondis.
    return {"chains": to_euros(by_day["chains"], billed["chains"]),
            "vany": to_euros(by_day["vany"], billed["vany"]),
            "total": to_euros(merge_days(by_day["chains"], by_day["vany"]),
                              merge_days(billed["chains"], billed["vany"]))}


def with_nature(reason: str | None, month: dict) -> str | None:
    """
    La raison du blocage, avec la part de la dépense du mois qui n'est qu'un équivalent API : le facturé et
    l'équivalent sont comptés ensemble dans l'enveloppe, la phrase le dit (issue #364). `month` est le compte des
    chaînes d'agents, les seules que le budget arrête.
    """
    if reason is None or month["equivalent_eur"] == 0:
        return reason
    return (f"{reason} (dépense du mois : {month['billed_eur']:.2f} € facturés, "
            f"{month['equivalent_eur']:.2f} € en équivalent API, non facturé, comptés ensemble)")


def chains_allowance(settings: dict, vany_month: float) -> float:
    """
    Ce que les chaînes d'agents ont le droit de dépenser ce mois-ci, en euros : l'enveloppe moins la part de Vany, ou
    moins ce que Vany a déjà dépensé si elle a dépassé sa part (ce dépassement est pris sur les chaînes).
    Jamais moins de 0.
    """
    taken_by_vany = max(settings["vany_reserve_eur"], vany_month)
    return max(0.0, settings["monthly_budget_eur"] - taken_by_vany)


def vany_note(settings: dict, vany_month: float) -> str:
    """La parenthèse qui dit ce que Vany retire de l'enveloppe : sa part, ou ce qu'elle a dépensé au-delà."""
    if vany_month > settings["vany_reserve_eur"]:
        return (f"Vany a dépassé sa part : {vany_month:.2f} € dépensés pour {settings['vany_reserve_eur']:.2f} € "
                f"gardés, le dépassement est pris sur les chaînes")
    return f"{settings['vany_reserve_eur']:.2f} € gardés pour Vany"


def block_reason(settings: dict, chains_today: float, chains_month: float, vany_month: float,
                 now: datetime) -> str | None:
    """
    Pourquoi un passage d'une chaîne d'agents ne peut pas partir maintenant, en phrase lisible ; None si le budget le
    permet. Les montants sont en euros : ce que les chaînes ont dépensé aujourd'hui et ce mois-ci, et ce que Vany a
    dépensé ce mois-ci pour les voyages.
    L'enveloppe du mois est regardée d'abord : si elle est atteinte, attendre demain ne suffit pas. `now` est une heure
    de la base (UTC, sans fuseau) : le jour de reprise dit est celui de Paris.
    """
    allowed = chains_allowance(settings, vany_month)
    if chains_month >= allowed:
        back = next_month(paris_time.paris_today(now))
        return (f"enveloppe du mois atteinte : {chains_month:.2f} € dépensés par les chaînes d'agents, "
                f"{allowed:.2f} € permis ({vany_note(settings, vany_month)}) ; les passages reprennent le "
                f"{back:%d/%m/%Y}, ou plus tôt si l'enveloppe est relevée")
    if chains_today >= settings["daily_budget_eur"]:
        return (f"plafond du jour atteint : {chains_today:.2f} € dépensés sur {settings['daily_budget_eur']:.2f} € ; "
                f"les passages reprennent demain, ou plus tôt si le plafond est relevé")
    return None


def missing_price_block() -> str | None:
    """
    Pourquoi un modèle sans tarif retient les passages payants ; None s'il ne les retient pas (issue #364). Seul le
    moteur API est concerné : ses appels n'ont pas d'autre prix que celui calculé avec le tarif. Avec l'abonnement,
    `claude` donne le prix de chaque appel, et le tarif manquant n'est que signalé dans la supervision.
    """
    try:
        engine = llm_config.engine()
    except LLMConfigError:
        return None
    if engine != llm_config.ENGINE_API:
        return None
    reason = model_prices_service.missing_price_reason()
    return f"modèle sans tarif, les dépenses ne peuvent pas être comptées : {reason}" if reason else None


def budget_state(now: datetime | None = None) -> dict:
    """
    Ce que la supervision montre du réglage et du budget : les montants réglés en euros, ce qui est dépensé (en euros
    TTC estimés et en dollars, avec à part la part facturée et la part en équivalent API, non facturé) et ce qui
    reste, le jour et le mois, le taux de la BCE utilisé pour aujourd'hui, et la raison du blocage si le budget est
    atteint (None sinon).
    La dépense est donnée en trois comptes (#438) : les chaînes d'agents (depense_chaines_…), les voyages de Vany
    (depense_vany_…) et le tout (depense_du_jour_…, depense_du_mois_…, gardés pour les branches qui les lisent encore).
    Les restes (reste_du_jour_eur, reste_du_mois_eur) sont ceux des chaînes, les seules que le budget arrête ;
    reste_vany_du_mois_eur dit ce qui reste de la part de Vany (0 quand elle l'a dépassée).
    Sans aucun taux connu, les montants en euros valent None et la raison du blocage le dit.
    Budget coupé (AGENT_BUDGET_ENABLED=0) : budget_actif vaut False, les dépenses sont comptées comme d'habitude, et la
    raison du blocage vaut toujours None, puisque rien ne retient la file.
    Un modèle sans tarif avec le moteur API retient les passages avant toute autre raison : sans tarif, les dépenses
    comptées seraient fausses (issue #364).
    `now` est une heure de la base (UTC, sans fuseau) ; l'heure du changement de réglage (modifie_le) est rendue à
    l'heure de Paris.
    """
    now = now or datetime.now()
    settings = load_settings()
    active = budget_enabled()
    price_block = missing_price_block() if active else None
    state = {"budget_actif": active, "services_apres_etl": settings["services_after_etl"],
             "enveloppe_du_mois_eur": settings["monthly_budget_eur"],
             "plafond_du_jour_eur": settings["daily_budget_eur"],
             "reserve_vany_eur": settings["vany_reserve_eur"],
             "depense_du_jour_eur": None, "depense_du_mois_eur": None,
             "depense_du_jour_usd": None, "depense_du_mois_usd": None,
             "depense_du_jour_facturee_eur": None, "depense_du_jour_equivalent_eur": None,
             "depense_du_mois_facturee_eur": None, "depense_du_mois_equivalent_eur": None,
             "depense_chaines_du_jour_eur": None, "depense_chaines_du_mois_eur": None,
             "depense_chaines_du_jour_usd": None, "depense_chaines_du_mois_usd": None,
             "depense_vany_du_jour_eur": None, "depense_vany_du_mois_eur": None,
             "depense_vany_du_jour_usd": None, "depense_vany_du_mois_usd": None,
             "permis_aux_chaines_du_mois_eur": None,
             "reste_du_jour_eur": None, "reste_du_mois_eur": None, "reste_vany_du_mois_eur": None, "taux": None,
             "modifie_le": paris_time.to_paris(settings["changed_at"]), "modifie_par": settings["changed_by"],
             "raison_du_changement": settings["reason"]}
    try:
        if settings["daily_budget_eur"] is None:
            raise RateUnavailable("le réglage en dollars ne peut pas être converti")
        day_start, month_start = period_starts(now)
        today, month = spent_since(day_start), spent_since(month_start)
        state["taux"] = exchange_rate_service.rate_label(exchange_rate_service.rate_for(paris_time.paris_today(now)))
    except RateUnavailable as error:
        state["budget_atteint"] = price_block
        if active and price_block is None:
            state["budget_atteint"] = (f"taux du dollar inconnu ({error}) ; "
                                       f"les passages attendent que le site de la BCE réponde")
        return state
    # Les dépenses, compte par compte : « chaines » pour les chaînes d'agents, « vany » pour ses voyages, et le tout
    # sous les anciens noms.
    for prefix, part in (("depense", "total"), ("depense_chaines", "chains"), ("depense_vany", "vany")):
        state.update({f"{prefix}_du_jour_eur": today[part]["eur"], f"{prefix}_du_mois_eur": month[part]["eur"],
                      f"{prefix}_du_jour_usd": today[part]["usd"], f"{prefix}_du_mois_usd": month[part]["usd"]})
    # Dépensé et restant se calculent sur les montants arrondis au centime : sinon 10 − 2,725 donnerait « 2,73 dépensés »
    # et « 7,28 restants » (essai du 19 novembre 2026).
    chains_today, chains_month = today["chains"]["eur"], month["chains"]["eur"]
    vany_month = month["vany"]["eur"]
    allowed = chains_allowance(settings, vany_month)
    state.update({"depense_du_jour_facturee_eur": today["total"]["billed_eur"],
                  "depense_du_jour_equivalent_eur": today["total"]["equivalent_eur"],
                  "depense_du_mois_facturee_eur": month["total"]["billed_eur"],
                  "depense_du_mois_equivalent_eur": month["total"]["equivalent_eur"],
                  "permis_aux_chaines_du_mois_eur": round(allowed, 2),
                  "reste_du_jour_eur": round(max(0.0, settings["daily_budget_eur"] - chains_today), 2),
                  "reste_du_mois_eur": round(max(0.0, allowed - chains_month), 2),
                  "reste_vany_du_mois_eur": round(max(0.0, settings["vany_reserve_eur"] - vany_month), 2),
                  "budget_atteint": None})
    if active:
        reason = block_reason(settings, chains_today, chains_month, vany_month, now)
        state["budget_atteint"] = price_block or with_nature(reason, month["chains"])
    return state


def budget_block() -> str | None:
    """La raison pour laquelle aucun passage payant ne peut partir maintenant, ou None si le budget le permet."""
    return budget_state()["budget_atteint"]
