"""
Supervision, « Décisions passées » : relire tout ce qui a été décidé sur les services (issue #232). Les spots ont leur
propre lecture (past_spot_decisions.py), qui reprend d'ici les filtres et les pages.

Les pages ne montraient que les dix dernières décisions. Après un passage des règles, qui en prend des centaines, une
erreur de la veille ne se retrouvait plus. Ici, on cherche parmi toutes les décisions encore valables (les annulées n'y
sont pas), par ville, période, auteur, décision et nom.

QUI A DÉCIDÉ : la règle automatique signe toujours du même nom (RULE_AUTHOR). Tout le reste est une personne, montrée
comme « administratrice » : elle seule peut décider dans la supervision.

Ce fichier ne fait que lire. L'annulation reste à un seul endroit : decisions.cancel_decision.
"""
from datetime import datetime, timedelta

from services.supervision import services_edit
from services.supervision import services_review as review
from services.supervision.decisions import read_detail
from utils.db_utils import MySQLUtils
from utils.geo_utils import address_town
from utils.paris_time import paris_midnight, paris_today, to_paris

PAGE_SIZE = 50
ADMIN, RULE = "administratrice", "regle"                 # les deux valeurs du filtre « auteur »
WEEK, TODAY = "semaine", "aujourdhui"                    # les deux valeurs du filtre « période »
PERIOD_DAYS = {WEEK: 7, TODAY: 0}                        # combien de jours on remonte avant aujourd'hui
AUTHOR_LABELS = {ADMIN: "administratrice", RULE: "règle automatique"}

# Les décisions encore valables sur un service qui existe : la base de toutes les lectures de ce fichier.
FROM_VALID_DECISIONS = """
    FROM decisions d JOIN poi p ON p.id = d.objet_id
    WHERE d.objet_type = %s AND d.annulee_at IS NULL
"""


def period_start(period: str, now: datetime | None = None) -> datetime:
    """Le premier moment de la période, à l'heure de la base : minuit à Paris, aujourd'hui ou il y a sept jours."""
    if period not in PERIOD_DAYS:
        raise ValueError(f"Période inconnue : {period}")
    return paris_midnight(paris_today(now) - timedelta(days=PERIOD_DAYS[period]))


def simple_filters(period: str | None, author: str | None, decision: str | None, name: str,
                   name_columns: tuple = ("p.name",)) -> tuple:
    """
    Les filtres qui se lisent directement dans la décision ou dans le nom : (conditions SQL, valeurs).
    name_columns : les colonnes où chercher le nom (un spot en a deux).
    """
    conditions, values = [], []
    if period:
        conditions.append("d.decided_at >= %s")
        values.append(period_start(period))
    if author:
        if author not in AUTHOR_LABELS:
            raise ValueError(f"Auteur inconnu : {author}")
        conditions.append("d.decided_by = %s" if author == RULE else "d.decided_by <> %s")
        values.append(review.RULE_AUTHOR)
    if decision:
        conditions.append("d.decision = %s")
        values.append(decision)
    if name:
        conditions.append("(" + " OR ".join(f"{column} LIKE %s" for column in name_columns) + ")")
        values += [f"%{name}%"] * len(name_columns)
    return conditions, values


def place_filter(cursor, city_id: int | None, town: str | None, all_cities: list) -> tuple:
    """
    Le filtre de ville ou de commune : (conditions SQL, valeurs), vides sans ville ni commune. Les services d'une ville
    sont ceux que montre « Tous les services » : la même recherche les donne, pour que les deux pages soient d'accord.
    """
    city = services_edit._city(cursor, city_id)
    if not city and not town:
        return [], []
    poi_ids = [row["id"] for row in services_edit._search_rows(cursor, city, "", all_cities, town)]
    if not poi_ids:
        return ["FALSE"], []
    return [f"d.objet_id IN ({','.join(['%s'] * len(poi_ids))})"], poi_ids


def author_of(decided_by: str) -> str:
    """Qui a pris la décision : la règle automatique, ou l'administratrice."""
    return RULE if decided_by == review.RULE_AUTHOR else ADMIN


def decision_row(row: dict) -> dict:
    """Une ligne de la liste : quand, sur quel service, quoi, par qui, et si elle peut encore s'annuler."""
    fields = read_detail(row["detail"]).get("champs", [])
    author = author_of(row["decided_by"])
    return {
        "id": row["id"], "objet_id": row["objet_id"], "nom": row["name"] or "",
        "service": review.SHEET_LABELS.get(row["table_categorie"] or row["shop_categorie"]) or row["service_name"] or "",
        "commune": address_town(row["address"]) or row["commune"] or "",
        "le": to_paris(row["decided_at"]).isoformat(),
        "decision": review.ACTION_LABELS.get(row["decision"], row["decision"]),
        "champs": ", ".join(services_edit.FIELD_NAMES.get(field, field) for field in fields),
        "note": row["note"] or "", "auteur": author, "par": AUTHOR_LABELS[author],
        "annulable": not row["suivie"],
    }


def page_numbers(cursor, where: str, values: list, page: int) -> tuple:
    """
    Combien de décisions répondent aux filtres, sur quelle page on est, et combien il y en a. Un numéro trop grand ramène à
    la dernière page.
    """
    cursor.execute(f"SELECT COUNT(*) AS n {where}", tuple(values))
    total = cursor.fetchone()["n"]
    pages = max(1, -(-total // PAGE_SIZE))      # la division arrondie vers le haut : 51 décisions font 2 pages
    return total, min(max(1, page), pages), pages


def read_page(cursor, where: str, values: list, page: int) -> list:
    """Les décisions d'une page, la plus récente d'abord."""
    # « suivie » : une décision plus récente existe sur le même service, il faut annuler celle-là d'abord
    # (decisions._refuse_if_followed, qui fait foi au moment du clic).
    cursor.execute(f"""
        SELECT d.id, d.objet_id, d.decision, d.note, d.decided_by, d.decided_at, d.detail, p.name, p.address, p.commune,
               (SELECT MIN(s.name) FROM poi_service ps JOIN services s ON s.id = ps.service_id
                WHERE ps.poi_id = p.id) AS service_name,
               (SELECT r.categorie FROM restaurants r WHERE r.poi_id = p.id) AS table_categorie,
               (SELECT c.categorie FROM commerces c WHERE c.poi_id = p.id) AS shop_categorie,
               EXISTS (SELECT 1 FROM decisions later WHERE later.objet_type = d.objet_type AND later.objet_id = d.objet_id
                       AND later.id > d.id AND later.annulee_at IS NULL) AS suivie
        {where} ORDER BY d.id DESC LIMIT %s OFFSET %s
    """, (*values, PAGE_SIZE, (page - 1) * PAGE_SIZE))
    return [decision_row(row) for row in cursor.fetchall()]


def count_decisions(cursor) -> tuple:
    """Les nombres du haut de la page, sans les filtres, et les décisions à proposer dans le filtre (celles qui existent)."""
    cursor.execute(f"SELECT d.decision, d.decided_by = %s AS par_regle, COUNT(*) AS n {FROM_VALID_DECISIONS}"
                   " GROUP BY d.decision, par_regle", (review.RULE_AUTHOR, review.POI))
    rows = cursor.fetchall()
    by_rule = sum(row["n"] for row in rows if row["par_regle"])
    total = sum(row["n"] for row in rows)
    names = {row["decision"] for row in rows}
    choices = [{"value": name, "label": review.ACTION_LABELS.get(name, name)} for name in names]
    return ({"total": total, ADMIN: total - by_rule, RULE: by_rule}, sorted(choices, key=lambda choice: choice["label"]))


def search(city_id: int | None = None, town: str | None = None, period: str | None = None, author: str | None = None,
           decision: str | None = None, name: str | None = None, page: int = 1) -> dict:
    """
    Une page des décisions qui répondent aux filtres, avec ce qu'il faut pour dessiner les filtres (villes, communes,
    décisions) et les nombres de décisions en tout. Un numéro de page trop grand ramène à la dernière page.
    """
    town = " ".join((town or "").split()) or None
    conditions, values = simple_filters(period, author, decision, " ".join((name or "").split()))
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        all_cities, cities, towns = services_edit.city_choices(cursor)
        place_conditions, place_values = place_filter(cursor, city_id, town, all_cities)
        where = " AND ".join([FROM_VALID_DECISIONS, *conditions, *place_conditions])
        where_values = [review.POI, *values, *place_values]
        total, page, pages = page_numbers(cursor, where, where_values, page)
        rows = read_page(cursor, where, where_values, page)
        counts, decision_choices = count_decisions(cursor)
        cursor.close()
        return {"decisions": rows, "total": total, "page": page, "pages": pages, "counts": counts,
                "decision_choices": decision_choices, "cities": cities, "towns": towns}
    finally:
        MySQLUtils.disconnect(connection)
