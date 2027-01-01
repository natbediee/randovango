"""
L'onglet Agents de la supervision, vue « Coûts » (issue #260) : ce que les appels d'agents ont coûté,
lus dans llm_calls (écrite par agents/llm_service.py).

LES FILTRES
La vue se filtre par période (depuis le début, un jour de Paris, un passage), par famille d'agents ou par agent, et par
ville. Tous les appels sont lus une fois, puis gardés ou non en Python (keep) : quelques dizaines de milliers de lignes,
et chaque partie de la vue se calcule sur la même liste filtrée.

LA PÉRIODE
La page propose des périodes relatives (aujourd'hui, 7 jours, 30 jours, 12 mois : un paramètre depuis), depuis le
début, une date précise (jour) ou un passage. Toutes les parties de la vue suivent la période, le graphique par jour
compris.

LA VILLE D'UN APPEL
Comme le bilan par commune de llm_calls_service : l'objet d'un appel est une commune (cities.id), un spot (sa commune
dans histo_scrap, la plus petite s'il y en a plusieurs) ou un voyage (sa commune de départ, trip_plans.city_id).

LE COÛT D'UNE COMMUNE, SEMAINE PAR SEMAINE (issue #495)
Les restaurants et les commerces coûtaient à eux seuls plus de la moitié des agents. Le coût moyen d'une commune, semaine
par semaine, montre ce que change un réglage de leurs agents, avant et après : en décembre 2026, deux recherches à
l'année au lieu de trois. Ce tableau lit tous les appels, sans les filtres : avec la période d'un mois proposée à
l'ouverture, les semaines d'avant un changement disparaîtraient.

LES EUROS
Chaque appel est converti au taux de la BCE de son jour de Paris, comme llm_calls_service.calls_cost. Les taux sont lus
une fois par jour présent (rates_by_day), puis servent à tous les regroupements : par agent, par jour, par passage.
"""
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

from agents import llm_config
from services import exchange_rate_service, llm_calls_service
from services.exchange_rate_service import RateUnavailable
from utils.db_utils import MySQLUtils
from utils.paris_time import paris_today, to_paris

# Les familles d'agents, dans l'ordre du filtre et de la légende : les services par catégorie, puis les spots et les
# pépites. Un agent qui n'entre dans aucune va dans « Autres ».
FAMILIES = [
    ("restaurants", "Services : restaurants"), ("commerces", "Services : commerces"),
    ("supermarches", "Services : supermarchés"), ("laveries", "Services : laveries"),
    ("spots", "Spots"), ("pepites", "Pépites"), ("autres", "Autres"),
]
SPOT_AGENTS = {"harmonize_spots", "read_openings", "verify_spots"}
PEPITE_AGENTS = {"discover_places", "locate_pepites", "find_pepites", "choose_pepites"}

# Le nom d'un agent en français, pour la page. Le nom de code (find_restaurants…) reste celui de llm_calls et des
# fichiers agents/ : la page le montre en petit, pour le retrouver dans le code et dans Langfuse.
AGENT_LABELS = {
    "harmonize_spots": "Harmonisation des spots", "read_openings": "Lecture des ouvertures",
    "verify_spots": "Vérification des spots", "discover_places": "Découverte des pépites",
    "locate_pepites": "Localisation des pépites", "find_pepites": "Pépites d'un voyage (Vany)",
    "choose_pepites": "Choix des pépites d'un voyage (Vany)",
    "classify_restaurants": "Catégorie des restaurants", "dedupe_spots": "Doublons des spots",
    "find_service_links": "Liens des services",
}
# Les agents de services : une action (chercher, analyser, prouver) sur une catégorie.
SERVICE_ACTIONS = {"find": "Recherche", "analyze": "Analyse", "prove": "Preuves"}
SERVICE_NAMES = {"restaurants": "restaurants", "commerces": "commerces", "supermarches": "supermarchés",
                 "laveries": "laveries"}

# Les familles dont la vue suit le coût d'une commune, semaine par semaine : les deux plus chères (issue #495).
COMMUNE_FAMILIES = ("restaurants", "commerces")

# Le détail des appels : les plus récents seulement, la page en montre dix et le reste à la demande.
SHOWN_CALLS = 50
# Le filtre « un passage » propose les plus récents : il y en a plus de 3 000 en décembre 2026.
CHOSEN_PASSAGES = 100

CALLS = """
    SELECT l.id, l.called_at, l.agent, l.model, l.engine, l.etape, l.status, l.error, l.duration_ms, l.turns,
           l.input_tokens, l.output_tokens, l.cache_read_tokens, l.cache_write_tokens, l.web_searches, l.pages_read,
           l.cost_usd, l.objet_type, l.objet_id, l.passage_id, c.id AS city_id, c.name AS ville
    FROM llm_calls l
    LEFT JOIN (SELECT spot_id, MIN(city_id) AS city_id FROM histo_scrap GROUP BY spot_id) hs
           ON l.objet_type = 'spot' AND hs.spot_id = l.objet_id
    LEFT JOIN trip_plans tp ON l.objet_type = 'plan' AND tp.id = l.objet_id
    LEFT JOIN cities c ON c.id = CASE l.objet_type
                                     WHEN 'commune' THEN l.objet_id
                                     WHEN 'spot' THEN hs.city_id
                                     WHEN 'plan' THEN tp.city_id
                                 END
    ORDER BY l.called_at, l.id
"""

# La date d'intégration d'une ville : son premier passage de la chaîne des spots, celui qui a lu son fichier.
INTEGRATED = """
    SELECT city_id, MIN(requested_at) AS integree_le
    FROM passages
    WHERE chain = 'spots'
    GROUP BY city_id
"""

# La chaîne et la ville de chaque passage, pour nommer les lignes des derniers passages.
PASSAGES = """
    SELECT p.passage_id, p.chain, c.name AS ville
    FROM passages p
    LEFT JOIN cities c ON c.id = p.city_id
"""


def family_of(agent: str) -> str:
    """La famille d'un agent, d'après son nom : find_restaurants va dans « restaurants », verify_spots dans « spots »."""
    if agent in SPOT_AGENTS:
        return "spots"
    if agent in PEPITE_AGENTS:
        return "pepites"
    category = agent.rsplit("_", 1)[-1]
    return category if category in dict(FAMILIES) else "autres"


def agent_label(agent: str) -> str:
    """Le nom d'un agent en français : find_restaurants donne « Recherche des restaurants » ; inconnu, son nom de code."""
    action, _, category = agent.partition("_")
    if action in SERVICE_ACTIONS and category in SERVICE_NAMES:
        return f"{SERVICE_ACTIONS[action]} des {SERVICE_NAMES[category]}"
    return AGENT_LABELS.get(agent, agent)


# Les étapes d'un agent de services (agents/service_chain.py), dites en clair. Un agent de recherche cherche plusieurs
# fois la même commune : répéter rapporte plus d'adresses que reformuler (essai de Plougonvelin, novembre 2026), et
# les lieux d'été passent à part, sinon ils passent à la trappe hors saison.
# « année » était le nom de l'étape dans le code jusqu'en décembre 2026 (« année 2 ») : il reste dans les anciens appels.
# Depuis l'issue #495, l'étape dit elle-même ce qu'elle cherche : « toute l'année (2/2) » (YEAR_STEP).
YEAR_STEP = re.compile(r"toute l'année \((\d+)/(\d+)\)")
STEP_WORDS = {"année": "recherche n° {} des lieux ouverts toute l'année", "été": "recherche des lieux ouverts l'été seulement",
              "cafés": "recherche des cafés et bars",
              "analyse": "relecture de tous les lieux trouvés", "preuves": "recherche de preuves, lot {}"}


def step_label(step: str | None) -> str | None:
    """
    L'étape d'un appel en clair : « zone 3 / 7, année 2 » donne « zone 3 sur 7 : recherche n° 2 des lieux ouverts toute
    l'année ». Une grande
    ville se cherche par zones autour de ses spots. Sans étape (spots, pépites : un seul appel par objet) : None.
    """
    if not step:
        return None
    zone = None
    if step.startswith("zone "):
        zone, _, step = step.partition(", ")
        zone = zone.replace(" / ", " sur ")
    year = YEAR_STEP.fullmatch(step)
    word, _, rest = step.replace(",", "").partition(" ")
    number = rest.replace("lot ", "").strip()
    if year:
        label = f"recherche {year.group(1)} sur {year.group(2)} des lieux ouverts toute l'année"
    else:
        label = STEP_WORDS[word].format(number) if word in STEP_WORDS else step
    return f"{zone} : {label}" if zone and step else (zone or label)


def call_tokens(call: dict) -> int:
    """
    Tous les tokens d'un appel : entrée, sortie, cache lu et écrit. L'entrée seule ne compte que les tokens neufs,
    quelques-uns par appel avec le programme `claude` : le gros de ce que l'agent lit passe par le cache.
    """
    return sum(call[column] or 0 for column in
               ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"))


def keep(calls: list, jour=None, depuis=None, passage_id=None, famille=None, agent=None, city_id=None) -> list:
    """
    Les appels qui passent les filtres choisis ; un filtre vide (None) garde tout. La période est un jour de Paris
    (jour), tous les jours à partir d'une date (depuis : la page propose le dernier mois par défaut), ou un passage.
    """
    return [call for call in calls
            if (jour is None or paris_today(call["called_at"]) == jour)
            and (depuis is None or paris_today(call["called_at"]) >= depuis)
            and (passage_id is None or call["passage_id"] == passage_id)
            and (famille is None or family_of(call["agent"]) == famille)
            and (agent is None or call["agent"] == agent)
            and (city_id is None or call["city_id"] == city_id)]


def rates_by_day(calls: list) -> dict | None:
    """Le taux de la BCE de chaque jour de Paris présent dans les appels ; None si aucun taux n'est connu."""
    try:
        return {day: exchange_rate_service.rate_for(day) for day in {paris_today(call["called_at"]) for call in calls}}
    except RateUnavailable:
        return None


def eur(calls: list, rates: dict | None) -> float | None:
    """Le coût de ces appels en euros TTC estimés, chaque jour à son taux ; None sans taux connu."""
    if rates is None:
        return None
    usd_by_day = defaultdict(float)
    for call in calls:
        usd_by_day[paris_today(call["called_at"])] += float(call["cost_usd"] or 0)
    return round(sum(exchange_rate_service.usd_to_eur(usd, rates[day]) for day, usd in usd_by_day.items()), 2)


def per_unit(cost: float | None, count: int) -> float | None:
    """Un coût divisé par un nombre (appels, objets) ; rien à diviser ou coût inconnu : None."""
    return round(cost / count, 4) if cost is not None and count else None


def split_cost(calls: list, rates: dict | None) -> dict:
    """
    Le coût de ces appels en deux parts, jamais mêlées à l'écran (issue #673) : ce qui est vraiment à payer (les
    moteurs payés à l'usage) et ce qui est compris dans l'abonnement, donc jamais facturé.
    """
    billed = [call for call in calls if llm_calls_service.is_billed(call["engine"])]
    included = [call for call in calls if not llm_calls_service.is_billed(call["engine"])]
    return {"a_payer_eur": eur(billed, rates), "compris_eur": eur(included, rates)}


def totals(calls: list, rates: dict | None) -> dict:
    """
    Les chiffres du haut de la vue : appels, échecs (refus, coupures, délais : tout appel qui n'a pas réussi), tokens,
    recherches web, pages lues, durée cumulée, coût en euros (le tout, puis en deux parts : split_cost), coût moyen d'un appel et coût par objet traité (un spot,
    une commune ou un voyage, compté une fois même s'il a demandé plusieurs appels).
    """
    def total(column):
        return sum(call[column] or 0 for call in calls)
    cost = eur(calls, rates)
    objects = {(call["objet_type"], call["objet_id"]) for call in calls if call["objet_type"]}
    last_rate = rates[max(rates)] if rates else None
    return {"appels": len(calls), "echecs": sum(1 for call in calls if call["status"] != "reussi"),
            "tokens_entree": total("input_tokens"), "tokens_sortie": total("output_tokens"),
            "tokens_cache": total("cache_read_tokens") + total("cache_write_tokens"),
            "recherches_web": total("web_searches"), "pages_lues": total("pages_read"), "duree_ms": total("duration_ms"),
            "cout_eur": cost, **split_cost(calls, rates), "cout_moyen_eur": per_unit(cost, len(calls)),
            "objets": len(objects), "cout_par_objet_eur": per_unit(cost, len(objects)),
            "taux": exchange_rate_service.rate_label(last_rate) if last_rate else "euros inconnus : aucun taux de la BCE"}


def by_agent(calls: list, rates: dict | None) -> list:
    """
    Le bilan par agent : appels, échecs, coût et coût moyen, durée moyenne, recherches web, pages lues, tokens lus et
    écrits, modèle. Le plus coûteux d'abord ; la page le trie ensuite sur la colonne choisie.
    """
    groups = defaultdict(list)
    for call in calls:
        groups[call["agent"]].append(call)
    rows = []
    for agent, group in groups.items():
        def total(column):
            return sum(call[column] or 0 for call in group)
        cost = eur(group, rates)
        rows.append({"agent": agent, "libelle": agent_label(agent), "famille": family_of(agent), "appels": len(group),
                     "echecs": sum(1 for call in group if call["status"] != "reussi"),
                     "tokens_entree": total("input_tokens"), "tokens_sortie": total("output_tokens"),
                     "cache_lu": total("cache_read_tokens"), "cache_ecrit": total("cache_write_tokens"),
                     "recherches_web": total("web_searches"), "pages_lues": total("pages_read"),
                     "cout_eur": cost, "cout_moyen_eur": per_unit(cost, len(group)),
                     "duree_moyenne_ms": round(total("duration_ms") / len(group)),
                     "modele": ", ".join(sorted({call["model"] for call in group if call["model"]}))})
    return sorted(rows, key=lambda row: row["cout_eur"] or 0, reverse=True)


def by_day(calls: list, rates: dict | None) -> list:
    """
    Les tokens de chaque jour de Paris, du plus ancien au plus récent, sous deux vues : par famille d'agents, et par
    sorte (entrée, sortie, cache lu, cache écrit).
    """
    days = defaultdict(list)
    for call in calls:
        days[paris_today(call["called_at"])].append(call)
    rows = []
    for day in sorted(days):
        group = days[day]
        families = Counter()
        for call in group:
            families[family_of(call["agent"])] += call_tokens(call)
        kinds = {kind: sum(call[column] or 0 for call in group) for kind, column in
                 (("entree", "input_tokens"), ("sortie", "output_tokens"),
                  ("cache_lu", "cache_read_tokens"), ("cache_ecrit", "cache_write_tokens"))}
        rows.append({"jour": day, "familles": dict(families), "sortes": kinds, "appels": len(group),
                     "cout_eur": eur(group, rates)})
    return rows


def by_passage(calls: list, rates: dict | None, passages: dict) -> list:
    """
    Les passages, le plus récent d'abord : début, fin (le dernier appel fini), appels, tokens, coût, les deux agents
    qui ont coûté le plus et les villes traitées. passages : {passage_id: {chain, ville}} lu dans la table passages.
    Les appels sans passage (anciens, ou lancés à la main) n'en font pas partie. Un passage de Vany (pépites d'un
    voyage) n'est pas dans la table passages : sa chaîne vaut « voyage ».
    """
    groups = defaultdict(list)
    for call in calls:
        if call["passage_id"]:
            groups[call["passage_id"]].append(call)
    rows = []
    for passage_id, group in groups.items():
        cost_by_agent = Counter()
        for call in group:
            cost_by_agent[call["agent"]] += float(call["cost_usd"] or 0)
        info = passages.get(passage_id, {})
        is_trip = any(call["objet_type"] == "plan" for call in group)
        rows.append({"passage_id": passage_id, "chaine": info.get("chain") or ("voyage" if is_trip else None),
                     "debut": to_paris(min(call["called_at"] for call in group)),
                     "fin": to_paris(max(call["called_at"] for call in group)),
                     "appels": len(group), "tokens": sum(call_tokens(call) for call in group),
                     "cout_eur": eur(group, rates),
                     "agents_principaux": [agent_label(agent) for agent, _ in cost_by_agent.most_common(2)],
                     "villes": sorted({call["ville"] for call in group if call["ville"]} or
                                      ({info["ville"]} if info.get("ville") else set()))})
    return sorted(rows, key=lambda row: row["debut"], reverse=True)


def week_of(called_at) -> date:
    """Le lundi de la semaine d'un appel, en jours de Paris : la semaine du lundi 30 novembre au dimanche 6 décembre."""
    day = paris_today(called_at)
    return day - timedelta(days=day.weekday())


def is_finished_commune(call: dict) -> bool:
    """
    Vrai pour l'appel qui marque une commune cherchée jusqu'au bout : l'analyse réussie de ses lieux. Une grande ville
    cherchée par zones a une analyse par zone : elle compte une fois par passage (commune_cost_by_week).
    """
    return call["agent"].startswith("analyze_") and call["status"] == "reussi"


def commune_cost_by_week(calls: list, rates: dict | None) -> list:
    """
    Le coût moyen d'une commune, semaine par semaine, pour les restaurants et les commerces (COMMUNE_FAMILIES), de la
    plus ancienne semaine à la plus récente. Pour une famille et une semaine : tout ce qu'ont coûté ses agents
    (recherches, analyse, preuves, échecs et passages coupés compris), divisé par le nombre de communes cherchées
    jusqu'à l'analyse. Un passage coupé puis repris coûte ainsi ce qu'il a vraiment coûté, et compte pour une commune.
    Renvoie [{semaine, restaurants: {communes, cout_moyen_eur}, commerces: {…}}] ; une famille sans commune finie
    cette semaine-là donne 0 commune et un coût inconnu (None).
    """
    weeks = defaultdict(lambda: {family: {"appels": [], "passages": set()} for family in COMMUNE_FAMILIES})
    for call in calls:
        family = family_of(call["agent"])
        if family not in COMMUNE_FAMILIES:
            continue
        week = weeks[week_of(call["called_at"])][family]
        week["appels"].append(call)
        if is_finished_commune(call) and call["passage_id"]:     # les tout premiers appels n'ont pas de passage
            week["passages"].add(call["passage_id"])
    rows = []
    for week in sorted(weeks):
        row = {"semaine": week}
        for family, group in weeks[week].items():
            communes = len(group["passages"])
            row[family] = {"communes": communes, "cout_moyen_eur": per_unit(eur(group["appels"], rates), communes)}
        rows.append(row)
    return rows


def last_calls(calls: list, rates: dict | None) -> list:
    """
    Les appels les plus récents, toutes colonnes : la page en montre d'abord une version courte (heure, agent, étape,
    objet, durée, fournisseur, recherches web, coût). Le fournisseur
    vient du moteur de l'appel ; c'est lui aussi qui a fait les recherches web (recherches_par), et lui qui dit si le
    coût est à payer (a_payer) ou compris dans l'abonnement. Un appel qui porte sur un spot ou une ville garde de quoi y mener (objet_type, objet_id, city_id).
    """
    rows = []
    for call in reversed(calls[-SHOWN_CALLS:]):
        rows.append({"heure": to_paris(call["called_at"]), "agent": call["agent"], "libelle": agent_label(call["agent"]),
                     "etape": step_label(call["etape"]),
                     "objet_type": call["objet_type"], "objet_id": call["objet_id"],
                     "city_id": call["city_id"], "ville": call["ville"], "statut": call["status"],
                     "erreur": call["error"], "duree_ms": call["duration_ms"], "tours": call["turns"],
                     "tokens": call_tokens(call), "recherches_web": call["web_searches"],
                     "pages_lues": call["pages_read"], "modele": call["model"],
                     "fournisseur": llm_config.ENGINE_LABELS.get(call["engine"], call["engine"]),
                     "recherches_par": llm_config.provider_of(call["engine"]), "cout_eur": eur([call], rates),
                     "a_payer": llm_calls_service.is_billed(call["engine"])})
    return rows


def choices(calls: list, passages: dict, integrated: dict) -> dict:
    """
    Ce que proposent les filtres, lu dans tous les appels : le premier et le dernier jour (les bornes du choix d'une
    date), les passages les plus
    récents, les familles qui ont des appels, les agents, et les villes, la dernière intégrée d'abord. integrated :
    {city_id: date du premier fichier de spots de la ville}, sa date d'intégration.
    """
    agents = sorted({call["agent"] for call in calls}, key=agent_label)
    families = {family_of(agent) for agent in agents}
    cities = {call["city_id"]: call["ville"] for call in calls if call["city_id"]}
    newest_first = sorted(cities, key=lambda city_id: (integrated.get(city_id) is not None, integrated.get(city_id)),
                          reverse=True)
    days = [paris_today(call["called_at"]) for call in calls]
    return {"premier_jour": min(days, default=None), "dernier_jour": max(days, default=None),
            "passages": [{"passage_id": row["passage_id"], "debut": row["debut"], "chaine": row["chaine"],
                          "villes": row["villes"]} for row in by_passage(calls, None, passages)[:CHOSEN_PASSAGES]],
            "familles": [{"cle": key, "label": label} for key, label in FAMILIES if key in families],
            "agents": [{"agent": agent, "libelle": agent_label(agent), "famille": family_of(agent)} for agent in agents],
            "villes": [{"id": city_id, "nom": cities[city_id], "integree_le": to_paris(integrated.get(city_id))}
                       for city_id in newest_first]}


def read_cost(calls: list, passages: dict, filters: dict, integrated: dict | None = None) -> dict:
    """
    La vue entière pour des appels déjà lus et des filtres ({jour, depuis, passage_id, famille, agent, city_id}) : les choix
    des filtres, les chiffres du haut, le graphique par jour, le coût d'une commune par semaine (sans les filtres), le
    bilan par agent, les passages et les derniers appels.
    """
    kept = keep(calls, **filters)
    rates = rates_by_day(kept)
    # Le coût d'une commune lit tous les appels de ses familles, sans les filtres : il lui faut donc leurs taux à eux.
    commune_calls = [call for call in calls if family_of(call["agent"]) in COMMUNE_FAMILIES]
    return {"choix": choices(calls, passages, integrated or {}), "totaux": totals(kept, rates),
            "par_jour": by_day(kept, rates),
            "cout_commune": commune_cost_by_week(commune_calls, rates_by_day(commune_calls)),
            "par_agent": by_agent(kept, rates), "passages": by_passage(kept, rates, passages),
            "appels": last_calls(kept, rates)}


def get_cost(**filters) -> dict:
    """La vue « Coûts », lue dans la base, pour les filtres choisis (None : pas de filtre)."""
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(CALLS)
        calls = cursor.fetchall()
        cursor.execute(PASSAGES)
        passages = {row["passage_id"]: row for row in cursor.fetchall()}
        cursor.execute(INTEGRATED)
        integrated = {row["city_id"]: row["integree_le"] for row in cursor.fetchall()}
        return read_cost(calls, passages, filters, integrated)
    finally:
        MySQLUtils.disconnect(connection)
