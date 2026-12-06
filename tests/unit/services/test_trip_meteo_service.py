"""
La météo d'une ville pour les jours d'un voyage (services/trip_meteo_service, issue #371) : la prévision jusqu'à J+6,
la tendance de J+7 à J+15, le temps habituel à cette période au-delà. Ni réseau ni base : la base, l'ETL météo et
les appels à Open-Meteo sont remplacés.
"""
from datetime import date, timedelta

import pytest

from services import trip_meteo_service as service

TODAY = date(2026, 11, 28)
PLOUGONVELIN = {"id": 2, "name": "Plougonvelin", "latitude": 48.34, "longitude": -4.72}


def day(offset: int) -> date:
    """Le jour J+offset, compté depuis TODAY."""
    return TODAY + timedelta(days=offset)


def stored_row(when: date) -> dict:
    """Une ligne de la table weather pour ce jour."""
    return {"date": when, "temp_max_c": 11.0, "temp_min_c": 6.0, "precipitation_mm": 0.0, "wind_max_kmh": 20.0,
            "weather_code": 3}


def open_meteo_row(when: date, temp_max=10.0, code=3) -> tuple:
    """Un jour tel que le rend Open-Meteo (voir api_meteo.daily_to_tuples)."""
    return (when.isoformat(), temp_max, temp_max - 6, 1.0, 25.0, code, 3.0)


@pytest.fixture
def no_open_meteo(monkeypatch):
    """Aucune base ni Open-Meteo : tout appel réel ferait échouer le test."""
    def forbidden(*args, **kwargs):
        raise AssertionError("appel inattendu")
    for name in ("read_stored_forecasts", "run_meteo_etl", "extract_forecast_between", "extract_archive_between"):
        monkeypatch.setattr(service, name, forbidden)


def test_the_trip_days_start_on_the_departure_day():
    """Un départ le 1er décembre à Plougonvelin montre du 1er au dernier jour du voyage, pas les jours qui suivent aujourd'hui (essai du 28 novembre 2026)."""
    assert service.trip_days(date(2026, 12, 1), date(2026, 12, 4), TODAY) == [
        date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)]


def test_days_already_gone_are_not_shown():
    """Un voyage parti avant-hier ne montre la météo qu'à partir d'aujourd'hui."""
    assert service.trip_days(day(-2), day(1), TODAY) == [day(0), day(1)]


@pytest.mark.parametrize("offset, kind", [(0, "forecast"), (6, "forecast"), (7, "trend"), (15, "trend"),
                                          (16, "season"), (200, "season")])
def test_each_day_gets_its_kind_from_its_distance(offset, kind):
    """Jusqu'à J+6 une prévision, de J+7 à J+15 une tendance, au-delà le temps habituel à cette période."""
    assert service.meteo_kind(day(offset), TODAY) == kind


def test_a_near_trip_uses_the_stored_forecasts(no_open_meteo, monkeypatch):
    """Un voyage dans les 7 jours prend les prévisions du tour quotidien en base, sans appeler Open-Meteo."""
    days = [day(3), day(4)]
    monkeypatch.setattr(service, "read_stored_forecasts", lambda city_id, wanted: {d: stored_row(d) for d in wanted})

    meteo = service.trip_meteo(PLOUGONVELIN, days[0], days[-1], TODAY)

    assert [(m["date"], m["kind"], m["picto"]) for m in meteo] == [(days[0], "forecast", "cloud"),
                                                                    (days[1], "forecast", "cloud")]


def test_a_missing_forecast_is_asked_again_once(no_open_meteo, monkeypatch):
    """Une ville que le tour quotidien n'a pas encore vue redemande sa météo une fois, puis la relit en base (issue #367)."""
    reads, etl_calls = [], []

    def read(city_id, wanted):
        reads.append(city_id)
        return {} if len(reads) == 1 else {d: stored_row(d) for d in wanted}

    monkeypatch.setattr(service, "read_stored_forecasts", read)
    monkeypatch.setattr(service, "run_meteo_etl", lambda city: etl_calls.append(city["name"]))

    meteo = service.trip_meteo(PLOUGONVELIN, day(5), day(6), TODAY)

    assert etl_calls == ["Plougonvelin"] and len(reads) == 2
    assert [m["date"] for m in meteo] == [day(5), day(6)]


def test_far_days_are_a_trend_asked_for_the_trip_dates_only(no_open_meteo, monkeypatch):
    """Un voyage de J+5 à J+9 : prévisions en base jusqu'à J+6, puis la tendance de J+7 à J+9 demandée pour ces seules dates."""
    asked = []

    def forecast_between(city, first, last):
        asked.append((first, last))
        return [open_meteo_row(day(n)) for n in range(7, 10)]

    monkeypatch.setattr(service, "read_stored_forecasts", lambda city_id, wanted: {d: stored_row(d) for d in wanted})
    monkeypatch.setattr(service, "extract_forecast_between", forecast_between)

    meteo = service.trip_meteo(PLOUGONVELIN, day(5), day(9), TODAY)

    assert asked == [(day(7), day(9))]
    assert [m["kind"] for m in meteo] == ["forecast", "forecast", "trend", "trend", "trend"]
    assert [m["date"] for m in meteo] == [day(n) for n in range(5, 10)]


def test_days_beyond_j15_show_the_usual_weather_of_past_years(no_open_meteo, monkeypatch):
    """Au-delà de J+15, un jour montre la moyenne des cinq dernières années à la même date, et le temps le plus fréquent."""
    trip_day = date(2027, 7, 14)
    asked_years = []

    def archive_between(city, first, last):
        asked_years.append(first.year)
        # Quatre étés de soleil (code 0) et un de pluie (code 61), de 20 à 24 °C au plus chaud.
        temp_max = 20.0 + len(asked_years) - 1
        return [open_meteo_row(first, temp_max=temp_max, code=61 if len(asked_years) == 1 else 0)]

    monkeypatch.setattr(service, "extract_archive_between", archive_between)

    (meteo,) = service.trip_meteo(PLOUGONVELIN, trip_day, trip_day, TODAY)

    assert asked_years == [2025, 2024, 2023, 2022, 2021]
    assert meteo["kind"] == "season" and meteo["date"] == trip_day
    assert meteo["temp_max"] == 22.0 and meteo["weather_code"] == 0 and meteo["picto"] == "sun"


def test_the_usual_weather_counts_kinds_of_weather_not_codes():
    """Le temps habituel compte les sortes de temps, pas les codes : à Plougonvelin un 22 décembre, la pluie l'emporte sur un code « neige » isolé (archives 2021-2025)."""
    # 2025 neige (71), 2024 bruine (53), 2023 bruine (51), 2022 pluie (63), 2021 couvert (3).
    assert service.meteo_code_to_picto(service.usual_code([71, 53, 51, 63, 3])) == "rain"
    assert service.usual_code([None, None]) is None


def test_a_29_february_uses_the_28_in_ordinary_years():
    """Un voyage un 29 février lit le 28 février des années qui n'en ont pas."""
    assert service.same_day_years_ago(date(2028, 2, 29), 1) == date(2027, 2, 28)
    assert service.same_day_years_ago(date(2028, 2, 29), 4) == date(2024, 2, 29)


def test_a_season_across_new_year_reads_contiguous_past_days(no_open_meteo, monkeypatch):
    """Un voyage du 30 décembre au 2 janvier lit, chaque année passée, les quatre mêmes jours d'affilée."""
    asked = []

    def archive_between(city, first, last):
        asked.append((first, last))
        return [open_meteo_row(first + timedelta(days=n)) for n in range((last - first).days + 1)]

    monkeypatch.setattr(service, "extract_archive_between", archive_between)

    meteo = service.trip_meteo(PLOUGONVELIN, date(2026, 12, 30), date(2027, 1, 2), TODAY)

    assert asked[0] == (date(2025, 12, 30), date(2026, 1, 2))
    assert len(asked) == service.SEASON_YEARS and len(meteo) == 4


def test_a_year_missing_from_the_archives_is_left_aside(no_open_meteo, monkeypatch):
    """Une année que les archives ne rendent pas est laissée de côté : la moyenne se fait sur les autres."""
    answers = iter([None, [open_meteo_row(date(2024, 7, 14), temp_max=18.0)]] + [[]] * 3)
    monkeypatch.setattr(service, "extract_archive_between", lambda city, first, last: next(answers))

    (meteo,) = service.trip_meteo(PLOUGONVELIN, date(2027, 7, 14), date(2027, 7, 14), TODAY)

    assert meteo["temp_max"] == 18.0


def test_a_silent_open_meteo_leaves_the_far_days_out(no_open_meteo, monkeypatch):
    """Si Open-Meteo ne répond pas, les jours lointains sont omis au lieu de faire planter la page."""
    monkeypatch.setattr(service, "extract_forecast_between", lambda city, first, last: None)
    monkeypatch.setattr(service, "extract_archive_between", lambda city, first, last: None)

    assert service.trip_meteo(PLOUGONVELIN, day(14), day(17), TODAY) == []
