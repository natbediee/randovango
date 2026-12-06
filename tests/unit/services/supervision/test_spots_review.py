import json
from datetime import date

from services.supervision import spots_review as supervision

TODAY = date(2026, 11, 2)
CLOSED = {"id": 10, "utilisable": "non"}
USABLE = {"id": 10, "utilisable": "oui"}


def decision(kind: str, verification_id: int = 10) -> dict:
    return {"decision": kind, "verification_id": verification_id}


def test_a_doubt_of_the_agent_waits_for_a_human() -> None:
    assert supervision.spot_status(CLOSED, None) == "propose"
    assert supervision.spot_status(USABLE, None) == "normal"
    assert supervision.spot_status(None, None) == "normal"


def test_the_human_decision_prevails_over_the_agent() -> None:
    assert supervision.spot_status(CLOSED, decision("garder")) == "garde"
    assert supervision.spot_status(CLOSED, decision("retirer")) == "retire"
    # Un retrait humain tient, même si une vérification plus récente ne voit plus de problème.
    assert supervision.spot_status(USABLE, decision("retirer", 9)) == "retire"


def test_a_newer_verification_reopens_a_kept_spot() -> None:
    # Le spot a été gardé, puis une interdiction est signalée : retour à la relecture.
    assert supervision.spot_status({"id": 11, "utilisable": "non"}, decision("garder")) == "propose"
    assert supervision.spot_status({"id": 11, "utilisable": "oui"}, decision("garder")) == "garde"


def test_in_doubt_the_traveller_does_not_see_the_spot() -> None:
    assert supervision.is_hidden("propose", None, TODAY)
    assert supervision.is_hidden("retire", None, TODAY)
    assert not supervision.is_hidden("garde", None, TODAY)
    assert not supervision.is_hidden("normal", None, TODAY)


def test_a_spot_comes_back_on_its_announced_reopening() -> None:
    assert supervision.is_hidden("propose", date(2027, 5, 1), TODAY)
    assert not supervision.is_hidden("propose", date(2027, 5, 1), date(2027, 5, 1))


def test_the_reopening_is_compared_to_the_night_of_the_trip() -> None:
    from api.routers.step3 import _night_date

    class Cursor:
        def execute(self, query, params):
            self.params = params

        def fetchone(self):
            return {"start_date": date(2027, 6, 10)}

    night = _night_date(Cursor(), 301, 3)
    assert night == date(2027, 6, 12)
    # Un camping qui rouvre en mai 2027 est proposé pour un voyage en juin 2027, pas avant.
    assert not supervision.is_hidden("propose", date(2027, 5, 1), night)
    assert _night_date(Cursor(), None, 1) == date.today()     # hors séjour


def test_a_corrected_text_is_split_into_sentences() -> None:
    assert supervision.corrected_sentences("Barre de 2 m.\n\n  Pas de services. \n") == ["Barre de 2 m.", "Pas de services."]
    assert supervision.corrected_sentences("") == []     # plus rien à signaler


# Le rangement des spots par ville de l'appli (issue #409) : la ville la plus proche n'est plus cherchée qu'une fois.
RANKING_CITIES = [
    {"id": 1, "name": "Le Conquet", "commune": "Le Conquet", "latitude": 48.36, "longitude": -4.77},
    {"id": 2, "name": "Plougonvelin", "commune": "Plougonvelin", "latitude": 48.34, "longitude": -4.72},
    {"id": 3, "name": "Trézien", "commune": "Plouarzel", "latitude": 48.43, "longitude": -4.77},
    {"id": 4, "name": "Brest", "commune": "Brest", "latitude": 48.39, "longitude": -4.49},
]


def old_spot_city(spot: dict, cities: list) -> dict | None:
    """L'ancienne règle, telle qu'elle était écrite : on demande à in_city, ville après ville, si le spot y est."""
    from services.supervision.services_edit import in_city
    town = supervision.spot_town(spot)
    return next((city for city in cities
                 if in_city(town, spot.get("latitude"), spot.get("longitude"), city, cities)), None)


def test_a_spot_takes_the_same_city_as_before_the_speed_up() -> None:
    """Chaque spot se range dans la même ville qu'avant (commune de l'adresse, lieu-dit Trézien, sans commune, sans position)."""
    spots = [
        {"address": "Rue du Port, 29217 Le Conquet", "latitude": 48.34, "longitude": -4.72},
        {"address": "Kerhornou, 29810 Plouarzel", "latitude": 48.43, "longitude": -4.77},
        {"address": "Port, 29730 Guilvinec", "latitude": 47.8, "longitude": -4.28},
        {"address": None, "city_label": "Brest", "latitude": 48.34, "longitude": -4.72},
        {"address": None, "city_label": None, "latitude": 48.35, "longitude": -4.71},
        {"address": None, "city_label": None, "latitude": 48.40, "longitude": -4.50},
        {"address": None, "city_label": None, "latitude": None, "longitude": None},
    ]
    found = [supervision.spot_city(spot, RANKING_CITIES) for spot in spots]
    assert found == [old_spot_city(spot, RANKING_CITIES) for spot in spots]
    assert [city["id"] if city else None for city in found] == [1, 3, None, 4, 2, 4, None]


# Le retrait par la règle quand l'agent est sûr (issue #455).
SURE_CLOSED = {"id": 10, "statut": "toujours_valable", "utilisable": "non"}
DOUBTFUL_CLOSED = {"id": 10, "statut": "incertain", "utilisable": "non"}


def by(author: str, kind: str = "retirer", verification_id: int = 10) -> dict:
    return {"decision": kind, "verification_id": verification_id, "decided_by": author}


def test_a_spot_the_agent_is_sure_about_is_removed_by_the_rule() -> None:
    """Un spot que l'agent dit sûrement inutilisable (panneau, barrière, camping fermé) est retiré sans relecture."""
    assert supervision.removed_by_rule(SURE_CLOSED, None, cancelled_before=False)


def test_a_doubt_of_the_agent_stays_in_removal_proposed() -> None:
    """Un spot dont l'agent doute reste dans « Retrait proposé » ; un spot utilisable n'est pas touché."""
    assert not supervision.removed_by_rule(DOUBTFUL_CLOSED, None, cancelled_before=False)
    assert not supervision.removed_by_rule({"id": 10, "statut": "toujours_valable", "utilisable": "oui"}, None, False)
    assert not supervision.removed_by_rule(None, None, False)


def test_the_rule_never_overrides_a_human_decision() -> None:
    """Un spot gardé ou retiré par un humain, même pour une vérification plus ancienne, n'est pas touché par la règle."""
    assert not supervision.removed_by_rule(SURE_CLOSED, by("admin", "garder"), cancelled_before=False)
    assert not supervision.removed_by_rule(SURE_CLOSED, by("admin", "garder", 9), cancelled_before=False)
    assert not supervision.removed_by_rule(SURE_CLOSED, by("admin", "retirer"), cancelled_before=False)


def test_a_cancelled_removal_is_not_redone_by_the_rule() -> None:
    """Un retrait annulé dans la supervision n'est pas refait pour la même vérification : l'annulation est un avis humain."""
    assert not supervision.removed_by_rule(SURE_CLOSED, None, cancelled_before=True)


def test_the_rule_removes_once_per_verification() -> None:
    """Déjà retiré par la règle pour cette vérification : rien à refaire ; une nouvelle vérification sûre le retire à nouveau."""
    assert not supervision.removed_by_rule(SURE_CLOSED, by(supervision.RULE_AUTHOR), cancelled_before=False)
    assert supervision.removed_by_rule(SURE_CLOSED, by(supervision.RULE_AUTHOR, verification_id=9), False)


def test_a_spot_removed_by_the_rule_is_removed() -> None:
    """Le spot retiré par la règle compte comme retiré et reste masqué au voyageur jusqu'à sa réouverture annoncée."""
    status = supervision.spot_status(SURE_CLOSED, by(supervision.RULE_AUTHOR))
    assert status == "retire"
    assert supervision.is_hidden(status, None, TODAY)
    assert supervision.is_hidden(status, date(2027, 5, 1), TODAY)
    assert not supervision.is_hidden(status, date(2027, 5, 1), date(2027, 5, 1))


def test_a_removal_by_the_rule_follows_a_newer_verification() -> None:
    """Retiré par la règle, puis l'agent revoit le lieu utilisable : le spot revient (un retrait humain, lui, tient)."""
    assert supervision.spot_status({"id": 11, "utilisable": "oui"}, by(supervision.RULE_AUTHOR)) == "normal"
    assert supervision.spot_status({"id": 11, "utilisable": "non"}, by(supervision.RULE_AUTHOR)) == "propose"
    assert supervision.spot_status({"id": 11, "utilisable": "oui"}, by("admin")) == "retire"


class RuleCursor:
    """Un faux curseur à tuples, comme celui de verify_spots : il rend les lignes prévues, dans l'ordre des requêtes."""

    def __init__(self, rows: list):
        self.rows = rows
        self.queries = []
        self.column_names = ()

    def execute(self, query, params=None):
        self.queries.append((query, params))
        self.column_names, self.row = self.rows.pop(0) if "SELECT" in query else ((), None)

    def fetchone(self):
        return self.row


def test_the_rule_writes_a_cancellable_decision() -> None:
    """La règle écrit un retrait au nom de « règle automatique », lié à la vérification, avec le badge d'avant pour l'annuler."""
    cursor = RuleCursor([
        (("id", "statut", "utilisable"), (10, "toujours_valable", "non")),
        (("decided_by", "verification_id"), None),
        (("n",), (0,)),
        (("verifie",), (0,)),
    ])
    assert supervision.apply_removal_rule(cursor, 1368)
    insert = next(params for query, params in cursor.queries if "INSERT INTO decisions" in query)
    assert insert[:5] == ("spot", 1368, "retirer", None, supervision.RULE_AUTHOR)
    assert insert[5] == 10 and json.loads(insert[-1]) == {"avant": {"verifie": False}}


def test_the_rule_writes_nothing_after_a_human_decision() -> None:
    """Un spot déjà tranché par un humain : la règle n'écrit rien."""
    cursor = RuleCursor([
        (("id", "statut", "utilisable"), (10, "toujours_valable", "non")),
        (("decided_by", "verification_id"), ("admin", 10)),
        (("n",), (0,)),
    ])
    assert not supervision.apply_removal_rule(cursor, 1368)
    assert not any("INSERT" in query for query, _ in cursor.queries)
