"""
Le travailleur de la file des passages : un programme à part de l'API, qui fait partir les passages des agents.

POURQUOI UN PROGRAMME À PART
En local, l'API tourne avec `uvicorn --reload` : elle redémarre dès qu'un fichier Python change, par exemple après un
`git pull` sur main. Quand les fils de la file tournaient dans l'API, ce redémarrage les coupait au milieu de leur
partie : le 28 novembre 2026, 18 passages sont tombés en échec ainsi, et leur partie payante coupée en route a été
refaite, donc payée une deuxième fois en partie.
Ce programme n'a pas de rechargement automatique : un `git pull` ne le touche pas, et les passages continuent. L'API,
elle, garde son `--reload` pour le confort du développement, et ne fait plus tourner la file (PASSAGE_QUEUE_ENABLED=0
dans docker-compose.yml).

PRENDRE LE NOUVEAU CODE DES AGENTS
Le travailleur garde le code chargé à son démarrage. Pour lui faire prendre le code mis à jour, on le relance au moment
choisi : `docker compose restart passage_worker`. Un passage coupé par cette relance est repris seul par la file, sans
refaire ses parties finies (services/passage_queue.py, resume_interrupted_passages).

Lancement : `python passage_worker.py`, depuis le dossier backend (c'est la commande du conteneur passage_worker).
"""
import threading
from pathlib import Path

from dotenv import load_dotenv

# Le .env du projet, lu avant d'importer les services : ils y trouvent la base, les clés des agents et le budget.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from services import passage_queue  # noqa: E402
from utils.logger_util import LoggerUtil  # noqa: E402

logger = LoggerUtil.get_logger("passages")


def wait_forever() -> None:
    """
    Garde le programme en vie : les fils de la file sont des fils « daemon », qui s'arrêtent avec le programme
    principal. Un arrêt du conteneur (docker compose stop ou restart) arrête le tout.
    """
    threading.Event().wait()


def main() -> None:
    """Lance les fils de la file des passages, puis attend sans fin."""
    logger.info("[file] travailleur de la file des passages démarré (sans rechargement automatique)")
    passage_queue.start_worker()
    wait_forever()


if __name__ == "__main__":
    main()
