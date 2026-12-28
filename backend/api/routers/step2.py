from fastapi import APIRouter, Query, Depends
from api.models.trip_days import DayChoice
from api.dependencies import require_plan_owner
from api.trip_limits import DEFAULT_RADIUS_KM, check_day_in_trip, check_radius
from services.plan_service import insert_or_update_plan
from utils.db_utils import MySQLUtils
from utils.display_utils import enrich_hike
from utils.geo_utils import SAME_COMMUNE_HIKES
from utils.logger_util import LoggerUtil

router = APIRouter()
logger = LoggerUtil.get_logger(__name__)

@router.get("/hikes", summary="Les randonnées d'une ville, avec leur détail.")
def get_hikes(
    city_id: int = Query(..., description="ID de la ville"),
    distance_km: float = Query(DEFAULT_RADIUS_KM, description="Rayon de recherche en km autour de la ville (25 au plus)")
):
    """
    Les randos qui partent près de la ville (`distance_km`), plus celles d'un lieu-dit de la même commune, de la plus
    proche à la plus lointaine. Chacune vient avec son nom, sa description, sa distance, son dénivelé, sa durée, sa
    difficulté et son point de départ. Toutes sont rendues, vérifiées ou non, avec ou sans compte. Une ville inconnue
    rend une liste vide.
    """
    check_radius(distance_km)   # avant toute lecture en base (issue #263)
    logger.info(f"Route /hikes appelée avec city_id={city_id}")
    from utils.geo_utils import get_bounding_box, haversine_distance_km

    # « with » : la connexion se ferme à la sortie du bloc, même si une requête échoue (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        # Récupérer les coordonnées de la ville
        cursor.execute(
            "SELECT latitude, longitude, insee FROM cities WHERE id = %s",
            (city_id,)
        )
        city = cursor.fetchone()

        if not city:
            return []

        # Calculer la bounding box autour de la ville
        min_lat, min_lon, max_lat, max_lon = get_bounding_box(
            city['latitude'],
            city['longitude'],
            distance_km
        )

        # Toutes les randonnées (vérifiées et non vérifiées) qui partent près de la ville, plus celles rangées dans une
        # ville de la même commune. Depuis que « Où pars-tu » ne propose plus les lieux-dits (issue #184), la rando
        # de Locuon (« Les sources de l'Aër »), à 6 km du centre de Ploërdut, ne serait sinon plus proposée nulle part.
        query = f"""
            SELECT
                id,
                name,
                difficulte,
                estimated_duration_h as duration,
                distance_km,
                start_latitude,
                start_longitude,
                elevation_gain_m,
                verifie,
                description,
                city_id
            FROM hikes
            WHERE (start_latitude BETWEEN %s AND %s AND start_longitude BETWEEN %s AND %s)
               OR {SAME_COMMUNE_HIKES}
        """

        cursor.execute(query, (min_lat, max_lat, min_lon, max_lon, city["insee"]))
        hikes = cursor.fetchall()

    # Les randos qui partent le plus près de la ville choisie d'abord (et non par
    # ordre alphabétique : une rando d'une commune voisine passait en tête).
    hikes.sort(key=lambda h: haversine_distance_km(city["latitude"], city["longitude"],
                                                   h["start_latitude"], h["start_longitude"]))

    # Champs prêts à afficher (badge, catégories, libellés) calculés en Python :
    # le frontend n'a plus qu'à les insérer dans la page.
    return [enrich_hike(h, i, len(hikes)) for i, h in enumerate(hikes)]

@router.get("/hike/{hike_id}/trace", summary="Les points GPS du tracé d'une randonnée.")
def get_hike_trace(hike_id: int):
    """
    Les points du tracé (latitude et longitude), dans l'ordre de la marche, pour le dessiner sur la carte. Une rando
    inconnue ou sans tracé rend une liste vide.
    """
    from utils.mongo_utils import MongoUtils
    from bson import ObjectId

    # « with » : la connexion se ferme à la sortie du bloc, même si la requête échoue (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        cursor.execute("SELECT mongo_id FROM hikes WHERE id = %s", (hike_id,))
        hike = cursor.fetchone()

    if not hike or not hike.get("mongo_id"):
        return {"points": []}

    try:
        MongoUtils.connect()
        doc = MongoUtils.get_collection("gpx_traces").find_one({"_id": ObjectId(hike["mongo_id"])})
        MongoUtils.disconnect()
        if not doc or not doc.get("points"):
            return {"points": []}
        return {"points": [{"lat": p["lat"], "lon": p["lon"]} for p in doc["points"]]}
    except Exception as e:
        logger.error(f"Erreur récupération trace hike {hike_id}: {e}")
        return {"points": []}


@router.put("/update_plan/{plan_id}", summary="Choisit la rando d'un jour du voyage, ou « sans rando ».",
            dependencies=[Depends(require_plan_owner)])
def update_plan(plan_id: int, body: DayChoice):
    """
    Enregistre la rando choisie pour un jour du voyage : `{"day_number": 2, "hike_id": 12}`. Avec `hike_id` à null, le
    jour est « sans rando ». Un champ absent ne change rien. Un jour hors du voyage est refusé (422).
    """
    # Seuls les champs envoyés passent au service : un champ absent laisse la colonne telle quelle (issue #190).
    data = body.model_dump(exclude_unset=True)
    # Un jour hors du séjour est refusé : insert_or_update_plan en créerait la ligne (issue #263).
    check_day_in_trip(plan_id, body.day_number)
    plan_id = insert_or_update_plan(plan_id, data)
    return {"status": "updated", "plan_id": plan_id, "recap": data}
