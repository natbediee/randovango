"""
Supervision, « Tous les services » : pourquoi un service est masqué (issue #232).

La page disait seulement « Masqué » : impossible de savoir s'il avait été retiré, fusionné, ou s'il attendait une
relecture. La raison se cherche dans cet ordre :
    1. la décision qui l'a masqué : retiré, fusionné avec son doublon, ou réuni avec lui (lieu mixte) ;
    2. sinon, un signal qui attend une relecture : un agent ou l'État a un doute, le service est caché d'ici là ;
    3. sinon, rien ne l'explique, et la page le dit.

Ce fichier ne fait que lire.
"""
from services.supervision import services_review as review
from services.supervision.past_decisions import AUTHOR_LABELS, author_of
from utils.paris_time import to_paris

MASKING_DECISIONS = ("retirer", "fusionner", review.MIXED)
# Qui a le doute. Les autres sources (OSM, l'État) gardent leur nom court : review.SOURCE_LABELS.
AGENT_LABELS = {"agent_restaurants": "agent des restaurants", "agent_commerces": "agent des commerces",
                "agent_laveries": "agent des laveries", "agent_supermarches": "agent des supermarchés"}


def masking_decision(cursor, poi_id: int) -> dict | None:
    """
    La décision qui a masqué ce service, None si aucune. La dernière décision tout court ne convient pas : un service
    retiré puis corrigé reste masqué par son retrait. On prend donc la dernière qui a touché à l'affichage (elle garde
    `masque` dans son état d'avant). Si celle-là l'affichait, elle n'explique rien : autre chose l'a masqué depuis.
    """
    marks = ",".join(["%s"] * len(MASKING_DECISIONS))
    cursor.execute(f"""
        SELECT decision, decided_by, decided_at, note FROM decisions
        WHERE objet_type = %s AND objet_id = %s AND annulee_at IS NULL
          AND (decision IN ({marks}) OR JSON_CONTAINS_PATH(detail, 'one', '$.avant.masque'))
        ORDER BY id DESC LIMIT 1
    """, (review.POI, poi_id, *MASKING_DECISIONS))
    decision = cursor.fetchone()
    return decision if decision and decision["decision"] in MASKING_DECISIONS else None


def waiting_signal(cursor, poi_id: int) -> dict | None:
    """Le dernier signal de ce service qui attend une relecture, None s'il n'y en a pas."""
    cursor.execute("""
        SELECT source, signal_type, detected_at FROM poi_signals
        WHERE poi_id = %s AND statut = 'a_relire' ORDER BY id DESC LIMIT 1
    """, (poi_id,))
    return cursor.fetchone()


def masked_reason(cursor, poi_id: int) -> dict:
    """
    Pourquoi ce service est masqué : {"type": "decision" | "signal" | "inconnue", …}, avec de quoi écrire la phrase
    (supervision_fiche.js, ficheMaskedText).
    """
    decision = masking_decision(cursor, poi_id)
    if decision:
        return {"type": "decision", "decision": decision["decision"], "par": AUTHOR_LABELS[author_of(decision["decided_by"])],
                "le": to_paris(decision["decided_at"]).isoformat(), "note": decision["note"] or ""}
    signal = waiting_signal(cursor, poi_id)
    if signal:
        source = signal["source"]
        return {"type": "signal", "signal": review.SIGNAL_LABELS.get(signal["signal_type"], signal["signal_type"]),
                "source": AGENT_LABELS.get(source) or review.SOURCE_LABELS.get(source, source),
                "le": to_paris(signal["detected_at"]).isoformat()}
    return {"type": "inconnue"}
