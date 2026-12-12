import os
from pathlib import Path

from dotenv import load_dotenv

# Le fichier .env (mots de passe, jetons, réglages) est à la racine du projet,
# deux dossiers au-dessus de ce fichier : utils/ -> backend/ -> racine.
# Dans Docker, c'est /usr/src/.env (voir docker-compose.yml).
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

 # Mapping OSM/Wikidata type -> label lisible (pour affichage front)
SERVICE_CATEGORY_LABEL_MAP = {
    'fuel': 'Station-service',
    'restaurant': 'Restaurant',
    'pharmacy': 'Pharmacie',
    'parking': 'Parking',
    'convenience': 'Supérette',
    'bakery': 'Boulangerie',
    'cafe': 'Café',
    'viewpoint': 'Point de vue',
    'attraction': 'Attraction',
    'beach': 'Plage',
    'drinking_water': "Point d'eau potable",
    'toilets': 'Toilettes',
    'shower': 'Douche publique',
    'sanitary_dump_station': 'Vidange camping-car',
    'waste_disposal': 'Poubelle',
    'shelter': 'Abri',
    'supermarket': 'Supermarché',
    'laundry': 'Laverie',
    'cinema': 'Cinéma',
    'theatre': 'Théâtre',
    'arts_centre': 'Centre culturel',
    'marketplace': 'Marché',
    'museum': 'Musée',
    'gallery': 'Galerie',
    'farm': 'Vente à la ferme',
    'brewery': 'Brasserie',
    # Les catégories de l'agent commerces sans service OSM à elles (8 novembre 2026, commerce_selection_service).
    'butcher': 'Boucherie, poissonnerie, fromagerie',
    'wine': 'Cave',
    'confectionery': 'Gourmandises',
    # Le service par défaut d'un commerce créé par l'agent quand sa catégorie n'a pas de service à elle.
    'shop': 'Commerce',
    'fast_food': 'Restauration rapide',
    'bar': 'Bar',
    'information': 'Office du tourisme',
    # Le patrimoine et les sites (issue #288). Aucun onglet de l'étape 4 ne les montre, mais les pépites de Vany se
    # placent sur ces lieux par leur nom : ils sont nommés plutôt qu'écartés.
    'place_of_worship': 'Lieu de culte',
    'fortification': 'Fortification',
    'archaeological_site': 'Site archéologique',
    'tourist_site': 'Site touristique',
    'lake': 'Lac',
    'fountain': 'Fontaine',
    'artwork': "Œuvre d'art",
    'washing_place': 'Lavoir',
    'wayside_cross': 'Calvaire',
}

# Les valeurs brutes d'OSM ou de Wikidata qui disent la même chose qu'un type déjà nommé : {valeur : type nommé}.
# Les libellés de Wikidata arrivent en français (« lac », « site archéologique ») ; OSM a deux mots pour le lavoir.
SERVICE_TYPE_ALIASES = {
    'monastery': 'place_of_worship',
    'crypt': 'place_of_worship',
    'castle': 'fortification',
    'site archéologique': 'archaeological_site',
    'mégalithes': 'archaeological_site',
    'site touristique': 'tourist_site',
    'lac': 'lake',
    'lavoir': 'washing_place',
    'croix': 'wayside_cross',
    'pub': 'bar',
}

# Quand une case réunit plusieurs valeurs (« site archéologique, fortification » chez Wikidata), le type gardé est le
# premier de cette liste ; à défaut, la première valeur connue dans l'ordre où elle est écrite.
SERVICE_TYPE_PRIORITY = ['fortification', 'archaeological_site', 'tourist_site']

# Mapping label -> type OSM/Wikidata (pour import ou reverse)
SERVICE_LABEL_TO_CATEGORY_MAP = {v: k for k, v in SERVICE_CATEGORY_LABEL_MAP.items()}


def known_service_type(value: str) -> str | None:
    """
    Le type nommé (clé de SERVICE_CATEGORY_LABEL_MAP) d'une seule valeur brute, ou None si on ne sait pas la nommer.
    Les majuscules ne comptent pas : Wikidata écrit « Mégalithes » comme « mégalithes ».
    """
    value = value.strip()
    if value in SERVICE_CATEGORY_LABEL_MAP:
        return value
    return SERVICE_TYPE_ALIASES.get(value.lower())


def service_type(raw_value) -> str | None:
    """
    Le type de service à enregistrer pour une valeur brute d'OSM ou de Wikidata, ou None si on ne sait pas la nommer.
    Une seule valeur par case : « site archéologique, fortification » donne « fortification », « bar;restaurant » donne
    « bar ». Une valeur inconnue (« yes », « hotel ») ne crée pas de type : l'ETL la compte dans son bilan (issue #288).
    """
    if not raw_value:
        return None
    parts = str(raw_value).replace(';', ',').split(',')
    known = [known_service_type(part) for part in parts]
    known = [service for service in known if service]
    if not known:
        return None
    # min garde le premier en cas d'égalité : sans priorité, c'est la première valeur écrite.
    return min(known, key=lambda service: SERVICE_TYPE_PRIORITY.index(service)
               if service in SERVICE_TYPE_PRIORITY else len(SERVICE_TYPE_PRIORITY))

# Mapping service_category DB (raw OSM/Wikidata) -> onglet frontend (étape 4 + bilan).
# Volontairement non mappés (= ignorés, pas de catégorie "Autres" fourre-tout) :
# parking (doublon avec les spots pour dormir de l'étape 3), shelter, waste_disposal
# hors vidange officielle, internet_access, power_supply, pets, etc.
POI_FRONTEND_CATEGORY_MAP = {
    # Eau
    "drinking_water":         "eau",
    "water":                  "eau",
    # Vidange (séparée de l'eau : point dédié, souvent pas au même endroit)
    "sanitary_dump_station":  "vidange",
    # Gasoil
    "fuel":                   "gasoil",
    # Supermarché (séparé du commerce de proximité)
    "supermarket":            "supermarche",
    # Commerce
    "convenience":            "commerce",
    "bakery":                 "commerce",
    "shop":                   "commerce",
    "marketplace":            "commerce",
    "farm":                   "commerce",
    "brewery":                "commerce",
    "butcher":                "commerce",
    "wine":                   "commerce",
    "confectionery":          "commerce",
    # Restauration
    "restaurant":             "restauration",
    # Café, bar : un onglet à part (7 novembre 2026). La restauration ne garde que les endroits où l'on mange ;
    # les cafés sont cherchés par l'agent commerces (agents/find_commerces.py), jamais par celui des restaurants.
    "cafe":                   "cafe",
    # Laverie : un onglet à part. Seules celles que l'agent des laveries a prouvées sont montrées (carte #195).
    "laundry":                "laverie",
    "fast_food":              "restauration",
    # Toilettes (séparée des douches : pas toujours au même endroit)
    "toilets":                "toilettes",
    # Hygiène (douches + baignade/piscine)
    "shower":                 "hygiene",
    "swimming":               "hygiene",
    "swimming_pool":          "hygiene",
    # Culture & Loisirs
    "tourism":                "culture",
    "attraction":             "culture",
    "museum":                 "culture",
    "gallery":                "culture",
    "cinema":                 "culture",
    "theatre":                "culture",
    "arts_centre":            "culture",
    "viewpoint":              "culture",
    "hiking":                 "culture",
    "bicycle":                "culture",
    "climbing":               "culture",
    "watersport":             "culture",
    "canoe":                  "culture",
    "fishing":                "culture",
    "playground":             "culture",
    "beach":                  "culture",
    # Urgences
    "pharmacy":               "urgence",
    "hospital":               "urgence",
    "doctors":                "urgence",
}

 # Mapping service → catégorie (p4n)
SERVICE_CATEGORY_MAP = {
    "Eaux usées": "sanitary_dump_station",
    "Boulangerie": "shop",
    "Monuments à visiter": "tourism",
    "Animaux autorisés": "pets",
    "Eau potable": "drinking_water",
    "Poubelle": "waste_disposal",
    "Toilettes": "toilets",
    "Douches (accès possible)": "shower",
    "Électricité (accès possible)": "power_supply",
    "Accès internet par WiFi": "internet_access",
    "Laverie": "laundry",
    "Baignade possible": "swimming",
    "Aire de jeux": "playground",
    "Eaux noires": "sanitary_dump_station",
    "Internet 3G/4G": "internet_access",
    "Pistes/balades de VTT": "bicycle",
    "Départ de randonnées": "hiking",
    "Point de vue": "viewpoint",
    "Coins de pêche": "fishing",
    "Windsurf/kitesurf (Spots de)": "watersport",
    "Pêche à pied": "fishing",
    "Canoë/kayak (Base de)": "canoe",
    "Dépannage en gaz": "fuel",
    "Station GPL": "fuel",
    "Piscine": "swimming_pool",
    "Escalade (Sites d')": "climbing",
    # Deux services P4N restés sans catégorie jusqu'ici (28 et 4 spots concernés) :
    # ils entraient en base via get_or_create_service_with_category avec category NULL.
    "Lavage pour camping-car": "car_wash",
    "Caravaneige": "caravan_site",
}

# Services p4n qu'on ne veut pas dans Randovango (hors sujet pour des
# randonneurs en van). Ils sont ignorés au chargement (etl/load/load_p4n.py) et
# supprimés de la base existante par le script ponctuel oneshot/clean_spots.py.
EXCLUDED_SERVICES = {
    "Belle balade à moto",
}


def is_excluded_service(service_name: str) -> bool:
    """True si ce service p4n ne doit pas entrer en base."""
    return service_name in EXCLUDED_SERVICES


class ServiceUtil:

    @staticmethod
    def get_or_create_service_with_category(cursor, service_name):
        """
        Insère le service (avec sa catégorie issue du mapping) dans la table services s'il n'existe pas, sinon retourne son id.
        """
        category = SERVICE_CATEGORY_MAP.get(service_name)
        cursor.execute("SELECT id FROM services WHERE name = %s", (service_name,))
        result = cursor.fetchone()
        if result:
            return result[0]
        cursor.execute("INSERT INTO services (name, category) VALUES (%s, %s)", (service_name, category))
        return cursor.lastrowid


    @staticmethod
    def load_env() -> None:
        """Charge les valeurs du fichier .env pour que get_env puisse les lire."""
        load_dotenv(ENV_FILE)

    @staticmethod
    def get_env(var: str, default: str = "") -> str:
        """Valeur d'une variable du .env, ou `default` si elle n'existe pas."""
        return os.getenv(var, default)

