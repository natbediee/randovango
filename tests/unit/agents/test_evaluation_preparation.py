"""
Tests de préparation sur le jeu d'évaluation de la chaîne des services : pour chaque passage du jeu, ce que l'agent
reçoit (le message, le registre, les zones d'une grande ville) est conforme, et chaque lieu rendu porte ce que les
règles lisent. Aucun agent n'est appelé : on construit ce qui lui serait envoyé, sans l'envoyer.
"""
import json
from functools import cache
from pathlib import Path

from agents import evaluation_set, service_chain
from utils.geo_utils import haversine_distance_km

DATA_DIR = Path(__file__).resolve().parents[2] / "evaluation"
CATEGORIES = {category.key: category for category in evaluation_set.CATEGORIES}


@cache
def _passages() -> list:
    """[(catégorie, trace)] : chaque passage du jeu une seule fois."""
    cases = json.loads((DATA_DIR / "cases.json").read_text())
    paths = sorted({(case["categorie"], case["trace"]) for case in cases})
    return [(CATEGORIES[key], json.loads((DATA_DIR / "traces" / path).read_text())) for key, path in paths]


def _city(trace: dict) -> dict:
    """La ville telle que la chaîne la reçoit, réduite à ce que le message lit."""
    return {"name": trace["commune"], "commune": trace["commune"], "department": "Finistère"}


def test_the_message_names_the_commune_and_carries_the_register():
    """Le message de chaque passage nomme la commune et porte le registre tel que l'agent doit le lire."""
    for category, trace in _passages():
        register = service_chain.register_for_agent(category, trace["registre"])
        message = service_chain.build_message(_city(trace), register)
        assert message.startswith(f"COMMUNE : {trace['commune']}, Finistère"), trace["commune"]
        assert json.loads(message.split("REGISTRE : ", 1)[1]) == register, trace["commune"]


def test_the_agent_never_reads_the_positions_of_the_register():
    """L'agent ne lit jamais les positions du registre : le code les garde pour lui (preuves, zones)."""
    for category, trace in _passages():
        register = service_chain.register_for_agent(category, trace["registre"])
        assert all("position" not in line for lines in register.values() for line in lines), trace["commune"]


def test_a_commune_searched_whole_gets_its_whole_register():
    """Une commune cherchée d'un bloc reçoit tout son registre, sans perdre une ligne (Plougonvelin, Le Conquet)."""
    for category, trace in _passages():
        if trace.get("zones"):
            continue
        register = service_chain.register_for_agent(category, trace["registre"])
        assert {kind: len(lines) for kind, lines in register.items()} == \
               {kind: len(lines) for kind, lines in trace["registre"].items()}, trace["commune"]
        assert not service_chain.is_big_city(category, trace["registre"]), trace["commune"]


def test_a_big_city_is_searched_by_zones():
    """Une ville au registre trop long pour une seule recherche est cherchée par zones (Douarnenez, 124 restaurants actifs)."""
    zoned = [(category, trace) for category, trace in _passages() if trace.get("zones")]
    assert zoned, "le jeu doit garder au moins un passage par zones"
    for category, trace in zoned:
        assert service_chain.is_big_city(category, trace["registre"]), trace["commune"]


def _without_position(line: dict) -> str:
    """Une ligne du registre sans sa position, écrite en texte pour la comparer à une autre."""
    return json.dumps({key: value for key, value in line.items() if key != "position"}, sort_keys=True, ensure_ascii=False)


def test_each_zone_reads_only_the_nearby_lines_of_its_activity():
    """Chaque zone ne lit que les lignes proches de son repère, de l'activité de la catégorie, et pas plus de ZONE_LINES."""
    for category, trace in _passages():
        for part in trace.get("zones") or []:
            zone = part["zone"]
            # Une enseigne peut être inscrite à plusieurs adresses : on compare des lignes entières, pas des noms.
            nearby = {_without_position(line) for line in trace["registre"]["actifs"]
                      if line.get("position") and line.get("activite", "").startswith(category.zone_activity)
                      and haversine_distance_km(zone["latitude"], zone["longitude"], *line["position"]) <= service_chain.ZONE_KM}
            register = service_chain.register_for_agent(category, trace["registre"], zone)
            assert {_without_position(line) for line in register["actifs"]} <= nearby, zone["repere"]
            assert len(register["actifs"]) <= service_chain.ZONE_LINES, zone["repere"]


def test_every_place_returned_carries_what_the_rules_read():
    """Chaque lieu rendu porte son nom et ses pages contrôlées, ce que les règles du rejeu lisent."""
    for _, trace in _passages():
        for row in trace["final"]:
            assert row["nom"], trace["commune"]
            assert all("url" in page and "verdict" in page for page in row["pages"]), row["nom"]
