"""La position GPS qu'une page d'office de tourisme ou de guide donne d'un lieu (utils/page_position.py)."""
from utils.page_position import positions_on_page, single_position


def test_the_structured_data_gives_the_position():
    """Les données structurées d'une fiche (Les Perles du Marais, Oléron) donnent la position du lieu."""
    page = '{"geo":{"@type":"GeoCoordinates","latitude":45.865308,"longitude":-1.07035}}'
    assert positions_on_page(page) == [(45.865308, -1.07035)]


def test_the_longitude_may_come_first():
    """Une page qui écrit la longitude avant la latitude (Wash'N Dry, Leucate) donne la même position."""
    page = '"geolocations":{"type":"08.02.02.03","longitude":"3.042949","latitude":"42.85625"}'
    assert positions_on_page(page) == [(42.85625, 3.042949)]


def test_the_meta_tags_give_the_position():
    """Les balises méta og:latitude et og:longitude donnent la position."""
    page = '<meta property="og:latitude" content="45.865308" />\n<meta property="og:longitude" content="-1.07035" />'
    assert positions_on_page(page) == [(45.865308, -1.07035)]


def test_the_map_attributes_may_use_a_decimal_comma():
    """Les attributs de la carte d'une fiche (La Ferme du Cairn, Campan) écrivent « 42,994488 » : la virgule est lue."""
    page = '<div class="dsio-detail--map" data-lat="42,994488" data-lng="0,210353"></div>'
    assert positions_on_page(page) == [(42.994488, 0.210353)]


def test_the_itinerary_links_give_the_position():
    """Les liens « Itinéraire » vers Google Maps ou Waze donnent la position, virgule encodée comprise."""
    page = ('<a href="https://www.google.com/maps/dir/?api=1&destination=42.85625,3.042949">'
            '<a href="https://www.waze.com/ul?ll=42.85625%2C3.042949&navigate=yes">')
    assert positions_on_page(page) == [(42.85625, 3.042949), (42.85625, 3.042949)]


def test_map_settings_are_not_a_position():
    """Les réglages d'une carte (« default_latitude »: 34, sans décimales) ne sont pas la position du lieu (Le Croisic)."""
    page = '{"default_latitude":34,"default_longitude":0,"dimension_unit":"kilometers"}'
    assert positions_on_page(page) == []


def test_the_same_position_written_twice_is_one_position():
    """La même position écrite deux fois, arrondie autrement, est la position du lieu."""
    assert single_position([(45.865308, -1.07035), (45.86531, -1.0704)]) == (45.865308, -1.07035)


def test_a_list_page_gives_no_position():
    """Une page de liste porte plusieurs positions : on ne sait pas laquelle est celle du lieu, rien n'est rendu."""
    assert single_position([(48.4567, -5.0957), (48.3581, -4.7708)]) is None


def test_a_page_without_position_gives_none():
    """Une page sans position ne rend rien."""
    assert single_position([]) is None
