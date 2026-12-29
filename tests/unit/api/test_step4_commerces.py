from datetime import date

from api.routers import step4
from test_step4_restaurants import _get_poi, _row


def _shop(poi_id, name, category, genre, address, categorie=None, jours=None, latitude=48.34):
    return {**_row(poi_id, name, category, None, address, latitude), "commerce_genre": genre, "commerce_pourquoi": None,
            "commerce_categorie": categorie, "commerce_registre_depuis": None, "jours": jours}


def test_the_query_reads_the_commerce_sheets(monkeypatch):
    """La requête de l'étape 4 lit aussi la fiche des commerces."""
    _, cursor = _get_poi(monkeypatch, [])
    assert "LEFT JOIN commerces c" in cursor.sql and "c.poi_id IS NOT NULL" in cursor.sql


def test_a_shop_shows_its_category_its_market_day_and_a_maps_link(monkeypatch):
    """Un marché affiche sa sous-catégorie, son jour, le texte de l'agent, la mention « nouveau » et un lien Google Maps."""
    rows = [{**_shop(1, "Marché de Plougonvelin", "marketplace", "marché", "Place, 29217 Plougonvelin", "marche", "jeudi matin"),
             "commerce_pourquoi": "Le marché du bourg.", "commerce_registre_depuis": date.today()}]
    result, _ = _get_poi(monkeypatch, rows)
    shop = result["commerce"][0]
    assert shop["service_type_label"] == "Marché" and shop["jours"] == "jeudi matin" and shop["description"] == "Le marché du bourg."
    assert "query=March" in shop["maps_url"] and shop["nouveau"] is True


def test_once_treated_only_the_checked_shops_remain(monkeypatch):
    """Là où l'agent est passé, seuls les commerces qui ont une fiche restent ; la commune voisine ne bouge pas, et un supermarché d'OSM sans fiche n'est jamais montré."""
    rows = [_shop(1, "Le Gall", "bakery", "boulangerie", "1 rue, 29217 Plougonvelin", "boulangerie"),
            _shop(2, "Boulangerie d'OSM", "bakery", None, "2 rue, 29217 Plougonvelin"),
            _shop(3, "Super U", "supermarket", None, "3 rue, 29217 Plougonvelin"),
            _shop(4, "Épicerie voisine", "convenience", None, "1 rue, 29280 Locmaria-Plouzané")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["commerce"]] == ["Le Gall", "Épicerie voisine"]
    assert result["supermarche"] == []
    assert "query=" in result["commerce"][1]["maps_url"]


def test_only_the_supermarkets_with_a_sheet_are_shown_everywhere(monkeypatch):
    """Seuls les supermarchés qui ont leur fiche sont montrés, même dans une commune où l'agent n'est jamais passé (le Leclerc et l'Aldi d'OSM de Guilers, dans l'onglet de Saint-Renan, 13 novembre 2026) ; celui qui a sa fiche affiche « Supermarché »."""
    rows = [_shop(1, "Lidl", "supermarket", "supermarché", "Rue du Pont de Bois, 29290 Saint-Renan", "supermarche"),
            _shop(2, "Ancien Lidl", "supermarket", None, "Rue du Pont-de-Bois, 29290 Saint-Renan"),
            _shop(3, "Centre Commercial E.Leclerc", "supermarket", None, "Rue du Tumulus, 29820 Guilers"),
            _shop(4, "Boulangerie d'OSM", "bakery", None, "2 rue, 29820 Guilers")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["supermarche"]] == ["Lidl"]
    assert result["supermarche"][0]["service_type_label"] == "Supermarché"
    assert [poi["name"] for poi in result["commerce"]] == ["Boulangerie d'OSM"]


def test_only_the_laundries_with_a_sheet_are_shown_everywhere(monkeypatch):
    """Seules les laveries qui ont leur fiche sont montrées, même là où l'agent n'est jamais passé : le pressing d'OSM de Lannilis, fermé au registre depuis le 31 mars 2026, ne l'est plus ; celle qui a sa fiche affiche « Laverie »."""
    rows = [_shop(1, "Laver'Ys", "laundry", "laverie automatique", "28 rue Pont-Neuf, 29100 Douarnenez", "laverie"),
            _shop(2, "Armor Pressing", "laundry", None, "6 rue de la Mairie, 29870 Lannilis"),
            _shop(3, "Laverie", "laundry", None, "Rue du Port, 29100 Douarnenez")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["laverie"]] == ["Laver'Ys"]
    assert result["laverie"][0]["service_type_label"] == "Laverie" and result["laverie"][0]["verifie"] == 1


def test_a_laundry_sheet_does_not_hide_the_shops_of_osm(monkeypatch):
    """Une fiche de laverie ne compte pas pour l'agent des commerces : la boulangerie d'OSM de la même commune reste montrée."""
    rows = [_shop(1, "Laver'Ys", "laundry", "laverie automatique", "28 rue Pont-Neuf, 29100 Douarnenez", "laverie"),
            _shop(2, "Boulangerie d'OSM", "bakery", None, "2 rue, 29100 Douarnenez")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["commerce"]] == ["Boulangerie d'OSM"]


def test_a_mixed_place_shows_the_right_sheet_in_each_tab(monkeypatch):
    """La Maison du Phare, boulangerie qui fait snack, a une fiche restaurant et une fiche commerce : elle apparaît dans les deux onglets, chacun avec sa fiche (Plougonvelin)."""
    both = {**_row(30745, "La Maison du Phare", "restaurant", "bistrot", "1 rue Antre Kear, 29217 Plougonvelin"),
            "categorie": "bistrot", "commerce_genre": "boulangerie, snack", "commerce_pourquoi": None,
            "commerce_categorie": "boulangerie", "commerce_registre_depuis": None, "jours": None}
    result, _ = _get_poi(monkeypatch, [both, {**both, "service_category": "bakery", "service_name": "bakery"}])
    assert [(poi["name"], poi["genre"]) for poi in result["restauration"]] == [("La Maison du Phare", "bistrot")]
    assert [(poi["name"], poi["genre"]) for poi in result["commerce"]] == [("La Maison du Phare", "boulangerie, snack")]
    assert result["commerce"][0]["service_type_label"] == "Boulangerie"


def test_a_commune_not_treated_keeps_its_osm_shops(monkeypatch):
    """Une commune où l'agent n'est pas passé garde ses commerces d'OSM."""
    rows = [_shop(1, "Boulangerie", "bakery", None, "1 rue, 29217 Plougonvelin"), _shop(2, "Ferme", "farm", None, "2 rue, 29217 Plougonvelin")]
    result, _ = _get_poi(monkeypatch, rows)
    assert {poi["name"] for poi in result["commerce"]} == {"Boulangerie", "Ferme"}


def test_a_shop_sheet_does_not_hide_the_osm_restaurants(monkeypatch):
    """La fiche d'un commerce ne fait pas disparaître les restaurants d'OSM."""
    rows = [_shop(1, "Le Gall", "bakery", "boulangerie", "1 rue, 29217 Plougonvelin", "boulangerie"),
            _row(2, "Restaurant d'OSM", "restaurant", None, "2 rue, 29217 Plougonvelin")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["restauration"]] == ["Restaurant d'OSM"]


def test_the_commune_shops_show_up_to_fifteen_nearest_the_spot(monkeypatch):
    """Les commerces de la commune sont montrés jusqu'à quinze, les plus proches du spot d'abord."""
    shops = [_shop(number, f"Commerce {number}", "bakery", "boulangerie", "1 rue, 29217 Plougonvelin", "boulangerie",
                   latitude=48.34 + 0.001 * number) for number in reversed(range(20))]
    result, _ = _get_poi(monkeypatch, shops, spot=(48.34, -4.70))
    assert [poi["name"] for poi in result["commerce"]] == [f"Commerce {number}" for number in range(step4.SHOPS_SHOWN)]


def test_an_osm_shop_without_a_sheet_is_not_shown_verified(monkeypatch):
    """Un commerce d'OSM sans fiche s'affiche « non vérifié », même chargé avec le badge ; les toilettes ouvertes à tous gardent le leur."""
    rows = [{**_shop(1, "Boulangerie d'OSM", "bakery", None, "1 rue, 29280 Locmaria-Plouzané"), "verifie": 1},
            {**_shop(2, "Le Gall", "bakery", "boulangerie", "2 rue, 29217 Plougonvelin", "boulangerie"), "verifie": 1},
            {**_row(3, "Toilettes", "toilets", None, "3 rue"), "verifie": 1, "acces_osm": "yes"}]
    result, _ = _get_poi(monkeypatch, rows)
    badges = {poi["name"]: poi["badge"]["text"] for category in ("commerce", "toilettes") for poi in result[category]}
    assert badges == {"Boulangerie d'OSM": "Non vérifié", "Le Gall": "Vérifié", "Toilettes": "Vérifié"}


def _get_poi_on(monkeypatch, rows, day):
    cursor_rows = rows
    from test_step4_restaurants import _Cursor
    cursor = _Cursor(cursor_rows)
    connection = type("Connection", (), {"cursor": lambda self, dictionary=False: cursor})()
    monkeypatch.setattr(step4.MySQLUtils, "connect", staticmethod(lambda: connection))
    monkeypatch.setattr(step4.MySQLUtils, "disconnect", staticmethod(lambda connection: None))
    return step4.get_poi(city_id=2, distance_km=5, spot_lat=None, spot_lon=None, day_date=day)


def test_a_place_out_of_season_on_the_trip_day_is_not_shown(monkeypatch):
    """Un service hors saison le jour du voyage n'est pas montré (le bateau de pêche Kervouroc, d'avril à octobre)."""
    fish = {**_shop(1, "Bateau de pêche Kervouroc", "farm", "poissonnier", "1 rue, 29217 Plougonvelin", "producteur"),
            "statut_saison": "confirmee", "mois_ouverture": "[3, 4, 5, 6, 7, 8, 9]"}
    assert _get_poi_on(monkeypatch, [fish], date(2026, 11, 7))["commerce"] == []
    shown = _get_poi_on(monkeypatch, [fish], date(2026, 10, 22))["commerce"]
    assert shown[0]["saison_label"] == "Ouvert d'avril à octobre"


def test_a_probable_season_is_shown_with_a_warning(monkeypatch):
    """Une saison probable, sans mois, est montrée avec la mention « vérifie l'ouverture » (La Balise)."""
    beach = {**_row(1, "La Balise", "restaurant", "x", "1 bd, 29217 Plougonvelin"), "statut_saison": "probable"}
    shown = _get_poi_on(monkeypatch, [beach], date(2026, 11, 7))["restauration"]
    assert shown[0]["saison_label"] == "Saisonnier, vérifie l'ouverture"


def test_without_a_trip_date_today_is_used(monkeypatch):
    """Sans date de voyage, la saison est comparée à aujourd'hui."""
    fish = {**_shop(1, "Kervouroc", "farm", "poissonnier", "1 rue, 29217 Plougonvelin", "producteur"),
            "statut_saison": "confirmee", "mois_ouverture": f"[{(date.today().month) % 12}]"}
    assert _get_poi_on(monkeypatch, [fish], None)["commerce"] == []


def test_cafes_and_laundries_have_their_own_tab(monkeypatch):
    """Les cafés et les laveries ont chacun leur onglet ; une laverie y est montrée avec sa fiche (carte #195)."""
    rows = [_shop(1, "Le Café du Port", "cafe", "café", "1 quai, 29217 Plougonvelin", "cafe"),
            _shop(2, "Laverie du Trez-Hir", "laundry", "laverie automatique", "2 bd, 29217 Plougonvelin", "laverie")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["cafe"]] == ["Le Café du Port"] and result["cafe"][0]["service_type_label"] == "Café, bar"
    assert [poi["name"] for poi in result["laverie"]] == ["Laverie du Trez-Hir"]
    assert result["restauration"] == [] and result["commerce"] == []


def test_shop_sheets_without_cafes_do_not_hide_the_osm_cafes(monkeypatch):
    """Une commune passée par la version 1 des commerces, qui ne cherchait pas les cafés, garde ses cafés d'OSM."""
    rows = [_shop(1, "Le Gall", "bakery", "boulangerie", "1 rue, 29217 Plougonvelin", "boulangerie"),
            _shop(2, "Bar d'OSM", "cafe", None, "2 rue, 29217 Plougonvelin")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["cafe"]] == ["Bar d'OSM"]
    rows.append(_shop(3, "Le Café du Port", "cafe", "café", "3 quai, 29217 Plougonvelin", "cafe"))
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["cafe"]] == ["Le Café du Port"]


def test_every_service_card_has_a_maps_link(monkeypatch):
    """Chaque carte de service a son lien Google Maps : la position pour un nom générique ou sans adresse, sinon le nom et la commune."""
    rows = [{**_shop(1, "Laverie", "laundry", "laverie automatique", None, "laverie"), "latitude": 48.3424, "longitude": -4.72313},
            _row(2, "Toilettes publiques", "toilets", None, "Place, 29217 Plougonvelin"),
            _row(3, "Musée", "museum", None, "1 rue, 29217 Plougonvelin"),
            {**_row(4, "Station Total", "fuel", None, "Route, 29217 Plougonvelin"), "source_name": "prix-carburants"}]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["laverie"][0]["maps_url"].endswith("query=48.342400%2C-4.723130")
    assert result["toilettes"][0]["maps_url"].endswith("%2C-4.700000")
    assert result["culture"][0]["maps_url"].endswith("query=Mus%C3%A9e+29217+Plougonvelin")
    assert result["gasoil"][0]["maps_url"].endswith("%2C-4.700000")    # sans marque : la position


def test_a_place_without_a_position_is_left_out(monkeypatch):
    """Un service sans position n'est pas montré : il ne peut être ni mesuré ni placé sur la carte."""
    rows = [{**_shop(1, "Biscuiterie", "farm", "biscuiterie", "Lieu-dit Le Lannou, 29217 Plougonvelin", "producteur"),
             "latitude": None, "longitude": None},
            _shop(2, "Le Gall", "bakery", "boulangerie", "1 rue, 29217 Plougonvelin", "boulangerie")]
    result, _ = _get_poi(monkeypatch, rows)
    assert [poi["name"] for poi in result["commerce"]] == ["Le Gall"]


def test_a_google_maps_link_typed_by_an_admin_wins(monkeypatch):
    """Le lien Google Maps saisi par un admin passe avant celui que le code fabrique."""
    rows = [{**_row(1, "Toilettes publiques", "toilets", None, None), "maps_saisi": "https://maps.app.goo.gl/AbCdEf123"}]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["toilettes"][0]["maps_url"] == "https://maps.app.goo.gl/AbCdEf123"


def test_a_laundry_with_a_common_name_is_searched_at_its_address(monkeypatch):
    """Une laverie au nom courant ouvre une recherche avec son nom et son adresse entière, pas un simple point."""
    rows = [_shop(1, "Laverie", "laundry", "laverie automatique", "6 Allée de Brno, 35700 Rennes", "laverie")]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["laverie"][0]["maps_url"].endswith("query=Laverie+6+All%C3%A9e+de+Brno%2C+35700+Rennes")


def test_a_laundry_without_a_town_in_its_address_opens_its_position(monkeypatch):
    """« 88 rue Louis Pasteur » sans commune existe dans beaucoup de villes : la laverie ouvre sa position."""
    rows = [_shop(1, "Laverie libre service", "laundry", "laverie automatique", "88 rue Louis Pasteur", "laverie")]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["laverie"][0]["maps_url"].endswith("query=48.340000%2C-4.700000")


def test_a_common_name_without_an_address_opens_its_position(monkeypatch):
    """Une laverie au nom courant et sans adresse ouvre sa position : son nom ferait sortir n'importe quelle laverie."""
    rows = [_shop(1, "Laverie Carnot", "laundry", "laverie automatique", None, "laverie")]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["laverie"][0]["maps_url"].endswith("query=48.340000%2C-4.700000")


def test_a_fountain_and_toilets_always_open_their_position(monkeypatch):
    """Un point d'eau et des toilettes ouvrent leur position, même avec un nom et une adresse (« Lavoir », « Toilettes »)."""
    rows = [_row(1, "Lavoir", "drinking_water", None, "Rue Édouard Athenor, 29217 Plougonvelin"),
            _row(2, "Toilettes", "toilets", None, "Rue Général Leclerc, 29217 Le Conquet"),
            _row(3, "Fontaine à eau", "drinking_water", None, None)]
    result, _ = _get_poi(monkeypatch, rows)
    links = [poi["maps_url"] for poi in result["eau"] + result["toilettes"]]
    assert len(links) == 3 and all(link.endswith("%2C-4.700000") for link in links)


def test_a_laundry_link_typed_by_an_admin_wins_over_its_address(monkeypatch):
    """Le lien saisi dans la supervision passe avant la recherche par le nom et l'adresse d'une laverie."""
    rows = [{**_shop(1, "Laverie", "laundry", "laverie automatique", "6 Allée de Brno, 35700 Rennes", "laverie"),
             "maps_saisi": "https://maps.app.goo.gl/AbCdEf123"}]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["laverie"][0]["maps_url"] == "https://maps.app.goo.gl/AbCdEf123"


def test_a_named_place_without_an_address_is_searched_in_its_commune(monkeypatch):
    """Un service sans adresse et au nom propre ouvre une recherche avec son nom et sa commune (L'Hermine, à Bodilis)."""
    rows = [{**_row(1, "L'Hermine", "restaurant", None, None), "commune": "Bodilis"},
            {**_row(2, "Iliz Coz", "museum", None, None), "commune": "Plouguerneau"}]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["restauration"][0]["maps_url"].endswith("query=L%27Hermine+Bodilis")
    assert result["culture"][0]["maps_url"].endswith("query=Iliz+Coz+Plouguerneau")


def test_a_named_place_without_an_address_nor_a_commune_opens_its_position(monkeypatch):
    """Sans adresse ni commune connue (un café de Genève), le service ouvre sa position : son nom seul irait n'importe où."""
    result, _ = _get_poi(monkeypatch, [{**_row(1, "Café du Lys", "restaurant", None, None), "commune": None}])
    assert result["restauration"][0]["maps_url"].endswith("query=48.340000%2C-4.700000")


def test_the_address_wins_over_the_commune(monkeypatch):
    """Un service qui a une adresse garde le lien de son adresse, même si une commune est écrite en base."""
    rows = [{**_row(1, "Musée", "museum", None, "1 rue, 29217 Plougonvelin"), "commune": "Brest"}]
    result, _ = _get_poi(monkeypatch, rows)
    assert result["culture"][0]["maps_url"].endswith("query=Mus%C3%A9e+29217+Plougonvelin")
