"""
Les décisions de la supervision, écrites à un seul endroit (carte #186).

Chaque geste de l'admin dans la supervision (garder ou retirer un spot, fixer son ouverture, trancher un service,
corriger un service dans « Tous les services ») laisse une ligne dans la table `decisions`. Cette ligne sert à trois choses :
- tracer qui a décidé quoi et quand ;
- garder dans `detail.avant` l'état d'avant, pour que l'annulation remette tout comme avant ;
- faire primer l'humain : les agents, les règles et l'affichage relisent ces décisions et ne défont jamais ce qu'un
  humain a tranché.

Avant cette carte, sept fonctions écrivaient chacune leur propre `INSERT INTO decisions`. Elles appellent toutes
`record_decision` désormais : la note coupée à 255 caractères et le détail mis en JSON se font ici, une seule fois.

De même, une seule fonction annule : `cancel_decision`. Elle lit le type de la décision avant de la défaire. Avant,
chaque page avait sa propre annulation, et celle des spots acceptait n'importe quel numéro : un numéro de service
reçu par erreur était marqué annulé sans que le service soit remis comme avant.
"""
import json

from utils.db_utils import MySQLUtils
from utils.text_rules import check_text

# Longueur de la colonne `note` dans la table `decisions` (VARCHAR(255)).
NOTE_MAX_LENGTH = 255


def clean_note(note: str | None) -> str | None:
    """
    La note libre de l'admin, prête à enregistrer : espaces en trop retirés, coupée à la taille de la colonne.
    Une note vide devient None (NULL en base), pour qu'aucune page n'affiche une note « » vide.
    Une note qui porte une balise HTML est refusée (utils/text_rules.check_text, issue #190).
    """
    return check_text(note)[:NOTE_MAX_LENGTH] or None


def record_decision(cursor, objet_type: str, objet_id: int, decision: str, note: str | None, decided_by: str,
                    detail: dict, *, verification_id: int | None = None, a_savoir_corrige: str | None = None,
                    pertinence: str | None = None, raison: str | None = None) -> None:
    """
    Enregistre une décision de l'admin, dans la transaction du curseur reçu : c'est l'appelant qui valide (commit),
    pour que la décision et les changements qu'elle entraîne (spot, service, signaux) passent ensemble ou pas du tout.

    objet_type : ce qui est décidé (spot, ouverture, poi). decided_by : le compte admin passé par la route.
    detail : ce qu'il faut pour annuler (`avant`) et pour relire la décision plus tard ; enregistré en JSON.
    Les quatre derniers champs ne servent qu'à certaines décisions et restent vides (NULL) sinon :
    verification_id et a_savoir_corrige pour un spot, pertinence et raison pour la note donnée à la proposition de
    l'agent (carte #201).
    """
    # default=str : un détail peut contenir une date ou un nombre décimal lu en base, que JSON ne sait pas écrire seul.
    detail_json = json.dumps(detail, ensure_ascii=False, default=str)
    cursor.execute("""
        INSERT INTO decisions (objet_type, objet_id, decision, note, decided_by, decided_at, verification_id,
                               a_savoir_corrige, pertinence, raison, detail)
        VALUES (%s, %s, %s, %s, %s, NOW(), %s, %s, %s, %s, %s)
    """, (objet_type, objet_id, decision, clean_note(note), decided_by, verification_id, a_savoir_corrige,
          pertinence, raison, detail_json))


def last_decision_id(cursor) -> int:
    """
    Le numéro de la dernière décision enregistrée, à lire au début d'un geste : decisions_since donne ensuite celles
    que le geste a créées.
    """
    cursor.execute("SELECT COALESCE(MAX(id), 0) AS last_id FROM decisions")
    return cursor.fetchone()["last_id"]


def decisions_since(cursor, last_id: int) -> list:
    """
    Les numéros des décisions créées par le geste en cours, la plus récente d'abord : l'ordre où les annuler. Un clic peut
    en créer plusieurs (« Retirer les deux lieux », un lien Google Maps qui confirme aussi le service).
    La lecture se fait dans la transaction du geste : MySQL n'y montre pas ce qu'une autre personne, ou une règle,
    enregistre au même moment. Seules les décisions de ce geste sont donc rendues.
    """
    cursor.execute("SELECT id FROM decisions WHERE id > %s ORDER BY id DESC", (last_id,))
    return [row["id"] for row in cursor.fetchall()]


def read_detail(stored) -> dict:
    """
    Le détail d'une décision, lu en base. Il arrive en texte JSON, parfois déjà converti en dictionnaire par le
    connecteur, et vaut NULL pour les plus anciennes décisions sur les spots, d'avant `detail`.
    """
    if isinstance(stored, str):
        return json.loads(stored)
    return stored or {}


def cancel_decision(decision_id: int) -> dict:
    """
    Annule une décision (erreur de clic, avis changé) : ce qu'elle avait changé revient comme avant, puis elle est
    marquée annulée (`annulee_at`). Elle reste en base : rien n'est effacé, l'historique garde la trace du geste.

    Refuse (ValueError, que la route rend en 422) une décision inconnue ou déjà annulée : annuler deux fois
    remettrait un état d'avant par-dessus un état qui a pu changer depuis (cas du double clic). Refuse aussi une
    décision suivie d'une autre sur le même objet (_refuse_if_followed).
    Rend la décision annulée : {"id", "objet_type", "objet_id"}, la réponse de la route.
    """
    connection = MySQLUtils.connect()
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT objet_type, objet_id, detail FROM decisions WHERE id = %s AND annulee_at IS NULL",
                       (decision_id,))
        decision = cursor.fetchone()
        if not decision:
            raise ValueError("Décision introuvable ou déjà annulée")
        undo = _undo_function(decision["objet_type"])
        detail = read_detail(decision["detail"])
        _refuse_if_followed(cursor, decision_id, decision["objet_type"], decision["objet_id"], detail)
        undo(cursor, decision["objet_id"], detail)
        cursor.execute("UPDATE decisions SET annulee_at = NOW() WHERE id = %s", (decision_id,))
        connection.commit()
        cursor.close()
        return {"id": decision_id, "objet_type": decision["objet_type"], "objet_id": decision["objet_id"]}
    except Exception:
        # Rien de partiel : si une étape échoue, la décision et ce qu'elle avait changé restent comme avant.
        connection.rollback()
        raise
    finally:
        MySQLUtils.disconnect(connection)


def _refuse_if_followed(cursor, decision_id: int, objet_type: str, objet_id: int, detail: dict) -> None:
    """
    Seule la dernière décision d'un spot ou d'un service s'annule. Chaque décision garde l'état d'avant elle : annuler
    une ancienne remettrait cet état par-dessus ce qu'une décision plus récente a changé. Exemple : un service renommé
    puis renommé encore ; annuler le premier nom effacerait le second.
    """
    touched_ids = [objet_id]
    # « Garder ce lieu » (services_review.keep_this_place) est enregistré sur le doublon masqué, mais l'annuler remet
    # aussi le lieu gardé comme avant : une décision plus récente sur ce lieu gardé compte donc aussi.
    if detail.get("garde"):
        touched_ids.append(detail["garde"]["poi_id"])
    marks = ",".join(["%s"] * len(touched_ids))
    cursor.execute(f"""
        SELECT id FROM decisions
        WHERE objet_type = %s AND objet_id IN ({marks}) AND id > %s AND annulee_at IS NULL LIMIT 1
    """, (objet_type, *touched_ids, decision_id))
    if cursor.fetchone():
        raise ValueError("Une décision plus récente a été prise depuis : annule d'abord la plus récente")


def _undo_function(objet_type: str):
    """
    La fonction qui défait une décision de ce type. Chacune vit à côté du code qui prend la décision, car c'est lui
    qui sait quoi remettre.
    """
    # Import ici et pas en tête du fichier : spots_review et services_review importent déjà ce fichier
    # (record_decision). Importés en tête, les deux fichiers s'attendraient l'un l'autre au démarrage.
    from services.supervision import services_review, spots_review

    undo_functions = {
        spots_review.SPOT: spots_review.undo_spot_decision,
        spots_review.OPENING_OBJECT: spots_review.undo_opening_decision,
        services_review.POI: services_review.undo_service_decision,
    }
    if objet_type not in undo_functions:
        raise ValueError(f"Type de décision inconnu : {objet_type}")
    return undo_functions[objet_type]
