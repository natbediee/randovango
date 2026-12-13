"""
Le bilan des appels d'agents, lu dans llm_calls (écrite par agents/llm_service.py).

Source du futur tableau de monitorage et du calcul du modèle économique. Chaque bilan
donne, par groupe : le nombre d'appels, les échecs, le coût en dollars, la durée, les
tokens, les recherches web et les pages lues (#273). Un appel raté compte aussi : il a
consommé du quota.

En ligne de commande, depuis backend/ : python -m services.llm_calls_service agent

Le coût en euros (#275) : calls_cost et run_cost_text convertissent les dollars en euros TTC estimés, au taux de la
BCE, et disent ce que vaut le coût (dépense réelle par l'API, ou équivalent API pour l'abonnement).

Le coût moyen d'une ville et d'un voyage (#364) : average_costs le donne à partir des bilans « commune » et « voyage »,
le coût facturé par l'API à part de l'équivalent API de l'abonnement, jamais additionnés.

Un passage de la chaîne des services (agents/find_services.py) se relit de deux façons : le bilan « passage », une
ligne par passage, et passage_calls, tous ses appels dans l'ordre.

Un appel est rattaché à une commune de trois façons, selon son objet :
    - commune : objet_id est cities.id ;
    - spot    : la commune du spot dans histo_scrap (la plus petite s'il y en a plusieurs) ;
    - plan    : la commune de départ du voyage, trip_plans.city_id.
"""
from datetime import datetime, time
from decimal import Decimal

from services import exchange_rate_service
from services.exchange_rate_service import RateUnavailable
from utils.db_utils import MySQLUtils
from utils.paris_time import paris_today

# Ce que vaut le coût d'un appel, selon son moteur (llm_calls.engine) : l'API facture vraiment ce prix ; le programme
# `claude` passe par l'abonnement, et son coût n'est que ce qu'aurait coûté l'appel par l'API.
NATURES = {"api": "dépense réelle", "api-batch": "dépense réelle", "claude-code": "équivalent API, abonnement"}

# Les moteurs dont le coût est facturé : leurs appels passent par l'API, payée à l'appel.
BILLED_ENGINES = "('api', 'api-batch')"

TOTALS = f"""
    COUNT(*) AS appels,
    SUM(l.status <> 'reussi') AS echecs,
    COALESCE(SUM(l.cost_usd), 0) AS cout_usd,
    COALESCE(SUM(CASE WHEN l.engine IN {BILLED_ENGINES} THEN l.cost_usd END), 0) AS cout_facture_usd,
    COALESCE(SUM(CASE WHEN l.engine NOT IN {BILLED_ENGINES} THEN l.cost_usd END), 0) AS cout_equivalent_usd,
    SUM(l.cost_usd IS NULL) AS appels_sans_prix,
    COALESCE(SUM(l.duration_ms), 0) AS duree_ms,
    COALESCE(SUM(l.input_tokens), 0) AS tokens_entree,
    COALESCE(SUM(l.output_tokens), 0) AS tokens_sortie,
    COALESCE(SUM(l.cache_read_tokens), 0) AS tokens_cache_lus,
    COALESCE(SUM(l.cache_write_tokens), 0) AS tokens_cache_ecrits,
    SUM(l.web_searches) AS recherches_web,
    SUM(l.pages_read) AS pages_lues
"""
# cout_usd additionne les deux natures : seule la ligne de commande le montre. La supervision ne reçoit que
# cout_facture et cout_equivalent, à part (average_costs, issue #364). appels_sans_prix compte les appels dont le coût
# est inconnu (un modèle sans tarif) : ils ne sont dans aucun des deux coûts.
# Recherches web et pages lues sans COALESCE (#273) : SUM saute les appels inconnus (NULL) ; un groupe dont tous les
# appels sont inconnus reste vide, au lieu d'afficher 0, qui voudrait dire « aucune ».

QUERIES = {
    "agent": f"""
        SELECT l.agent AS agent, {TOTALS}
        FROM llm_calls l
        GROUP BY l.agent
        ORDER BY cout_usd DESC
    """,
    # Par heure UTC : cost_report range ensuite chaque heure dans son jour de Paris (paris_days, #299).
    "jour": f"""
        SELECT DATE(l.called_at) AS jour_utc, HOUR(l.called_at) AS heure_utc, {TOTALS}
        FROM llm_calls l
        GROUP BY DATE(l.called_at), HOUR(l.called_at)
    """,
    "voyage": f"""
        SELECT l.objet_id AS plan_id, {TOTALS}
        FROM llm_calls l
        WHERE l.objet_type = 'plan'
        GROUP BY l.objet_id
        ORDER BY cout_usd DESC
    """,
    "commune": f"""
        SELECT c.id AS city_id, c.name AS commune, {TOTALS}
        FROM llm_calls l
        LEFT JOIN (SELECT spot_id, MIN(city_id) AS city_id FROM histo_scrap GROUP BY spot_id) hs
               ON l.objet_type = 'spot' AND hs.spot_id = l.objet_id
        LEFT JOIN trip_plans tp ON l.objet_type = 'plan' AND tp.id = l.objet_id
        JOIN cities c ON c.id = CASE l.objet_type
                                    WHEN 'commune' THEN l.objet_id
                                    WHEN 'spot' THEN hs.city_id
                                    WHEN 'plan' THEN tp.city_id
                                END
        GROUP BY c.id, c.name
        ORDER BY cout_usd DESC
    """,
    "passage": f"""
        SELECT l.passage_id AS passage_id, MIN(l.called_at) AS debut, MIN(c.name) AS commune, {TOTALS}
        FROM llm_calls l
        LEFT JOIN cities c ON l.objet_type = 'commune' AND c.id = l.objet_id
        WHERE l.passage_id IS NOT NULL
        GROUP BY l.passage_id
        ORDER BY debut DESC
    """,
}

PASSAGE_CALLS = """
    SELECT l.called_at, l.agent, l.etape, l.status, l.duration_ms, l.cost_usd, l.web_searches, l.pages_read, l.turns, l.error
    FROM llm_calls l
    WHERE l.passage_id = %s
    ORDER BY l.called_at, l.id
"""


def _dicts(cursor) -> list:
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def passage_calls(cursor, passage_id: str) -> list:
    """
    Tous les appels d'un passage, dans l'ordre : quel agent, à quelle étape (« zone 3 / 10, année 2 », « analyse »,
    « preuves, lot 2 »), avec son statut, sa durée, son coût, ses recherches web et ses pages lues. On y lit ce qui a été refait
    (« preuves, lot 1, lieu par lieu ») et ce qui a échoué.
    """
    cursor.execute(PASSAGE_CALLS, (passage_id,))
    return _dicts(cursor)


def paris_days(hours: list) -> list:
    """
    Le bilan « jour » à partir du bilan heure UTC par heure UTC : chaque heure va dans son jour de Paris, ses totaux
    s'additionnent, et les jours vont du plus récent au plus ancien. Paris est toujours à un nombre entier d'heures de
    l'UTC : une heure UTC tombe entière dans un seul jour de Paris.
    """
    days = {}
    for row in hours:
        day = paris_today(datetime.combine(row["jour_utc"], time(row["heure_utc"])))
        totals = days.setdefault(day, {"jour": day})
        for name, value in row.items():
            if name not in ("jour_utc", "heure_utc"):
                totals[name] = totals.get(name, 0) + (value or 0)
    return [days[day] for day in sorted(days, reverse=True)]


def cost_report(cursor, by: str) -> list:
    """
    [{groupe..., appels, echecs, cout_usd, ...}] ; `by` vaut agent, jour, voyage, commune ou passage. Le jour est
    celui de Paris (#299).
    """
    if by not in QUERIES:
        raise ValueError(f"Bilan inconnu : {by} (attendu : {', '.join(QUERIES)})")
    cursor.execute(QUERIES[by])
    rows = _dicts(cursor)
    return paris_days(rows) if by == "jour" else rows


def load_cost_report(by: str) -> list:
    """Le même bilan, lu directement dans la base."""
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor()
        rows = cost_report(cursor, by)
        cursor.close()
        return rows
    finally:
        MySQLUtils.disconnect(connection)


# --- Le coût en euros (#275) ---

def cost_nature(engines) -> str | None:
    """
    Ce que vaut un coût, d'après les moteurs des appels qu'il additionne : « dépense réelle », « équivalent API,
    abonnement », ou « en partie réelle, en partie équivalent API » quand les deux se mêlent. None sans aucun appel :
    un passage d'une chaîne gratuite (OSM, FINESS, carburants) n'appelle aucun agent, son coût n'est ni l'un ni l'autre.
    """
    natures = {NATURES.get(engine, "équivalent API, abonnement") for engine in engines}
    if len(natures) > 1:
        return "en partie réelle, en partie équivalent API"
    return natures.pop() if natures else None


def calls_cost(calls: list) -> dict:
    """
    Le coût d'une liste d'appels de llm_calls (avec called_at, engine et cost_usd) : en dollars, en euros TTC estimés,
    chaque appel au taux de la BCE de son jour, le taux du dernier jour en clair, et ce que vaut le coût (cost_nature).
    Sans aucun taux connu, cout_eur vaut None et taux dit pourquoi.
    """
    usd_by_day = {}
    for call in calls:
        day = paris_today(call["called_at"])     # le jour de Paris de l'appel, pour son taux (#299)
        usd_by_day[day] = usd_by_day.get(day, 0.0) + float(call["cost_usd"] or 0)
    cost = {"cout_usd": round(sum(usd_by_day.values()), 4), "cout_eur": None, "taux": None,
            "nature_du_cout": cost_nature({call["engine"] for call in calls})}
    if not usd_by_day:
        cost["cout_eur"] = 0.0
        return cost
    try:
        rates = {day: exchange_rate_service.rate_for(day) for day in usd_by_day}
    except RateUnavailable as error:
        cost["taux"] = f"euros inconnus : {error}"
        return cost
    cost["cout_eur"] = round(sum(exchange_rate_service.usd_to_eur(usd, rates[day]) for day, usd in usd_by_day.items()), 2)
    cost["taux"] = exchange_rate_service.rate_label(rates[max(rates)])
    return cost


def run_cost_text(run: dict) -> str:
    """
    La fin d'une ligne du journal d'un agent : durée et coût d'un appel qui vient de finir (last_run du service), en
    dollars et en euros TTC estimés au taux du jour, avec ce que vaut ce coût. « 42 s, 0.53 $ ≈ 0.58 € TTC (équivalent
    API, abonnement ; taux BCE du 19/11/2026 : 1 € = 1.0992 $ (dernier connu)) ».
    """
    nature = NATURES.get(run.get("engine"), NATURES["claude-code"])
    usd = run.get("cost_usd") or 0
    seconds = (run.get("duration_ms") or 0) / 1000
    try:
        rate = exchange_rate_service.rate_for(paris_today())
    except RateUnavailable:
        return f"{seconds:.0f} s, {usd:.2f} $ ({nature} ; euros inconnus, aucun taux de la BCE)"
    eur = exchange_rate_service.usd_to_eur(usd, rate)
    return f"{seconds:.0f} s, {usd:.2f} $ ≈ {eur:.2f} € TTC ({nature} ; {exchange_rate_service.rate_label(rate)})"


# --- Ce que la supervision montre (#364) ---

def today_rate() -> dict | None:
    """Le taux de la BCE du jour (ou le dernier connu) ; None si aucun taux n'a encore pu être lu."""
    try:
        return exchange_rate_service.rate_for(paris_today())
    except RateUnavailable:
        return None


def plain_number(value):
    """
    Un nombre de la base en nombre simple : la base rend ses sommes en Decimal. Un compte reste entier (3 appels,
    pas 3.0), un coût garde ses décimales ; une autre valeur (texte, date, None) ne change pas.
    """
    if not isinstance(value, Decimal):
        return value
    return int(value) if value == value.to_integral_value() else float(value)


def with_euros(row: dict, rate: dict | None) -> dict:
    """
    Une ligne de bilan pour la supervision : ses nombres en nombres simples (plain_number), le coût facturé et
    l'équivalent API convertis en euros TTC au taux donné, et sans cout_usd, qui mêle les deux.
    """
    row = {name: plain_number(value) for name, value in row.items()}
    row.pop("cout_usd", None)
    for nature in ("facture", "equivalent"):
        usd = row[f"cout_{nature}_usd"]
        row[f"cout_{nature}_eur"] = exchange_rate_service.usd_to_eur(usd, rate) if rate else None
    return row


def average_of(rows: list) -> dict:
    """
    La moyenne d'un bilan déjà converti (with_euros) : combien de lignes, et par ligne le coût facturé, l'équivalent
    API, les tokens d'entrée et de sortie et les recherches web. Une valeur inconnue (les recherches web d'avant leur
    comptage, des euros sans taux) est laissée de côté : la moyenne se fait sur les lignes qui la connaissent, et
    reste vide si aucune ne la connaît.
    """
    count = len(rows)
    names = ("cout_facture_eur", "cout_equivalent_eur", "cout_facture_usd", "cout_equivalent_usd",
             "tokens_entree", "tokens_sortie", "recherches_web")
    average = {"nombre": count}
    for name in names:
        values = [row[name] for row in rows if row[name] is not None]
        average[name] = round(sum(values) / len(values), 2) if values else None
    return average


def average_costs() -> dict:
    """
    Le coût moyen d'une ville et d'un voyage, à mettre à côté des totaux du mois : un total seul laisse croire que le
    projet coûte trop cher, alors qu'il dit surtout combien de villes ont été ajoutées. Une ville compte dès qu'un
    agent a travaillé pour elle (ses spots, ses services, ses pépites) ; un voyage, dès que Vany l'a préparé.
    """
    rate = today_rate()
    cities = [with_euros(row, rate) for row in load_cost_report("commune")]
    trips = [with_euros(row, rate) for row in load_cost_report("voyage")]
    return {"ville": average_of(cities), "voyage": average_of(trips),
            "taux": exchange_rate_service.rate_label(rate) if rate else None}


# --- En ligne de commande (#273) ---

def report_text(rows: list) -> str:
    """
    Un bilan en texte, une ligne par groupe : chaque colonne sous la forme « nom : valeur », séparées par « | ».
    Une valeur vide s'écrit « inconnu » : ce n'est pas 0.
    """
    return "\n".join(" | ".join(f"{name} : {'inconnu' if value is None else value}" for name, value in row.items())
                     for row in rows)


if __name__ == "__main__":
    import sys
    # Le bilan demandé (agent par défaut), lu dans la base et écrit à l'écran.
    print(report_text(load_cost_report(sys.argv[1] if len(sys.argv) > 1 else "agent")))
