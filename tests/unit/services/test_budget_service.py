"""
Le réglage des agents et le budget qui limite leurs passages (services/budget_service.py, issues #211 et #275).

Aucune base ni réseau : le réglage en vigueur, les dépenses de llm_calls et le taux de la BCE sont remplacés par des
valeurs posées par chaque test. Le taux par défaut, 1,20 $ pour un euro, compense exactement la TVA de 20 % : un dollar
dépensé fait alors un euro TTC, et les montants se lisent sans calcul.
"""
from datetime import date, datetime, timedelta

import pytest

from services import budget_service
from services.exchange_rate_service import RateUnavailable
from utils.paris_time import to_paris

NOW = datetime(2026, 11, 19, 15, 30)    # une heure de la base, en UTC : 16 h 30 à Paris
TODAY, FIRST_OF_MONTH = date(2026, 11, 19), date(2026, 11, 1)
# Minuit à Paris le 19 et le 1er novembre, en heure UTC de la base (Paris est à UTC+1 en novembre).
DAY_START, MONTH_START = datetime(2026, 11, 18, 23, 0), datetime(2026, 10, 31, 23, 0)


class FixedDatetime(datetime):
    """Une horloge arrêtée à NOW : les tests donnent le même résultat quel que soit le jour où la CI les lance."""

    @classmethod
    def now(cls, tz=None):
        """L'heure rendue au service quand il demande l'heure actuelle : toujours NOW."""
        return NOW


def rate(usd_per_eur, day=TODAY):
    """Un taux de la BCE tel que le rend exchange_rate_service.rate_for."""
    return {"usd_per_eur": usd_per_eur, "rate_date": day, "same_day": True}


@pytest.fixture
def base(monkeypatch):
    """
    Le réglage en base (None : personne n'a rien réglé), les lignes écrites, les dépenses en dollars du jour et du
    mois des chaînes d'agents (today, month) et des voyages de Vany (vany_today, vany_month), et le taux de chaque
    jour (rates, 1,20 par défaut ; None : aucun taux connu).
    Tout est à payer par défaut, comme en production. billed_today et billed_month donnent la part à payer des chaînes
    quand le reste passe par l'abonnement ; vany_billed=False met les voyages de Vany dans l'abonnement. chains_paid et
    vany_paid disent par quoi passent les prochains appels (is_paid).
    """
    state = {"latest": None, "inserted": [], "today": 0.0, "month": 0.0, "vany_today": 0.0, "vany_month": 0.0,
             "rates": {}, "price_block": None, "billed_today": None, "billed_month": None,
             "vany_billed": True, "chains_paid": True, "vany_paid": True}

    def by_day(start, today, month):
        # Le début du jour ou le début du mois (minuit le 1er à Paris, soit 23 h UTC la veille) : chaque test compte
        # à la date NOW.
        if to_paris(start).day != 1:
            return {TODAY: today}
        return {FIRST_OF_MONTH: month - today, TODAY: today}

    def spent_by_day(start, billed_only=False):
        vany = by_day(start, state["vany_today"], state["vany_month"])
        if billed_only:
            today = state["today"] if state["billed_today"] is None else state["billed_today"]
            month = state["month"] if state["billed_month"] is None else state["billed_month"]
            return {"chains": by_day(start, today, month), "vany": vany if state["vany_billed"] else {}}
        return {"chains": by_day(start, state["today"], state["month"]), "vany": vany}

    def insert(settings, changed_by, reason=None):
        state["inserted"].append((settings, changed_by))
        state["latest"] = {**settings, "changed_at": NOW, "changed_by": changed_by, "reason": reason}

    def rate_for(day):
        if state["rates"] is None:
            raise RateUnavailable("aucun taux de la BCE connu")
        return rate(state["rates"].get(day, 1.20), day)

    # vany_block, budget_block et save_settings lisent l'heure actuelle : sans horloge arrêtée, le 1er du mois, le jour et
    # le mois commencent ensemble et by_day compte la dépense du mois comme celle du jour (CI du 1er janvier 2027).
    monkeypatch.setattr(budget_service, "datetime", FixedDatetime)
    # Le .env du poste peut couper le budget (AGENT_BUDGET_ENABLED=0) : chaque test part du budget actif par défaut.
    monkeypatch.delenv("AGENT_BUDGET_ENABLED", raising=False)
    # De même, le seuil des chaînes du jour est celui par défaut, 1 €, sauf si un test le règle (CHAINS_DAILY_LIMIT_EUR).
    monkeypatch.delenv("CHAINS_DAILY_LIMIT_EUR", raising=False)
    store = budget_service.agent_settings_store
    monkeypatch.setattr(store, "load_latest", lambda: state["latest"])
    monkeypatch.setattr(store, "insert", insert)
    monkeypatch.setattr(store, "spent_by_day", spent_by_day)
    monkeypatch.setattr(budget_service.exchange_rate_service, "rate_for", rate_for)
    # Le modèle sans tarif (price_block) : None par défaut, chaque modèle a son tarif ; le .env du poste n'est pas lu.
    monkeypatch.setattr(budget_service, "missing_price_block", lambda: state["price_block"])
    monkeypatch.setattr(budget_service, "is_paid", lambda agent=None: state["vany_paid" if agent else "chains_paid"])
    return state


def test_without_any_setting_the_test_phase_defaults_apply(base):
    """Tant que l'admin n'a rien réglé, la mise à jour automatique est activée, avec 100 € par mois, 10 € par jour et 25 € pour Vany."""
    state = budget_service.budget_state(NOW)
    assert state["services_apres_etl"] is True
    assert (state["enveloppe_du_mois_eur"], state["plafond_du_jour_eur"], state["reserve_vany_eur"]) == (100, 10, 25)
    assert state["budget_atteint"] is None and state["modifie_par"] is None


def test_a_change_keeps_what_was_not_sent_and_names_the_admin(base):
    """Couper la mise à jour automatique garde le budget tel quel, et la nouvelle ligne porte le nom de l'admin."""
    state = budget_service.save_settings({"services_after_etl": False}, "camille")
    [(settings, changed_by)] = base["inserted"]
    assert changed_by == "camille" and settings["services_after_etl"] is False
    assert (settings["monthly_budget_eur"], settings["daily_budget_eur"], settings["vany_reserve_eur"]) == (100, 10, 25)
    assert state["services_apres_etl"] is False and state["modifie_par"] == "camille"


def test_the_amounts_set_in_euros_are_also_written_in_dollars_at_the_rate_of_the_day(base):
    """Un plafond de 6 € réglé un jour où l'euro vaut 1,08 $ est aussi écrit 5,40 $ (TVA retirée), pour les branches qui lisent les dollars."""
    base["rates"] = {date.today(): 1.08}
    budget_service.save_settings({"daily_budget_eur": 6.0}, "camille")
    [(settings, _)] = base["inserted"]
    assert (settings["daily_budget_eur"], settings["daily_budget_usd"]) == (6.0, 5.4)


@pytest.mark.parametrize("changes,message", [
    ({"daily_budget_eur": 150.0}, "plafond du jour"),
    ({"vany_reserve_eur": 120.0}, "part gardée pour Vany"),
])
def test_amounts_that_do_not_fit_together_are_refused(base, changes, message):
    """Un plafond du jour ou une part de Vany plus grands que l'enveloppe du mois sont refusés, et rien n'est écrit."""
    with pytest.raises(ValueError, match=message):
        budget_service.save_settings(changes, "camille")
    assert base["inserted"] == []


ALL_AT_ZERO = {"monthly_budget_eur": 0.0, "daily_budget_eur": 0.0, "vany_reserve_eur": 0.0}


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_an_envelope_set_to_zero_without_a_reason_is_refused(base, reason):
    """Une enveloppe du mois mise à 0 sans raison écrite est refusée et rien n'est écrit (exemple de /docs envoyé tel quel le 20 novembre 2026)."""
    with pytest.raises(ValueError, match="enveloppe du mois à 0"):
        budget_service.save_settings(ALL_AT_ZERO, "camille", reason)
    assert base["inserted"] == []


def test_an_envelope_set_to_zero_with_a_reason_is_accepted(base):
    """Avec une raison écrite, l'admin peut mettre l'enveloppe du mois à 0 pour arrêter tous les passages payants."""
    state = budget_service.save_settings(ALL_AT_ZERO, "camille", "plus de crédit ce mois-ci")
    assert state["enveloppe_du_mois_eur"] == 0 and state["raison_du_changement"] == "plus de crédit ce mois-ci"


def test_the_chains_daily_limit_blocks_until_tomorrow(base):
    """Quand la journée a coûté 1 € ou plus, les chaînes attendent demain : la raison le dit en euros et garde le reste du plafond à Vany."""
    base["today"], base["month"] = 1.2, 40.0
    state = budget_service.budget_state(NOW)
    assert state["budget_atteint"].startswith("seuil du jour des chaînes atteint : 1.20 € à payer aujourd'hui "
                                              "(chaînes et Vany), une chaîne ne part que sous 1.00 € ; le reste du "
                                              "plafond du jour (10.00 €) est gardé pour Vany ; les passages reprennent demain")
    assert state["reste_du_jour_eur"] == 0 and state["reste_du_mois_eur"] == 35.0
    assert state["seuil_chaines_du_jour_eur"] == 1.0


def test_the_month_envelope_keeps_vany_share(base):
    """Les chaînes d'agents s'arrêtent quand il ne reste que la part de Vany : 75 € dépensés sur 100 €, avec 25 € gardés pour elle."""
    base["today"], base["month"] = 2.0, 75.0
    reason = budget_service.budget_state(NOW)["budget_atteint"]
    assert reason.startswith("enveloppe du mois atteinte : 75.00 € à payer pour les chaînes d'agents, 75.00 € permis "
                             "(25.00 € gardés pour Vany)")
    assert "reprennent le 01/12/2026" in reason


def test_a_raised_chains_limit_lets_passages_go_again(base, monkeypatch):
    """Un seuil des chaînes relevé à 2 € dans le .env laisse repartir les passages d'une journée qui a coûté 1,20 €."""
    base["today"], base["month"] = 1.2, 40.0
    assert budget_service.budget_state(NOW)["budget_atteint"] is not None
    monkeypatch.setenv("CHAINS_DAILY_LIMIT_EUR", "2")
    assert budget_service.budget_state(NOW)["budget_atteint"] is None


def test_the_chains_limit_never_goes_above_the_daily_cap(base):
    """Un plafond du jour baissé à 0,50 €, sous le seuil de 1 €, arrête aussi les chaînes à 0,50 € : Vany n'a pas moins que les chaînes."""
    budget_service.save_settings({"daily_budget_eur": 0.5}, "camille")
    base["today"], base["month"] = 0.6, 40.0
    state = budget_service.budget_state(NOW)
    assert state["seuil_chaines_du_jour_eur"] == 0.5
    assert "une chaîne ne part que sous 0.50 €" in state["budget_atteint"]


def test_each_day_of_spending_is_converted_at_its_own_rate(base):
    """La dépense du mois additionne chaque jour converti à son taux : 10 $ à 1,20 $ (10 €) et 10 $ à 1,00 $ (12 €) font 22 € TTC, et 20 $."""
    base["today"], base["month"] = 10.0, 20.0
    base["rates"] = {FIRST_OF_MONTH: 1.20, TODAY: 1.00}
    state = budget_service.budget_state(NOW)
    assert (state["depense_du_mois_eur"], state["depense_du_mois_usd"]) == (22.0, 20.0)
    assert state["taux"] == "taux BCE du 19/11/2026 : 1 € = 1.0000 $"


def test_a_setting_written_in_dollars_is_read_in_euros_at_the_rate_of_its_day(base):
    """Le plafond de 5 $ réglé le 20 novembre, avant les euros, se lit 5,56 € TTC au taux de ce jour-là (1,08 $)."""
    base["latest"] = {"services_after_etl": 1, "monthly_budget_usd": 400.0, "daily_budget_usd": 5.0,
                      "vany_reserve_usd": 25.0, "monthly_budget_eur": None, "daily_budget_eur": None,
                      "vany_reserve_eur": None, "changed_at": datetime(2026, 11, 20, 12, 58), "changed_by": "admin",
                      "reason": "plafond de test remis à 5 $"}
    base["rates"] = {date(2026, 11, 20): 1.08}
    assert budget_service.budget_state(NOW)["plafond_du_jour_eur"] == 5.56


def test_without_any_known_rate_passages_wait_and_the_etl_still_reads_its_setting(base):
    """Sans aucun taux de la BCE, la dépense ne se compte pas en euros : les passages attendent, mais la fin de l'ETL lit toujours son réglage."""
    budget_service.save_settings({"services_after_etl": False}, "camille")
    base["latest"].update({"monthly_budget_eur": None, "daily_budget_eur": None, "vany_reserve_eur": None})
    base["rates"] = None
    assert budget_service.load_settings()["services_after_etl"] is False
    state = budget_service.budget_state(NOW)
    assert state["budget_atteint"].startswith("taux du dollar inconnu")
    assert state["plafond_du_jour_eur"] is None and state["depense_du_jour_eur"] is None


def test_without_any_known_rate_nothing_is_written(base):
    """Sans aucun taux de la BCE, un changement de montant est refusé : rien n'est écrit en dollars au hasard."""
    base["rates"] = None
    with pytest.raises(RateUnavailable):
        budget_service.save_settings({"daily_budget_eur": 6.0}, "camille")
    assert base["inserted"] == []


def test_the_next_month_of_december_is_january():
    """L'enveloppe de décembre repart le 1er janvier de l'année suivante."""
    assert budget_service.next_month(date(2026, 12, 31)) == date(2027, 1, 1)


# --- Le jour et le mois de Paris (issue #299) ---

def test_in_winter_the_day_and_the_month_start_at_midnight_in_paris():
    """En novembre, le plafond du jour repart à minuit à Paris (23 h UTC la veille), et l'enveloppe le 1er à minuit à Paris."""
    assert budget_service.period_starts(NOW) == (DAY_START, MONTH_START)


def test_in_summer_the_day_and_the_month_start_at_midnight_in_paris():
    """En juillet, à l'heure d'été, minuit à Paris tombe à 22 h UTC la veille : le jour et le mois repartent une heure plus tôt en UTC."""
    starts = budget_service.period_starts(datetime(2026, 7, 15, 10, 0))
    assert starts == (datetime(2026, 7, 14, 22, 0), datetime(2026, 6, 30, 22, 0))


def test_at_half_past_midnight_in_paris_the_new_day_is_already_counted():
    """À 0 h 30 à Paris le 20 novembre (23 h 30 UTC le 19), la dépense de la veille ne compte plus dans le plafond du jour."""
    day_start, _ = budget_service.period_starts(datetime(2026, 11, 19, 23, 30))
    assert day_start == datetime(2026, 11, 19, 23, 0)


def test_on_the_first_of_the_month_in_paris_the_envelope_restarts_before_midnight_utc():
    """À 0 h 30 à Paris le 1er décembre (23 h 30 UTC le 30 novembre), l'enveloppe de décembre est déjà neuve."""
    day_start, month_start = budget_service.period_starts(datetime(2026, 11, 30, 23, 30))
    assert day_start == month_start == datetime(2026, 11, 30, 23, 0)


def test_a_full_envelope_names_the_next_first_of_the_month_in_paris():
    """L'enveloppe atteinte le 1er décembre à 0 h 30 à Paris (le 30 novembre en UTC) reprend le 1er janvier, pas le 1er décembre."""
    settings = {"monthly_budget_eur": 100.0, "vany_reserve_eur": 25.0, "daily_budget_eur": 10.0}
    reason = budget_service.block_reason(settings, 0.0, 80.0, 0.0, datetime(2026, 11, 30, 23, 30))
    assert "reprennent le 01/01/2027" in reason


def test_the_time_of_a_change_of_setting_is_shown_in_paris(base):
    """Un réglage changé à 10 h 49 en base, le 20 novembre, s'affiche à 11 h 49, l'heure de Paris (cas vu pendant #211)."""
    base["latest"] = {**budget_service.DEFAULTS, "changed_at": datetime(2026, 11, 20, 10, 49), "changed_by": "admin",
                      "reason": None}
    shown = budget_service.budget_state(NOW)["modifie_le"]
    assert (shown.day, shown.hour, shown.minute) == (20, 11, 49) and shown.utcoffset() == timedelta(hours=1)


def test_the_reason_of_a_change_is_kept_with_it(base):
    """La raison libre que l'admin donne à un changement est gardée avec lui, et rendue avec le réglage."""
    state = budget_service.save_settings({"daily_budget_eur": 0.0}, "camille", "test du budget atteint")
    assert state["raison_du_changement"] == "test du budget atteint" and state["budget_atteint"] is not None


def test_what_is_left_adds_up_with_what_is_spent(base):
    """Dépensé et restant s'additionnent au centime près : 2,73 € dépensés sur 10 € laissent 7,27 € à Vany (essai du 19 novembre, où 2,725 donnait 7,28)."""
    base["today"], base["month"] = 2.725, 40.0
    state = budget_service.budget_state(NOW)
    assert state["depense_du_jour_eur"] + state["reste_vany_du_jour_eur"] == pytest.approx(10.0)


def test_without_the_setting_the_budget_is_active(base):
    """Sans AGENT_BUDGET_ENABLED, comme en préprod et en prod, le budget est actif et le plafond du jour retient la file."""
    base["today"], base["month"] = 10.4, 40.0
    state = budget_service.budget_state(NOW)
    assert state["budget_actif"] is True and state["budget_atteint"] is not None


def test_a_cut_budget_lets_passages_go_past_the_daily_cap_and_the_month_envelope(base, monkeypatch):
    """Budget coupé sur le poste de développement : ni le plafond du jour ni l'enveloppe du mois ne retiennent un passage (file arrêtée le 24 novembre à 70,40 € sur 70 €)."""
    monkeypatch.setenv("AGENT_BUDGET_ENABLED", "0")
    base["today"], base["month"] = 80.0, 900.0
    assert budget_service.budget_block() is None


def test_a_cut_budget_still_counts_and_shows_the_spending(base, monkeypatch):
    """Budget coupé : les dépenses du jour et du mois restent comptées et affichées, et budget_actif dit à la supervision qu'il est coupé."""
    monkeypatch.setenv("AGENT_BUDGET_ENABLED", "0")
    base["today"], base["month"] = 10.4, 40.0
    state = budget_service.budget_state(NOW)
    assert state["budget_actif"] is False and state["budget_atteint"] is None
    assert (state["depense_du_jour_eur"], state["depense_du_mois_eur"]) == (10.4, 40.0)


def test_a_cut_budget_does_not_wait_for_the_exchange_rate(base, monkeypatch):
    """Budget coupé : même sans taux de la BCE connu, rien ne retient la file, puisque le budget ne compte plus."""
    monkeypatch.setenv("AGENT_BUDGET_ENABLED", "0")
    base["rates"] = None
    assert budget_service.budget_block() is None


def test_vany_trips_do_not_count_against_the_agent_chains(base):
    """Les voyages de Vany ne pèsent pas deux fois sur les chaînes : 70 € des chaînes et 20 € de Vany laissent passer les passages, avec 25 € gardés pour elle (#438)."""
    base["today"], base["month"] = 0.5, 70.0
    base["vany_today"], base["vany_month"] = 0.3, 20.0
    state = budget_service.budget_state(NOW)
    assert state["budget_atteint"] is None
    assert (state["permis_aux_chaines_du_mois_eur"], state["reste_du_mois_eur"]) == (75.0, 5.0)


def test_what_vany_spends_today_holds_the_chains(base):
    """Vany passe en priorité : 1,50 € de voyages dans la journée suffisent à faire attendre les chaînes, alors que Vany continue (choix du 14 décembre 2026)."""
    base["vany_today"], base["vany_month"] = 1.5, 1.5
    state = budget_service.budget_state(NOW)
    assert state["budget_atteint"].startswith("seuil du jour des chaînes atteint : 1.50 € à payer aujourd'hui")
    assert state["vany_atteint"] is None and state["reste_vany_du_jour_eur"] == 8.5


def test_vany_searches_up_to_the_daily_cap(base):
    """Vany cherche tant que la journée, chaînes et Vany ensemble, a coûté moins que le plafond du jour : 9,90 € sur 10 € la laissent chercher."""
    base["today"], base["month"] = 2.0, 40.0
    base["vany_today"], base["vany_month"] = 7.9, 7.9
    assert budget_service.vany_block() is None


def test_vany_stops_at_the_daily_cap_until_tomorrow(base):
    """À 10 € dépensés sur 10 €, chaînes et Vany ensemble, Vany ne lance plus de recherche et la raison annonce la reprise pour demain."""
    base["today"], base["month"] = 2.0, 40.0
    base["vany_today"], base["vany_month"] = 8.0, 8.0
    assert budget_service.vany_block() == ("plafond du jour épuisé : 10.00 € à payer sur 10.00 € (chaînes et Vany) ; "
                                           "Vany reprend demain, ou plus tôt si le plafond est relevé")


def test_vany_may_go_beyond_her_share_until_the_envelope_is_spent(base):
    """Vany peut dépasser sa part du mois (30 € pour 25 € gardés) tant que l'enveloppe n'est pas épuisée : elle a droit à toute l'enveloppe."""
    base["month"], base["vany_month"] = 40.0, 30.0
    assert budget_service.vany_block() is None


def test_vany_stops_when_the_month_envelope_is_spent(base):
    """Quand l'enveloppe du mois est épuisée (70 € des chaînes et 30 € de Vany sur 100 €), Vany s'arrête jusqu'au 1er du mois suivant."""
    base["month"], base["vany_month"] = 70.0, 30.0
    reason = budget_service.budget_state(NOW)["vany_atteint"]
    assert reason.startswith("enveloppe du mois épuisée : 100.00 € à payer sur 100.00 € ; Vany reprend le 01/12/2026")


def test_a_cut_budget_does_not_stop_vany(base, monkeypatch):
    """Budget coupé sur le poste de développement : Vany cherche même au-delà du plafond du jour et de l'enveloppe."""
    monkeypatch.setenv("AGENT_BUDGET_ENABLED", "0")
    base["month"], base["vany_today"], base["vany_month"] = 90.0, 12.0, 30.0
    assert budget_service.vany_block() is None


def test_without_any_known_rate_vany_waits_too(base):
    """Sans aucun taux de la BCE, la dépense de Vany ne se compte pas : elle attend avec les chaînes, pour la même raison."""
    base["rates"] = None
    state = budget_service.budget_state(NOW)
    assert state["vany_atteint"] is not None and state["vany_atteint"] == state["budget_atteint"]


def test_a_model_without_a_price_stops_vany_too(base):
    """Avec le moteur API, un modèle sans tarif arrête aussi Vany : le coût de ses recherches ne se compterait pas."""
    base["price_block"] = PRICE_BLOCK
    assert budget_service.vany_block() == PRICE_BLOCK


def test_what_vany_spends_beyond_her_share_is_taken_from_the_agent_chains(base):
    """Quand Vany dépasse sa part (30 € pour 25 € gardés), le dépassement est pris sur les chaînes : elles n'ont plus que 70 € sur 100 €."""
    base["today"], base["month"] = 2.0, 70.0
    base["vany_month"] = 30.0
    state = budget_service.budget_state(NOW)
    assert state["permis_aux_chaines_du_mois_eur"] == 70.0 and state["reste_vany_du_mois_eur"] == 0
    assert state["budget_atteint"].startswith("enveloppe du mois atteinte : 70.00 € à payer pour les chaînes d'agents, "
                                              "70.00 € permis (Vany a dépassé sa part : 30.00 € à payer pour 25.00 € gardés")


def test_the_supervision_gets_the_spending_of_the_chains_and_of_vany_apart(base):
    """La supervision reçoit à part ce que les chaînes et ce que Vany ont dépensé, le jour et le mois, et le tout sous les anciens noms."""
    base["today"], base["month"] = 3.0, 40.0
    base["vany_today"], base["vany_month"] = 0.5, 6.0
    state = budget_service.budget_state(NOW)
    assert (state["depense_chaines_du_jour_eur"], state["depense_chaines_du_mois_eur"]) == (3.0, 40.0)
    assert (state["depense_vany_du_jour_eur"], state["depense_vany_du_mois_eur"]) == (0.5, 6.0)
    assert (state["depense_du_jour_eur"], state["depense_du_mois_eur"]) == (3.5, 46.0)
    assert (state["depense_vany_du_mois_usd"], state["reste_vany_du_mois_eur"]) == (6.0, 19.0)


PRICE_BLOCK = "modèle sans tarif, les dépenses ne peuvent pas être comptées : pas de tarif pour le modèle claude-sonnet-6-0"


def test_a_model_without_a_price_holds_the_paid_passages(base):
    """Avec le moteur API, un modèle sans tarif retient les passages payants même loin du plafond, et la raison le nomme."""
    base["price_block"] = PRICE_BLOCK
    assert budget_service.budget_state(NOW)["budget_atteint"] == PRICE_BLOCK
    assert budget_service.budget_block() == PRICE_BLOCK


def test_a_model_without_a_price_is_said_before_an_unknown_rate(base):
    """Sans taux de la BCE ni tarif, la supervision dit d'abord le tarif manquant : c'est lui qu'il faut ajouter au code."""
    base["price_block"], base["rates"] = PRICE_BLOCK, None
    assert budget_service.budget_state(NOW)["budget_atteint"] == PRICE_BLOCK


def test_a_switched_off_budget_does_not_hold_for_a_missing_price(base, monkeypatch):
    """Budget coupé sur le poste de développement : un tarif manquant ne retient pas la file, comme le plafond du jour."""
    monkeypatch.setenv("AGENT_BUDGET_ENABLED", "0")
    base["price_block"] = PRICE_BLOCK
    assert budget_service.budget_state(NOW)["budget_atteint"] is None


def test_a_model_without_a_price_gives_the_reason_to_hold(monkeypatch):
    """Un modèle sans tarif, par l'API de Claude, donne la raison qui retient les passages payants ; sinon, rien ne les retient."""
    prices = budget_service.model_prices_service
    monkeypatch.setattr(prices, "missing_price_reason", lambda: "pas de tarif pour le modèle claude-sonnet-6-0")
    assert "claude-sonnet-6-0" in budget_service.missing_price_block()
    monkeypatch.setattr(prices, "missing_price_reason", lambda: None)
    assert budget_service.missing_price_block() is None


def test_what_is_to_pay_and_what_the_subscription_covers_are_shown_apart(base):
    """Sur 40 € d'appels ce mois-ci, 15 € à payer et 25 € compris dans l'abonnement sont donnés à part."""
    base["today"], base["month"], base["billed_today"], base["billed_month"] = 4.0, 40.0, 1.0, 15.0
    state = budget_service.budget_state(NOW)
    assert (state["depense_du_mois_facturee_eur"], state["depense_du_mois_equivalent_eur"]) == (15.0, 25.0)
    assert (state["depense_du_jour_facturee_eur"], state["depense_du_jour_equivalent_eur"]) == (1.0, 3.0)
    assert state["depense_du_mois_eur"] == 40.0


def test_what_the_subscription_covers_never_blocks(base):
    """830 € compris dans l'abonnement et 0,06 € à payer ne bloquent ni les chaînes ni Vany (cas du 30 décembre 2026)."""
    base["today"], base["month"], base["billed_today"], base["billed_month"] = 26.55, 830.0, 0.0, 0.0
    base["vany_today"], base["vany_month"] = 0.06, 0.06
    state = budget_service.budget_state(NOW)
    assert (state["budget_atteint"], state["vany_atteint"], state["reprise"]) == (None, None, None)
    assert (state["reste_du_mois_eur"], state["reste_vany_du_jour_eur"]) == (75.0, 9.94)


def test_what_vany_uses_from_the_subscription_is_not_taken_from_the_chains(base):
    """60 € de voyages compris dans l'abonnement ne retirent rien aux chaînes : elles gardent leurs 75 € permis."""
    base["vany_month"], base["vany_billed"] = 60.0, False
    assert budget_service.budget_state(NOW)["permis_aux_chaines_du_mois_eur"] == 75.0


def test_chains_on_the_subscription_never_wait_for_the_budget(base):
    """Vany a dépensé tout le plafond du jour, mais les chaînes passent par l'abonnement : elles partent, et seule Vany attend demain."""
    base["vany_today"], base["vany_month"], base["chains_paid"] = 10.0, 10.0, False
    state = budget_service.budget_state(NOW)
    assert state["budget_atteint"] is None and state["vany_atteint"] is not None
    assert state["reprise"] == "Vany reprend demain ; les passages continuent."


def test_vany_on_the_subscription_never_waits_for_the_budget(base):
    """Les chaînes ont atteint l'enveloppe du mois, mais Vany passe par l'abonnement : elle continue de chercher."""
    base["month"], base["vany_paid"] = 100.0, False
    state = budget_service.budget_state(NOW)
    assert state["vany_atteint"] is None and state["alerte_plafond_du_jour"] is None
    assert state["reprise"] == "Les passages payants reprennent le 01/12/2026 ; Vany continue."


@pytest.mark.parametrize("today,month,expected", [
    (0.0, 0.0, None),
    (1.0, 10.0, "Les passages payants reprennent demain ; Vany continue."),
    (10.0, 20.0, "Les passages payants et Vany reprennent demain."),
    (10.0, 80.0, "Les passages payants reprennent le 01/12/2026, Vany demain."),
    (2.0, 100.0, "Les passages payants et Vany reprennent le 01/12/2026."),
])
def test_one_line_says_who_goes_again_and_when(base, today, month, expected):
    """Une seule ligne dit qui reprend et quand : demain pour une limite du jour, le 1er du mois suivant pour l'enveloppe, rien si rien n'attend."""
    base["today"], base["month"] = today, month
    assert budget_service.budget_state(NOW)["reprise"] == expected


def test_the_line_says_what_to_fix_when_spending_cannot_be_counted(base):
    """Un modèle sans tarif fait tout attendre : la ligne donne la raison, puisqu'aucune date de reprise n'existe."""
    base["price_block"] = PRICE_BLOCK
    assert budget_service.budget_state(NOW)["reprise"] == f"Passages payants et Vany en attente : {PRICE_BLOCK}."


@pytest.mark.parametrize("engine,paid", [("claude-code", False), ("claude-api", True), ("perplexity", True),
                                         ("inconnu", True), ("", True)])
def test_only_the_subscription_is_not_paid(monkeypatch, engine, paid):
    """Seul l'abonnement Claude n'est pas payé à l'usage ; un réglage inconnu ou absent compte comme payé, par prudence."""
    monkeypatch.setattr(budget_service.llm_config.ServiceUtil, "load_env", staticmethod(lambda: None))
    monkeypatch.setenv("LLM_ENGINE", engine)
    assert budget_service.is_paid() is paid


def test_the_pepites_of_a_trip_follow_their_own_provider(monkeypatch):
    """La base par l'abonnement et les pépites par Perplexity : les chaînes ne sont pas payées, Vany l'est (réglage du 30 décembre 2026)."""
    monkeypatch.setattr(budget_service.llm_config.ServiceUtil, "load_env", staticmethod(lambda: None))
    monkeypatch.setenv("LLM_ENGINE", "claude-code")
    monkeypatch.setenv("LLM_ENGINE_PEPITES", "perplexity")
    assert (budget_service.is_paid(), budget_service.is_paid("find_pepites")) == (False, True)


def test_each_gauge_gets_its_own_billed_part(base):
    """Chaque jauge a sa part à payer : 15 € pour les chaînes ce mois-ci, rien pour Vany, 15 € pour le tout."""
    base["vany_billed"] = False
    base["today"], base["month"], base["billed_month"], base["vany_month"] = 4.0, 40.0, 15.0, 6.0
    state = budget_service.budget_state(NOW)
    assert (state["depense_chaines_du_mois_facturee_eur"], state["depense_chaines_du_mois_equivalent_eur"]) == (15.0, 25.0)
    assert (state["depense_vany_du_mois_facturee_eur"], state["depense_vany_du_mois_equivalent_eur"]) == (0, 6.0)
    assert state["depense_du_mois_facturee_eur"] == 15.0


def test_the_supervision_is_warned_when_the_daily_cap_comes_near(base):
    """À 8,50 € sur 10 €, chaînes et Vany ensemble, la supervision est prévenue que Vany va bientôt s'arrêter."""
    base["today"], base["vany_today"], base["month"], base["vany_month"] = 1.0, 7.5, 40.0, 7.5
    assert budget_service.budget_state(NOW)["alerte_plafond_du_jour"] == (
        "plafond du jour bientôt atteint : 8.50 € à payer sur 10.00 € (chaînes et Vany) ; Vany s'arrêtera à 10.00 €")


@pytest.mark.parametrize("vany_today", [5.0, 9.0])
def test_no_warning_far_from_the_daily_cap_nor_once_it_is_reached(base, vany_today):
    """Pas d'alerte loin du plafond (6 € sur 10 €), ni une fois atteint (10 € sur 10 €) : vany_atteint le dit alors."""
    base["today"], base["vany_today"], base["month"], base["vany_month"] = 1.0, vany_today, 40.0, vany_today
    assert budget_service.budget_state(NOW)["alerte_plafond_du_jour"] is None
