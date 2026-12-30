import pandas as pd

from utils.logger_util import LoggerUtil
from utils.service_utils import ServiceUtil, is_excluded_service
from utils.db_utils import MySQLUtils
from services import passage_store
from utils.display_utils import EXCLUDED_SPOT_TYPES
from utils.geo_utils import commune_of_town, load_communes
from utils.text_rules import kept_link, kept_name, kept_text, refused

# Le nom de la source des spots dans le journal des textes refusés (utils/text_rules).
SPOTS_SOURCE = "source des spots"
# Les ouvertures et les prix d'un spot tiennent dans des colonnes de 255 caractères.
LINE_MAX_LENGTH = 255


def save_reviews(cursor, spot_id: int, reviews: list) -> None:
    """
    Enregistre les commentaires d'un spot. INSERT IGNORE : un commentaire déjà
    en base (même identifiant p4n) n'est pas ajouté une seconde fois.
    """
    for review in reviews or []:
        # Un commentaire est un texte venu de l'extérieur, contrôlé comme une description (issue #190) :
        # un commentaire refusé n'est pas enregistré, les autres le sont.
        text = kept_text(review["text"], SPOTS_SOURCE, "review", spot_id)
        if refused(review["text"], text):
            continue
        cursor.execute(
            "INSERT IGNORE INTO spot_reviews (spot_id, p4n_review_id, review_date, rating, text)"
            " VALUES (%s, %s, %s, %s, %s)",
            (spot_id, review["p4n_review_id"], review["review_date"], review["rating"], text),
        )


def commune_label(row) -> str | None:
    """
    La commune d'un spot, à la place du lieu-dit que porte son nom dans la source des spots (issue #184) :
    « 29880 Lilia » est rangé à Plouguerneau. Le code postal et la position désignent la commune ; si on ne sait pas
    la trouver (pas de code postal, l'État ne répond pas), le nom reçu est gardé.
    """
    label, postcode = row.get('city_label'), row.get('postal_code')
    if not label or not postcode:
        return label
    return commune_of_town(postcode, label, row.get('latitude'), row.get('longitude')) or label


def with_communes(df: pd.DataFrame) -> pd.DataFrame:
    """
    Les spots rangés à leur commune (commune_label), dans la colonne city_label.
    À appeler hors du verrou d'écriture : la commune peut être demandée à geo.api.gouv.fr, parfois lent ou muet.
    """
    load_communes()     # toutes les communes de France en une demande ; seuls les lieux-dits (Lilia) sont encore demandés un par un
    labels = [commune_label(row) for _, row in df.iterrows()]
    # dtype=object : une commune absente reste None, pandas ne la change pas en NaN (que MySQL n'accepte pas).
    return df.assign(city_label=pd.Series(labels, index=df.index, dtype=object))


def load_p4n_to_mysql(df: pd.DataFrame, city: dict) -> None:
    """
    Charge un DataFrame transformé de la source des spots dans la base MySQL.
    `city` : la ville passée explicitement par la chaîne des spots (une ligne de cities, {"id", "name", ...}) ; les
    spots sont rattachés à son numéro. Avant l'issue #443, elle était retrouvée par son nom : les spots de Saint-Aignan
    (Gironde) seraient allés sur Saint-Aignan (Morbihan), la plus ancienne des deux.
    """
    logger = LoggerUtil.get_logger("etl_p4n")
    if not isinstance(df, pd.DataFrame):
        logger.error("[load] : Le premier argument doit être un DataFrame transformé (pas de compatibilité CSV).")
        return
    logger.info(f"[load] : Chargement de {len(df)} lignes depuis DataFrame fourni")
    # Remplacer tous les NaN par None pour éviter les erreurs MySQL
    df = df.where(pd.notnull(df), None)
    df = with_communes(df)
    # Sous le verrou commun aux étapes de la file, et refait depuis le début si MySQL l'annule pour interblocage
    # (issue #361). Refaire ne crée rien en double : les spots déjà enregistrés sont relus, puis écartés.
    MySQLUtils.exclusive_write(lambda: _load_spots_once(df, city, logger), f"les spots de {city['name']}")


def _load_spots_once(df: pd.DataFrame, city: dict, logger) -> None:
    """
    Un essai du chargement des spots d'une ville : la transaction entière, de la source au dernier spot, jusqu'au commit.
    Les spots ont déjà leur commune (with_communes) : aucune demande au réseau ici.
    """
    # « with » : la connexion se ferme à la sortie du bloc, même en cas d'erreur ou de return anticipé (issue #206).
    # Une seule connexion pour tout le chargement. Avant, la fonction en ouvrait deux et ne fermait jamais la
    # première : une connexion perdue à chaque passage, même sans erreur, y compris dans l'API (envoi d'un GPX).
    # Curseur bufferisé : save_reviews et get_or_create_service_with_category enchaînent des centaines de petites
    # requêtes ; il lit tout le résultat d'un coup, pour qu'une ligne non lue ne bloque pas la suivante.
    with MySQLUtils.open_cursor(buffered=True) as (conn, cursor):
        # Gestion de la source (p4n)
        source_name = 'Park4Night'
        cursor.execute("SELECT id FROM sources WHERE name = %s", (source_name,))
        result = cursor.fetchone()
        if result:
            source_id = result[0]
        else:
            cursor.execute("INSERT INTO sources (name) VALUES (%s)", (source_name,))
            conn.commit()
            source_id = cursor.lastrowid

        # Récupère tous les p4n_id déjà présents dans spots
        cursor.execute("SELECT p4n_id FROM spots")
        existing_ids = set(str(row[0]) for row in cursor.fetchall())
        logger.info(f"[load] : {len(existing_ids)} p4n_id déjà présents dans la table spots")

        # Filtre le DataFrame pour ne garder que les nouveaux p4n_id
        df_new = df[~df['p4n_id'].astype(str).isin(existing_ids)]

        # On ne charge pas les spots où l'on ne peut pas dormir (ex : "PARKING JOUR UNIQUEMENT").
        excluded = df_new['Type_Place'].isin(EXCLUDED_SPOT_TYPES)
        if excluded.any():
            logger.info(f"[load] : {int(excluded.sum())} spot(s) ignoré(s), type exclu : {sorted(set(df_new[excluded]['Type_Place']))}")
        df_new = df_new[~excluded]
        logger.info(f"[load] : {len(df_new)} nouveaux spots à insérer")

        # Prépare les requêtes
        insert_spot_sql = """
            INSERT INTO spots (name, description, type, latitude, longitude, p4n_id, rating, url, source_id, verifie,
                               postal_code, city_label, place_label,
                               opening_period, price_parking, price_services, details_scraped_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s,1, %s, %s, %s, %s, %s, %s, NOW())
        """
        # select_service_sql = "SELECT id FROM services WHERE name=%s"
        # insert_service_sql = "INSERT INTO services (name, category) VALUES (%s, %s)"
        insert_spot_service_sql = "INSERT IGNORE INTO spot_service (spot_id, service_id) VALUES (%s, %s)"

        # Prépare la requête pour histo_ (ou city_spot_scraped)
        insert_histo_sql = """
            INSERT IGNORE INTO histo_scrap (spot_id, city_id, scraped_at)
            VALUES (%s, %s, NOW())
        """

        # Utilise uniquement la ville passée explicitement par la chaîne des spots, par son numéro
        city_id = city["id"]
        logger.info(f"[load] : Ville utilisée pour l'insertion : {city['name']} (id={city_id})")
        for _, row in df_new.iterrows():
            # Les textes passent les règles de text_rules avant la base (issue #190). Un spot dont le nom est refusé
            # n'entre pas ; un autre texte refusé est vidé. Chaque refus est journalisé.
            name = kept_name(row['Nom_Place'], SPOTS_SOURCE, ref=row['p4n_id'])
            if refused(row['Nom_Place'], name):
                continue
            # 1. Insert spot
            spot_values = (
                name,
                kept_text(row['Description'], SPOTS_SOURCE, ref=row['p4n_id']),
                row['Type_Place'],
                row['latitude'],
                row['longitude'],
                row['p4n_id'],
                row['note'],
                kept_link(row['URL_fiche'], SPOTS_SOURCE, ref=row['p4n_id']),
                source_id,
                row.get('postal_code'),
                kept_name(row.get('city_label'), SPOTS_SOURCE, 'city_label', row['p4n_id']),
                kept_name(row.get('place_label'), SPOTS_SOURCE, 'place_label', row['p4n_id']),
                kept_text(row.get('Ouverture'), SPOTS_SOURCE, 'opening_period', row['p4n_id'], LINE_MAX_LENGTH),
                kept_text(row.get('Prix_stationnement'), SPOTS_SOURCE, 'price_parking', row['p4n_id'], LINE_MAX_LENGTH),
                kept_text(row.get('Prix_services'), SPOTS_SOURCE, 'price_services', row['p4n_id'], LINE_MAX_LENGTH),
            )
            cursor.execute(insert_spot_sql, spot_values)
            spot_id = cursor.lastrowid
            # Le journal des passages (#276) : ce spot a été ajouté par la lecture de la source (chaîne « spots »).
            passage_store.note_item(cursor, "spot", spot_id, passage_store.ADDED, "source")
            logger.info(f"[load] : Spot inséré - Nom: {row['Nom_Place']}, p4n_id: {row['p4n_id']}, ville: {city['name']}, spot_id: {spot_id}")

            # 2. Insert services et liaisons
            services = [s.strip() for s in str(row['Services']).split(',') if s.strip()]
            for service in services:
                # Services hors sujet (ex : "Belle balade à moto") : on ne les enregistre pas.
                if is_excluded_service(service):
                    continue
                service_id = ServiceUtil.get_or_create_service_with_category(cursor, service)
                cursor.execute(insert_spot_service_sql, (spot_id, service_id))
                logger.info(f"[load] : Service lié - spot_id: {spot_id}, service: {service}, service_id: {service_id}")

            # 3. Commentaires (échantillon choisi au scraping)
            avis = row.get('Avis')
            if isinstance(avis, list):
                save_reviews(cursor, spot_id, avis)

            # 4. Ajout dans histo_scrap (ou city_spot_scraped) avec la ville principale
            cursor.execute(insert_histo_sql, (spot_id, city_id))
            logger.info(f"[load] : Ajout dans histo_scrap - spot_id: {spot_id}, city_id: {city_id}")

        conn.commit()
        logger.info(f"[load] : {len(df_new)} nouveaux spots insérés avec services associés.")