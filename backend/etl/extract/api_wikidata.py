import requests
import time 

from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("etl_wikidata")

# Délai maximal d'attente de Wikidata, en secondes. Sans délai, un serveur muet ferait attendre l'appel sans fin :
# l'étape OSM de la file des passages resterait figée sur cette ville, et toutes les villes en attente derrière elle.
# Une requête ordinaire répond en 2 à 4 secondes (Le Conquet, Brest, mesuré le 28 novembre 2026) : 30 secondes laissent
# de la marge à un serveur chargé. Au-delà, requests lève une erreur Timeout : la ville reste sans lieux Wikidata
# et le passage continue.
TIMEOUT_SECONDS = 30

def extract_wikidata(city: dict) -> dict:
    """
    Récupère les POI dans un rayon de 5 km autour de la ville, en utilisant des
    agrégations (GROUP BY) pour simplifier les données et obtenir tous les types
    (types) et labels (itemLabel) corrects en une seule ligne par POI.
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}) : le cercle est centré sur sa
    position, jamais cherchée par son nom (deux communes peuvent le porter, issue #443).
    Renvoie None si Wikidata ne répond pas dans le délai TIMEOUT_SECONDS ou répond en erreur.
    """
    logger.info(f"[Extract] : Lancement de l'extraction Wikidata pour : {city['name']} ({city['id']})")
    latitude, longitude = city["latitude"], city["longitude"]

    # --- Requête SPARQL ---
    sparql_query = f"""
        SELECT ?item
            (SAMPLE(?label) AS ?itemLabel)
            (SAMPLE(?desc) AS ?itemDescription)
            (SAMPLE(?coord) AS ?coord)
            (SAMPLE(?image) AS ?image)
            (SAMPLE(?commonsCat) AS ?commonsCat)
            (GROUP_CONCAT(DISTINCT ?baseTypeLabel; separator=", ") AS ?types)
        WHERE {{
          # 1. POI dans un rayon de 5 km autour de la ville (format WKT : longitude d'abord)
          ?item wdt:P625 ?coord .
          SERVICE wikibase:around {{
            ?item wdt:P625 ?loc .
            bd:serviceParam wikibase:center "Point({longitude} {latitude})"^^geo:wktLiteral .
            bd:serviceParam wikibase:radius "5" .
          }}

          # 2. Types visés (incluant les sous-classes)
          VALUES ?baseType {{
            wd:Q570116  # Phare
            wd:Q23397   # Plage
            wd:Q57821   # Fort
            wd:Q839954  # Phare (répétition mais utile pour la robustesse)
            wd:Q4989906 # Site naturel / Géosite (ajouté pour la côte)
            # Église/Chapelle (Q49899) et Ruines (Q44539) retirés : leurs
            # sous-classes (temple, fortification, croix, lavoir, site
            # archéologique...) noyaient les résultats utiles en van life.
          }}
          ?item wdt:P31/wdt:P279* ?baseType .

          # 3. Propriétés Optionnelles
          OPTIONAL {{ ?item wdt:P18 ?image. }}
          OPTIONAL {{ ?item wdt:P373 ?commonsCat. }}
          OPTIONAL {{ ?item schema:description ?desc FILTER(LANG(?desc)="fr") }}

          # 4. Labels robustes avec fallback (pour éviter les valeurs vides)
          OPTIONAL {{ ?item rdfs:label ?lfr FILTER(LANG(?lfr)="fr") }}
          OPTIONAL {{ ?item rdfs:label ?len FILTER(LANG(?len)="en") }}
          BIND( COALESCE(?lfr, ?len, STRAFTER(STR(?item),"entity/")) AS ?label )

          # 5. Service de labels pour les types
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "fr,en".
                                   ?baseType rdfs:label ?baseTypeLabel. }}
        }}
        GROUP BY ?item
        ORDER BY ?itemLabel
        LIMIT 500
    """
    
    wikidata_url = 'https://query.wikidata.org/sparql'
    params = {'query': sparql_query, 'format': 'json'} 
    headers = {'User-Agent': f'MonProjetGeospatial/{city["name"]} (contact@example.com)'}
    
    MAX_RETRIES = 3
    
    # --- Logique de réessai ---
    for attempt in range(MAX_RETRIES):
        try:
            response = requests.get(wikidata_url, params=params, headers=headers, timeout=TIMEOUT_SECONDS)
            response.raise_for_status() 

            data = response.json()
            if not data.get('results', {}).get('bindings'):
                logger.warning(f"[Extract] : La requête a réussi, mais 0 POI a été trouvé autour de {city['name']}.")
                return None
            logger.info(f"[Extract] : Données Wikidata extraites pour {city['name']} ({len(data['results']['bindings'])} POI)")
            return data
            
        except requests.exceptions.HTTPError as e:
            if response.status_code in (500, 502, 503, 504) and attempt < MAX_RETRIES - 1:
                logger.warning(f"[Extract] : Erreur {response.status_code}, tentative de réessai dans 5 secondes ({attempt + 1}/{MAX_RETRIES})...")
                time.sleep(5)
                continue
            # Échec définitif : on logue et on renvoie None plutôt que de lever une
            # exception, pour qu'un échec Wikidata sur une ville ne fasse pas
            # échouer sa partie OSM, dont il est la dernière étape (etl_wikidata.py).
            logger.error(f"[Extract] : Erreur HTTP {response.status_code} pour '{city['name']}', abandon après {attempt + 1} tentative(s) : {e}")
            return None

        except requests.exceptions.Timeout:
            # Pas de nouvel essai : un serveur muet le resterait sans doute, et l'attente totale reste bornée au délai.
            logger.error(f"[Extract] : Wikidata n'a pas répondu en {TIMEOUT_SECONDS} secondes pour '{city['name']}', ville passée sans ses lieux Wikidata")
            return None

        except requests.exceptions.RequestException as e:
            logger.error(f"[Extract] : Erreur de connexion pour '{city['name']}' : {e}")
            return None
        except Exception as e:
            logger.error(f"[Extract] : Erreur de traitement des données pour '{city['name']}' : {e}")
            return None
