"""
Mapping code météo (OpenMeteo/ECMWF) -> nom de pictogramme (sans extension),
libellés en français et heure du coucher du soleil.
"""
from datetime import date, datetime, time, timedelta, timezone
from math import acos, cos, degrees, pi, radians, sin, tan
from zoneinfo import ZoneInfo

FRANCE = ZoneInfo("Europe/Paris")

# Libellé d'un picto, pour un texte (message envoyé à Vany par exemple).
PICTO_LABELS = {
    "sun": "ensoleillé",
    "partly_cloudy": "éclaircies",
    "cloud": "couvert",
    "fog": "brouillard",
    "drizzle": "crachin",
    "rain": "pluie",
    "snow": "neige",
    "ice": "verglas",
    "storm": "orage",
}

# Pluie et bruine verglaçantes (codes 56, 57, 66, 67) : l'eau gèle en touchant le sol.
# Ce n'est ni de la pluie ni du crachin : c'est de la glace au sol, sur les sentiers comme
# sur la route du van, même quand il tombe presque rien (la plupart de ces jours ont 0 mm).
ICE_CODES = {56, 57, 66, 67}

def meteo_code_to_picto(code):
    """
    Mapping Open-Meteo weather_code + temp_max vers le nom du picto (image).
    """
    if code in [0, 1]:
        return 'sun'
    elif code in [2]:
        return 'partly_cloudy'
    elif code in [3]:
        return 'cloud'
    elif code in [45, 48]:
        return 'fog'
    elif code in ICE_CODES:
        return 'ice'
    elif code in [51, 53, 55, 61, 63, 65, 80, 81, 82]:
        return 'rain'
    elif code in [71, 73, 75, 77, 85, 86]:
        return 'snow'
    elif code in [95, 96, 99]:
        return 'storm'
    else:
        return 'indisponible'


# Le crachin breton : la météo donne un code de bruine ou de pluie faible pour toute la journée
# dès qu'il bruine une heure. Mesure en base (29 novembre 2026) : sur 9 300 jours « pluie »,
# 3 300 n'ont pas 2 mm d'eau sur la journée, dont 2 200 jours de bruine légère sous 1 mm.
# Ces jours-là, on peut encore aller voir la pointe Saint-Mathieu, avec un ciré.
LIGHT_RAIN_CODES = {51, 53, 55, 61, 80}   # bruine, pluie faible, averses faibles
DRIZZLE_MAX_MM = 2                        # en dessous, sur la journée, c'est du crachin


def day_picto(code, precipitation_mm):
    """
    Comme meteo_code_to_picto, mais avec la quantité d'eau de la journée : une bruine ou une
    pluie faible de moins de 2 mm devient "drizzle" (crachin), qui n'empêche pas de sortir.
    """
    if code in LIGHT_RAIN_CODES and (precipitation_mm or 0) < DRIZZLE_MAX_MM:
        return "drizzle"
    return meteo_code_to_picto(code)


def sunset_time(day: date, latitude: float, longitude: float) -> time:
    """
    Heure locale (France) du coucher du soleil, à la minute près environ : formule
    de la NOAA (équation du temps et déclinaison du soleil selon le jour de l'année).
    Assez précis pour conseiller un point de vue « au coucher du soleil ».
    """
    gamma = 2 * pi / 365 * (day.timetuple().tm_yday - 1)
    equation_of_time = 229.18 * (0.000075 + 0.001868 * cos(gamma) - 0.032077 * sin(gamma)
                                 - 0.014615 * cos(2 * gamma) - 0.040849 * sin(2 * gamma))
    declination = (0.006918 - 0.399912 * cos(gamma) + 0.070257 * sin(gamma) - 0.006758 * cos(2 * gamma)
                   + 0.000907 * sin(2 * gamma) - 0.002697 * cos(3 * gamma) + 0.00148 * sin(3 * gamma))
    lat = radians(latitude)
    hour_angle = degrees(acos(cos(radians(90.833)) / (cos(lat) * cos(declination)) - tan(lat) * tan(declination)))
    minutes_utc = 720 - 4 * (longitude - hour_angle) - equation_of_time
    sunset_utc = datetime.combine(day, time(0), tzinfo=timezone.utc) + timedelta(minutes=minutes_utc)
    return sunset_utc.astimezone(FRANCE).time().replace(second=0, microsecond=0)
