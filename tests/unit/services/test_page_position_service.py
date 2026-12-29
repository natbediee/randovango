"""La règle qui place un service « position introuvable » par la position de sa page (services/page_position_service.py)."""
import json
from unittest.mock import MagicMock

from services import page_position_service as rule
from services.supervision import services_review as review

ONE_POSITION = '<div data-lat="48.4567179" data-lng="-5.0957935"></div>'
LIST_PAGE = '<div data-lat="48.4567179" data-lng="-5.0957935"></div><div data-lat="48.3581" data-lng="-4.7708"></div>'
# La fiche de Mac Ludo avec deux lieux voisins « à proximité », écrits sur le lien de leur propre page (issue #509).
PAGE_WITH_NEIGHBOURS = ('<div data-lat="48.4567179" data-lng="-5.0957935"></div>'
                        '<a href="/offres/creperie-ty-korn/" data-lat="48.4573" data-lng="-5.0960">'
                        '<a href="/offres/phare-du-creac-h/" data-lat="48.4594" data-lng="-5.1311">')
OUESSANT = {"name": "Ouessant", "insee": "29155"}
MAC_LUDO = {"id": 32017, "name": "Mac Ludo", "address": "Bourg de Lampaul, 29242 Ouessant",
            "url": "https://www.ouessant-tourisme.com/offres/mac-ludo-ouessant-fr-6275356/"}


def _judge(monkeypatch, page, commune=OUESSANT, insees=("29155",)):
    """Ce que la règle ferait de Mac Ludo avec cette page et cette commune au point lu."""
    monkeypatch.setattr(rule, "read_page", lambda url: page)
    monkeypatch.setattr(rule, "get_commune_at", lambda latitude, longitude: commune)
    cursor = MagicMock()
    cursor.fetchall.return_value = [{"insee": insee} for insee in insees]
    return rule.judge(cursor, MAC_LUDO)


def test_one_position_in_its_commune_places_the_service(monkeypatch):
    """Mac Ludo (Ouessant) : sa fiche d'office de tourisme donne une seule position, dans sa commune, il est placé."""
    assert _judge(monkeypatch, ONE_POSITION) == (rule.PLACED, (48.4567179, -5.0957935))


def test_a_list_page_places_nothing(monkeypatch):
    """Une page de liste (plusieurs positions) ne place rien : le service reste à confirmer."""
    assert _judge(monkeypatch, LIST_PAGE) == (rule.SEVERAL, None)


def test_a_page_with_neighbours_places_the_service_at_its_own_position(monkeypatch):
    """Une fiche qui montre aussi des lieux voisins « à proximité » place le service à la position de son lieu (issue #509)."""
    assert _judge(monkeypatch, PAGE_WITH_NEIGHBOURS) == (rule.PLACED, (48.4567179, -5.0957935))


def test_a_page_with_neighbours_out_of_its_commune_places_nothing(monkeypatch):
    """Le lieu principal d'une page avec voisins, hors de la commune du service, ne place rien."""
    judged = _judge(monkeypatch, PAGE_WITH_NEIGHBOURS, commune={"name": "Brest", "insee": "29019"})
    assert judged[0] == rule.OUT_OF_COMMUNE


def test_a_position_out_of_its_commune_places_nothing(monkeypatch):
    """Une position hors de la commune du service ne place rien : la page parle sans doute d'un autre lieu."""
    assert _judge(monkeypatch, ONE_POSITION, commune={"name": "Brest", "insee": "29019"})[0] == rule.OUT_OF_COMMUNE


def test_a_position_in_no_commune_places_nothing(monkeypatch):
    """Un point que l'État ne range dans aucune commune (en mer : La Baie des Singes, Marseille) ne place rien."""
    assert _judge(monkeypatch, ONE_POSITION, commune=None)[0] == rule.OUT_OF_COMMUNE


def test_the_address_commune_is_enough(monkeypatch):
    """Sans ville de passage dans cette commune, celle que nomme l'adresse après le code postal suffit."""
    assert _judge(monkeypatch, ONE_POSITION, insees=())[0] == rule.PLACED


def test_a_page_that_does_not_answer_places_nothing(monkeypatch):
    """Une page qui ne répond pas ne place rien : le service sera repris au passage suivant."""
    assert _judge(monkeypatch, None) == (rule.NO_PAGE, None)


def _signals(*details):
    cursor = MagicMock()
    cursor.fetchall.return_value = [{"detail": json.dumps(detail)} for detail in details]
    return cursor


def test_only_a_service_waiting_for_its_position_alone_is_taken():
    """Seul un service qui n'attend que sa position, avec la fiche préparée par l'agent, est repris par la règle."""
    waiting = {"raison": "position introuvable", "fiche": {"genre": "crêperie"}}
    assert rule.only_position_missing(_signals(waiting), 1)
    assert not rule.only_position_missing(_signals(waiting, {"raison": "registre : enseigne fermée"}), 1)
    assert not rule.only_position_missing(_signals({"raison": "position introuvable", "fiche": {}}), 1)
    assert not rule.only_position_missing(_signals(), 1)


def test_a_service_put_back_by_a_human_is_not_taken():
    """Un service dont une confirmation a été annulée (un humain l'a remis en attente) n'est pas repris."""
    cursor = MagicMock()
    cursor.fetchall.return_value = []
    rule.waiting_services(cursor)
    sql = " ".join(cursor.execute.call_args_list[0][0][0].split())
    assert "d.decision = 'valider_pepite' AND d.annulee_at IS NOT NULL" in sql


def test_placing_confirms_by_the_rule_without_the_verified_badge(monkeypatch):
    """Le service est confirmé sous le nom de la règle, avec la position de sa page, et reste sans le badge « Vérifié »."""
    calls = []
    monkeypatch.setattr(review, "decide_one", lambda *args, **kwargs: calls.append(("decide", args[1:], kwargs)))
    monkeypatch.setattr(rule.service_store, "set_verified", lambda cursor, poi_id, verified: calls.append(("badge", poi_id, verified)))
    rule.place(None, 32017, (48.4567179, -5.0957935))
    assert calls == [("decide", ("confirmer", 32017, "valider_pepite", rule.NOTE, "règle automatique", None),
                      {"position": (48.4567179, -5.0957935)}),
                     ("badge", 32017, False)]


def test_the_position_goes_through_the_decision_to_be_cancelled(monkeypatch):
    """La position donnée en confirmant est gardée dans la décision : l'annuler remet le service masqué et sans position."""
    monkeypatch.setattr(review.service_store, "save_validated_sheet", lambda *args: None)
    cursor = MagicMock()
    cursor.fetchall.return_value = [{"id": 5, "poi_id": 32017, "source": "agent_commerces", "signal_type": "a_confirmer",
                                     "detail": json.dumps({"raison": "position introuvable", "fiche": {"genre": "bar"}})}]
    cursor.fetchone.return_value = {column: None for column in review.APPLIED_COLUMNS} | {"masque": 1}
    review.decide_one(cursor, "confirmer", 32017, "valider_pepite", "", "règle automatique", None,
                      position=(48.4567179, -5.0957935))
    sql = [(" ".join(call[0][0].split()), call[0][1] if len(call[0]) > 1 else None) for call in cursor.execute.call_args_list]
    assert ("UPDATE poi SET masque = %s, latitude = %s, longitude = %s, commune = %s WHERE id = %s",
            (0, 48.4567179, -5.0957935, None, 32017)) in sql
    detail = json.loads(next(params[-1] for query, params in sql if query.startswith("INSERT INTO decisions")))
    assert detail["avant"] == {"masque": 1, "latitude": None, "longitude": None}


def test_a_busy_database_skips_the_service_without_stopping(monkeypatch):
    """La base occupée par un passage (« Lock wait timeout », Ferme Soubille, 6 décembre 2026) : le service n'est pas placé, la règle continue."""
    import mysql.connector

    def busy(cursor, write, label):
        raise mysql.connector.DatabaseError(msg="Lock wait timeout exceeded", errno=1205)

    monkeypatch.setattr(rule.MySQLUtils, "exclusive_commit", busy)
    connection = MagicMock()
    assert rule.place_alone(connection, MagicMock(), MAC_LUDO, (48.4567179, -5.0957935)) is False
    connection.rollback.assert_called_once()


def test_placing_goes_through_the_common_write_lock(monkeypatch):
    """Le placement passe sous le verrou commun des écritures, comme les passages des agents."""
    locked = []
    monkeypatch.setattr(rule.MySQLUtils, "exclusive_commit", lambda cursor, write, label: locked.append(label))
    assert rule.place_alone(MagicMock(), MagicMock(), MAC_LUDO, (48.4567179, -5.0957935)) is True
    assert locked == ["la position de Mac Ludo"]


def _place_waiting(monkeypatch, outcomes, written=True, trial=False):
    """Passe la règle sur des services aux issues données (poi.id -> issue) ; rend les services envoyés aux doublons."""
    services = [{**MAC_LUDO, "id": poi_id} for poi_id in outcomes]
    shown = []
    monkeypatch.setattr(rule.MySQLUtils, "connect", lambda: MagicMock())
    monkeypatch.setattr(rule.MySQLUtils, "disconnect", lambda connection: None)
    monkeypatch.setattr(rule, "waiting_services", lambda cursor, city, poi_ids, limit: services)
    monkeypatch.setattr(rule, "judge", lambda cursor, poi: (outcomes[poi["id"]], (48.4567179, -5.0957935)))
    monkeypatch.setattr(rule, "place_alone", lambda connection, cursor, poi, position: written)
    monkeypatch.setattr(rule.poi_duplicates_service, "after_shown", lambda poi_ids: shown.append(poi_ids))
    rule.place_waiting(trial=trial)
    return shown


def test_placed_services_go_through_the_duplicates_rule(monkeypatch):
    """Les services placés passent ensuite par la règle des doublons de leur commune (issue #508 : Le Coq Noir restait à côté de son jumeau d'OSM)."""
    assert _place_waiting(monkeypatch, {32017: rule.PLACED, 32018: rule.SEVERAL, 32019: rule.PLACED}) == [[32017, 32019]]


def test_nothing_placed_runs_no_duplicates_rule(monkeypatch):
    """Sans service placé (pages sans position, ou écriture impossible), la règle des doublons ne repasse pas."""
    assert _place_waiting(monkeypatch, {32017: rule.NO_POSITION}) == []
    assert _place_waiting(monkeypatch, {32017: rule.PLACED}, written=False) == []


def test_a_trial_runs_no_duplicates_rule(monkeypatch):
    """À l'essai, rien n'est affiché : la règle des doublons ne repasse pas."""
    assert _place_waiting(monkeypatch, {32017: rule.PLACED}, trial=True) == []
