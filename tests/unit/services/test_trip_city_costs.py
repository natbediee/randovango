"""
Ce que coûtent un voyage et une ville ajoutée, lu dans llm_calls (services/llm_calls_service.py, issue #207).
Les bilans de la base sont remplacés par des lignes écrites ici : rien n'est lu ni appelé.
"""
from decimal import Decimal

from services import llm_calls_service


def trip(zone: str, days: int, equivalent: str, billed: str = "0") -> dict:
    """Une ligne du bilan « voyage_zone » : un voyage, ses jours, sa zone et ses deux coûts (la base rend des Decimal)."""
    return {"zone": zone, "jours": days, "cout_facture_usd": Decimal(billed), "cout_equivalent_usd": Decimal(equivalent)}


def city(equivalent: str, billed: str = "0") -> dict:
    """Une ligne du bilan « ville » : une ville et ses deux coûts."""
    return {"cout_facture_usd": Decimal(billed), "cout_equivalent_usd": Decimal(equivalent)}


def test_a_trip_in_a_new_zone_is_set_apart_from_a_trip_in_a_searched_zone():
    """Les voyages où Vany a dû chercher sont moyennés à part de ceux où elle n'a fait que choisir (0,85 $ contre 0,05 $ en décembre 2026)."""
    summary = llm_calls_service.trips_by_zone([trip("nouvelle", 1, "0.8"), trip("nouvelle", 1, "1.0"),
                                               trip("deja_cherchee", 1, "0.05")])
    new, searched = summary
    assert (new["zone"], new["voyages"], new["equivalent_par_voyage_usd"]) == ("nouvelle", 2, 0.9)
    assert (searched["zone"], searched["voyages"], searched["equivalent_par_voyage_usd"]) == ("deja_cherchee", 1, 0.05)


def test_the_cost_per_day_divides_by_all_the_days_of_the_zone():
    """Le coût par jour divise le coût des voyages par tous leurs jours : un voyage de 7 jours pèse 7 fois un voyage d'un jour (voyage 371)."""
    new = llm_calls_service.trips_by_zone([trip("nouvelle", 7, "0.98"), trip("nouvelle", 1, "0.62")])[0]
    assert new["jours"] == 8
    assert new["equivalent_par_voyage_usd"] == 0.8
    assert new["equivalent_par_jour_usd"] == 0.2


def test_the_billed_cost_and_the_api_equivalent_stay_apart():
    """Le coût facturé par l'API et l'équivalent API de l'abonnement ne sont jamais additionnés dans le bilan d'un voyage."""
    new = llm_calls_service.trips_by_zone([trip("nouvelle", 2, "1.0", billed="0.4")])[0]
    assert new["facture_par_voyage_usd"] == 0.4
    assert new["equivalent_par_voyage_usd"] == 1.0
    assert new["facture_par_jour_usd"] == 0.2


def test_a_zone_without_any_trip_has_no_average():
    """Sans aucun voyage dans une zone déjà cherchée, sa moyenne reste vide au lieu de valoir 0 $."""
    searched = llm_calls_service.trips_by_zone([trip("nouvelle", 1, "0.8")])[1]
    assert searched["voyages"] == 0
    assert searched["equivalent_par_voyage_usd"] is None
    assert searched["equivalent_par_jour_usd"] is None


def test_the_cost_of_a_city_gives_its_average_and_its_median():
    """Une ville repassée plusieurs fois tire la moyenne vers le haut : la médiane dit ce que coûte une ville ajoutée une fois (jusqu'à 26 $ en décembre 2026)."""
    summary = llm_calls_service.cities_summary([city("2.0"), city("2.2"), city("26.0")])
    assert summary["villes"] == 3
    assert summary["equivalent_moyen_usd"] == 10.0667
    assert summary["equivalent_median_usd"] == 2.2


def test_without_any_city_the_city_summary_is_empty():
    """Sans aucune ville mesurée, le coût d'une ville ajoutée reste vide."""
    summary = llm_calls_service.cities_summary([])
    assert summary == {"villes": 0, "facture_moyen_usd": None, "facture_median_usd": None,
                       "equivalent_moyen_usd": None, "equivalent_median_usd": None}


def test_each_agent_is_averaged_over_the_cities_it_worked_on():
    """Un agent passé dans peu de villes (les preuves des laveries) est moyenné sur ses propres villes, pas sur toutes."""
    rows = [{"agent": "prove_laveries", "villes": 4, "cout_facture_usd": Decimal("0"),
             "cout_equivalent_usd": Decimal("0.4")}]
    assert llm_calls_service.cost_per_city(rows) == [{"agent": "prove_laveries", "villes": 4,
                                                      "facture_par_ville_usd": 0.0, "equivalent_par_ville_usd": 0.1}]


def test_the_report_reads_the_three_reports_of_the_base(monkeypatch):
    """Le bilan du coût d'un voyage et d'une ville lit les bilans voyage_zone, ville et ville_agent, sans les voyages dans la ville."""
    reports = {"voyage_zone": [trip("nouvelle", 1, "0.8")], "ville": [city("2.0")],
               "ville_agent": [{"agent": "find_restaurants", "villes": 1, "cout_facture_usd": Decimal("0"),
                                "cout_equivalent_usd": Decimal("0.43")}]}
    monkeypatch.setattr(llm_calls_service, "load_cost_report", lambda by: reports[by])
    costs = llm_calls_service.trip_and_city_costs()
    assert costs["voyages"][0]["equivalent_par_voyage_usd"] == 0.8
    assert costs["ville"]["equivalent_moyen_usd"] == 2.0
    assert costs["ville_par_agent"][0]["equivalent_par_ville_usd"] == 0.43
    text = llm_calls_service.trip_and_city_text(costs)
    assert "Coût d'un voyage, selon sa zone :" in text
    assert "agent : find_restaurants" in text
