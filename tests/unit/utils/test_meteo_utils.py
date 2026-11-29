from datetime import date, time

from utils.meteo_utils import day_picto, meteo_code_to_picto, sunset_time


def test_meteo_code_to_picto_known_values() -> None:
    assert meteo_code_to_picto(0) == "sun"
    assert meteo_code_to_picto(2) == "partly_cloudy"
    assert meteo_code_to_picto(3) == "cloud"
    assert meteo_code_to_picto(45) == "fog"
    assert meteo_code_to_picto(63) == "rain"
    assert meteo_code_to_picto(71) == "snow"
    assert meteo_code_to_picto(95) == "storm"


def test_meteo_code_to_picto_unknown_value() -> None:
    assert meteo_code_to_picto(999) == "indisponible"


def test_a_light_drizzle_is_only_crachin() -> None:
    """Une bruine de moins de 2 mm sur la journée est du crachin, pas de la pluie (Plougonvelin, 20 novembre 2026 : code 51, 0,6 mm)."""
    assert day_picto(51, 0.6) == "drizzle"
    assert day_picto(61, None) == "drizzle"


def test_real_rain_stays_rain() -> None:
    """Une vraie pluie reste de la pluie : 19 mm à Plougonvelin le 15 novembre 2026 (code 63), ou une bruine de 2,7 mm."""
    assert day_picto(63, 19.33) == "rain"
    assert day_picto(53, 2.7) == "rain"
    assert day_picto(95, 0) == "storm"
    assert day_picto(3, 0) == "cloud"


def test_sunset_time_in_local_time_summer_and_winter() -> None:
    # Brest : vers 18 h début novembre (heure d'hiver), vers 22 h 20 fin juin (heure d'été).
    assert time(17, 50) <= sunset_time(date(2026, 11, 1), 48.39, -4.49) <= time(18, 10)
    assert time(22, 10) <= sunset_time(date(2026, 6, 21), 48.39, -4.49) <= time(22, 30)


def test_the_sun_sets_later_in_the_west() -> None:
    # Paris est 6,8° plus à l'est que Brest : environ 27 min plus tôt (4 min par degré).
    brest = sunset_time(date(2026, 11, 1), 48.39, -4.49)
    paris = sunset_time(date(2026, 11, 1), 48.85, 2.35)
    minutes = (brest.hour * 60 + brest.minute) - (paris.hour * 60 + paris.minute)
    assert 20 <= minutes <= 35
