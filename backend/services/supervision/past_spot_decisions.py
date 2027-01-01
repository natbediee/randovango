"""
Supervision, « Décisions passées » des spots : relire ce qui a été décidé sur les spots et sur leurs dates d'ouverture
(issue #232). Le même principe que pour les services (past_decisions.py), dont viennent les filtres et les pages.

Deux sortes de décisions se mêlent dans la liste : garder ou retirer un spot, et fixer son ouverture. Chaque sorte a sa
propre suite : retirer un spot n'empêche pas d'annuler son ouverture fixée avant.

LE TEXTE D'OUVERTURE QUI CHANGE : une ouverture est fixée en lisant le texte du spot. Si ce texte change ensuite, les dates
fixées ne sont peut-être plus bonnes. La ligne le signale, et `counts` dit combien sont dans ce cas.

Ce fichier ne fait que lire. L'annulation reste à un seul endroit : decisions.cancel_decision.
"""
from services.supervision import past_decisions as past
from services.supervision import services_edit, spots_edit
from services.supervision import spots_review as review
from services.supervision.decisions import read_detail
from utils.db_utils import MySQLUtils
from utils.geo_utils import address_town, communes_only, namesake_departments, town_choices
from utils.paris_time import to_paris
from utils.postcode_utils import city_choice

OBJECTS = (review.SPOT, review.OPENING_OBJECT)
NAME_COLUMNS = ("s.name", "s.place_label")

# Les décisions encore valables sur un spot ou sur son ouverture : la base de toutes les lectures de ce fichier.
FROM_VALID_DECISIONS = """
    FROM decisions d JOIN spots s ON s.id = d.objet_id
    WHERE d.objet_type IN (%s, %s) AND d.annulee_at IS NULL
"""
# Une décision plus récente existe sur le même objet : il faut annuler celle-là d'abord (decisions._refuse_if_followed).
FOLLOWED = """
    EXISTS (SELECT 1 FROM decisions later WHERE later.objet_type = d.objet_type AND later.objet_id = d.objet_id
            AND later.id > d.id AND later.annulee_at IS NULL)
"""


def city_choices(cursor) -> tuple:
    """
    Ce que le filtre de ville propose : (toutes les villes lues en base, les villes à montrer, les communes des spots décidés
    qui n'en sont pas).
    """
    cursor.execute("SELECT id, name, commune, insee, department, country, latitude, longitude FROM cities"
                   f" WHERE {communes_only()} ORDER BY name")
    all_cities = cursor.fetchall()
    cursor.execute(f"SELECT DISTINCT s.address, s.postal_code, s.city_label {FROM_VALID_DECISIONS}", OBJECTS)
    # Un spot sans commune dans son adresse a souvent un code postal et un nom de commune à part : on les réunit.
    addresses = [row["address"] if address_town(row["address"]) else f"{row['postal_code'] or ''} {row['city_label'] or ''}"
                 for row in cursor.fetchall()]
    city_codes, towns = town_choices(addresses, all_cities)
    departments = namesake_departments(all_cities)
    return all_cities, [city_choice(row, departments, city_codes.get(row["id"], [])) for row in all_cities], towns


def place_filter(cursor, city_id: int | None, town: str | None, all_cities: list) -> tuple:
    """
    Le filtre de ville ou de commune : (conditions SQL, valeurs), vides sans ville ni commune. Les spots d'une ville sont
    ceux que montre « Tous les spots » : la même recherche les donne, pour que les deux pages soient d'accord.
    """
    city = services_edit._city(cursor, city_id)
    if not city and not town:
        return [], []
    spot_ids = [row["id"] for row in spots_edit._search_rows(cursor, city, "", all_cities, town)]
    if not spot_ids:
        return ["FALSE"], []
    return [f"d.objet_id IN ({','.join(['%s'] * len(spot_ids))})"], spot_ids


def decision_text(row: dict, detail: dict) -> str:
    """Ce qui a été décidé, en clair : « gardé », ou « ouvert du 01/04 au 31/10 » pour une ouverture."""
    if row["decision"] == "periode":
        return f"ouvert du {review._day_month(detail.get('debut'))} au {review._day_month(detail.get('fin'))}"
    return spots_edit.DECISION_LABELS.get(row["decision"], row["decision"])


def changed_text(row: dict, detail: dict) -> dict | None:
    """
    Le texte d'ouverture lu en décidant et celui d'aujourd'hui, s'ils diffèrent ; None sinon. Seule la dernière ouverture
    fixée compte : une plus ancienne ne s'applique plus.
    """
    if row["objet_type"] != review.OPENING_OBJECT or row["suivie"] or detail.get("texte") == row["opening_period"]:
        return None
    return {"avant": detail.get("texte") or "", "maintenant": row["opening_period"] or ""}


def decision_row(row: dict) -> dict:
    """Une ligne de la liste, avec les mêmes champs que pour un service, et le texte d'ouverture s'il a changé."""
    detail = read_detail(row["detail"])
    author = past.author_of(row["decided_by"])
    extra = ["dates par convention"] if detail.get("convention") else []
    if row["a_savoir_corrige"] is not None:
        extra.append("« À savoir » corrigé")
    return {
        "id": row["id"], "objet_id": row["objet_id"], "nom": review._name(row), "service": row["type"] or "",
        "commune": review.spot_town(row) or "", "le": to_paris(row["decided_at"]).isoformat(),
        "decision": decision_text(row, detail), "champs": ", ".join(extra), "note": row["note"] or "",
        "auteur": author, "par": past.AUTHOR_LABELS[author], "annulable": not row["suivie"],
        "texte_change": changed_text(row, detail),
    }


def read_page(cursor, where: str, values: list, page: int) -> list:
    """Les décisions d'une page, la plus récente d'abord."""
    cursor.execute(f"""
        SELECT d.id, d.objet_type, d.objet_id, d.decision, d.note, d.decided_by, d.decided_at, d.detail, d.a_savoir_corrige,
               s.name, s.type, s.place_label, s.city_label, s.address, s.opening_period, {FOLLOWED} AS suivie
        {where} ORDER BY d.id DESC LIMIT %s OFFSET %s
    """, (*values, past.PAGE_SIZE, (page - 1) * past.PAGE_SIZE))
    return [decision_row(row) for row in cursor.fetchall()]


def count_changed_texts(cursor) -> int:
    """Combien d'ouvertures fixées sont à relire, parce que le texte du spot a changé depuis."""
    cursor.execute(f"SELECT d.objet_type, d.detail, s.opening_period, {FOLLOWED} AS suivie {FROM_VALID_DECISIONS}"
                   " AND d.objet_type = %s", (*OBJECTS, review.OPENING_OBJECT))
    return sum(1 for row in cursor.fetchall() if changed_text(row, read_detail(row["detail"])))


def count_decisions(cursor) -> tuple:
    """Les nombres du haut de la page, sans les filtres, et les décisions à proposer dans le filtre (celles qui existent)."""
    cursor.execute(f"SELECT d.objet_type, d.decision, COUNT(*) AS n {FROM_VALID_DECISIONS}"
                   " GROUP BY d.objet_type, d.decision", OBJECTS)
    rows = cursor.fetchall()
    numbers = {(row["objet_type"], row["decision"]): row["n"] for row in rows}
    counts = {"total": sum(numbers.values()),
              "gardes": numbers.get((review.SPOT, "garder"), 0), "retires": numbers.get((review.SPOT, "retirer"), 0),
              "ouvertures": sum(n for (objet_type, _), n in numbers.items() if objet_type == review.OPENING_OBJECT),
              "textes_changes": count_changed_texts(cursor)}
    choices = [{"value": name, "label": spots_edit.DECISION_LABELS.get(name, name)} for _, name in numbers]
    return counts, sorted(choices, key=lambda choice: choice["label"])


def search(city_id: int | None = None, town: str | None = None, period: str | None = None, author: str | None = None,
           decision: str | None = None, name: str | None = None, page: int = 1) -> dict:
    """Une page des décisions sur les spots qui répondent aux filtres : la même réponse que past_decisions.search."""
    town = " ".join((town or "").split()) or None
    conditions, values = past.simple_filters(period, author, decision, " ".join((name or "").split()), NAME_COLUMNS)
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        all_cities, cities, towns = city_choices(cursor)
        place_conditions, place_values = place_filter(cursor, city_id, town, all_cities)
        where = " AND ".join([FROM_VALID_DECISIONS, *conditions, *place_conditions])
        where_values = [*OBJECTS, *values, *place_values]
        total, page, pages = past.page_numbers(cursor, where, where_values, page)
        rows = read_page(cursor, where, where_values, page)
        counts, decision_choices = count_decisions(cursor)
        cursor.close()
        return {"decisions": rows, "total": total, "page": page, "pages": pages, "counts": counts,
                "decision_choices": decision_choices, "cities": cities, "towns": towns}
    finally:
        MySQLUtils.disconnect(connection)
