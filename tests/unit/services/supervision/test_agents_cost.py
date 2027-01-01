"""
L'onglet Agents, vue « Coûts » (issue #260) : le coût des appels d'agents, calculé sur des appels écrits
à la main (sans la base), filtré par période, agent ou famille, et ville.
"""
from datetime import date, datetime

from services import exchange_rate_service
from services.supervision import agents_cost

# Un taux simple (1 € = 1 $, sans TVA dans le calcul du test) : les euros valent les dollars.
RATE = {"usd_per_eur": 1.0, "rate_date": date(2026, 12, 1), "same_day": True}


def call(agent="find_restaurants", called_at=datetime(2026, 12, 1, 10), **fields):
    """Un appel d'agent réussi sur Le Conquet, avec ses tokens et un coût d'un dollar."""
    row = {"id": 1, "called_at": called_at, "agent": agent, "model": "claude-sonnet-5-5", "engine": "claude-code",
           "etape": "année 1", "status": "reussi", "error": None, "duration_ms": 20000, "turns": 4,
           "input_tokens": 5, "output_tokens": 100, "cache_read_tokens": 1000, "cache_write_tokens": 200,
           "web_searches": 2, "pages_read": 1, "cost_usd": 1.0, "objet_type": "commune", "objet_id": 7,
           "passage_id": "p1", "city_id": 7, "ville": "Le Conquet"}
    return {**row, **fields}


def no_vat(monkeypatch):
    """Le taux du test pour tous les jours, et un euro qui vaut un dollar."""
    monkeypatch.setattr(exchange_rate_service, "rate_for", lambda day: RATE)
    monkeypatch.setattr(exchange_rate_service, "usd_to_eur", lambda usd, rate: round(usd, 2))


def test_each_agent_belongs_to_its_family():
    """Un agent se range dans sa famille : services par catégorie, spots, pépites, et « Autres » pour le reste."""
    assert [agents_cost.family_of(agent) for agent in
            ("find_restaurants", "prove_laveries", "verify_spots", "discover_places", "plan_trip")] == [
        "restaurants", "laveries", "spots", "pepites", "autres"]


def test_tokens_of_a_call_include_the_cache():
    """Les tokens d'un appel comptent le cache lu et écrit : l'entrée seule n'en compte que quelques-uns (remarque de #273)."""
    assert agents_cost.call_tokens(call()) == 1305


def test_filters_keep_only_the_chosen_day_family_and_city():
    """Les filtres gardent le jour de Paris, la famille et la ville choisis ; un filtre vide garde tout."""
    calls = [call(), call(agent="verify_spots"), call(city_id=9), call(called_at=datetime(2026, 12, 2, 10))]

    kept = agents_cost.keep(calls, jour=date(2026, 12, 1), famille="restaurants", city_id=7)

    assert kept == [calls[0]]
    assert agents_cost.keep(calls) == calls


def test_a_call_late_in_the_evening_counts_on_its_paris_day():
    """Un appel à 23 h 30 UTC le 1er décembre compte le 2 décembre, jour de Paris."""
    late = call(called_at=datetime(2026, 12, 1, 23, 30))

    assert agents_cost.keep([late], jour=date(2026, 12, 2)) == [late]


def test_totals_give_average_cost_and_cost_per_object(monkeypatch):
    """Le haut de la vue : appels, échecs, coût moyen d'un appel et coût par objet traité (un objet compté une fois)."""
    no_vat(monkeypatch)
    calls = [call(), call(status="echec"), call(objet_id=8)]

    totals = agents_cost.totals(calls, agents_cost.rates_by_day(calls))

    assert (totals["appels"], totals["echecs"], totals["objets"]) == (3, 1, 2)
    assert (totals["cout_eur"], totals["cout_moyen_eur"], totals["cout_par_objet_eur"]) == (3.0, 1.0, 1.5)


def test_the_total_shows_apart_what_is_to_pay_and_what_is_included(monkeypatch):
    """Le haut de la vue sépare ce qui est à payer (Perplexity, API de Claude) de ce qui est compris dans l'abonnement."""
    no_vat(monkeypatch)
    calls = [call(engine="perplexity", cost_usd=0.06), call(engine="api", cost_usd=0.5), call(cost_usd=6.8)]
    totals = agents_cost.totals(calls, agents_cost.rates_by_day(calls))
    assert (totals["a_payer_eur"], totals["compris_eur"]) == (0.56, 6.8)


def test_a_view_without_the_subscription_has_nothing_included(monkeypatch):
    """Quand tous les appels sont payés à l'usage, comme en production, rien n'est compris dans l'abonnement."""
    no_vat(monkeypatch)
    calls = [call(engine="perplexity")]
    totals = agents_cost.totals(calls, agents_cost.rates_by_day(calls))
    assert (totals["a_payer_eur"], totals["compris_eur"]) == (1.0, 0)


def test_each_call_says_if_its_cost_is_to_pay():
    """Dans le détail, un appel par Perplexity ou par l'API de Claude est à payer ; un appel par l'abonnement est compris."""
    calls = [call(engine=engine) for engine in ("claude-code", "api", "perplexity")]
    assert [row["a_payer"] for row in agents_cost.last_calls(calls, None)] == [True, True, False]


def test_the_agent_table_puts_the_most_expensive_first(monkeypatch):
    """Le bilan par agent met le plus coûteux d'abord, avec son coût moyen, sa durée moyenne et son modèle."""
    no_vat(monkeypatch)
    calls = [call(), call(agent="verify_spots", cost_usd=3.0, duration_ms=10000)]

    rows = agents_cost.by_agent(calls, agents_cost.rates_by_day(calls))

    assert [row["agent"] for row in rows] == ["verify_spots", "find_restaurants"]
    assert (rows[0]["cout_moyen_eur"], rows[0]["duree_moyenne_ms"], rows[0]["modele"]) == (3.0, 10000, "claude-sonnet-5-5")


def test_days_are_split_by_family():
    """Le graphique par jour répartit les tokens de chaque jour par famille d'agents."""
    calls = [call(), call(agent="verify_spots"), call(called_at=datetime(2026, 12, 2, 10))]

    days = agents_cost.by_day(calls, None)

    assert [day["familles"] for day in days] == [{"restaurants": 1305, "spots": 1305}, {"restaurants": 1305}]


def test_passages_name_their_main_agents_and_cities(monkeypatch):
    """Un passage dit ses deux agents les plus coûteux et ses villes ; les appels sans passage n'en font pas partie."""
    no_vat(monkeypatch)
    calls = [call(), call(agent="prove_restaurants", cost_usd=2.0), call(agent="analyze_restaurants", cost_usd=0.5),
             call(passage_id=None)]

    rows = agents_cost.by_passage(calls, agents_cost.rates_by_day(calls), {"p1": {"chain": "services", "ville": "Le Conquet"}})

    assert len(rows) == 1
    assert (rows[0]["appels"], rows[0]["chaine"], rows[0]["villes"]) == (3, "services", ["Le Conquet"])
    assert rows[0]["agents_principaux"] == ["Preuves des restaurants", "Recherche des restaurants"]


def test_a_vany_passage_is_named_voyage():
    """Un passage de Vany (pépites d'un voyage) n'est pas dans la table passages : il s'appelle « voyage »."""
    rows = agents_cost.by_passage([call(agent="find_pepites", objet_type="plan")], None, {})

    assert rows[0]["chaine"] == "voyage"


def test_agents_are_named_in_french():
    """Chaque agent a un nom en français pour la page ; un agent inconnu garde son nom de code."""
    assert [agents_cost.agent_label(agent) for agent in ("find_supermarches", "verify_spots", "plan_trip")] == [
        "Recherche des supermarchés", "Vérification des spots", "plan_trip"]


def test_the_last_month_keeps_calls_from_a_date_on():
    """La période par défaut, le dernier mois, garde les appels à partir d'une date (depuis)."""
    calls = [call(called_at=datetime(2026, 11, 1, 10)), call()]

    assert agents_cost.keep(calls, depuis=date(2026, 11, 7)) == [calls[1]]


def test_filters_offer_only_families_with_calls_and_newest_cities_first():
    """Le filtre ne propose que les familles qui ont des appels, et les villes de la dernière intégrée à la première."""
    calls = [call(), call(city_id=9, ville="Quiberon")]
    integrated = {7: datetime(2026, 11, 20), 9: datetime(2026, 12, 6)}

    offered = agents_cost.choices(calls, {}, integrated)

    assert [family["cle"] for family in offered["familles"]] == ["restaurants"]
    assert [city["nom"] for city in offered["villes"]] == ["Quiberon", "Le Conquet"]


def test_the_chosen_period_applies_to_the_whole_view(monkeypatch):
    """Un jour choisi s'applique à toute la vue : les chiffres comme le graphique par jour ne comptent que lui."""
    no_vat(monkeypatch)
    calls = [call(), call(called_at=datetime(2026, 12, 2, 10))]

    view = agents_cost.read_cost(calls, {}, {"jour": date(2026, 12, 2)})

    assert view["totaux"]["appels"] == 1
    assert [day["jour"] for day in view["par_jour"]] == [date(2026, 12, 2)]
    assert (view["choix"]["premier_jour"], view["choix"]["dernier_jour"]) == (date(2026, 12, 1), date(2026, 12, 2))


def test_the_most_recent_calls_come_first_with_their_city():
    """Le détail des appels commence par le plus récent et garde la ville, pour y mener."""
    calls = [call(), call(called_at=datetime(2026, 12, 2, 10), agent="verify_spots", objet_type="spot", objet_id=42)]

    rows = agents_cost.last_calls(calls, None)

    assert [(row["agent"], row["objet_type"], row["city_id"]) for row in rows] == [
        ("verify_spots", "spot", 7), ("find_restaurants", "commune", 7)]


def test_a_call_names_its_provider_and_who_searched_the_web():
    """Chaque appel dit qui a répondu et qui a cherché sur le web : Perplexity, ou Claude avec la façon de le payer."""
    calls = [call(engine=engine) for engine in ("claude-code", "api", "perplexity")]
    rows = agents_cost.last_calls(calls, None)
    assert [(row["fournisseur"], row["recherches_par"]) for row in rows] == [
        ("Perplexity", "Perplexity"), ("Claude (API)", "Claude"), ("Claude (abonnement)", "Claude")]


def test_steps_of_a_service_agent_are_said_plainly():
    """Les étapes d'un agent de services se lisent en clair : lieux ouverts toute l'année ou l'été seulement, zone d'une grande ville, preuves."""
    assert [agents_cost.step_label(step) for step in
            ("année 2", "été", "analyse", "preuves, lot 1", "zone 3 / 7, année 2", None)] == [
        "recherche n° 2 des lieux ouverts toute l'année", "recherche des lieux ouverts l'été seulement",
        "relecture de tous les lieux trouvés", "recherche de preuves, lot 1",
        "zone 3 sur 7 : recherche n° 2 des lieux ouverts toute l'année", None]


def test_a_commune_costs_all_the_calls_of_its_family_in_the_week(monkeypatch):
    """Le coût moyen d'une commune réunit recherches, analyse, preuves et échecs de la semaine, divisés par les communes cherchées jusqu'à l'analyse."""
    no_vat(monkeypatch)
    calls = [call(passage_id="p1"), call(passage_id="p1", agent="analyze_restaurants"),
             call(passage_id="p1", agent="prove_restaurants"),
             call(passage_id="p2", status="erreur"),                                   # un passage coupé : payé, sans commune
             call(passage_id="p3"), call(passage_id="p3", agent="analyze_restaurants")]

    rows = agents_cost.commune_cost_by_week(calls, {date(2026, 12, 1): RATE})

    assert rows == [{"semaine": date(2026, 11, 30), "restaurants": {"communes": 2, "cout_moyen_eur": 3.0},
                     "commerces": {"communes": 0, "cout_moyen_eur": None}}]


def test_a_big_city_counts_once_even_with_one_analysis_per_zone(monkeypatch):
    """Une grande ville cherchée par zones a une analyse par zone, mais elle ne compte que pour une commune."""
    no_vat(monkeypatch)
    calls = [call(agent="analyze_commerces", etape="zone 1 / 2, analyse"),
             call(agent="analyze_commerces", etape="zone 2 / 2, analyse")]

    rows = agents_cost.commune_cost_by_week(calls, {date(2026, 12, 1): RATE})

    assert rows[0]["commerces"] == {"communes": 1, "cout_moyen_eur": 2.0}


def test_the_weeks_go_from_the_oldest_to_the_newest_and_ignore_the_filters(monkeypatch):
    """Les semaines vont de la plus ancienne à la plus récente, et le tableau garde l'avant même quand la période choisie est courte."""
    no_vat(monkeypatch)
    before = [call(called_at=datetime(2026, 11, 24, 10), passage_id="old"),
              call(called_at=datetime(2026, 11, 24, 10), passage_id="old", agent="analyze_restaurants")]
    after = [call(passage_id="new", agent="analyze_restaurants"), call(agent="verify_spots")]

    view = agents_cost.read_cost(before + after, {}, {"jour": date(2026, 12, 1)})

    assert [row["semaine"] for row in view["cout_commune"]] == [date(2026, 11, 23), date(2026, 11, 30)]
    assert [row["restaurants"]["cout_moyen_eur"] for row in view["cout_commune"]] == [2.0, 1.0]


def test_the_new_year_search_step_is_said_plainly():
    """L'étape « toute l'année (2/2) » se lit « recherche 2 sur 2 des lieux ouverts toute l'année », zone comprise."""
    assert [agents_cost.step_label(step) for step in ("toute l'année (2/2)", "zone 3 / 7, toute l'année (1/2)")] == [
        "recherche 2 sur 2 des lieux ouverts toute l'année", "zone 3 sur 7 : recherche 1 sur 2 des lieux ouverts toute l'année"]
