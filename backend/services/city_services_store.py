"""
La lecture en base des services d'une ville pour l'étape 4 (api/routers/step4.py, route /poi).

Ce fichier ne fait que lire : la ville demandée, puis tous les services de sa zone et de sa commune, avec ce que chaque
onglet affiche (la fiche de l'agent restaurants ou commerces, la station et ses prix, la source du lieu).
Le tri, le masquage et la fabrication des cartes restent dans la route : ce sont des règles d'affichage.
"""
from utils.display_utils import PENDING_DOUBT_SQL, PROVED_LINK_SQL
from utils.geo_utils import city_commune, get_bounding_box

# Tous les services de la zone (vérifiés et non vérifiés), sauf ceux masqués par une décision humaine.
# Un même lieu revient sur plusieurs lignes s'il porte plusieurs services (une boulangerie qui fait snack).
CITY_SERVICES_QUERY = f"""
    SELECT
        p.id,
        p.name,
        p.description,
        p.latitude,
        p.longitude,
        p.verifie,
        {PENDING_DOUBT_SQL} AS doute,
        {PROVED_LINK_SQL} AS lien_prouve,
        p.image_url,
        p.url,
        p.address,
        p.commune,
        p.maps_url AS maps_saisi,
        p.acces_osm,
        p.payant,
        --
        s.category as service_category,
        s.name as service_name,
        r.genre,
        r.pourquoi,
        r.budget,
        r.jours_fermeture,
        r.distinction,
        r.categorie,
        r.registre_depuis,
        c.genre AS commerce_genre,
        c.pourquoi AS commerce_pourquoi,
        c.categorie AS commerce_categorie,
        c.registre_depuis AS commerce_registre_depuis,
        c.jours,
        p.statut_saison,
        p.mois_ouverture,
        src.name AS source_name,
        sc.marque AS station_marque,
        sc.code_postal AS station_code_postal,
        sc.ville_etat AS station_ville,
        sc.automate_24_24 AS station_automate,
        sc.route AS station_route,
        sc.fermeture_type AS station_fermeture_type,
        sc.fermeture_debut AS station_fermeture_debut,
        sc.fermeture_fin AS station_fermeture_fin,
        sc.lu_le AS station_lu_le,
        -- Les prix de la station en une colonne JSON : pas de deuxième requête, pas de ligne en double.
        (SELECT JSON_ARRAYAGG(JSON_OBJECT('carburant', pc.carburant, 'prix', pc.prix, 'releve_le', pc.releve_le,
                                          'rupture_type', pc.rupture_type))
         FROM prix_carburants pc WHERE pc.poi_id = sc.poi_id) AS station_prix
    FROM poi p
    JOIN poi_service ps ON p.id = ps.poi_id
    JOIN services s ON ps.service_id = s.id
    LEFT JOIN sources src ON src.id = p.source_id
    LEFT JOIN stations_carburant sc ON sc.poi_id = p.id
    LEFT JOIN restaurants r ON r.poi_id = p.id
    LEFT JOIN commerces c ON c.poi_id = p.id
    WHERE p.masque = 0
    AND (
        (p.latitude BETWEEN %s AND %s AND p.longitude BETWEEN %s AND %s)
        -- Une commune déborde de la zone : la Pointe Saint-Mathieu est à 5,2 km du centre de Plougonvelin.
        OR ((r.poi_id IS NOT NULL OR c.poi_id IS NOT NULL) AND p.address LIKE %s)
    )
    ORDER BY s.category, p.name ASC
"""


def find_city(cursor, city_id: int) -> dict | None:
    """La ville demandée (nom, commune, position), ou None si elle n'existe pas."""
    cursor.execute("SELECT name, commune, latitude, longitude FROM cities WHERE id = %s", (city_id,))
    return cursor.fetchone()


def find_city_services(cursor, city: dict, distance_km: float) -> list:
    """
    Tous les services à moins de distance_km du centre de la ville (un carré autour de lui), plus les fiches de sa
    commune situées au-delà. Le curseur doit rendre des dictionnaires (dictionary=True).
    """
    min_lat, min_lon, max_lat, max_lon = get_bounding_box(city["latitude"], city["longitude"], distance_km)
    # Une adresse finit par la commune (« 29810 Plouarzel »), jamais par le lieu-dit (Trézien).
    commune_address = f"%{city_commune(city)}"
    cursor.execute(CITY_SERVICES_QUERY, (min_lat, max_lat, min_lon, max_lon, commune_address))
    return cursor.fetchall()
