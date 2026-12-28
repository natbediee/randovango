from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from api.dependencies import require_plan_owner
from fastapi.responses import Response
from utils.db_utils import MySQLUtils
from utils.service_utils import POI_FRONTEND_CATEGORY_MAP
from services.supervision.spots_review import reworked_a_savoir
from utils.display_utils import result_day_display, spot_description_label, spot_name_label, with_a_savoir
from services.pepite_service import fetch_chosen_pepites, fetch_trail_tips
from services.pdf_service import render_trip_pdf_html
from services.plan_service import MAX_FREE_PDF_BOOKLETS, release_pdf_booklet, reserve_pdf_booklet

router = APIRouter()


def _fetch_plan_data(plan_id: int):
    """Lit le plan et ses jours (rando, spot, pépites, services choisis), prêts pour la page results et le PDF."""
    # « with » : la connexion se ferme à la sortie du bloc, même si une requête échoue (issue #206).
    with MySQLUtils.open_cursor(dictionary=True) as (cnx, cursor):
        # Plan principal (avec la ville associée)
        cursor.execute("""
            SELECT tp.*, c.name AS city_name, c.latitude AS city_latitude, c.longitude AS city_longitude,
                   c.department AS city_department, c.region AS city_region
            FROM trip_plans tp
            LEFT JOIN cities c ON tp.city_id = c.id
            WHERE tp.id = %s
        """, (plan_id,))
        plan = cursor.fetchone()

        if not plan:
            return None

        # Jours du plan avec randonnée et spot (spot_id FK → spots)
        cursor.execute("""
            SELECT
                td.id,
                td.day_number,
                td.hike_id,
                td.spot_id,
                td.city_id,
                c2.name               AS city_name,
                c2.latitude           AS city_latitude,
                c2.longitude          AS city_longitude,
                c2.department         AS city_department,
                h.name               AS hike_name,
                h.description        AS hike_description,
                h.distance_km,
                h.difficulte,
                h.elevation_gain_m,
                h.estimated_duration_h AS hike_duration_h,
                h.verifie            AS hike_verifie,
                h.start_latitude     AS hike_latitude,
                h.start_longitude    AS hike_longitude,
                h.address            AS hike_address,
                h.mongo_id           AS hike_mongo_id,
                -- Le nom affiché est calculé en Python (spot_name_label), avec la
                -- même règle que l'étape 3. La description harmonisée prime sur le
                -- texte contributeur brut quand elle existe.
                p.place_label         AS spot_place_label,
                p.city_label          AS spot_city_label,
                p.name                AS spot_raw_name,
                p.description_ia      AS spot_description_ia,
                p.description         AS spot_raw_description,
                p.prompt_version      AS spot_prompt_version,
                p.type                AS spot_type,
                p.rating              AS spot_rating,
                p.url                 AS spot_url,
                p.latitude           AS spot_latitude,
                p.longitude          AS spot_longitude,
                p.address            AS spot_address
            FROM trip_days td
            LEFT JOIN hikes h ON td.hike_id = h.id
            LEFT JOIN spots p ON td.spot_id = p.id
            LEFT JOIN cities c2 ON td.city_id = c2.id
            WHERE td.trip_plan_id = %s
            ORDER BY td.day_number ASC
        """, (plan_id,))
        days = cursor.fetchall()

        # POI/services, idées de Vany ajoutées et conseils « En chemin » pour chaque jour
        for day in days:
            day["pepites"] = fetch_chosen_pepites(cursor, day["id"])
            day["trail_tips"] = fetch_trail_tips(cursor, day.get("hike_mongo_id"))
            day["spot_name"] = spot_name_label(
                day.pop("spot_place_label"), day.pop("spot_city_label"),
                day.pop("spot_raw_name"), day.get("spot_type"),
            )
            day["spot_description"] = spot_description_label(
                day.pop("spot_description_ia"), day.pop("spot_raw_description"), day.pop("spot_prompt_version"),
            ) if day.get("spot_id") else None
            # L'« À savoir » retravaillé par verify_spots, valable à la date de cette nuit.
            if day.get("spot_id") and plan.get("start_date"):
                night = plan["start_date"] + timedelta(days=day["day_number"] - 1)
                sentences = reworked_a_savoir(cursor, [day["spot_id"]], night).get(day["spot_id"])
                if sentences is not None:
                    day["spot_description"] = with_a_savoir(day["spot_description"], sentences)
            cursor.execute("""
                SELECT p.id, p.name, p.latitude, p.longitude, p.address,
                       s.name AS service_type, s.category AS service_category
                FROM trip_day_pois tdp
                JOIN poi p        ON tdp.poi_id = p.id
                LEFT JOIN poi_service ps ON p.id = ps.poi_id
                LEFT JOIN services s     ON ps.service_id = s.id
                WHERE tdp.trip_day_id = %s
            """, (day["id"],))
            pois = cursor.fetchall()
            for poi in pois:
                raw_category = (poi.pop("service_category") or "").lower()
                poi["category"] = POI_FRONTEND_CATEGORY_MAP.get(raw_category)
            day["pois"] = pois
            # Textes prêts à afficher pour le tableau récapitulatif de la page
            # results (le PDF, lui, utilise son propre gabarit et ignore ce champ).
            day["display"] = result_day_display(day)

        plan["days"] = days

    return plan


@router.get("/", summary="Le détail d'un voyage, à partir de son identifiant.",
            dependencies=[Depends(require_plan_owner)])
def get_plan(
    plan_id: int = Query(...),
    up_to_day: int = Query(None, description="Ne renvoyer que les jours 1 à up_to_day (récapitulatif partiel)")
):
    """
    Le voyage et ses jours dans l'ordre. Chaque jour donne sa ville, sa rando, son spot, ses services, les pépites
    ajoutées et les conseils « en chemin » de Vany, avec les textes prêts à afficher dans le récapitulatif (`display`).
    Un jour où rien n'est encore choisi est rendu aussi, sans rando ni spot.
    """
    plan = _fetch_plan_data(plan_id)
    # Sans up_to_day, comportement inchangé : tous les jours sont renvoyés
    # (l'endpoint est aussi utilisé ailleurs sans filtre).
    if plan and up_to_day is not None:
        plan["days"] = [d for d in plan["days"] if d["day_number"] <= up_to_day]
    return plan


# Le message quand les 3 carnets du voyage sont faits : ce qui s'est passé, et ce que l'offre payante changera.
PDF_BOOKLETS_USED_MESSAGE = (f"Tu as déjà préparé ton carnet {MAX_FREE_PDF_BOOKLETS} fois pour ce voyage, "
                             "le maximum de l'offre gratuite. Les carnets sans limite viendront avec l'offre payante.")


@router.get("/pdf", summary="Télécharge le carnet de voyage en PDF, prêt à imprimer.",
            dependencies=[Depends(require_plan_owner)])
def get_plan_pdf(plan_id: int = Query(...)):
    """
    Le carnet PDF du voyage, avec les jours où le voyageur a choisi quelque chose. Il se fabrique 3 fois au plus par
    voyage (offre gratuite) : le voyageur le refait après ses modifications. Au-delà, refus 403 avec un message qui
    l'explique. Une fabrication en panne ne compte pas.
    """
    # Fabriquer un carnet (cartes dessinées, mise en page) occupe le serveur plusieurs secondes : sans limite, un
    # script pourrait le demander sans fin (issue #263).
    plan = _fetch_plan_data(plan_id)
    if not plan:
        return Response(content="Plan introuvable", status_code=404)

    # La place est réservée avant la fabrication, et rendue si elle échoue.
    if not reserve_pdf_booklet(plan_id):
        raise HTTPException(status_code=403, detail=PDF_BOOKLETS_USED_MESSAGE)
    try:
        pdf_bytes = make_pdf_booklet(plan)
    except Exception:
        release_pdf_booklet(plan_id)
        raise

    city_name = (plan.get("city_name") or "voyage").lower().replace(" ", "-")
    filename = f"carnet-voyage-{city_name}-{plan_id}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


def booklet_days(days: list) -> list:
    """
    Les jours qui entrent dans le carnet : ceux où le voyageur a choisi quelque chose
    (une rando, un spot, un service ou une pépite).
    create_plan pré-crée tous les jours du séjour, vides, dès le départ : un jour où rien n'a été choisi
    n'a rien à montrer. Mais un jour « sans rando » et « autre hébergement » peut porter des pépites et
    des services : il est dans le récap, il doit être dans le carnet aussi.
    """
    return [day for day in days
            if day.get("hike_id") or day.get("spot_id") or day.get("pois") or day.get("pepites")]


def make_pdf_booklet(plan: dict) -> bytes:
    """Fabrique le PDF du carnet à partir du voyage lu en base (les jours où quelque chose est choisi)."""
    plan["days"] = booklet_days(plan["days"])
    html = render_trip_pdf_html(plan)
    from weasyprint import HTML
    return HTML(string=html).write_pdf()
