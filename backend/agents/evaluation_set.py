"""
Le jeu d'évaluation de la chaîne des services : des cas réels, chacun avec la réponse qu'on attend de l'agent.

POURQUOI
Une règle ou des consignes changées peuvent améliorer l'agent sur une commune et le dégrader sur une autre. Pour le
savoir avant une livraison, on rejoue l'agent sur des cas déjà tranchés par un humain et on compte les accords.

D'OÙ VIENNENT LES CAS
- Les cas terrain (tests/evaluation/terrain.json) : des lieux du Conquet et de Plougonvelin que l'administratrice
  connaît sur place. Écrits à la main, ils passent avant tout le reste.
- Les décisions de la supervision (table decisions) sur un service trouvé par la chaîne : « retirer » dit que le lieu ne
  devait pas être montré, « valider_pepite » ou « garder » qu'il devait l'être, « valider_saison » qu'il est saisonnier.
  Une note de pertinence (decisions.pertinence) est gardée avec le cas quand elle existe.

CE QUE CONTIENT UN CAS
L'entrée de l'agent est le fichier du passage (la trace) qui a trouvé ou écarté le lieu : le registre, les lieux rendus,
les preuves. Il est copié dans le jeu, sans les réponses brutes des recherches, trop lourdes et inutiles au rejeu
(service_chain.replay_rules ne les lit pas). La réponse attendue tient en deux champs : « visible » (le voyageur doit-il
voir ce lieu ?) et, si on la connaît, « saisonnier ». Aucune donnée personnelle : ni l'auteur de la décision, ni ses notes.

LANCEMENT, dans le conteneur du backend, qui lit la base et les traces des passages (logs/ y est monté, tests/ non) :
    docker cp tests/evaluation/terrain.json fastapi_backend:/tmp/terrain.json
    docker exec fastapi_backend sh -c "rm -rf /tmp/evaluation && python -m agents.evaluation_set --terrain /tmp/terrain.json --sortie /tmp/evaluation"
    rm -r tests/evaluation/traces        # une trace qui ne sert plus à aucun cas ne doit pas rester
    docker cp fastapi_backend:/tmp/evaluation/. tests/evaluation/
Aucun agent n'est appelé. Le dossier tests/evaluation/ n'est pas sous un dossier « data » : le .gitignore l'écarterait.
"""
import argparse
import json
import re
from pathlib import Path

from agents.find_commerces import COMMERCES
from agents.find_laveries import LAVERIES
from agents.find_restaurants import RESTAURANTS
from agents.find_supermarches import SUPERMARCHES
from services import service_store
from utils.db_utils import MySQLUtils

CATEGORIES = (RESTAURANTS, COMMERCES, SUPERMARCHES, LAVERIES)

# Les décisions qui disent si le lieu devait être montré. Corriger un nom, un lien ou la fiche, c'est dire que le lieu
# existe : il devait être montré.
SHOWN = ("valider_pepite", "garder", "modifier_fiche", "autre_lien", "autre_maps", "autre_nom", "renommer",
         "valider_lien", "valider_lien_nom", "valider_saison", "pas_saisonnier")
HIDDEN = ("retirer",)
# Les décisions sur la saison.
SEASON = {"valider_saison": True, "pas_saisonnier": False}
# Les décisions écartées : « fusionner » juge le rapprochement avec un lieu d'une autre source, pas la chaîne, et
# « sans_suite » est prise par une règle, pas par un humain.

# Les clés lourdes d'une trace que le rejeu ne lit pas : les réponses brutes des recherches, du contrôle et de l'analyste.
HEAVY_KEYS = ("recherches", "controle", "analyse")
RULE_AUTHOR = "règle automatique"


# --- La réponse attendue ---

def expected_from_decisions(decisions: list) -> dict | None:
    """
    La réponse attendue pour un lieu, d'après ses décisions rangées de la plus ancienne à la plus récente : la dernière
    qui dit s'il devait être montré l'emporte (Boucherie Chez Sylvain, retirée puis remise le 14 novembre 2026).
    None si aucune décision ne le dit.
    """
    visible, seasonal = None, None
    for decision in decisions:
        if decision in SHOWN:
            visible = True
        elif decision in HIDDEN:
            visible = False
        if decision in SEASON:
            seasonal = SEASON[decision]
    if visible is None:
        return None
    expected = {"visible": visible}
    if seasonal is not None:
        expected["saisonnier"] = seasonal
    return expected


# --- Retrouver le lieu dans les traces ---

def same_place(first: str, second: str) -> bool:
    """Deux noms du même lieu : à l'espace près (« Ti Madeo »), ou sans le mot qui dit ce qu'il est (« Crêperie Riboul »)."""
    return (service_store.compact_name(first) == service_store.compact_name(second)
            or service_store.place_key(first) == service_store.place_key(second))


def postcode(address: str | None) -> str | None:
    """Le code postal d'une adresse (« 29217 »), None s'il n'y en a pas (« Centre-ville, Plougonvelin »)."""
    found = re.search(r"\b\d{5}\b", address or "")
    return found.group(0) if found else None


def same_town(trace: dict, row: dict, address: str | None) -> bool:
    """
    Le lieu de la trace est-il dans la commune du service en base ? Par le code postal quand les deux adresses en ont
    un, sinon par le nom du passage dans l'adresse en base. La Marina retirée au Trez Hir (29217 Plougonvelin) n'est
    ni celle de Cherbourg-en-Cotentin, ni celle d'Arzon, dont l'adresse n'a pas de code postal.
    Sans adresse en base (cas terrain), rien n'est vérifié : la commune du passage est déjà la bonne.
    """
    if not address:
        return True
    code, row_code = postcode(address), postcode(row.get("adresse"))
    if code and row_code:
        return code == row_code
    return service_store.name_key(trace["commune"]) in service_store.name_key(address)


def place_in_trace(trace: dict, name: str, address: str | None = None) -> str | None:
    """« final » si le lieu est parmi ceux que la chaîne a rendus, « ecartes » s'il a été écarté, None s'il n'y est pas."""
    for part in ("final", "ecartes"):
        if any(same_place(row["nom"], name) and same_town(trace, row, address) for row in trace.get(part) or []):
            return part
    return None


def trace_stamp(file_name: str) -> str:
    """La date d'un fichier de passage, lue dans son nom : « Plougonvelin_20261113_090953.json » → « 20261113_090953 »."""
    return "_".join(Path(file_name).stem.rsplit("_", 2)[-2:])


def choose_trace(traces: list, name: str, address: str | None = None, before: str | None = None) -> tuple | None:
    """
    (nom du fichier, trace) du passage qui a rendu ou écarté le lieu : le plus récent d'avant la décision, sinon le plus
    récent. traces : [(nom du fichier, trace)].
    """
    seen = sorted(((file, trace) for file, trace in traces if place_in_trace(trace, name, address)),
                  key=lambda item: trace_stamp(item[0]))
    earlier = [item for item in seen if before is None or trace_stamp(item[0]) <= before]
    return (earlier or seen or [None])[-1]


def latest_trace_of(traces: list, passage: str) -> tuple | None:
    """
    (nom du fichier, trace) du dernier passage qui porte ce nom. Un cas terrain le prend même si le lieu n'y est pas :
    un lieu que la chaîne a laissé tomber en route (La Vinotière, « pas un restaurant » pour l'analyste) n'est ni parmi
    les lieux rendus ni parmi les écartés, et c'est justement la bonne réponse.
    """
    mine = sorted(((file, trace) for file, trace in traces if trace["commune"] == passage),
                  key=lambda item: trace_stamp(item[0]))
    return mine[-1] if mine else None


def trace_path(category: str, file_name: str) -> str:
    """
    Le chemin d'une trace dans le jeu, sans accent ni espace : « restaurants/ploudalmezeau_20261107_102124.json ».
    macOS et Linux n'écrivent pas pareil un « é » dans un nom de fichier, et git verrait deux fichiers.
    """
    town, stamp = Path(file_name).stem.rsplit("_", 2)[0], trace_stamp(file_name)
    return f"{category}/{service_store.name_key(town).replace(' ', '_')}_{stamp}.json"


def trim_trace(trace: dict) -> dict:
    """La trace sans les réponses brutes (HEAVY_KEYS), dans chaque zone aussi : ce que le rejeu lit, rien de plus."""
    trimmed = {key: value for key, value in trace.items() if key not in HEAVY_KEYS}
    if trimmed.get("zones"):
        trimmed["zones"] = [{key: value for key, value in zone.items() if key not in HEAVY_KEYS} for zone in trimmed["zones"]]
    return trimmed


# --- Les cas ---

def case_id(category: str, commune: str, name: str) -> str:
    """Un identifiant lisible et stable : « restaurants/le_conquet/ar_dagenta »."""
    return "/".join(service_store.name_key(part).replace(" ", "_") for part in (category, commune, name))


def make_case(category: str, commune: str, found: tuple, name: str, expected: dict, source: dict,
              address: str | None = None) -> dict:
    """Un cas du jeu : où trouver l'entrée de l'agent, ce que la chaîne en avait fait, et la réponse attendue."""
    file_name, trace = found
    return {"id": case_id(category, commune, name), "categorie": category, "commune": commune, "nom": name,
            "trace": trace_path(category, file_name), "version_consignes": trace.get("version"),
            "vu_dans": place_in_trace(trace, name, address), "attendu": expected, "source": source}


def place_of(case: dict) -> tuple:
    """(catégorie, nom compact) : deux cas sur le même lieu, même sous deux noms de passage (Lochrist, Le Conquet)."""
    return case["categorie"], service_store.compact_name(case["nom"])


def terrain_cases(terrain: list, traces: dict) -> tuple:
    """
    (cas, passages introuvables) des cas terrain. traces : {catégorie : [(nom du fichier, trace)]}.
    « passage » est le nom que porte le fichier, quand il n'est pas celui de la commune : le dernier passage des
    restaurants du Conquet, le 6 novembre 2026, porte celui de Lochrist, la ville de départ (avant le 8 novembre).
    """
    cases, missing = [], []
    for item in terrain:
        found = latest_trace_of(traces.get(item["categorie"], []), item.get("passage", item["commune"]))
        if found is None:
            missing.append(item["nom"])
            continue
        source = {"type": "terrain", "raison": item["raison"]}
        cases.append(make_case(item["categorie"], item["commune"], found, item["nom"], item["attendu"], source))
    return cases, missing


def decision_cases(places: list, traces: dict, known: set) -> tuple:
    """
    (cas, lieux introuvables) tirés des décisions. places : [{"categorie", "nom", "adresse", "decisions",
    "derniere_date", "ids", "pertinence"}], un par lieu. known : les lieux déjà pris par un cas terrain (place_of), qui l'emporte toujours.
    Un lieu qu'aucun passage n'a rendu ni écarté est introuvable (Crêperie Laer-Mor, retirée le 3 novembre 2026 : les
    passages suivants la connaissent comme ancien nom des Boucaniers).
    """
    cases, missing = [], []
    for place in places:
        expected = expected_from_decisions(place["decisions"])
        if expected is None:
            continue
        found = choose_trace(traces.get(place["categorie"], []), place["nom"], place["adresse"], place["derniere_date"])
        if found is None:
            missing.append(place["nom"])
            continue
        source = {"type": "supervision", "decisions": place["ids"], "pertinence": place["pertinence"]}
        case = make_case(place["categorie"], found[1]["commune"], found, place["nom"], expected, source, place["adresse"])
        if place_of(case) not in known:
            known.add(place_of(case))
            cases.append(case)
    return cases, missing


# --- La lecture de la base et des traces ---

def read_places(cursor) -> list:
    """Les services trouvés par la chaîne qu'un humain a tranchés, un par lieu, avec leurs décisions dans l'ordre."""
    sources = {category.source: category.key for category in CATEGORIES}
    cursor.execute(f"""
        SELECT p.id, p.name, p.address, so.name AS source, d.id AS decision_id, d.decision, d.pertinence,
               d.decided_at
        FROM decisions d JOIN poi p ON p.id = d.objet_id JOIN sources so ON so.id = p.source_id
        WHERE d.objet_type = 'poi' AND d.annulee_at IS NULL AND d.decided_by <> %s
          AND so.name IN ({", ".join(["%s"] * len(sources))})
        ORDER BY p.id, d.decided_at, d.id
    """, (RULE_AUTHOR, *sources))
    places = {}
    for row in cursor.fetchall():
        place = places.setdefault(row["id"], {"categorie": sources[row["source"]], "nom": row["name"],
                                              "adresse": row["address"], "decisions": [], "ids": [],
                                              "pertinence": None, "derniere_date": None})
        place["decisions"].append(row["decision"])
        place["ids"].append(row["decision_id"])
        place["pertinence"] = row["pertinence"] or place["pertinence"]
        # Au format des noms de fichiers des passages, pour comparer les deux dates (trace_stamp).
        place["derniere_date"] = row["decided_at"].strftime("%Y%m%d_%H%M%S")
    return list(places.values())


def read_traces(category) -> list:
    """[(nom du fichier, trace)] des passages de la catégorie qui sont allés au bout."""
    traces = []
    for path in sorted(category.trace_dir.glob("*.json")):
        trace = json.loads(path.read_text())
        if trace.get("final") is not None:
            traces.append((path.name, trace))
    return traces


def write_set(cases: list, traces: dict, output: Path) -> None:
    """Le jeu sur le disque : cases.json, et sous traces/ la trace allégée de chaque passage utilisé."""
    by_file = {trace_path(category, file): trace for category, items in traces.items() for file, trace in items}
    for name in sorted({case["trace"] for case in cases}):
        path = output / "traces" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(trim_trace(by_file[name]), ensure_ascii=False, indent=1))
    cases = sorted(cases, key=lambda case: case["id"])
    (output / "cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description="Construit le jeu d'évaluation de la chaîne des services")
    parser.add_argument("--terrain", required=True, help="Le fichier des cas terrain (tests/evaluation/terrain.json)")
    parser.add_argument("--sortie", required=True, help="Le dossier où écrire cases.json et traces/")
    args = parser.parse_args()
    traces = {category.key: read_traces(category) for category in CATEGORIES}
    with MySQLUtils.open_cursor(dictionary=True) as (_, cursor):
        places = read_places(cursor)
    cases, missing = terrain_cases(json.loads(Path(args.terrain).read_text()), traces)
    more, missing_decisions = decision_cases(places, traces, {place_of(case) for case in cases})
    write_set(cases + more, traces, Path(args.sortie))
    print(json.dumps({"cas_terrain": len(cases), "cas_supervision": len(more),
                      "introuvables": missing + missing_decisions}, ensure_ascii=False))


if __name__ == "__main__":
    main()
