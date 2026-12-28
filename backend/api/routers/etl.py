from fastapi import APIRouter, UploadFile, File, Form, Depends, Request
from api.dependencies import require_admin, require_contributor
from api.models.etl import GPXUploadResponse, GPXDeleteResponse
from api.rate_limit import client_ip
from etl.etl_pipeline import process_upload
from etl.extract.gpx import UPLOAD_DIR
from etl.load.load_gpx import delete_hike_with_trace
from services.authentification import get_roles_for_user, insert_auth_log
from utils.logger_util import LoggerUtil

router = APIRouter()
logger = LoggerUtil.get_logger("router")

ALLOWED_EXT = {"gpx"}
REFUSED_NAME_MESSAGE = "Fichier refusé : seul un fichier .gpx est accepté."
# Le message d'un chargement qui plante (issue #213). Le texte de l'erreur, lui, ne part que dans le journal du serveur :
# il peut montrer la base, un chemin ou une requête, que le navigateur n'a pas à voir.
UPLOAD_FAILED_MESSAGE = "Le chargement du fichier a échoué. Réessaie plus tard ; si cela recommence, préviens l'administratrice."


def safe_gpx_name(filename) -> str | None:
    """
    Nettoie le nom du fichier reçu, et rend None s'il n'est pas acceptable.
    Ce nom vient du navigateur, et n'importe qui peut l'écrire : « ../../x.gpx » ferait écrire le fichier hors du
    dossier d'attente. On ne garde donc que le dernier morceau du nom, après le dernier « / » ou « \\ » (le séparateur
    de Windows) : jamais de chemin. Puis on refuse un nom caché (qui commence par un point, comme « .. »), un nom
    vide ou un fichier qui ne finit pas par « .gpx ».
    """
    name = (filename or "").replace("\\", "/").split("/")[-1]
    if name.startswith(".") or "\0" in name:
        return None
    if name.split(".")[-1].lower() not in ALLOWED_EXT:
        return None
    return name


@router.post("/upload_gpx", summary="Ajoute une rando à partir de son fichier GPX (administratrice et contributeur seulement).", response_model=GPXUploadResponse)
def upload_gpx(
    request: Request,
    file: UploadFile = File(..., description="Fichier GPX"),
    load_anyway: bool = Form(False, description="L'admin charge le tracé même s'il suit le chemin d'une rando en base"),
    user=Depends(require_contributor)
):
    """
    Reçoit le fichier GPX d'une rando, la charge en base avec son tracé et dit ce qui s'est vraiment passé : la ville
    de la rando chargée, ou le motif du refus. Un refus répond 200, avec `success` à false et le motif dans `message`.
    Les spots et les services autour de la rando sont cherchés ensuite, sans faire attendre la réponse.

    - Un tracé qui suit le chemin d'une rando déjà en base est refusé, avec le nom de cette rando. Seul un admin peut
      alors le charger quand même, en le renvoyant avec `load_anyway` : pour un contributeur, le refus reste.
    - Un tracé identique (même chemin, même départ) est refusé pour tous.
    - Une rando dont le départ est hors de France est chargée, avec un avertissement (`warning`) qui dit ce qui
      manquera.
    """
    # Seul ce fichier est attendu : ceux d'un envoi en masse, déposés dans le dossier d'attente, passent ensuite, en fond.
    # Une route « def », et non « async def » (issue #328) : le pipeline attend la base et des API sans rendre la main.
    # Dans une route « async def », il bloquait tout le serveur : le 25 novembre 2026, pendant les 5 minutes d'un envoi
    # de 240 randos, ni l'application ni la supervision ne répondaient. Une route « def », FastAPI la fait tourner à
    # part (dans un fil de son groupe de fils) : les autres requêtes continuent d'être servies pendant l'envoi.
    # Récupérer le rôle de l'utilisateur
    user_id = user["user_id"]
    roles = get_roles_for_user(user_id)
    user_role = "admin" if "admin" in roles else "user"
    # Le nom reçu, sans chemin et en .gpx seulement (issue #213) : c'est lui qui sert ensuite, jamais file.filename.
    filename = safe_gpx_name(file.filename)
    if filename is None:
        return GPXUploadResponse(success=False, message=REFUSED_NAME_MESSAGE)
    # Le fichier envoyé attend à part, dans le sous-dossier « envoi » du dossier d'attente (volume Docker) : il est
    # traité tout de suite, avant les fichiers d'un envoi en masse déposés dans le dossier (issue #328).
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest_path = UPLOAD_DIR / filename
    with open(dest_path, "wb") as f:
        # file.file : le fichier reçu, lu directement, puisqu'une route « def » ne peut pas attendre file.read().
        f.write(file.file.read())
    # Le pipeline traite ce seul fichier et rend son résultat ; les fichiers du dossier d'attente passent après, en fond.
    # La confirmation ne vaut que pour un admin : un contributeur qui l'envoie quand même reste refusé.
    allow_same_path = load_anyway and user_role == "admin"
    try:
        outcome = process_upload(dest_path, user_role=user_role, allow_same_path=allow_same_path)
    except Exception as e:
        # Le fichier non chargé ne reste pas dans le dossier d'attente, sinon il repasserait au prochain envoi.
        dest_path.unlink(missing_ok=True)
        # Audit log - échec
        insert_auth_log(
            user_id=user_id,
            username=user["username"],
            action="upload_gpx_failed",
            route="/api/etl/upload_gpx",
            status_code=500,
            filename=filename,
            ip_address=client_ip(request),
        )
        logger.error(f"[ETL] Échec du chargement de {filename} envoyé par {user['username']} : {e}")
        return GPXUploadResponse(success=False, message=UPLOAD_FAILED_MESSAGE, role=user_role)

    if outcome["reason"]:
        # Refus : la page d'ajout montre le motif, pour que l'admin ou le contributeur sache quoi corriger (issue #266).
        insert_auth_log(
            user_id=user_id,
            username=user["username"],
            action="upload_gpx_refused",
            route="/api/etl/upload_gpx",
            status_code=200,
            filename=filename,
            ip_address=client_ip(request),
        )
        same_path = outcome.get("same_path")
        return GPXUploadResponse(success=False, message=f"Fichier {filename} non chargé : {outcome['reason']}.",
                                 role=user_role, same_path_hike=same_path["name"] if same_path else None,
                                 can_load_anyway=can_load_anyway(same_path, user_role))

    # Audit log - succès
    insert_auth_log(
        user_id=user_id,
        username=user["username"],
        action="upload_gpx",
        route="/api/etl/upload_gpx",
        status_code=200,
        filename=filename,
        ip_address=client_ip(request),
    )
    city = outcome["city"]
    # warning : la rando est chargée, mais son départ est hors de France et des services manqueront (issue #272).
    return GPXUploadResponse(success=True, message=f"Nouveau tracé sur {city} (fichier {filename}).",
                             city=city, role=user_role, warning=outcome.get("warning"))


def can_load_anyway(same_path, user_role) -> bool:
    """
    Dit si la page d'ajout propose « Charger quand même » : à un admin seulement, après le refus d'un tracé qui suit
    le chemin d'une rando en base sans lui être identique (un tracé identique est la même rando, rien à décider).
    """
    return bool(same_path) and not same_path["identical"] and user_role == "admin"


@router.delete("/delete_gpx/{filename}", summary="Supprime une rando et son tracé, d'après le nom de son fichier GPX (administratrice seulement).", response_model=GPXDeleteResponse)
def delete_gpx(
    request: Request,
    filename: str,
    user=Depends(require_admin)
):
    """
    Retire de la base la rando chargée depuis ce fichier, et son tracé : les deux ensemble, ou rien si l'un des deux
    retraits échoue. Une rando déjà choisie dans un voyage n'est pas supprimée. `message` dit combien de randos et de
    tracés ont été retirés (0 si aucun ne porte ce nom de fichier).
    """
    # Une route « def », et non « async def » (issue #384, comme l'envoi d'un GPX dans l'issue #328) : MySQL et
    # MongoDB s'attendent sans rendre la main. En « async def », tout le serveur attendait la fin de la suppression.
    # Une route « def », FastAPI la fait tourner à part, et les autres pages continuent de répondre.
    user_id = user["user_id"]

    # Vérifier l'extension
    ext = filename.split(".")[-1].lower()
    if ext not in ALLOWED_EXT:
        return GPXDeleteResponse(success=False, message=f"Extension non autorisée: {ext}")

    # La rando et son tracé, retirés ensemble ou pas du tout (issue #285).
    mysql_deleted, mongo_deleted = delete_hike_with_trace(filename)

    # Audit log - succès
    insert_auth_log(
        user_id=user_id,
        username=user["username"],
        action="delete_gpx",
        route="/api/etl/delete_gpx",
        status_code=200,
        filename=filename,
        ip_address=client_ip(request),
    )
    msg = f"Suppression en base : MySQL={mysql_deleted}, MongoDB={mongo_deleted}"
    return GPXDeleteResponse(success=True, message=msg, deleted_file=filename)