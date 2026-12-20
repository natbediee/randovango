"""
L'évaluation de la chaîne des services sur son jeu de cas réels (tests/evaluation, construit par evaluation_set.py).

DEUX FAÇONS D'ÉVALUER
- Hors ligne, gratuite, à chaque changement et dans la CI : les règles d'aujourd'hui sont rejouées sur la trace de
  chaque cas (service_chain.replay_rules). Aucun agent n'est appelé. On mesure ainsi un changement des RÈGLES du code.
- Réelle, payante, à la demande seulement : les communes du jeu sont cherchées à nouveau par les vrais agents, et
  leurs réponses notées de la même façon. C'est la seule qui mesure un changement des CONSIGNES (prompt_version) ou du
  MODÈLE (llm_config). Le coût estimé est annoncé, et rien ne part sans --oui.

CE QUE DEVIENT UN CAS (outcome), comme dans service_store.save_commune
    montre    : le lieu a une page acceptée ou le registre à son nom, sans relecture : le voyageur le voit ;
    relecture : la chaîne n'a pas tranché, un humain le relira (a_relire, alerte du registre) ;
    a_prouver : au rejeu, les règles d'aujourd'hui demanderaient une recherche de preuve, donc un appel payant ;
    absent    : la chaîne ne l'a pas rendu, ou l'a rendu sans aucune preuve, ou le registre dit qu'il est liquidé.

LES MESURES (score)
    accord          : la part des cas où la chaîne a fait ce que l'humain attendait (montré, ou pas montré) ;
    montres_a_tort  : les lieux montrés alors qu'ils ne devaient pas l'être : l'erreur qui coûte le plus au voyageur ;
    faux_verifies   : parmi eux, ceux qui portaient en plus le badge « Vérifié » ;
    oublis          : les lieux à montrer que la chaîne a perdus (La Balise à Plougonvelin) ;
    doutes          : la part des cas laissés à un humain (relecture ou preuve à chercher), à garder entre 10 et 20 % ;
    saison          : parmi les lieux montrés dont on connaît la saison, ceux où la chaîne dit juste.

LANCEMENT, dans le conteneur du backend :
    python -m agents.evaluate_services                       # hors ligne, lit tests/evaluation copié dans /tmp/evaluation
    python -m agents.evaluate_services --reel --commune Plougonvelin          # annonce le coût, ne paie rien
    python -m agents.evaluate_services --reel --commune Plougonvelin --oui    # paie et garde le résultat

DANS LA CHAÎNE DE LIVRAISON (.github/workflows/ci.yml), depuis le dossier backend, sans conteneur :
    python -m agents.evaluate_services --jeu ../tests/evaluation --sortie ../evaluation
La commande échoue (code de sortie 1) quand un seuil de validation n'est pas tenu : la chaîne s'arrête là et aucune
image n'est publiée.
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

from agents import evaluation_set, service_chain
from agents.llm_config import AGENTS, model_of
from agents.llm_service import mesure_passage, new_passage_id
from services import service_store
from utils.db_utils import MySQLUtils

SHOWN, REVIEW, TO_PROVE, ABSENT = "montre", "relecture", "a_prouver", "absent"

# Le seuil de validation : en dessous, tests/unit/agents/test_evaluation_offline.py échoue. Mesuré sur le jeu du
# 29 novembre 2026 (29 cas) : accord 76 %, 1 lieu montré à tort et « Vérifié » (Aux Vieux Gréements, à Ploudalmézeau,
# retiré en supervision le 8 novembre 2026), 1 oubli (La Balise), 17 % de doutes. Le seuil interdit de faire pire ;
# on le relève quand une correction fait mieux.
MIN_AGREEMENT = 0.75
MAX_WRONGLY_SHOWN = 1
MAX_FALSE_VERIFIED = 1

CATEGORIES = {category.key: category for category in evaluation_set.CATEGORIES}
DEFAULT_SET = Path("/tmp/evaluation")
RESULTS_DIR = Path("/usr/src/logs/evaluation")
# Ce que coûtent les trois agents d'une catégorie, en moyenne par passage, sur les passages de ces derniers jours.
COST_DAYS = 30


# --- Ce que devient un cas ---

def find_row(rows: list, name: str) -> dict | None:
    """Le lieu du cas parmi ceux que la chaîne a rendus, ou None."""
    return next((row for row in rows if evaluation_set.same_place(row["nom"], name)), None)


def outcome(category, row: dict | None, commune: str) -> dict:
    """{"resultat", "verifie", "saisonnier"} : ce que la chaîne a fait du lieu, avec les règles de save_commune."""
    if row is None or service_store.is_liquidated(row):
        return {"resultat": ABSENT, "verifie": False, "saisonnier": None}
    accepted = [page for page in row.get("pages") or [] if category.accepts(page, row, commune)]
    if row.get("a_relire") or row.get("alerte_registre"):
        result = REVIEW
    elif accepted or row.get("au_registre"):
        result = SHOWN
    else:
        result = ABSENT
    return {"resultat": result, "verifie": result == SHOWN and service_store.is_verified(row, accepted),
            "saisonnier": bool(row.get("saisonnier"))}


def replay_case(case: dict, trace: dict) -> dict:
    """Un cas rejoué hors ligne : les règles d'aujourd'hui sur sa trace, sans appeler d'agent."""
    category = CATEGORIES[case["categorie"]]
    answer = service_chain.replay_rules(category, trace)
    if any(evaluation_set.same_place(name, case["nom"]) for name in answer["preuve_a_chercher"]):
        return {"resultat": TO_PROVE, "verifie": False, "saisonnier": None}
    return outcome(category, find_row(answer[category.key], case["nom"]), trace["commune"])


# --- Les mesures ---

def is_agreement(expected: dict, result: dict) -> bool:
    """La chaîne a-t-elle fait ce que l'humain attendait ? Un doute n'est pas un accord, mais pas une faute non plus."""
    return (result["resultat"] == SHOWN) == expected["visible"] and result["resultat"] in (SHOWN, ABSENT)


def score(results: list) -> dict:
    """Les mesures d'une évaluation. results : [{"id", "attendu", "obtenu"}]."""
    total = len(results)
    shown_wrongly = [item for item in results if item["obtenu"]["resultat"] == SHOWN and not item["attendu"]["visible"]]
    seasons = [item for item in results if "saisonnier" in item["attendu"] and item["obtenu"]["resultat"] == SHOWN]
    return {
        "cas": total,
        "accord": round(sum(is_agreement(item["attendu"], item["obtenu"]) for item in results) / total, 3) if total else 0,
        "montres_a_tort": [item["id"] for item in shown_wrongly],
        "faux_verifies": [item["id"] for item in shown_wrongly if item["obtenu"]["verifie"]],
        "oublis": [item["id"] for item in results if item["attendu"]["visible"] and item["obtenu"]["resultat"] == ABSENT],
        "doutes": round(sum(item["obtenu"]["resultat"] in (REVIEW, TO_PROVE) for item in results) / total, 3) if total else 0,
        "saison": f"{sum(item['obtenu']['saisonnier'] == item['attendu']['saisonnier'] for item in seasons)} / {len(seasons)}",
    }


def failures(metrics: dict) -> list:
    """Les seuils de validation que l'évaluation ne tient pas, en clair ; une liste vide si tout va bien."""
    problems = []
    if metrics["accord"] < MIN_AGREEMENT:
        problems.append(f"accord {metrics['accord']:.0%}, sous le seuil de {MIN_AGREEMENT:.0%}")
    if len(metrics["montres_a_tort"]) > MAX_WRONGLY_SHOWN:
        problems.append(f"{len(metrics['montres_a_tort'])} lieux montrés à tort, {MAX_WRONGLY_SHOWN} au plus")
    if len(metrics["faux_verifies"]) > MAX_FALSE_VERIFIED:
        problems.append(f"{len(metrics['faux_verifies'])} faux « Vérifié », {MAX_FALSE_VERIFIED} au plus")
    return problems


# --- L'évaluation hors ligne ---

def load_set(directory: Path) -> list:
    """[(cas, trace)] du jeu rangé dans ce dossier."""
    cases = json.loads((directory / "cases.json").read_text())
    return [(case, json.loads((directory / "traces" / case["trace"]).read_text())) for case in cases]


def evaluate_offline(directory: Path) -> dict:
    """Tous les cas du jeu rejoués hors ligne : {"mesures", "cas"}."""
    results = [{"id": case["id"], "attendu": case["attendu"], "obtenu": replay_case(case, trace)}
               for case, trace in load_set(directory)]
    return {"mesures": score(results), "cas": results}


# --- La version de l'agent : ce qu'on évalue ---

def settings() -> dict:
    """
    Le réglage évalué, gardé avec le résultat pour comparer deux réglages : pour chaque catégorie, la version de ses
    consignes, et pour chacun de ses trois agents son niveau, son effort (llm_config.py) et la version exacte de son
    modèle. Le modèle se lit dans le .env ; la chaîne de livraison, qui n'en a pas, le reçoit dans ses variables.
    """
    return {key: {"prompt_version": category.prompt_version,
                  "agents": {agent: {"niveau": AGENTS[agent].niveau, "effort": AGENTS[agent].effort,
                                     "modele": model_of(agent)}
                             for agent in agents_of(category)}}
            for key, category in CATEGORIES.items()}


def prompt_versions() -> str:
    """
    La version des consignes de chaque catégorie en une ligne, « restaurants-13.commerces-4… » : la chaîne de
    livraison l'écrit sur l'image du backend, pour savoir quelles consignes une image porte.
    """
    return ".".join(f"{key}-{category.prompt_version}" for key, category in CATEGORIES.items())


# --- L'évaluation réelle, payante ---


def agents_of(category) -> tuple:
    """Les trois agents d'une catégorie : celui qui cherche, celui qui relit, celui qui prouve."""
    return category.find_agent, category.analyze_agent, category.prove_agent


def estimated_cost(cursor, category) -> float:
    """Le coût moyen, en dollars, d'un passage des trois agents de la catégorie sur une commune, ces derniers jours."""
    agents = agents_of(category)
    cursor.execute(f"""
        SELECT COALESCE(SUM(cost_usd) / NULLIF(COUNT(DISTINCT passage_id), 0), 0) AS moyenne FROM llm_calls
        WHERE agent IN ({", ".join(["%s"] * len(agents))}) AND called_at >= NOW() - INTERVAL %s DAY
    """, (*agents, COST_DAYS))
    return float(cursor.fetchone()["moyenne"] or 0)


def read_city(cursor, commune: str) -> dict | None:
    """La ville de la table cities qui porte ce nom de commune (ou ce nom, pour un passage d'avant le 8 novembre)."""
    cursor.execute("""SELECT id, name, commune, department, latitude, longitude, insee FROM cities
                      WHERE commune = %s OR name = %s ORDER BY name = %s DESC LIMIT 1""", (commune, commune, commune))
    return cursor.fetchone()


def evaluate_real(directory: Path, commune: str, confirmed: bool) -> dict:
    """
    Les cas d'une commune, cherchés à nouveau par les vrais agents. Sans confirmation, seul le coût est annoncé.
    Les réponses ne sont pas enregistrées en base : seule la trace du passage est écrite, comme pour tout passage.
    """
    chosen = [(case, trace) for case, trace in load_set(directory) if trace["commune"] == commune]
    keys = sorted({case["categorie"] for case, _ in chosen})
    with MySQLUtils.open_cursor(dictionary=True) as (_, cursor):
        cost = sum(estimated_cost(cursor, CATEGORIES[key]) for key in keys)
        city = read_city(cursor, commune)
    plan = {"commune": commune, "categories": keys, "cas": len(chosen), "cout_estime_usd": round(cost, 2)}
    if not confirmed or city is None or not chosen:
        return {"plan": plan, "ville_trouvee": city is not None, "lance": False}
    answers = {key: service_chain.search_commune(CATEGORIES[key], city) for key in keys}
    results = [{"id": case["id"], "attendu": case["attendu"],
                "obtenu": outcome(CATEGORIES[case["categorie"]],
                                  find_row(answers[case["categorie"]][case["categorie"]], case["nom"]), commune)}
               for case, _ in chosen]
    return {"plan": plan, "lance": True, "mesures": score(results), "cas": results}


def save_result(result: dict, mode: str, directory: Path | None = None) -> Path:
    """
    Le résultat gardé avec la version des consignes et les modèles évalués, pour comparer deux réglages.
    directory : logs/evaluation dans le conteneur ; un dossier du dépôt dans la chaîne de livraison, qui le garde en
    pièce jointe de son lancement. Sans dossier, celui du conteneur.
    """
    directory = directory or RESULTS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{datetime.now():%Y%m%d_%H%M%S}_{mode}.json"
    path.write_text(json.dumps({**result, "reglage": settings()}, ensure_ascii=False, indent=1))
    return path


def main() -> None:
    """
    Lance l'évaluation demandée. Quand un seuil de validation n'est pas tenu, la commande s'arrête avec le code de
    sortie 1 : c'est ce que lit la chaîne de livraison pour s'arrêter.
    """
    parser = argparse.ArgumentParser(description="Évalue la chaîne des services sur son jeu de cas réels")
    parser.add_argument("--jeu", type=Path, default=DEFAULT_SET, help="Le dossier du jeu (cases.json et traces/)")
    parser.add_argument("--reel", action="store_true", help="Appelle les vrais agents (payant) au lieu du rejeu")
    parser.add_argument("--commune", help="Avec --reel : la commune du jeu à chercher à nouveau (le nom du passage)")
    parser.add_argument("--oui", action="store_true", help="Avec --reel : confirme la dépense annoncée")
    parser.add_argument("--sortie", type=Path, help="Le dossier où garder le résultat (logs/evaluation par défaut)")
    args = parser.parse_args()
    if args.reel and not args.commune:
        parser.error("--reel demande --commune : on n'évalue en payant qu'une petite partie du jeu")
    result = evaluate_real(args.jeu, args.commune, args.oui) if args.reel else evaluate_offline(args.jeu)
    if result.get("lance") is False:
        print(json.dumps(result, ensure_ascii=False))
        print("Rien n'a été payé. Relancer avec --oui pour confirmer la dépense.")
        return
    path = save_result(result, "reel" if args.reel else "hors_ligne", args.sortie)
    problems = failures(result["mesures"])
    print(json.dumps({"mesures": result["mesures"], "seuils_non_tenus": problems, "resultat": str(path)},
                     ensure_ascii=False))
    if problems:
        raise SystemExit(1)


if __name__ == "__main__":
    # Une évaluation réelle est un passage : tous ses appels portent le même identifiant dans llm_calls.
    with mesure_passage(new_passage_id()):
        main()
