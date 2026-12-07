"""
L'onglet Agents de la supervision, vue « Ce qu'ils ont trouvé » (issue #260) : ce qu'un fichier exécuté a produit.

UN FICHIER EXÉCUTÉ
C'est un passage de la chaîne des spots sur une ville dont la lecture de la source (la partie « source ») est finie et
a lu au moins un spot : la ville et la date où la source a été lue. Une relance sur une ville déjà lue saute la source
(« spots_lus » à 0) : ce n'est pas un nouveau fichier. L'onglet s'ouvre sur le plus récent ; l'administratrice peut en choisir
un autre (list_files).

CE QUE LE FICHIER A DÉCLENCHÉ
Un fichier ne vient jamais seul : l'ajout d'une ville lance aussi OSM, les pharmacies, les carburants, les pépites et
les agents de services, chacun dans son passage, sur la même ville (passage_service.request_etl_passage). On rattache
au fichier les passages de la même ville lancés entre une heure avant lui (OSM et les registres partent juste avant
les spots) et le fichier suivant de cette ville. Leurs appels d'agents (llm_calls) font le coût du passage ; leur
journal (passage_items, #276) dit ce qu'ils ont trouvé.

RIEN NE RÉPÈTE LE BILAN
Les chiffres d'ici ne portent que sur ce que ce fichier a lu ou ajouté. L'état de toute la base et ce qui reste à
trancher sont dans l'onglet Bilan (services/supervision/summary.py), dont on reprend seulement les règles : pourquoi
un spot n'est pas proposé (spot_hidden_reason), gratuit ou payant (spot_category), l'onglet d'un service (step4_tab).
"""
import json
from collections import Counter
from datetime import timedelta

from services import llm_calls_service
from services.supervision import services_review, spots_review, summary
from utils.db_utils import MySQLUtils
from utils.display_utils import PEPITE_CATEGORY_LABELS, spot_category
from utils.paris_time import paris_today, to_paris

# Une heure avant le fichier : OSM, les pharmacies et les carburants d'une nouvelle ville partent juste avant lui.
BEFORE_FILE = timedelta(hours=1)
SHOWN_FILES = 50   # les fichiers proposés dans le menu, du plus récent au plus ancien

FILES = """
    SELECT p.passage_id, p.city_id, c.name AS ville, p.requested_at, pp.finished_at AS lu_le
    FROM passages p
    JOIN passage_parts pp ON pp.passage_id = p.passage_id AND pp.part = 'source' AND pp.status = 'fini'
    JOIN cities c ON c.id = p.city_id
    WHERE p.chain = 'spots' AND JSON_EXTRACT(pp.summary, '$.spots_lus') > 0
    ORDER BY pp.finished_at DESC
"""

# Les sources gratuites, sans agent : (origine, libellé, partie, compte, détail). `part` est la partie du passage qui
# les lit (c'est aussi le nom de sa chaîne), `count` le compte écrit dans son bilan (passage_parts.summary), `detail`
# ce qu'il compte. Wikidata n'a pas de chaîne à lui : la chaîne OSM le lit juste après, et garde son compte à part.
# Chaque origine porte le nom de sa source, sans catégorie (« base ouverte », « registre officiel ») à décoder.
FREE_ORIGINS = [
    ("osm", "OpenStreetMap", "osm", "lieux", "lieux lus"),
    ("wikidata", "Wikidata", "osm", "lieux_wikidata", "lieux chargés"),
    ("finess", "FINESS (pharmacies)", "finess", "pharmacies", "pharmacies lues"),
    ("carburants", "prix-carburants.gouv.fr (stations)", "carburants", "stations", "stations lues"),
]
AGENT_ORIGINS = [
    ("restaurants", "Restaurants"), ("commerces", "Commerces"),
    ("supermarches", "Supermarchés"), ("laveries", "Laveries"),
]

# Les étapes du traitement des spots, dans l'ordre. Chaque étape compte des spots du fichier ; le détail dit d'où
# vient le chiffre, pour qu'on ne le lise pas de travers. Le détail des spots trouvés se calcule (found_detail).
FUNNEL_STEPS = [
    ("trouves", "Spots trouvés", None),
    ("harmonises", "Harmonisés", "nom, type et texte remis au propre par l'agent"),
    ("decrits", "Décrits", "une description rédigée pour le voyageur"),
    ("ouvertures", "Ouvertures lues", "dates d'ouverture lues par l'agent, quand le spot en donne"),
    ("verifies", "Vérifiés", "alerte de voyageur contrôlée sur le web par l'agent"),
    ("proposes", "Proposés au voyageur", "visibles à l'étape 3 aujourd'hui"),
]


def list_files(cursor) -> list:
    """Les fichiers exécutés, du plus récent au plus ancien : [{passage_id, ville, lu_le}], à l'heure de Paris."""
    cursor.execute(FILES + f" LIMIT {SHOWN_FILES}")
    return [{"passage_id": row["passage_id"], "ville": row["ville"], "lu_le": to_paris(row["lu_le"])}
            for row in cursor.fetchall()]


def find_file(cursor, passage_id: str | None) -> dict | None:
    """Le fichier demandé, ou le plus récent sans passage_id ; None s'il n'existe pas."""
    cursor.execute(FILES)
    files = cursor.fetchall()
    if passage_id is None:
        return files[0] if files else None
    return next((row for row in files if row["passage_id"] == passage_id), None)


def related_passages(cursor, file: dict) -> list:
    """
    Les passages que ce fichier a déclenchés (lui compris) : même ville, lancés entre une heure avant lui et le
    fichier suivant de cette ville. [{passage_id, chain}]
    """
    cursor.execute("""SELECT MIN(p.requested_at) AS suivant FROM passages p
                      JOIN passage_parts pp ON pp.passage_id = p.passage_id AND pp.part = 'source'
                      WHERE p.chain = 'spots' AND p.city_id = %s AND p.requested_at > %s
                        AND JSON_EXTRACT(pp.summary, '$.spots_lus') > 0""",
                   (file["city_id"], file["requested_at"]))
    next_file = cursor.fetchone()["suivant"]
    cursor.execute("""SELECT passage_id, chain FROM passages
                      WHERE city_id = %s AND requested_at >= %s AND (%s IS NULL OR requested_at < %s)""",
                   (file["city_id"], file["requested_at"] - BEFORE_FILE, next_file, next_file))
    return cursor.fetchall()


def found_detail(spots: list) -> str:
    """
    Ce qu'on sait des spots trouvés, en une phrase : ceux que la source a retirés depuis, et ceux dont la page n'a pas
    pu être lue (prix, services, période). Juste après la lecture, tous sont à la source et ont leurs détails : la
    phrase le dit sans ajouter de ligne au tableau.
    """
    removed = sum(1 for spot in spots if spot["p4n_removed"])
    no_details = sum(1 for spot in spots if not spot["details_scraped_at"])
    gaps = []
    if removed:
        gaps.append(f"{removed} retirés depuis par la source")
    if no_details:
        gaps.append(f"{no_details} sans leurs détails (prix, services, période)")
    if not gaps:
        return "lus par la source autour de la ville, tous encore présents, avec leurs détails"
    return "lus par la source autour de la ville ; dont " + " et ".join(gaps)


def funnel(spots: list, done: dict, hidden_ids: set) -> list:
    """
    Le traitement des spots du fichier, étape par étape : [{cle, label, detail, n}].
    spots : les spots lus dans le fichier (une ligne de la table spots chacun) ; done : pour les étapes des agents
    (harmonisation, ouvertures, verification), les spots que les passages du fichier ont traités.
    """
    counts = {
        "trouves": len(spots),
        "harmonises": len(done.get("harmonisation", ())),
        "decrits": sum(1 for spot in spots if (spot["description_ia"] or "").strip()),
        "ouvertures": len(done.get("ouvertures", ())),
        "verifies": len(done.get("verification", ())),
        "proposes": sum(1 for spot in spots if summary.spot_hidden_reason(spot, hidden_ids) is None),
    }
    return [{"cle": key, "label": label, "detail": detail or found_detail(spots), "n": counts[key]}
            for key, label, detail in FUNNEL_STEPS]


def offered_spots(spots: list, hidden_ids: set) -> dict:
    """
    Les spots du fichier proposés au voyageur (gratuits, payants, vérifiés ou non) et les masqués, avec leur raison,
    comptés avec les règles de l'étape 3, comme le Bilan.
    """
    proposed = [spot for spot in spots if summary.spot_hidden_reason(spot, hidden_ids) is None]
    prices = Counter(spot_category(spot["type"]) for spot in proposed)
    reasons = Counter(summary.spot_hidden_reason(spot, hidden_ids) for spot in spots)
    verified = sum(1 for spot in proposed if spot["verifie"])
    return {
        "proposes": len(proposed), "gratuits": prices["gratuit"], "payants": prices["payant"],
        "verifies": verified, "non_verifies": len(proposed) - verified, "masques": len(spots) - len(proposed),
        "masques_par_raison": [{"label": label, "n": reasons[code]} for code, label in summary.HIDDEN_SPOT_REASONS.items()],
    }


def services_by_origin(passages: list, parts: list, items: list) -> list:
    """
    Les services rattachés par ce passage, origine par origine : [{origine, label, agent, passe, n, detail}].
    Les agents d'abord (ce qu'ils ont trouvé est l'objet de l'onglet), puis les sources gratuites, sans agent
    (agent = False), que la page montre juste en dessous.
    passages : les passages du fichier ({passage_id, chain}) ; parts : leurs parties finies ({part, summary}) ;
    items : leur journal des services ({part, action}). Une origine sans passage sur la ville a passe = False :
    la page la montre « pas passé sur la ville », ce qui n'est pas « rien trouvé ».
    """
    chains = {passage["chain"] for passage in passages}
    parts_run = {part["part"] for part in parts}
    rows = []
    actions = Counter((item["part"], item["action"]) for item in items)
    for key, label in AGENT_ORIGINS:
        added, updated = actions[(key, "ajout")], actions[(key, "modification")]
        rows.append({"origine": key, "label": label, "agent": True, "passe": key in parts_run, "n": added,
                     "detail": f"{added} ajoutés, {updated} mis à jour"})
    for key, label, part_name, count, detail in FREE_ORIGINS:
        # Le plus grand compte, pas la somme : une chaîne relancée dans la même heure relit les mêmes lieux.
        found = max([(part["summary"] or {}).get(count, 0) for part in parts if part["part"] == part_name], default=0)
        rows.append({"origine": key, "label": label, "agent": False, "passe": part_name in chains, "n": found,
                     "detail": detail})
    return rows


def registry_found(parts: list, items: list) -> dict:
    """
    Ce que le registre SIRENE a apporté, tous agents confondus : {ajoutes, inscrits, liquidations}.
    SIRENE n'a pas de passage à lui : chaque agent de services lit le registre de la commune avant de chercher
    (etl/extract/api_registre.py). Un service ajouté est « inscrit » quand l'agent y a lu sa date d'inscription
    (au_registre, colonne registre_depuis) ; liquidations : les services écartés par les agents parce que la société
    est liquidée ou fermée (annonces du BODACC, pages lues), compte « liquidation » de leur bilan.
    """
    added = [item for item in items if item["action"] == "ajout"]
    return {"ajoutes": len(added),
            "inscrits": sum(1 for item in added if item.get("au_registre")),
            "liquidations": sum((part["summary"] or {}).get("liquidation", 0) for part in parts)}


def services_by_type(categories: list) -> list:
    """Les services ajoutés par les agents, par onglet de l'étape 4 : [{label, n}], le plus fourni d'abord."""
    tabs = Counter(summary.RATING_CATEGORIES.get(services_review.step4_tab(category), "Hors étape 4")
                   for category in categories)
    return summary.ranked(tabs)


def pepites_by_category(rows: list) -> list:
    """Les pépites trouvées, par catégorie, chacune nommée : [{label, noms}], dans l'ordre des catégories."""
    names = {}
    for row in rows:
        names.setdefault(row["categorie"], []).append(row["nom"])
    order = list(PEPITE_CATEGORY_LABELS) + sorted(set(names) - set(PEPITE_CATEGORY_LABELS))
    return [{"label": PEPITE_CATEGORY_LABELS.get(code, code), "noms": sorted(names[code])}
            for code in order if code in names]


def call_totals(calls: list) -> dict:
    """
    Le coût des appels d'agents du fichier : appels, échecs, tokens (entrée, sortie, cache lu et écrit), recherches
    web, et le coût en dollars et en euros (llm_calls_service.calls_cost, qui dit aussi ce que vaut ce coût).
    """
    def total(column):
        return sum(call[column] or 0 for call in calls)
    return {"appels": len(calls), "echecs": sum(1 for call in calls if call["status"] != "reussi"),
            "tokens_entree": total("input_tokens"), "tokens_sortie": total("output_tokens"),
            "tokens_cache": total("cache_read_tokens") + total("cache_write_tokens"),
            "recherches_web": total("web_searches"), "duree_ms": total("duration_ms"),
            **llm_calls_service.calls_cost(calls)}


def _in(ids: list) -> str:
    """Les %s d'une liste SQL « IN (...) », un par identifiant (au moins un, pour une liste vide)."""
    return ", ".join(["%s"] * max(1, len(ids)))


def read_registered(cursor, poi_ids: list) -> list:
    """Parmi ces services, ceux qu'un agent a trouvés inscrits au registre SIRENE (une date d'inscription lue)."""
    ids = poi_ids or [0]
    cursor.execute(f"""SELECT poi_id FROM restaurants WHERE registre_depuis IS NOT NULL AND poi_id IN ({_in(ids)})
                       UNION SELECT poi_id FROM commerces WHERE registre_depuis IS NOT NULL AND poi_id IN ({_in(ids)})""",
                   tuple(ids) * 2)
    return [row["poi_id"] for row in cursor.fetchall()]


def read_found(connection, cursor, file: dict) -> dict:
    """Tout ce que la vue montre pour un fichier, lu en base."""
    passages = related_passages(cursor, file)
    ids = [passage["passage_id"] for passage in passages] or [""]
    cursor.execute(f"""SELECT part, item_type, item_id, action, passage_id FROM passage_items
                       WHERE passage_id IN ({_in(ids)})""", tuple(ids))
    items = cursor.fetchall()
    spot_ids = [item["item_id"] for item in items
                if item["passage_id"] == file["passage_id"] and item["part"] == "source"] or [0]
    cursor.execute(f"""SELECT id, type, nuit_interdite, verifie, p4n_removed, details_scraped_at, description_ia
                       FROM spots WHERE id IN ({_in(spot_ids)})""", tuple(spot_ids))
    spots = cursor.fetchall()
    done = {}
    file_spots = set(spot_ids)
    for item in items:
        if item["item_type"] == "spot" and item["item_id"] in file_spots:
            done.setdefault(item["part"], set()).add(item["item_id"])
    cursor.execute(f"""SELECT part, summary FROM passage_parts WHERE status = 'fini' AND passage_id IN ({_in(ids)})""",
                   tuple(ids))
    parts = [{"part": row["part"], "summary": _json(row["summary"])} for row in cursor.fetchall()]
    service_items = [item for item in items if item["item_type"] == "service"]
    registered_ids = set(read_registered(cursor, [item["item_id"] for item in service_items]))
    for item in service_items:
        item["au_registre"] = item["item_id"] in registered_ids
    added = [item["item_id"] for item in service_items if item["action"] == "ajout"] or [0]
    cursor.execute(f"""SELECT (SELECT MIN(s.category) FROM poi_service ps JOIN services s ON s.id = ps.service_id
                               WHERE ps.poi_id = p.id) AS categorie
                       FROM poi p WHERE p.id IN ({_in(added)})""", tuple(added))
    categories = [row["categorie"] for row in cursor.fetchall()]
    pepite_ids = [item["item_id"] for item in items if item["item_type"] == "pepite" and item["action"] == "ajout"] or [0]
    cursor.execute(f"SELECT nom, categorie FROM pepites WHERE id IN ({_in(pepite_ids)})", tuple(pepite_ids))
    pepites = cursor.fetchall()
    cursor.execute(f"""SELECT called_at, engine, cost_usd, status, input_tokens, output_tokens, cache_read_tokens,
                              cache_write_tokens, web_searches, duration_ms
                       FROM llm_calls WHERE passage_id IN ({_in(ids)})""", tuple(ids))
    calls = cursor.fetchall()
    hidden_ids = spots_review.hidden_spot_ids(connection, cursor, paris_today())
    return {
        "fichier": {"passage_id": file["passage_id"], "ville": file["ville"], "lu_le": to_paris(file["lu_le"])},
        "cout": call_totals(calls),
        "spots": funnel(spots, done, hidden_ids),
        "spots_proposes": offered_spots(spots, hidden_ids),
        "services": {"par_origine": services_by_origin(passages, parts, service_items),
                     "par_type": services_by_type(categories),
                     "sirene": registry_found(parts, service_items)},
        "pepites": pepites_by_category(pepites),
    }


def _json(value):
    """Le bilan d'une partie (colonne JSON) en dictionnaire : le connecteur le rend parfois en texte."""
    if isinstance(value, (bytes, str)):
        return json.loads(value)
    return value or {}


def get_found(passage_id: str | None = None) -> dict | None:
    """
    La vue « Ce qu'ils ont trouvé » pour un fichier (le plus récent sans passage_id), avec la liste des fichiers à
    choisir. None si le fichier demandé n'existe pas.
    """
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        file = find_file(cursor, passage_id)
        if file is None:
            return None
        return {"fichiers": list_files(cursor), **read_found(connection, cursor, file)}
    finally:
        MySQLUtils.disconnect(connection)
