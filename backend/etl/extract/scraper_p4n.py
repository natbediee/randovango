import glob
import os
import shutil
import signal
import subprocess
import time
import pandas as pd
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.chrome.service import Service 
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from utils.logger_util import LoggerUtil
from utils.service_utils import ServiceUtil

from utils.db_utils import p4n_id_exists
from utils.review_utils import STORED_SELECTION, parse_review_date, select_reviews


ServiceUtil.load_env()

logger = LoggerUtil.get_logger("etl_p4n")

# Chemin vers data à la racine du projet (volume Docker)
DATA = Path(__file__).resolve().parents[2] / "data"

# --- CONFIGURATION FIXE ---
CHROME_BINARY_PATH = '/usr/bin/chromium'  # Pour Docker : Chromium Debian
CHROMEDRIVER_PATH = '/usr/bin/chromedriver'      # Pour Docker : chromedriver Debian
BASE_SEARCH_URL = "https://park4night.com/fr/search" 
ZOOM_LEVEL = 15 # Niveau de zoom par défaut pour un affichage local
# ---


# --- Navigateur ---
# Les programmes du navigateur dans le conteneur, et les profils qu'ils laissent dans /tmp. selenium_chrome_profile
# est l'ancien profil fixe, abandonné (issue #333) : il est effacé lui aussi.
BROWSER_PROGRAMS = ("chromium", "chromedriver")
ORPHAN_PARENT = 1   # le processus n° 1 du conteneur (docker-init) recueille les processus dont le parent est mort
LEFTOVER_PROFILES = ("/tmp/org.chromium.Chromium.*", "/tmp/selenium_chrome_profile")


def list_processes() -> list:
    """
    Les processus du conteneur, chacun en dictionnaire : son numéro (pid), celui de son parent (ppid), le nom de son
    programme et sa ligne de commande complète (où se lit le profil d'un Chromium, --user-data-dir=…).
    """
    output = subprocess.run(["ps", "-eo", "pid=,ppid=,comm=,args="], capture_output=True, text=True).stdout
    processes = []
    for line in output.splitlines():
        fields = line.split(None, 3)
        if len(fields) >= 3:
            processes.append({"pid": int(fields[0]), "ppid": int(fields[1]), "name": fields[2],
                              "args": fields[3] if len(fields) == 4 else ""})
    return processes


def orphan_browsers(processes: list) -> set:
    """
    Les numéros des processus de navigateur orphelins : ceux dont le passage a été tué, et tout ce qu'ils ont lancé.
    Un Chrome vivant a pour parent le Python qui le pilote (ou le chromedriver de celui-ci). Quand ce Python est tué
    net, son chromedriver et son Chrome sont rattachés au processus n° 1 du conteneur : c'est à cela qu'on les
    reconnaît (issue #350). Ainsi, une lecture de la source qui démarre ne ferme plus le navigateur d'une
    vérification des spots en cours sur une autre ville (villes 607 et 608, 27 novembre 2026).
    """
    orphans = {process["pid"] for process in processes
               if process["name"] in BROWSER_PROGRAMS and process["ppid"] == ORPHAN_PARENT}
    # Les enfants d'un orphelin (les processus que Chrome lance pour ses pages) partent avec lui. On reparcourt la
    # liste tant qu'on en trouve de nouveaux : un petit-enfant n'est vu qu'une fois son parent ajouté.
    found = True
    while found:
        children = {process["pid"] for process in processes if process["ppid"] in orphans} - orphans
        orphans |= children
        found = bool(children)
    return orphans


def profiles_in_use(processes: list) -> str:
    """Les lignes de commande des processus restés ouverts, mises bout à bout : le profil d'un Chrome vivant y figure."""
    return " ".join(process["args"] for process in processes)


def close_leftover_browsers() -> None:
    """
    Ferme les navigateurs orphelins du conteneur (orphan_browsers) et efface de /tmp les profils que plus aucun
    navigateur n'utilise.
    Un passage coupé net (par exemple quand uvicorn --reload redémarre le backend après un fichier modifié) ne ferme
    pas son Chrome : il garderait sa mémoire jusqu'au redémarrage du conteneur.
    Un navigateur vivant, lui, n'est jamais fermé : depuis la file par étapes, la lecture de la source tourne en même
    temps que la vérification des spots, qui a son propre Chrome. Son profil n'est pas effacé non plus.
    """
    # Hors du conteneur (sur le Mac, par exemple), Chromium n'est pas là : on ne ferme surtout pas le Chrome
    # de l'utilisatrice.
    if not os.path.exists(CHROME_BINARY_PATH):
        return
    processes = list_processes()
    orphans = orphan_browsers(processes)
    for pid in orphans:
        try:
            os.kill(pid, signal.SIGKILL)       # un reste qui ne répond plus est fermé quand même
        except ProcessLookupError:
            pass                               # déjà fermé, avec son parent
    if orphans:
        logger.warning(f"[Extract] : {len(orphans)} processus de navigateur laissés par un passage coupé, fermés.")
    in_use = profiles_in_use([process for process in processes if process["pid"] not in orphans])
    for pattern in LEFTOVER_PROFILES:
        for path in glob.glob(pattern):
            if path not in in_use:
                shutil.rmtree(path, ignore_errors=True)


class BrowserNotStarted(RuntimeError):
    """Le navigateur n'a pas pu démarrer : la source des spots n'a même pas été demandée."""


def create_driver(is_headless: bool = True):
    """
    Crée le navigateur Chromium piloté par Selenium (installé dans le conteneur).
    Lève BrowserNotStarted si Chromium ne démarre pas, pour que l'échec soit dit comme tel.
    """
    options = webdriver.ChromeOptions()
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    # Pas de --user-data-dir : chromedriver donne à chaque navigateur un profil neuf dans /tmp, effacé à sa fermeture.
    # Un profil fixe se partageait entre tous les navigateurs : le 26 novembre 2026, un passage coupé net a laissé
    # son Chrome ouvert sur ce profil, chaque Chrome suivant l'a trouvé pris et s'est fermé aussitôt
    # (197 passages en échec en 35 minutes).
    options.binary_location = CHROME_BINARY_PATH
    if is_headless:
        options.add_argument('--headless')
        logger.info("[Extract] : Mode Headless activé (Sans interface graphique).")
    else:
        logger.info("[Extract] : Mode Visuel activé (Avec interface graphique, pour débogage).")
    try:
        return webdriver.Chrome(service=Service(CHROMEDRIVER_PATH), options=options)
    except WebDriverException as error:
        # Le message de chromedriver seul, sans la pile ni le lien de documentation qu'il ajoute après « ; ».
        reason = (error.msg or type(error).__name__).split(";")[0]
        logger.critical(f"[Extract] : le navigateur ne démarre pas : {reason}")
        raise BrowserNotStarted(f"le navigateur ne démarre pas ({reason})") from error


def dismiss_cookies(driver, wait) -> None:
    """Refuse le bandeau de cookies s'il apparaît (sinon il masque la page)."""
    try:
        consent_button = wait.until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, '.cc-container .cc-btn-reject'))
        )
        driver.execute_script("arguments[0].click();", consent_button)
        wait.until(EC.invisibility_of_element_located((By.CSS_SELECTOR, '.cc-container')))
        logger.info("[Extract] : Cookies gérés.")
    except Exception:
        pass


# --- Extraction des informations complémentaires d'une fiche ---
def extract_description(driver) -> str:
    """
    Description de la fiche : en français si elle existe, sinon dans la première
    autre langue disponible (certaines fiches n'ont qu'une version anglaise ou allemande).
    """
    paragraphs = driver.find_elements(By.CSS_SELECTOR, 'div.place-info-description p[lang]')
    texts = {}
    for p in paragraphs:
        # textContent et non .text : les autres langues sont masquées (d-none), et
        # Selenium renvoie un texte vide pour un élément masqué.
        text = (p.get_attribute('textContent') or '').strip()
        if text:
            texts[p.get_attribute('lang')] = text
    if 'fr' in texts:
        return texts['fr']
    if texts:
        return next(iter(texts.values()))
    return "Description non trouvée"


def extract_details(driver) -> dict:
    """
    Le bloc "détails" de la fiche : des paires titre / valeur, par exemple
    "Ouverture/Fermeture" -> "Pitch open only from may 1st to sep 15th".
    Renvoie {titre: valeur}.
    """
    titles = driver.find_elements(By.CSS_SELECTOR, 'dl.place-info-details dt')
    values = driver.find_elements(By.CSS_SELECTOR, 'dl.place-info-details dd')
    details = {}
    for title, value in zip(titles, values):
        details[title.get_attribute('textContent').strip()] = value.get_attribute('textContent').strip()
    return details


def extract_reviews(driver) -> list:
    """
    Tous les commentaires de la fiche (ils sont tous dans la page, certains masqués).
    Chaque commentaire : identifiant p4n, date, note, texte. L'auteur n'est
    volontairement PAS récupéré (donnée personnelle, inutile pour Randovango).
    """
    reviews = []
    for article in driver.find_elements(By.CSS_SELECTOR, 'ul.place-feedback-list article.place-feedback-article'):
        try:
            date_text = article.find_element(By.CSS_SELECTOR, 'span.caption.text-gray').get_attribute('textContent')
            text = article.find_element(By.CSS_SELECTOR, 'p.place-feedback-article-content').get_attribute('textContent')
        except NoSuchElementException:
            continue
        rating = article.get_attribute('data-review-rating')
        reviews.append({
            'p4n_review_id': article.get_attribute('data-review-id'),
            'review_date': parse_review_date(date_text),
            'rating': int(rating) if rating and rating.isdigit() else None,
            'text': text.strip(),
        })
    return reviews


# --- Fonction d'Extraction des Détails d'un Emplacement ---
def scrape_place_details(driver, url, wait) -> dict:
    logger.info(f"[Extract] : Scraping de l'URL : {url} ---")
    try:
        driver.get(url)
        # --- Extraction du nom du lieu ---
        header_name_element = wait.until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'h1.place-header-name'))
        )
        name = header_name_element.text.strip()

        # --- Extraction des coordonnées ---
        coords_text = "Coordonnées non trouvées"
        try:
            coords_element = driver.find_element(By.XPATH, "//span[contains(text(), '(lat, lng)')]")
            coords_text = coords_element.text.split('(')[0].strip()
        except NoSuchElementException:
            pass

        # --- Extraction du type de lieu ---
        place_type_element = driver.find_element(By.CSS_SELECTOR, 'span.place-specs-type.tag')
        place_type = place_type_element.text.strip()

        # --- Extraction de la note ---
        rating_score = None
        try:
            rating_element = driver.find_element(By.CSS_SELECTOR, 'span.rating-note')
            rating_score = rating_element.text.strip()
        except NoSuchElementException:
            pass

        # --- Extraction de la description (fr, sinon une autre langue) ---
        description_text = extract_description(driver)

        # --- Ouverture, prix et commentaires ---
        details = extract_details(driver)
        all_reviews = extract_reviews(driver)
        # Certaines fiches ont des centaines de commentaires : on n'en garde
        # qu'un échantillon (récents + mauvais + bons, voir utils/review_utils.py).
        reviews = select_reviews(all_reviews, *STORED_SELECTION)

        # --- Extraction des services disponibles ---
        services = []
        try:
            service_elements = driver.find_elements(By.CSS_SELECTOR, 'ul.place-specs-services li img')
            for element in service_elements:
                service_name = element.get_attribute('aria-label')
                if service_name:
                    services.append(service_name)
        except NoSuchElementException:
            services.append("Aucun service listé")
        logger.info(f"[Extract] : Extrait: {name} ({len(reviews)}/{len(all_reviews)} commentaires gardés)")
        result = {
            'URL_fiche': url,
            'Nom_Place': name,
            'Coordonnees': coords_text,
            'Description': description_text,
            'Type_Place': place_type,
            'Note_Avis': rating_score,
            'Services': ', '.join(services),
            'Ouverture': details.get('Ouverture/Fermeture'),
            'Prix_stationnement': details.get('Prix du stationnement'),
            'Prix_services': details.get('Prix des services'),
            'Avis': reviews,
        }
        logger.debug(f"[Extract] : Sortie scrape_place_details: type={type(result)}, keys={list(result.keys())}")
        return result
    except (TimeoutException, NoSuchElementException, StaleElementReferenceException) as e:
        logger.error(f"[Extract] : Erreur lors du scraping de {url}: {type(e).__name__}")
        return {'URL_fiche': url, 'Erreur': f"Impossible de scraper les détails: {type(e).__name__}"}

# --- Fonction Principale de Scraping (MODIFIÉE) ---

def run_p4n_scraper(city: dict, is_headless=True, save_csv=False) -> pd.DataFrame | None:
    """
    Construit l'URL de recherche de la source des spots à la position de la ville,
    scrappe les résultats et sauvegarde en CSV en option.
    `city` : la ville de la table cities ({"id", "name", "latitude", "longitude"}). La recherche part de sa position,
    jamais de son nom : deux communes peuvent le porter (Saint-Aignan, Gironde et Morbihan, issue #443).
    Renvoie None si la page n'a pas pu être lue ;
    lève BrowserNotStarted si le navigateur ne démarre pas (un autre échec, à dire autrement).
    """
    city_name = city["name"]
    latitude, longitude = city["latitude"], city["longitude"]

    # 1. Construction de l'URL de recherche géographique
    search_url = f"{BASE_SEARCH_URL}?lat={latitude}&lng={longitude}&z={ZOOM_LEVEL}"
    logger.info(f"[Extract] : URL de recherche construite : {search_url}")

    driver = None
    scraped_data = []
    try:
        driver = create_driver(is_headless)

        # 2. Accès direct à la page de résultats
        driver.get(search_url)
        wait = WebDriverWait(driver, 40) # 40s pour le chargement initial

        # --- Gestion des Cookies (Reste essentielle) ---
        dismiss_cookies(driver, wait)

        # --- Récupération des Liens de Résultats (ancienne logique robuste) ---
        RESULT_LIST_ID = "searchmap-list-results"
        wait.until(EC.presence_of_element_located((By.ID, RESULT_LIST_ID)))
        links_elements = driver.find_elements(
            By.CSS_SELECTOR,
            f'#{RESULT_LIST_ID} li a[href*="/fr/place/"]'
        )
        base_url = "https://park4night.com"
        n_total = 0
        n_skipped = 0
        n_scraped = 0
        place_urls = []
        for link_element in links_elements:
            href = link_element.get_attribute('href')
            if href:
                url = href if "http" in href else base_url + href
                place_urls.append(url)
        if not place_urls:
            html_path = f"/usr/src/logs/p4n_debug_{city_name.replace(' ', '_')}.html"
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(driver.page_source)
            logger.warning(f"[Extract] : Aucun spot trouvé pour {city_name}. HTML sauvegardé dans {html_path}")
        for url in place_urls:
            n_total += 1
            # Extraire p4n_id depuis l'URL (ex: /fr/place/18293)
            try:
                p4n_id = url.split("/fr/place/")[1].split("/")[0]
            except Exception:
                p4n_id = None
            if p4n_id and p4n_id_exists(p4n_id):
                logger.info(f"[Extract] : Spot déjà en base (p4n_id={p4n_id}), on saute le scraping.")
                n_skipped += 1
                continue
            data = scrape_place_details(driver, url, wait)
            if 'Erreur' not in data:
                data['city'] = city_name
                data['p4n_id'] = p4n_id
                scraped_data.append(data)
                n_scraped += 1
            time.sleep(1)
        logger.info(f"[Extract] : {n_total} spots trouvés, {n_skipped} déjà en base, {n_scraped} nouveaux scrapés.")

        # --- Option de sauvegarde CSV manuelle ---
        if scraped_data:
            df = pd.DataFrame(scraped_data)
            if save_csv:
                if not df.empty:
                    output_folder = DATA
                    os.makedirs(output_folder, exist_ok=True)
                    csv_file_name = f'p4n_results_{city_name.replace(" ", "_")}.csv'
                    csv_file_path = os.path.join(output_folder, csv_file_name)
                    df.to_csv(csv_file_path, sep=';', index=False, encoding='utf-8')
                    logger.info(f"[Extract] : SUCCÈS : {len(scraped_data)} emplacements sauvegardés dans '{csv_file_path}' avec Pandas.")
                else:
                    logger.warning(f"[Extract] : Aucune donnée trouvée pour {city_name}. Le fichier précédent n'a pas été créé/écrasé.")
            # df peut être passé à transform et load
            logger.info(f"[Extract] : Sortie run_p4n_scraper: type=DataFrame, shape={df.shape}")
            return df
        elif place_urls and n_skipped == n_total:
            # La page a été lue et tous ses spots sont déjà en base : rien de nouveau, ce n'est pas une panne.
            # Un tableau vide le dit à l'appelant ; None reste réservé à une page qui n'a pas pu être lue.
            # Cas réel : Ploumoguer, 113 spots trouvés, tous connus, notés en échec (essai du 22 novembre 2026).
            logger.info("[Extract] : Aucun spot nouveau : tous les spots de la page sont déjà en base.")
            return pd.DataFrame()
        else:
            logger.warning("[Extract] : Aucune donnée valide à traiter.")
            return None

    except BrowserNotStarted:
        # Pas avalé par le « except Exception » plus bas : l'appelant doit savoir que c'est le navigateur.
        raise
    except TimeoutException:
        logger.error("[Extract] : ÉCHEC : Timeout. La liste des résultats n'a pas chargé à temps.")
        return None
    except Exception as e:
        logger.critical(f"[Extract] : ERREUR FATALE : {e}")
        return None
    finally:
        if driver:
            driver.quit()
