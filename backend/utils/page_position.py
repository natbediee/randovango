"""
La position GPS qu'une page web donne d'un lieu, lue dans son code, sans aucun appel payant.

POURQUOI (6 décembre 2026)
Des services attendent une relecture pour une seule raison : « position introuvable ». La Base Adresse ne place ni un
marché, ni un chalet, ni un lieu sans adresse. Mais la page de l'office de tourisme ou du guide que l'agent a acceptée
porte souvent la position du lieu (17 pages sur 25 dans l'échantillon), écrite pour sa carte ou son bouton « Itinéraire ».

OÙ LES PAGES L'ÉCRIVENT (formes relevées sur les pages des agents)
    - les données structurées : "geo": {"latitude": 45.865308, "longitude": -1.07035} (Oléron) ;
    - les balises méta : <meta property="og:latitude" content="45.865308"> ;
    - les attributs d'une carte : data-lat="44.299732" data-lng="4.8068", parfois avec une virgule (« 42,994488 ») ;
    - les objets d'une carte : "latLng": {"lat": 45.865308, "lng": -1.07035} ;
    - les liens d'itinéraire : google.com/maps/dir/?api=1&destination=42.85625,3.042949, waze.com/ul?ll=42.85625%2C3.042949.

UNE SEULE POSITION, SINON RIEN
Une page de liste (les marchés d'une vallée, les restaurants d'une station) porte plusieurs positions : on ne sait pas
laquelle est celle du lieu. single_position ne rend une position que si toutes celles de la page tombent au même
endroit (à SAME_POINT_KM près : la même position écrite deux fois, arrondie autrement).
"""
import re

from utils.geo_utils import haversine_distance_km

# Deux positions plus proches que ça sont la même, écrite deux fois (45.865308 dans les données, 45.86531 sur la carte).
SAME_POINT_KM = 0.1

# Un nombre à au moins trois décimales, avec un point ou une virgule : « 48.3581 », « -4,7708 ». Les trois décimales
# écartent les réglages d'une carte (« "default_latitude": 34 », le zoom) qui ne disent rien du lieu.
_NUMBER = r"(-?\d{1,3}[.,]\d{3,})"
# Le nom d'une latitude ou d'une longitude, avec ses guillemets éventuels. Il ne doit pas être collé à une lettre ou à
# un « _ » devant : « default_latitude » n'est pas la position du lieu. Un « - » ou un « : » devant est permis
# (« data-lat », « og:latitude »).
_LAT_KEY = r"(?<![\w])[\"']?(?:lat|latitude)[\"']?"
_LON_KEY = r"(?<![\w])[\"']?(?:lng|lon|long|longitude)[\"']?"
_VALUE = rf"\s*[:=]\s*[\"']?{_NUMBER}[\"']?"
# Entre les deux valeurs, au plus 300 signes et jamais la fin d'un objet ni d'une balise : la latitude d'un lieu et la
# longitude du suivant ne font pas une position.
_BETWEEN = r"[^{}<>]{0,300}?"

_KEY_PAIRS = (
    (re.compile(rf"{_LAT_KEY}{_VALUE}{_BETWEEN}{_LON_KEY}{_VALUE}", re.I), False),
    # La longitude d'abord : "geolocations": {"longitude": "3.042949", "latitude": "42.85625"} (Leucate).
    (re.compile(rf"{_LON_KEY}{_VALUE}{_BETWEEN}{_LAT_KEY}{_VALUE}", re.I), True),
)
# Les balises méta : <meta property="og:latitude" content="45.865308">, une balise pour chaque nombre.
_META_LAT = re.compile(rf"<meta[^>]+(?:property|name)=[\"'][^\"']*:latitude[\"'][^>]*content=[\"']{_NUMBER}", re.I)
_META_LON = re.compile(rf"<meta[^>]+(?:property|name)=[\"'][^\"']*:longitude[\"'][^>]*content=[\"']{_NUMBER}", re.I)
# Les liens vers une carte ou un itinéraire : « destination=42.85625,3.042949 », « ll=42.85625%2C3.042949 », « /@48.35,-4.77 ».
_LINK_PAIRS = re.compile(rf"(?:[?&;](?:destination|daddr|saddr|q|query|ll|center)=|/@){_NUMBER}(?:,|%2C)\s*{_NUMBER}",
                         re.I)


def to_float(text: str) -> float:
    """« 42,994488 » ou « 42.994488 » -> 42.994488 : certaines pages écrivent les décimales avec une virgule."""
    return float(text.replace(",", "."))


def is_valid(latitude: float, longitude: float) -> bool:
    """Une position possible sur la Terre, et pas le point (0, 0) qu'une carte vide écrit parfois."""
    return -90 <= latitude <= 90 and -180 <= longitude <= 180 and (latitude, longitude) != (0, 0)


def positions_on_page(page: str) -> list:
    """
    Toutes les positions (latitude, longitude) écrites dans le code de la page, dans l'ordre où on les trouve,
    répétitions comprises. Vide si la page n'en porte aucune.
    """
    found = []
    for pattern, longitude_first in _KEY_PAIRS:
        for first, second in pattern.findall(page):
            latitude, longitude = (second, first) if longitude_first else (first, second)
            found.append((to_float(latitude), to_float(longitude)))
    # Les balises méta viennent par deux : la première latitude va avec la première longitude.
    found += [(to_float(lat), to_float(lon)) for lat, lon in zip(_META_LAT.findall(page), _META_LON.findall(page))]
    found += [(to_float(lat), to_float(lon)) for lat, lon in _LINK_PAIRS.findall(page)]
    return [position for position in found if is_valid(*position)]


def single_position(positions: list) -> tuple | None:
    """
    La position du lieu si la page n'en donne qu'une (toutes ses positions au même endroit, à SAME_POINT_KM près),
    None si elle n'en donne aucune ou plusieurs (une page de liste).
    """
    if not positions:
        return None
    first = positions[0]
    if all(haversine_distance_km(*first, *other) <= SAME_POINT_KM for other in positions[1:]):
        return first
    return None
