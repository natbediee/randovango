"""
Le contrôle par tirage au sort de la supervision (services_review._audit_sample) : quelques décisions de la règle sont
montrées à l'administratrice pour qu'elle les juge. Le filtre est en SQL : il se vérifie sur une vraie base.
"""
import json
from datetime import datetime

from services.supervision import services_review as review


def _pharmacy(base, name: str, source_id: int, service_id: int) -> int:
    """Une pharmacie à Guidel, d'une source donnée (le registre de l'État ou OSM)."""
    poi = base.insert("poi", name=name, latitude=47.79, longitude=-3.49, address="22 Rue de l'Océan, 56520 Guidel",
                      source_id=source_id, masque=0)
    base.insert("poi_service", poi_id=poi, service_id=service_id)
    return poi


def _rule_merge(base, masked: int, signal_on: int, other: int) -> None:
    """Une fusion de la règle des doublons qui masque `masked` ; son signal est posé sur `signal_on`, face à `other`."""
    base.insert("poi_signals", poi_id=signal_on, source="doublons", signal_type="doublon_service", statut="valide",
                detected_at=datetime.now(), detail=json.dumps({"autre_id": other}))
    base.insert("decisions", objet_type="poi", objet_id=masked, decision="fusionner", decided_by=review.RULE_AUTHOR,
                decided_at=datetime.now(), detail=json.dumps({"file": "doublons"}))


def test_a_state_pharmacy_merge_is_never_drawn_for_control(base):
    """Une pharmacie d'OSM fusionnée dans celle du registre n'est jamais tirée au sort, dans les deux sens du signal ; un autre doublon l'est (Guidel)."""
    finess, osm = base.insert("sources", name="finess"), base.insert("sources", name="osm")
    pharmacy = base.insert("services", name="pharmacie", category="pharmacy")
    cafe = base.insert("services", name="café", category="cafe")
    # Le signal sur la pharmacie d'OSM, face à celle du registre (le cas courant).
    ocean_osm = _pharmacy(base, "Pharmacie de l'Océan", osm, pharmacy)
    _rule_merge(base, ocean_osm, ocean_osm, _pharmacy(base, "Pharmacie de l'Ocean", finess, pharmacy))
    # Le signal sur la pharmacie du registre, qui portait le doute et que la règle a gardée.
    laita_osm = _pharmacy(base, "Pharmacie La Laïta", osm, pharmacy)
    laita_state = _pharmacy(base, "Pharmacie la Laita", finess, pharmacy)
    _rule_merge(base, laita_osm, laita_state, laita_osm)
    # Un café dessiné deux fois dans OSM : celui-là reste à contrôler.
    cafe_twin = base.insert("poi", name="Ty Kalon", latitude=47.79, longitude=-3.49, source_id=osm, masque=1)
    base.insert("poi_service", poi_id=cafe_twin, service_id=cafe)
    _rule_merge(base, cafe_twin, cafe_twin, cafe_twin + 1000)

    drawn = review._audit_sample(base.cursor, review.ALL_TABS)

    assert [row["nom"] for row in drawn] == ["Ty Kalon"]


def test_two_osm_pharmacies_merged_together_stay_drawn_for_control(base):
    """Deux pharmacies d'OSM fusionnées entre elles restent au tirage au sort : seul le registre de l'État dispense du contrôle."""
    osm = base.insert("sources", name="osm")
    pharmacy = base.insert("services", name="pharmacie", category="pharmacy")
    first, second = (_pharmacy(base, "Pharmacie de l'Église", osm, pharmacy) for _ in range(2))
    _rule_merge(base, second, second, first)

    assert [row["nom"] for row in review._audit_sample(base.cursor, review.ALL_TABS)] == ["Pharmacie de l'Église"]
