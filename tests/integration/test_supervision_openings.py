"""
Fixer l'ouverture d'un spot, la refixer, puis annuler : chaque annulation ne défait que son propre geste.
"""
import pytest

URL = "/api/supervision/decisions"


@pytest.fixture
def spot(base) -> int:
    """Un parking dont l'agent a lu l'ouverture : toute l'année."""
    return base.insert("spots", name="Parking du phare", type="PARKING JOUR ET NUIT", latitude=48.33, longitude=-4.77,
                       address="29217 Plougonvelin", opening_period="Toute l'année", ouverture_statut="toute_annee")


def fix_opening(admin_api, spot: int, start: str, end: str) -> int:
    """Fixe une période d'ouverture, comme « Fixer l'ouverture » dans « Tous les spots » ; rend le numéro de la décision."""
    body = {"objet": "ouverture", "objet_id": spot, "statut": "periode", "debut": start, "fin": end}
    answer = admin_api.post(URL, json=body)
    assert answer.status_code == 200
    [decision_id] = answer.json()["decision_ids"]
    return decision_id


def opening_of(base, spot: int) -> tuple:
    """L'ouverture enregistrée sur le spot."""
    [row] = base.read("SELECT ouverture_statut, ouverture_debut, ouverture_fin FROM spots WHERE id = %s", spot)
    return row["ouverture_statut"], row["ouverture_debut"], row["ouverture_fin"]


def test_cancelling_a_second_opening_gives_back_the_first(admin_api, base, spot):
    """Ouverture fixée puis refixée : annuler la seconde rend la première, puis annuler la première rend la lecture de l'agent."""
    first = fix_opening(admin_api, spot, "01/04", "31/10")
    second = fix_opening(admin_api, spot, "01/05", "30/09")
    assert opening_of(base, spot) == ("periode", "05-01", "09-30")
    assert admin_api.delete(f"{URL}/{second}").status_code == 200
    assert opening_of(base, spot) == ("periode", "04-01", "10-31")
    assert admin_api.delete(f"{URL}/{first}").status_code == 200
    assert opening_of(base, spot) == ("toute_annee", None, None)


def test_an_opening_fixed_twice_counts_for_one_spot(admin_api, spot):
    """L'accueil compte les spots dont l'ouverture est fixée : refixer la même ne fait pas un spot de plus."""
    fix_opening(admin_api, spot, "01/04", "31/10")
    fix_opening(admin_api, spot, "01/05", "30/09")
    summary = admin_api.get("/api/supervision/reviews/summary")
    assert summary.status_code == 200, summary.text
    assert summary.json()["spots"]["ouvertures"] == 1
