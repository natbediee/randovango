"""La position GPS qu'une page d'office de tourisme ou de guide donne d'un lieu (utils/page_position.py)."""
from utils.page_position import main_positions, positions_on_page, single_position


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


# --- Le lieu principal d'une page qui montre aussi des lieux voisins (issue #509) ---

NORMANDY_MAP_CENTER = '"center":{"lat":49.1252092,"lng":0.1019667}'


def test_the_place_structured_data_wins_over_the_map_center():
    """Boa et Spot (Normandie) : les données structurées du restaurant donnent le lieu, pas le centre de la carte de la région."""
    page = (f'<script>var map = {{{NORMANDY_MAP_CENTER}}};</script>'
            '<script type="application/ld+json">{"@type":"Restaurant","name":"Boa et Spot",'
            '"geo":{"@type":"GeoCoordinates","latitude":"49.100751","longitude":"-1.608201"}}</script>')
    assert single_position(main_positions(page)) == (49.100751, -1.608201)


def test_the_tourist_office_structured_data_is_not_the_place():
    """Auberge des 4 Générations (Jura) : la position de l'office de tourisme est ignorée, la carte et l'itinéraire donnent le lieu."""
    page = ('<script type="application/ld+json">{"@type":"TouristInformationCenter","name":"Jura tourisme",'
            '"geo":{"@type":"GeoCoordinates","latitude":"46.671492","longitude":"5.554475"}}</script>'
            '<script>var map = {"latitude":"46.6025326","longitude":"5.96140151","zoom":"12"};</script>'
            '<a target="_blank" href="https://maps.google.fr/?saddr=&daddr=46.6025326,5.96140151" class="button">')
    assert single_position(main_positions(page)) == (46.6025326, 5.96140151)


def test_the_neighbours_written_on_links_are_left_out():
    """La Table des Granges (Auvergne-Rhône-Alpes) : la carte du lieu est gardée, les voisins écrits sur leur lien sont retirés."""
    page = ('<div class="maps" data-callback="callbackMapSingleSIT" data-lat="45.896581" data-lng="6.771027"></div>'
            '<a href="https://www.auvergnerhonealpes-tourisme.com/fiches/le-saint-gervais-hotel-spa/" class="card"'
            ' data-lat="45.896755" data-lng="6.710019" data-id="5904396">'
            '<a href="/fiches/telecabine-du-prarion/" class="card" data-lat="45.894589" data-lng="6.78181">')
    assert single_position(main_positions(page)) == (45.896581, 6.771027)


def test_the_meta_tags_give_the_place_among_neighbours():
    """Les balises méta décrivent la page elle-même : elles donnent le lieu, même avec une carte des environs."""
    page = ('<meta property="place:location:latitude" content="47.2183" />'
            '<meta property="place:location:longitude" content="-1.5536" />'
            '<div data-lat="47.2501" data-lng="-1.5012"></div>')
    assert single_position(main_positions(page)) == (47.2183, -1.5536)


def test_a_real_list_page_still_gives_no_position():
    """Une vraie liste (les crêperies du pays de Quimperlé) : plusieurs lieux dans les données structurées, rien n'est rendu."""
    page = ('<script type="application/ld+json">{"@type":"ItemList","itemListElement":['
            '{"@type":"Restaurant","name":"Crêperie Le Préau","geo":{"latitude":"47.8136","longitude":"-3.6289"}},'
            '{"@type":"Restaurant","name":"Crêperie l\'Arbre Rouge","geo":{"latitude":"47.7934","longitude":"-3.5542"}}'
            ']}</script>')
    assert single_position(main_positions(page)) is None


def test_a_list_of_markers_without_links_still_gives_no_position():
    """Une liste dont les lieux ne sont pas écrits sur des liens (les marchés d'une ville) garde plusieurs positions."""
    page = '<div data-lat="48.8166" data-lng="-3.4878"></div><div data-lat="48.8352" data-lng="-3.4870"></div>'
    assert single_position(main_positions(page)) is None


def test_a_broken_structured_data_block_is_skipped():
    """Un bloc de données structurées mal écrit est sauté : la carte du lieu donne encore sa position."""
    page = '<script type="application/ld+json">{oups</script><div data-lat="45.123" data-lng="6.234"></div>'
    assert single_position(main_positions(page)) == (45.123, 6.234)
