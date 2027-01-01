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
dollars, et la dépense est convertie en euros TTC jour par jour, au taux de la BCE de chaque jour
(exchange_rate_service.py). Le plafond ne bouge donc pas quand le dollar varie.
Les colonnes en dollars d'agent_settings restent remplies, converties au taux du jour du réglage, pour les branches
qui les lisent encore. Une ligne d'avant les euros n'a que des dollars : on la convertit au taux du jour où elle a été
écrite.

SEULEMENT CE QUI EST À PAYER (issue #673)
Les appels payés à l'usage (API de Claude, Perplexity) sont une vraie dépense : le budget les compte. Ceux qui passent
par l'abonnement Claude ont aussi un prix dans llm_calls, ce qu'ils auraient coûté à l'usage, mais personne ne le paie :
le budget ne le compte pas, et la supervision le montre à part (« compris dans l'abonnement »). Le 30 décembre 2026, les
additionner aurait arrêté Vany pour environ 830 € jamais payés.
Pour la même raison, ce qui passe par l'abonnement n'est jamais retenu par le budget (is_paid) : l'attente ne ferait
rien économiser, et seules les limites de l'abonnement l'arrêtent.

VANY D'ABORD, LES CHAÎNES AVEC CE QUI RESTE (issue #198, choix de l'administratrice du 14 décembre 2026)
La base a déjà beaucoup de services : ce qui distingue l'application, c'est Vany. Le budget lui est donc réservé en
priorité, et les chaînes d'agents (services, spots, pépites des villes) se contentent de ce qui reste.
Le mois :
    - les chaînes ont droit à l'enveloppe moins la part gardée pour Vany ; quand Vany dépasse sa part, ce qu'elle
      dépense en plus est pris sur les chaînes : elles ont droit à l'enveloppe moins le plus grand des deux, la part
      de Vany ou ce qu'elle a déjà dépensé ce mois-ci (#438) ;
    - Vany peut utiliser toute l'enveloppe, chaînes et Vany comptées ensemble.
Le jour, une seule dépense, chaînes et Vany comptées ensemble :
    - une chaîne ne part que si la journée a coûté moins que le seuil des chaînes (CHAINS_DAILY_LIMIT_EUR dans le
      .env, 1 € par défaut ; jamais plus que le plafond du jour) ;
    - Vany cherche jusqu'au plafond du jour, puis s'arrête jusqu'au lendemain. C'est ce qui protège le budget d'un
      abus réparti sur beaucoup d'adresses : les plafonds de débit (api/rate_limit.py) comptent par voyageur.
Les voyages de Vany (recherche et choix des pépites d'un voyage) ne comptent pas dans la dépense des chaînes du mois
(#438) : sinon ils pèseraient deux fois, une fois dans la dépense et une fois dans la part retirée de l'enveloppe.

Le jour et le mois sont ceux de Paris (#299) : le plafond du jour repart à minuit à Paris, l'enveloppe le 1er du mois
à minuit à Paris, été comme hiver. Les heures de llm_calls sont en UTC (utils/paris_time.py) : on compare donc à
l'heure UTC de ce minuit-là.
Le passage en cours n'est jamais coupé : on peut dépasser d'un passage, soit une ville (2 à 4 €).
Sans aucun taux connu (site de la BCE jamais lu), la dépense ne peut pas se compter en euros : les passages attendent.
Un modèle sans tarif (issue #364) : avec le moteur API, ses appels auraient un coût inconnu, compté pour zéro ; les
passages payants attendent donc qu'un tarif lui soit ajouté dans le code (missing_price_block).
Ces deux cas (aucun taux connu, modèle sans tarif) arrêtent aussi Vany : sa dépense ne s'y compte pas non plus.

LE BUDGET COUPÉ, SUR LE POSTE DE DÉVELOPPEMENT (issue #324)
AGENT_BUDGET_ENABLED=0 dans le .env coupe le plafond du jour et l'enveloppe du mois : la file ne retient plus aucun
passage à cause du budget, et Vany n'est plus arrêtée. Les dépenses restent comptées et affichées, et
budget_actif le dit à la supervision.
Sans ce réglage, le budget est actif (préprod, prod), comme les plafonds de RATE_LIMIT_ENABLED.
"""
import os
from datetime import date, datetime, timedelta

from agents import llm_config
from services import agent_settings_store, exchange_rate_service, model_prices_service
from services.exchange_rate_service import RateUnavailable
from utils import paris_time

# Les montants réglables, sans leur monnaie : chacun a une colonne _eur et une colonne _usd dans agent_settings.
AMOUNTS = ("monthly_budget", "daily_budget", "vany_reserve")

# Les réglages de la phase de test, en euros TTC, quand personne n'a encore rien réglé : une enveloppe large, deux à
# trois villes par jour, et à peu près la part que Vany a dépensée en novembre 2026.
DEFAULTS = {"services_after_etl": True, "monthly_budget_eur": 100.0, "daily_budget_eur": 10.0,
            "vany_reserve_eur": 25.0}
# Le seuil des chaînes du jour quand le .env ne le donne pas : une chaîne ne part que si la journée a coûté moins d'un
# euro, chaînes et Vany ensemble ; le reste du plafond du jour est gardé pour Vany (choix du 14 décembre 2026).
DEFAULT_CHAINS_DAILY_LIMIT_EUR = 1.0
# La part du plafond du jour à partir de laquelle la supervision prévient que Vany va bientôt s'arrêter : 80 %, comme
# le seuil où les jauges de l'onglet Réglages passent en ocre.
ALERT_SHARE = 0.8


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


def chains_daily_limit(settings: dict) -> float:
    """
    Le seuil des chaînes du jour, en euros : une chaîne ne part que si la journée a coûté moins que lui (#198).
    Il se règle dans le .env (CHAINS_DAILY_LIMIT_EUR), relu à chaque décision comme AGENT_BUDGET_ENABLED.
    Jamais plus que le plafond du jour : un plafond baissé sous le seuil arrête aussi les chaînes.
    """
    limit = float(os.getenv("CHAINS_DAILY_LIMIT_EUR", DEFAULT_CHAINS_DAILY_LIMIT_EUR))
    return min(limit, settings["daily_budget_eur"])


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
    {"eur": euros TTC, "usd": dollars, "billed_eur": ce qui est à payer, "equivalent_eur": ce qui est compris dans
    l'abonnement}. Le budget ne compte que ce qui est à payer ; la supervision montre les deux à part (issue #673).
    Lève RateUnavailable si aucun taux n'est connu.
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
    de Vany (vany) et le tout (total). Chacun est un compte de to_euros, avec ce qui est à payer et ce qui est compris dans
    l'abonnement. Lève RateUnavailable si aucun taux n'est connu.
    """
    by_day = agent_settings_store.spent_by_day(start)
    billed = agent_settings_store.spent_by_day(start, billed_only=True)
    # Le tout se convertit jour par jour lui aussi, plutôt que d'additionner deux montants déjà arrondis.
    return {"chains": to_euros(by_day["chains"], billed["chains"]),
            "vany": to_euros(by_day["vany"], billed["vany"]),
            "total": to_euros(merge_days(by_day["chains"], by_day["vany"]),
                              merge_days(billed["chains"], billed["vany"]))}


def chains_allowance(settings: dict, vany_month: float) -> float:
    """
    Ce que les chaînes d'agents ont le droit de dépenser ce mois-ci, en euros : l'enveloppe moins la part de Vany, ou
    moins ce que Vany a déjà dépensé si elle a dépassé sa part (ce dépassement est pris sur les chaînes).
    Jamais moins de 0.
    """
    taken_by_vany = max(settings["vany_reserve_eur"], vany_month)
    return max(0.0, settings["monthly_budget_eur"] - taken_by_vany)


def vany_note(settings: dict, vany_month: float) -> str:
    """La parenthèse qui dit ce que Vany retire de l'enveloppe : sa part, ou ce qu'elle a coûté au-delà."""
    if vany_month > settings["vany_reserve_eur"]:
        return (f"Vany a dépassé sa part : {vany_month:.2f} € à payer pour {settings['vany_reserve_eur']:.2f} € "
                f"gardés, le dépassement est pris sur les chaînes")
    return f"{settings['vany_reserve_eur']:.2f} € gardés pour Vany"


def is_paid(agent: str | None = None) -> bool:
    """
    Les appels de cet agent sont-ils payés à l'usage ? Non quand il passe par l'abonnement (moteur claude-code) : le
    budget ne le retient jamais, seules les limites de l'abonnement l'arrêtent. Sans agent : les chaînes, qui suivent
    LLM_ENGINE. Un réglage absent ou inconnu compte comme payé, par prudence.
    """
    try:
        return llm_config.engine(agent) != llm_config.ENGINE_CLAUDE_CODE
    except llm_config.LLMConfigError:
        return True


def chains_wait(settings: dict, day_total: float, chains_month: float, vany_month: float) -> str | None:
    """
    La limite qui retient les chaînes d'agents : "mois" (l'enveloppe), "jour" (le seuil des chaînes), ou None. Les
    montants sont ce qui est à payer, en euros : la journée (chaînes et Vany ensemble), le mois des chaînes, le mois de
    Vany. L'enveloppe du mois est regardée d'abord : si elle est atteinte, attendre demain ne suffit pas.
    """
    if chains_month >= chains_allowance(settings, vany_month):
        return "mois"
    return "jour" if day_total >= chains_daily_limit(settings) else None


def vany_wait(settings: dict, day_total: float, month_total: float) -> str | None:
    """
    La limite qui arrête Vany : "mois", "jour", ou None (#198). Elle a droit à tout le budget, chaînes et Vany comptées
    ensemble : toute l'enveloppe du mois (month_total) et tout le plafond du jour (day_total), en euros à payer.
    """
    if month_total >= settings["monthly_budget_eur"]:
        return "mois"
    return "jour" if day_total >= settings["daily_budget_eur"] else None


def back_text(limit: str, now: datetime) -> str:
    """
    Quand ça reprend : « demain », ou « le 01/12/2026 » pour l'enveloppe du mois. `now` est une heure de la base (UTC,
    sans fuseau) : le jour dit est celui de Paris.
    """
    return "demain" if limit == "jour" else f"le {next_month(paris_time.paris_today(now)):%d/%m/%Y}"


def block_reason(settings: dict, day_total: float, chains_month: float, vany_month: float,
                 now: datetime) -> str | None:
    """
    Pourquoi un passage d'une chaîne d'agents ne peut pas partir maintenant, en phrase lisible ; None si le budget le
    permet. Les montants sont ceux de chains_wait.
    """
    limit = chains_wait(settings, day_total, chains_month, vany_month)
    if limit == "mois":
        return (f"enveloppe du mois atteinte : {chains_month:.2f} € à payer pour les chaînes d'agents, "
                f"{chains_allowance(settings, vany_month):.2f} € permis ({vany_note(settings, vany_month)}) ; "
                f"les passages reprennent {back_text(limit, now)}, ou plus tôt si l'enveloppe est relevée")
    if limit == "jour":
        return (f"seuil du jour des chaînes atteint : {day_total:.2f} € à payer aujourd'hui (chaînes et Vany), "
                f"une chaîne ne part que sous {chains_daily_limit(settings):.2f} € ; le reste du plafond du jour "
                f"({settings['daily_budget_eur']:.2f} €) est gardé pour Vany ; "
                f"les passages reprennent {back_text(limit, now)}")
    return None


def vany_block_reason(settings: dict, day_total: float, month_total: float, now: datetime) -> str | None:
    """
    Pourquoi Vany ne peut plus chercher maintenant, en phrase lisible ; None si le budget le permet (#198). Les
    montants sont ceux de vany_wait.
    """
    limit = vany_wait(settings, day_total, month_total)
    if limit == "mois":
        return (f"enveloppe du mois épuisée : {month_total:.2f} € à payer sur {settings['monthly_budget_eur']:.2f} € ; "
                f"Vany reprend {back_text(limit, now)}, ou plus tôt si l'enveloppe est relevée")
    if limit == "jour":
        return (f"plafond du jour épuisé : {day_total:.2f} € à payer sur {settings['daily_budget_eur']:.2f} € "
                f"(chaînes et Vany) ; Vany reprend {back_text(limit, now)}, ou plus tôt si le plafond est relevé")
    return None


def resume_line(chains: str | None, vany: str | None, now: datetime) -> str | None:
    """
    La ligne du message de la supervision qui dit qui reprend, et quand ; None si rien n'attend. chains et vany sont
    les limites atteintes (chains_wait, vany_wait).
    """
    if chains and vany:
        if chains == vany:
            return f"Les passages payants et Vany reprennent {back_text(vany, now)}."
        return f"Les passages payants reprennent {back_text(chains, now)}, Vany {back_text(vany, now)}."
    if chains:
        return f"Les passages payants reprennent {back_text(chains, now)} ; Vany continue."
    if vany:
        return f"Vany reprend {back_text(vany, now)} ; les passages continuent."
    return None


def daily_alert(settings: dict, day_total: float) -> str | None:
    """
    L'alerte de la supervision quand le plafond du jour approche (#198) : une phrase dès que ce qui est à payer
    atteint 80 % du plafond, chaînes et Vany ensemble, tant que Vany cherche encore ; None sinon. Une fois le plafond atteint,
    c'est vany_atteint qui le dit.
    """
    daily = settings["daily_budget_eur"]
    if daily <= day_total or day_total < ALERT_SHARE * daily:
        return None
    return (f"plafond du jour bientôt atteint : {day_total:.2f} € à payer sur {daily:.2f} € (chaînes et Vany) ; "
            f"Vany s'arrêtera à {daily:.2f} €")


def missing_price_block() -> str | None:
    """
    Pourquoi un modèle sans tarif retient les passages payants ; None s'il ne les retient pas (issue #364). Seul le
    moteur API est concerné : ses appels n'ont pas d'autre prix que celui calculé avec le tarif. Avec l'abonnement,
    `claude` donne le prix de chaque appel, et le tarif manquant n'est que signalé dans la supervision. Perplexity
    donne aussi le prix des siens. Il suffit que la base ou les pépites d'un voyage passent par l'API de Claude.
    """
    reason = model_prices_service.missing_price_reason()
    return f"modèle sans tarif, les dépenses ne peuvent pas être comptées : {reason}" if reason else None


def waiting_line(reason: str | None) -> str | None:
    """La ligne du message quand les dépenses ne peuvent pas se compter : tout attend, et la raison dit quoi corriger."""
    return f"Passages payants et Vany en attente : {reason}." if reason else None


# Les dépenses rendues à la supervision : le début du nom de chaque champ, et le compte de spent_since qu'il lit.
# « depense » garde le tout, sous les noms d'avant la séparation des chaînes et de Vany (#438).
SPENDING_PARTS = {"depense": "total", "depense_chaines": "chains", "depense_vany": "vany"}
# La fin du nom de chaque champ, et le chiffre du compte qu'il lit : euros, dollars, à payer, compris dans l'abonnement.
SPENDING_UNITS = {"eur": "eur", "usd": "usd", "facturee_eur": "billed_eur", "equivalent_eur": "equivalent_eur"}


def spending_fields(today: dict | None, month: dict | None) -> dict:
    """
    Les champs de dépense que montre la supervision, pour chaque compte (le tout, les chaînes, Vany), chaque période
    (le jour, le mois) et chaque chiffre : « depense_chaines_du_mois_facturee_eur », par exemple.
    `today` et `month` sont rendus par spent_since ; None quand la dépense ne se compte pas (aucun taux connu) :
    chaque champ vaut alors None.
    """
    fields = {}
    for prefix, part in SPENDING_PARTS.items():
        for period, counts in (("jour", today), ("mois", month)):
            for suffix, number in SPENDING_UNITS.items():
                fields[f"{prefix}_du_{period}_{suffix}"] = counts[part][number] if counts else None
    return fields


def budget_state(now: datetime | None = None) -> dict:
    """
    Ce que la supervision montre du réglage et du budget : les montants réglés en euros, ce qu'ont coûté les agents (en
    euros TTC estimés et en dollars, avec à part ce qui est à payer et ce qui est compris dans l'abonnement) et ce qui
    reste, le jour et le mois, le taux de la BCE utilisé pour aujourd'hui, et la raison du blocage si le budget est
    atteint (None sinon).
    La dépense est donnée en trois comptes (#438) : les chaînes d'agents (depense_chaines_…), les voyages de Vany
    (depense_vany_…) et le tout (depense_du_jour_…, depense_du_mois_…, gardés pour les branches qui les lisent encore),
    chacun avec ce qui est à payer (…_facturee_eur) et ce qui est compris dans l'abonnement (…_equivalent_eur). Les
    restes, les raisons et l'alerte ne comptent que ce qui est à payer (issue #673).
    Le jour se compte chaînes et Vany ensemble (#198) : seuil_chaines_du_jour_eur est le seuil sous lequel une chaîne
    part, reste_du_jour_eur ce qui reste aux chaînes sous ce seuil, reste_vany_du_jour_eur ce qui reste à Vany sous
    le plafond du jour. reste_du_mois_eur est le reste des chaînes sur le mois ; reste_vany_du_mois_eur dit ce qui
    reste de la part de Vany (0 quand elle l'a dépassée).
    budget_atteint dit pourquoi les chaînes attendent, vany_atteint pourquoi Vany ne cherche plus (None sinon),
    reprise le résume en une ligne (qui reprend, et quand), et alerte_plafond_du_jour prévient quand le plafond approche
    (daily_alert). chaines_payantes vaut False quand les chaînes passent par l'abonnement : le budget ne les retient pas.
    Sans aucun taux connu, les montants en euros valent None et les deux raisons le disent.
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
    chains_paid, vany_paid = is_paid(), is_paid(llm_config.TRIP_PEPITE_AGENTS[0])
    state = {"budget_actif": active, "chaines_payantes": chains_paid, "services_apres_etl": settings["services_after_etl"],
             "enveloppe_du_mois_eur": settings["monthly_budget_eur"],
             "plafond_du_jour_eur": settings["daily_budget_eur"],
             "reserve_vany_eur": settings["vany_reserve_eur"],
             **spending_fields(None, None),
             "permis_aux_chaines_du_mois_eur": None,
             "seuil_chaines_du_jour_eur": None,
             "reste_du_jour_eur": None, "reste_du_mois_eur": None, "reste_vany_du_mois_eur": None,
             "reste_vany_du_jour_eur": None, "alerte_plafond_du_jour": None, "reprise": None, "taux": None,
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
        # Sans taux, la dépense de Vany ne se compte pas non plus : elle attend avec les chaînes.
        state["vany_atteint"] = state["budget_atteint"]
        state["reprise"] = waiting_line(state["budget_atteint"])
        return state
    state.update(spending_fields(today, month))
    # Seulement ce qui est à payer (billed_eur) : ce qui est compris dans l'abonnement ne retient rien (issue #673).
    # Dépensé et restant se calculent sur les montants arrondis au centime : sinon 10 − 2,725 donnerait « 2,73 dépensés »
    # et « 7,28 restants » (essai du 19 novembre 2026).
    day_total, chains_month = today["total"]["billed_eur"], month["chains"]["billed_eur"]
    vany_month, month_total = month["vany"]["billed_eur"], month["total"]["billed_eur"]
    allowed = chains_allowance(settings, vany_month)
    limit = chains_daily_limit(settings)
    state.update({"permis_aux_chaines_du_mois_eur": round(allowed, 2),
                  "seuil_chaines_du_jour_eur": round(limit, 2),
                  "reste_du_jour_eur": round(max(0.0, limit - day_total), 2),
                  "reste_du_mois_eur": round(max(0.0, allowed - chains_month), 2),
                  "reste_vany_du_mois_eur": round(max(0.0, settings["vany_reserve_eur"] - vany_month), 2),
                  "reste_vany_du_jour_eur": round(max(0.0, settings["daily_budget_eur"] - day_total), 2),
                  "budget_atteint": None, "vany_atteint": None})
    if active and price_block:
        state.update({"budget_atteint": price_block, "vany_atteint": price_block, "reprise": waiting_line(price_block)})
    elif active:
        # Ce qui passe par l'abonnement n'attend jamais le budget : sa raison reste vide.
        if chains_paid:
            state["budget_atteint"] = block_reason(settings, day_total, chains_month, vany_month, now)
        if vany_paid:
            state["vany_atteint"] = vany_block_reason(settings, day_total, month_total, now)
            state["alerte_plafond_du_jour"] = daily_alert(settings, day_total)
        state["reprise"] = resume_line(
            chains_wait(settings, day_total, chains_month, vany_month) if chains_paid else None,
            vany_wait(settings, day_total, month_total) if vany_paid else None, now)
    return state


def budget_block() -> str | None:
    """La raison pour laquelle aucun passage payant ne peut partir maintenant, ou None si le budget le permet."""
    return budget_state()["budget_atteint"]


def vany_block() -> str | None:
    """La raison pour laquelle Vany ne peut plus lancer de recherche maintenant, ou None si le budget le permet."""
    return budget_state()["vany_atteint"]
