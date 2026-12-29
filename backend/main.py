import sys
import os
from fastapi import FastAPI
from pathlib import Path
from dotenv import load_dotenv

from api.access import document_access
from api.cors import add_cors
from api.rate_limit import add_rate_limit
from api.refusal_log import add_refusal_log
from api.routers import step1, step2, step3, step4, result, auth, etl, pepites, supervision_agents, supervision_decisions, supervision_passages, supervision_reviews, supervision_search, supervision_sheets, sources, vany
from utils.logger_util import LoggerUtil

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

# Le texte d'accueil de /docs : ce que fait l'API, comment on se connecte, qui a le droit de quoi, et les plafonds.
# tests/functional/test_docs_home.py le compare au code : une durée, un niveau d'accès ou un plafond changé dans le code
# sans l'être ici fait échouer les tests.
API_DESCRIPTION = """
L'API de RandoVanGo prépare des voyages en van et en randonnée. Pour chaque jour du **voyage**, le voyageur choisit une
ville, une rando, un **spot** où passer la nuit, des **services** (eau, carburant, commerces, restaurants…) et des
**pépites**, les trouvailles de Vany. Le tout forme son carnet de voyage. Les routes de supervision, réservées à
l'administratrice, servent à vérifier ces informations et à suivre les agents qui les cherchent.

Dans les noms des routes et des champs, `plan` désigne un voyage et `poi` un service.

## Connexion

Le jeton de connexion est posé dans un **cookie httpOnly `access_token`**, jamais dans la réponse ni dans un en-tête :
le JavaScript des pages ne peut pas le lire.

- **Compte** : `POST /api/auth/login` pose un jeton d'accès valable **15 minutes**, et un second cookie,
  `refresh_token`, qui sert seulement à le renouveler.
- **Renouvellement** : `POST /api/auth/refresh` donne un nouveau jeton d'accès sans redemander le mot de passe. La
  session se ferme après **30 minutes** sans activité pour un admin ou un contributeur, **2 heures** pour un autre
  compte, et **12 heures** après la connexion dans tous les cas : il faut alors se reconnecter.
- **Voyageur sans compte** : `POST /api/auth/guest` pose un jeton invité valable **30 jours**, sans renouvellement.
- **Déconnexion** : `POST /api/auth/logout` ferme la session et efface les cookies.

Depuis cette page, il suffit d'appeler `/api/auth/login` ou `/api/auth/guest` : le navigateur garde le cookie et le
joint aux appels suivants. Si un compte reçoit une réponse 401 après 15 minutes, appeler `/api/auth/refresh`.

## Niveaux d'accès

Chaque route affiche le sien au début de sa description.

| Niveau | Il faut | Sinon |
| --- | --- | --- |
| public | rien | |
| voyageur | un jeton, de compte ou d'invité | 401 |
| propriétaire du plan | un jeton, et le voyage doit être à ce voyageur | 401, 403, 404 |
| compte | un compte connecté (pas un invité) | 401, 403 |
| compte avec Vany | un compte qui a débloqué Vany (aucune route pour l'instant : il attend le chat de Vany) | 401, 403 |
| contributeur | un compte qui a le rôle contributeur ou admin | 401, 403 |
| admin | un compte qui a le rôle admin | 401, 403 |

Les rôles et le déblocage de Vany sont relus en base à chaque appel. 401 : « je ne sais pas qui tu es » (jeton absent,
faux ou expiré). 403 : « je sais qui tu es, et c'est non ». 404 : ce voyage n'existe pas.

## Plafonds de débit

Au-delà de ces plafonds, la route répond **429** sans s'exécuter, avec un message qui dit quand réessayer.

| Route | Plafond | Compté par |
| --- | --- | --- |
| `POST /api/step1/create_plan` (créer un voyage) | 1 par jour | voyageur |
| `PUT /api/step1/update_day_city/{plan_id}` (ville du jour) | 15 par heure | voyageur |
| `PUT /api/step3/update_plan/{plan_id}` (spot du jour) | 30 par heure | voyageur |
| `GET /api/step1/trip-meteo/{city_id}` (météo d'une ville) | 30 par heure | voyageur |
| `GET /api/step1/commune` (situer une commune) | 60 par heure | voyageur |
| `POST /api/vany/redeem` (saisir un code Vany) | 10 par heure | compte |
| `POST /api/auth/guest` (jeton invité) | 10 par heure | adresse IP |
| `POST /api/auth/login` (connexions manquées) | 5 en 15 minutes | compte |
| `POST /api/auth/login` (connexions manquées) | 20 en 15 minutes | adresse IP |

À la connexion, seuls les essais manqués comptent. Le carnet PDF a sa propre limite : 3 par voyage, puis 403.

## Appels depuis une page web (CORS)

Seules les pages des sites autorisés (`ALLOWED_ORIGINS`) peuvent appeler l'API avec le cookie, avec les méthodes GET,
POST, PUT et DELETE et l'en-tête Content-Type.
"""

app = FastAPI(
    title="API RandoVanGo",
    description=API_DESCRIPTION,
)

# Règles CORS : origines exactes (ALLOWED_ORIGINS), méthodes et en-têtes utilisés seulement (api/cors.py).
add_cors(app)
# Plafonds de débit des routes qui lancent les recherches de Vany (api/rate_limit.py).
add_rate_limit(app)
# Chaque refus (401, 403, 429) noté dans auth_log, avec la route et l'adresse du visiteur (api/refusal_log.py).
add_refusal_log(app)

app.include_router(auth.router, prefix="/api/auth", tags=["Authentification"])
app.include_router(step1.router, prefix="/api/step1", tags=["Étape 1 · Villes"])
app.include_router(step2.router, prefix="/api/step2", tags=["Étape 2 · Randonnées"])
app.include_router(step3.router, prefix="/api/step3", tags=["Étape 3 · Spots"])
app.include_router(step4.router, prefix="/api/step4", tags=["Étape 4 · Services"])
app.include_router(result.router, prefix="/api/result", tags=["Carnet de voyage"])
app.include_router(pepites.router, prefix="/api/pepites", tags=["Pépites de Vany"])
app.include_router(etl.router, prefix="/api/etl", tags=["Fichiers GPX"])
app.include_router(sources.router, prefix="/api/sources", tags=["Sources et crédits"])
app.include_router(vany.router, prefix="/api/vany", tags=["Déblocage de Vany"])
# La supervision (admin) : une section de /docs par ressource (carte #186), dans l'ordre où l'admin s'en sert.
app.include_router(supervision_reviews.router, prefix="/api/supervision", tags=["Supervision · Relectures"])
app.include_router(supervision_decisions.router, prefix="/api/supervision", tags=["Supervision · Décisions"])
app.include_router(supervision_search.router, prefix="/api/supervision", tags=["Supervision · Recherche"])
app.include_router(supervision_sheets.router, prefix="/api/supervision", tags=["Supervision · Services"])
app.include_router(supervision_passages.router, prefix="/api/supervision", tags=["Supervision · Passages des agents"])
app.include_router(supervision_agents.router, prefix="/api/supervision", tags=["Supervision · Agents"])

# Le niveau d'accès de chaque route, écrit dans la doc OpenAPI (api/access.py) : après tous les routers.
document_access(app)


# Logger principal pour le backend
logger = LoggerUtil.get_logger("startup")

def init_sqlite_users():
    db_path = Path(__file__).resolve().parents[1] / "storage" / "rando_users.sqlite"
    if not db_path.exists():
        logger.info("[INIT] Création de la base utilisateurs SQLite...")
        db_init_script = Path(__file__).parent / "db_init" / "db_users.py"
        os.system(f"{sys.executable} {db_init_script}")
    else:
        logger.info(f"[INIT] Base utilisateurs déjà présente: {db_path}")


def init_mysql_randovango():
    # Vérifie si la base MySQL existe déjà via un flag fichier, sinon lance le script d'init
    flag_path = Path(__file__).resolve().parents[1] / "storage" / ".randovango_db_initialized"
    if not flag_path.exists():
        logger.info("[INIT] Création/init de la base MySQL randovango...")
        db_init_script = Path(__file__).parent / "db_init" / "db_randovango.py"
        exit_code = os.system(f"{sys.executable} {db_init_script}")
        if exit_code == 0:
            flag_path.touch()
            logger.info(f"[INIT] Base MySQL randovango initialisée, flag créé: {flag_path}")
        else:
            logger.error("[ERREUR] L'initialisation de la base MySQL randovango a échoué.")
    else:
        logger.info(f"[INIT] Base MySQL randovango déjà initialisée (flag: {flag_path})")

def auto_init_enabled() -> bool:
    """
    Dit si l'API doit créer les bases au démarrage (comptes de départ, tables MySQL). Seulement quand ENV vaut
    « dev », écrit en toutes lettres : sans ENV, la réponse est non. Avant, « dev » était la valeur par défaut, et une
    préproduction où l'on aurait oublié ENV aurait créé les comptes de départ. En préproduction, les bases se
    remplissent depuis un dump, pas par le code à chaque démarrage.
    """
    return os.getenv("ENV") == "dev"


# Auto-init/seed (comptes par défaut, création de schéma) : uniquement quand ENV=dev est écrit.
if auto_init_enabled():
    init_sqlite_users()
    init_mysql_randovango()
else:
    logger.info("[INIT] ENV n'est pas « dev » : auto-init des bases désactivée.")


def passage_queue_enabled() -> bool:
    """
    Dit si cette API doit faire tourner la file des passages. Non pendant les tests (ENV=test) : aucun thread ne doit y
    lire la base. Non quand PASSAGE_QUEUE_ENABLED vaut « 0 », ce qui est le cas de deux backends :
    - le backend principal en local (docker-compose.yml) : il tourne avec --reload, et un git pull coupait ses passages
      en route (18 passages le 28 novembre 2026). C'est le travailleur à part (passage_worker.py) qui fait la file ;
    - un backend de branche (docker-compose.branche.yml), qui partage la base commune et ne doit pas prendre les
      passages du principal pour les faire tourner avec le code de sa branche.
    Sans ce réglage, l'API fait tourner la file elle-même : utile pour un serveur sans --reload et sans travailleur.
    """
    if os.getenv("ENV") == "test":
        return False
    return os.getenv("PASSAGE_QUEUE_ENABLED", "1") != "0"


@app.on_event("startup")
def start_passage_queue():
    """
    Au démarrage du serveur, lance les threads de la file des passages (services/passage_queue.py) : les villes ajoutées
    par l'ETL y attendent leur tour, et celles restées en file avant un redémarrage repartent. Sur une API qui ne fait
    pas tourner la file (passage_queue_enabled), les villes ajoutées entrent quand même en file : c'est le backend
    principal qui les fait partir.
    """
    if not passage_queue_enabled():
        logger.info("[file] file des passages non lancée sur cette API (ENV=test ou PASSAGE_QUEUE_ENABLED=0)")
        return
    from services import passage_queue
    passage_queue.start_worker()



# Temps laissé aux recherches de pépites pour finir quand l'API s'arrête. Le conteneur de préproduction attend un peu
# plus longtemps avant de couper le programme (stop_grace_period dans docker-compose.preprod.yml).
SHUTDOWN_WAIT_SECONDS = 600


@app.on_event("shutdown")
def finish_pepite_searches():
    """
    À l'arrêt du serveur (un déploiement, un redémarrage), attend la fin des recherches de pépites en cours.
    Le serveur a déjà fini les requêtes en cours (un envoi de randos, un carnet PDF) et n'en accepte plus de
    nouvelles ; restent les recherches de Vany, lancées en tâche de fond, que l'arrêt couperait au milieu.
    """
    from services import pepite_service
    if pepite_service.running_background_tasks() == 0:
        return
    logger.info("[arrêt] recherches de pépites en cours : l'API attend qu'elles finissent avant de s'arrêter")
    left = pepite_service.wait_for_background_tasks(SHUTDOWN_WAIT_SECONDS)
    if left:
        logger.warning(f"[arrêt] {left} recherche(s) de pépites encore en cours après {SHUTDOWN_WAIT_SECONDS} s : coupée(s)")


@app.on_event("shutdown")
def close_mongo_client():
    """
    À l'arrêt du serveur, ferme le client MongoDB partagé par toutes les requêtes (tracés des randos, envois de GPX).
    Déclarée après finish_pepite_searches : FastAPI lance les fonctions d'arrêt dans cet ordre, le client se ferme
    donc une fois les recherches en cours finies (issue #254).
    """
    from utils.mongo_utils import MongoUtils
    MongoUtils.close()
