"""
La source des pharmacies : le registre FINESS de l'État (carte #194).

LE FICHIER
L'ancien fichier CSV de FINESS est arrêté depuis mai 2026. Le registre est publié depuis juillet 2026 sous le nom
« FINESS - Structures » sur data.gouv.fr (Licence Ouverte v2.0) : un JSON compressé de toute la France, refait chaque
jour. Son adresse change chaque jour (la date est dans le nom) : on la demande d'abord à l'API de data.gouv.fr.

LE LIRE EN FLUX
Le fichier pèse 52 Mo compressé mais 767 Mo une fois ouvert : lu d'un seul bloc, il prenait 4,5 Go de mémoire
(essai du 14 novembre 2026). ijson le lit structure par structure, sans jamais tout garder : on ne retient que les
pharmacies, environ 24 000 petites entrées.

OÙ SONT LES PHARMACIES
Le fichier liste des entités juridiques (« pmej »), chacune avec ses établissements (« ege »). Une pharmacie
est un établissement de catégorie 620.

UN SEUL TÉLÉCHARGEMENT PAR JOUR
Le fichier n'est refait qu'une fois par nuit, mais chaque passage le retéléchargeait : environ 260 fois le
30 novembre 2026. Ce jour-là, de 11 h 27 à 13 h 49, data.gouv.fr a donné l'adresse d'un fichier déjà supprimé (404),
et neuf villes sont tombées en échec alors que le fichier du jour avait été lu à 10 h 58.
Désormais, les pharmacies lues sont gardées sur le disque dans un fichier daté du jour (storage/finess/) : les
passages suivants de la journée le relisent sans rien demander à data.gouv.fr. Le premier passage du lendemain
télécharge le nouveau fichier et efface celui de la veille.
"""
import gzip
import json
import os
import tempfile
import threading
from datetime import date
from pathlib import Path

import ijson
import requests

from utils.logger_util import LoggerUtil
from utils.paris_time import paris_today

logger = LoggerUtil.get_logger("etl_pharmacies")

DATASET_URL = "https://www.data.gouv.fr/api/1/datasets/finess-structures-1/"
DAILY_FILE_PREFIX = "finess-structures-journalier"
PHARMACY_CATEGORY = "620"
HEADERS = {"User-Agent": "RandoVanGo-ETL/1.0 (https://github.com/natbediee/randovango)"}
TIMEOUT_SECONDS = 120
CHUNK_BYTES = 1024 * 1024

# Le dossier des pharmacies du jour : storage/ est monté dans les conteneurs (/usr/src/storage) et reste hors git.
CACHE_DIR = Path(__file__).resolve().parents[3] / "storage" / "finess"
CACHE_PREFIX = "pharmacies_"

# Plusieurs fils d'un même programme peuvent demander FINESS en même temps (la file des passages et la relecture du
# jour) : le verrou fait attendre le second, qui trouve alors le fichier du jour au lieu de le télécharger lui aussi.
cache_lock = threading.Lock()


def daily_file_url(dataset: dict) -> str | None:
    """L'adresse du fichier du jour parmi les fichiers du jeu de données (les autres sont les copies mensuelles)."""
    for resource in dataset.get("resources", []):
        if resource.get("title", "").startswith(DAILY_FILE_PREFIX):
            return resource.get("url")
    return None


def pharmacies_of(structure: dict) -> list:
    """Les établissements de catégorie 620 (pharmacies) d'une entité juridique du fichier."""
    return [ege for ege in structure.get("ege") or []
            if ege.get("categorieentiteGeographiqueExercice") == PHARMACY_CATEGORY]


def read_pharmacies_file(compressed_file) -> list:
    """Toutes les pharmacies d'un fichier FINESS compressé, ouvertes ou fermées, lues en flux."""
    pharmacies = []
    with gzip.open(compressed_file) as content:
        for structure in ijson.items(content, "pmej.item"):
            pharmacies.extend(pharmacies_of(structure))
    return pharmacies


def download_pharmacies() -> list | None:
    """
    Les pharmacies du fichier FINESS du jour. None si data.gouv.fr ne répond pas ou si le fichier est illisible :
    le passage s'arrête alors sans rien écrire.
    """
    try:
        dataset = requests.get(DATASET_URL, headers=HEADERS, timeout=TIMEOUT_SECONDS).json()
        url = daily_file_url(dataset)
        if url is None:
            logger.error("[Extract] : aucun fichier FINESS du jour sur data.gouv.fr")
            return None
        # Le fichier est écrit sur le disque, pas gardé en mémoire : ijson le relit ensuite morceau par morceau.
        with tempfile.TemporaryFile() as temporary, requests.get(url, headers=HEADERS, timeout=TIMEOUT_SECONDS,
                                                                 stream=True) as response:
            response.raise_for_status()
            for chunk in response.iter_content(CHUNK_BYTES):
                temporary.write(chunk)
            temporary.seek(0)
            pharmacies = read_pharmacies_file(temporary)
    except (requests.exceptions.RequestException, ValueError, OSError, ijson.JSONError) as error:
        logger.error(f"[Extract] : fichier FINESS illisible : {error}")
        return None
    logger.info(f"[Extract] : {len(pharmacies)} pharmacies lues dans FINESS ({url})")
    return pharmacies


def cache_path(day: date) -> Path:
    """Le fichier des pharmacies lues ce jour-là : storage/finess/pharmacies_2026-11-30.json."""
    return CACHE_DIR / f"{CACHE_PREFIX}{day.isoformat()}.json"


def read_cache(day: date) -> list | None:
    """Les pharmacies déjà lues ce jour-là, ou None si elles ne l'ont pas encore été (ou si le fichier est abîmé)."""
    path = cache_path(day)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        logger.warning(f"[Extract] : pharmacies du jour illisibles sur le disque, nouveau téléchargement : {error}")
        return None


def write_cache(day: date, pharmacies: list) -> None:
    """
    Garde les pharmacies du jour sur le disque et efface celles des jours d'avant. Le fichier est d'abord écrit sous
    un autre nom puis renommé : un autre programme (l'API, la file des passages) ne lit jamais un fichier à moitié écrit.
    Un échec d'écriture est seulement noté : le passage a ses pharmacies, le suivant retéléchargera.
    """
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = cache_path(day)
        temporary = path.with_suffix(".tmp")
        # ijson lit les nombres (les coordonnées) en Decimal, que json ne sait pas écrire : ils deviennent des float.
        temporary.write_text(json.dumps(pharmacies, default=float), encoding="utf-8")
        os.replace(temporary, path)
        for old in CACHE_DIR.glob(f"{CACHE_PREFIX}*.json"):
            if old != path:
                old.unlink()
    except OSError as error:
        logger.warning(f"[Extract] : pharmacies du jour non gardées sur le disque : {error}")


def daily_pharmacies() -> list | None:
    """
    Les pharmacies du fichier FINESS du jour (jour de Paris), téléchargées au plus une fois par jour : relues sur le
    disque si un passage les a déjà lues aujourd'hui, sans rien demander à data.gouv.fr (même s'il donne ce jour-là
    l'adresse d'un fichier supprimé). None si elles n'ont pas encore été lues et que le téléchargement échoue.
    """
    with cache_lock:
        today = paris_today()
        pharmacies = read_cache(today)
        if pharmacies is not None:
            logger.info(f"[Extract] : {len(pharmacies)} pharmacies FINESS déjà lues aujourd'hui")
            return pharmacies
        pharmacies = download_pharmacies()
        if pharmacies is not None:
            write_cache(today, pharmacies)
        return pharmacies
