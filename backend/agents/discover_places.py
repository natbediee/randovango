"""
Découverte des lieux qui valent le détour autour d'une ville : sites naturels,
points de vue, plages, monuments, patrimoine, et les grands lieux à l'abri ouverts
toute l'année (musée, aquarium) pour les jours de pluie. Les pépites de Vany « en toute saison ».

UNE TRANSFORMATION POST-CHARGEMENT, comme harmonize_spots.py
Les lieux en accès libre ne changent pas : on les cherche une fois par ville, à son
import par l'ETL (etl_pipeline.py), une fois ses POI chargés, ou par le rattrapage
pour les villes déjà en base. Aucun utilisateur n'attend. La recherche est refaite
au bout d'un an (pepite_service.SEARCH_FRESH_DAYS), pour en trouver de nouveaux.
L'agenda du séjour (événements, marchés...) est l'affaire de find_pepites.py.

C'est services/pepite_service.py qui décide quand l'appeler (zone déjà couverte ou
non) et ce qu'on fait de ses réponses (position, stockage) ; les champs et le
contrôle des idées sont communs aux deux agents (pepite_common.py).

UTILISATION (dans le conteneur backend, depuis /usr/src/app) :
    python -m agents.discover_places --city 2                 # une ville, par son numéro (cities.id)
    python -m agents.discover_places --rattrapage --limit 3   # villes qui n'en ont pas encore
"""
import argparse

from agents.llm_service import mesure_passage, new_passage_id
from agents.pepite_common import COMMON_RULES, known_ideas_lines, pepite_schema, run_search, search_header
from services import pepite_service
from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("agent_pepites")

# Version des consignes. À AUGMENTER À CHAQUE MODIFICATION DU PROMPT (ou de COMMON_RULES).
#   8 : création, à partir de find_pepites.py version 7, qui cherchait lieux et agenda ensemble
#   9 : thèmes de chaque lieu (pepite_common.THEMES)
#  10 : les grands lieux à l'abri ouverts toute l'année (musée, aquarium), pour les jours de pluie ;
#       un édifice à l'intérieur fermé se visite dehors (le 15 novembre 2026 à Plougonvelin, un
#       dimanche de pluie, Vany ne proposait que des églises, dont Sainte-Croix, fermée pour travaux)
#  11 : au plus 10 lieux, sans compléter pour atteindre le compte ; pas de petit patrimoine courant proposé seul ;
#       le message dit quand la zone est déjà couverte (le 29 novembre 2026, au Conquet, la recherche en version 10
#       rendait encore 10 lieux, dont une pompe, un cadran solaire et un lavoir, notés 7)
PLACES_PROMPT_VERSION = 11

# Version des consignes à partir de laquelle une recherche couvre sa zone (pepite_service.covering_version) : une
# zone cherchée avec une version plus ancienne est cherchée de nouveau. La version 11 rend seulement l'agent plus
# exigeant : les 226 zones déjà cherchées en version 10 restent couvertes, au lieu d'être recherchées pour environ
# 230 $ en équivalent API (relevé du 17 décembre 2026).
PLACES_COVERAGE_VERSION = 10

MAX_PROPOSALS = 10
# Une zone est « déjà couverte » quand on y connaît déjà au moins autant de lieux qu'une recherche peut en rendre.
COVERED_ZONE_MIN_KNOWN = MAX_PROPOSALS
# Dans une zone déjà couverte, un nouveau lieu doit avoir au moins cette note (le seuil habituel est
# pepite_service.NOTE_MIN, 7) : ce qui manque encore doit valoir le détour à lui seul. Au Conquet, les 9 nouveaux
# lieux de la recherche du 29 novembre 2026 avaient tous 7.
COVERED_ZONE_NOTE_MIN = 8
CATEGORIES = ["lieu", "point_de_vue"]

SYSTEM_PROMPT = f"""Tu repères pour les voyageurs de Randovango, une application de randonnée en van,
les lieux qui valent le détour autour d'une commune : ce qu'un habitant du coin conseillerait à un ami
de passage, en toute saison.

## Ce qu'on cherche
Des lieux en accès libre, qui ne dépendent ni d'une date ni d'horaires d'ouverture : site naturel,
point de vue (au coucher du soleil par exemple), plage remarquable, phare, monument, patrimoine
(chapelle, calvaire, menhir, fort), village ou port de caractère. Les pépites auxquelles on ne pense
pas sont bienvenues, si elles valent le détour à elles seules. Le petit patrimoine courant (pompe,
lavoir, cadran solaire, borne, puits, croix) ne se propose pas seul : cite-le au plus dans la
description du lieu qui l'abrite. Les lieux remarquables sur le parcours des randonnées de la commune
sont bienvenus aussi : ils seront conseillés à faire en chemin.
Au plus {MAX_PROPOSALS} lieux. Ne complète pas pour atteindre ce nombre : dans une zone déjà bien
connue, en rendre moins, voire aucun, est une bonne réponse. Pas d'événement, de marché, de producteur ni d'activité : une autre
recherche s'en charge, aux dates du séjour. Pas d'ordinaire (parking, plage quelconque).

## Les lieux à l'abri, pour les jours de pluie
Sous la pluie, il ne reste que les lieux à l'abri : sans eux, le voyageur n'aurait que des églises.
Ajoute donc les grands lieux à l'abri OUVERTS TOUTE L'ANNÉE : musée, aquarium, écomusée, centre
d'interprétation, maison du patrimoine. Un lieu ouvert seulement en saison n'en fait pas partie.
Pour eux : permanent = true, exterieur = false, creneau = "journee", avec leurs jours d'ouverture
et leurs horaires.
Un édifice dont l'intérieur est fermé (travaux, fermé au public) ne se visite que dehors :
exterieur = true.

{COMMON_RULES}"""


def is_covered_zone(known_names: list) -> bool:
    """La zone est-elle déjà couverte ? On y connaît déjà au moins autant de lieux qu'une recherche peut en rendre."""
    return len(known_names) >= COVERED_ZONE_MIN_KNOWN


def build_user_message(zone: dict, known_names: list) -> str:
    """Le centre de la recherche, les randos de la commune et les lieux déjà connus."""
    lines = search_header(zone)
    if is_covered_zone(known_names):
        # Sans cette ligne, l'agent cherchait à rendre 10 lieux même là où l'essentiel est déjà connu.
        lines.append(f"ZONE DÉJÀ COUVERTE : {len(known_names)} lieux déjà connus (liste plus bas). Ne rends que les"
                     " lieux de premier plan qui manquent encore ; aucun s'il n'en manque pas.")
    lines.append("RANDONNÉES (les lieux sur leur parcours sont bienvenus) :")
    lines += [f"- {name}" for name in zone.get("trip_hikes") or []] or ["(aucune)"]
    return "\n".join(lines + known_ideas_lines(known_names))


def keep_major_places(ideas: list, known_names: list) -> list:
    """
    Dans une zone déjà couverte, ne garde que les lieux notés au moins COVERED_ZONE_NOTE_MIN : ce qui manque encore
    doit valoir le détour à lui seul. Dans une zone neuve, tout est gardé (le seuil habituel est déjà passé).
    C'est une garantie du code, au cas où l'agent noterait 7 un lieu mineur malgré ses consignes.
    """
    if not is_covered_zone(known_names):
        return ideas
    kept = [idea for idea in ideas if idea["note"] >= COVERED_ZONE_NOTE_MIN]
    dropped = [idea["nom"] for idea in ideas if idea["note"] < COVERED_ZONE_NOTE_MIN]
    if dropped:
        logger.info(f"[pépites] zone déjà couverte, écartés (note sous {COVERED_ZONE_NOTE_MIN}) : {', '.join(dropped)}")
    return kept


def search_places(zone: dict, known_names: list) -> tuple:
    """
    Cherche les lieux d'une zone. Renvoie (idées valides, modèle, version du prompt).
    Dans une zone déjà couverte, seuls les lieux qui valent le détour à eux seuls sont gardés (keep_major_places).
    Lève LLMUnavailable si l'agent n'a pas pu répondre.
    """
    ideas, model = run_search(f"lieux {zone.get('city_name')}", SYSTEM_PROMPT,
                              build_user_message(zone, known_names),
                              pepite_schema(CATEGORIES, MAX_PROPOSALS), agent="discover_places", permanent_only=True)
    return keep_major_places(ideas, known_names), model, PLACES_PROMPT_VERSION


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # Le numéro de la ville, pas son nom : deux communes peuvent porter le même (Beaumont, issue #443).
    parser.add_argument("--city", type=int, help="Numéro d'une ville (cities.id)")
    parser.add_argument("--rattrapage", action="store_true", help="Toutes les villes qui n'ont pas encore de lieux")
    parser.add_argument("--limit", type=int, help="Avec --rattrapage : nombre maximal de recherches")
    args = parser.parse_args()
    if args.rattrapage:
        pepite_service.search_missing_places(limit=args.limit)
    elif args.city:
        pepite_service.search_city_places(args.city)
    else:
        parser.error("indiquer --city ou --rattrapage")


if __name__ == "__main__":
    # Un lancement en ligne de commande est un passage : tous ses appels d'agents portent le même identifiant dans
    # llm_calls (issue #276), et on sait ce qu'il a coûté. Il n'a pas de ligne dans la table passages.
    with mesure_passage(new_passage_id()):
        main()
