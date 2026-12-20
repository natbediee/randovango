"""Les doublons de services : un même lieu chargé deux fois, quel que soit son service."""
from services import poi_duplicates_service as duplicates
from services.supervision import services_review as review

# À Plougonvelin, 0,0001 degré de latitude fait environ 11 m.
METRE = 0.0001 / 11.1


def _place(id, name, address="Route de Saint-Mathieu, 29217 Plougonvelin", metres=0.0, categories=("attraction",),
           source="osm", url=None, sheet=False, restaurant=False, decided=False, shop=None):
    return {"id": id, "name": name, "address": address, "latitude": 48.3349 + metres * METRE, "longitude": -4.759,
            "categories": set(categories), "source": source, "url": url, "sheet": sheet or bool(shop), "restaurant": restaurant,
            "decided": decided, "shop": shop}


def _found(places):
    return [(kept["id"], other["id"], found) for _, kept, other, found, _ in duplicates.find_pairs(places)]


def test_the_same_place_drawn_twice_in_osm_is_merged_and_the_oldest_stays():
    """Un lieu dessiné deux fois dans OSM est fusionné, le plus ancien reste (2 pignons de Kéravel, 9690 et 9691, à 12 m)."""
    assert _found([_place(9691, "2 pignons de Kéravel", metres=12), _place(9690, "2 pignons de Kéravel")]) == [
        (9690, 9691, duplicates.SAME_PLACE)]


def _ty_kalon(osm_decided=False):
    return [_place(21292, "Ty Kalon", "14 Place de l'Eglise", categories=("cafe",), decided=osm_decided),
            _place(32311, "Ty Kalon", "14 place de l'Église, 29100 Le Juch", 3, ("restaurant",), "agent_restaurants",
                   sheet=True, restaurant=True)]


def test_an_agent_sheet_is_never_masked_its_twin_without_a_sheet_is():
    """Le service qui a la fiche d'un agent reste, son jumeau d'OSM sans fiche est masqué (Ty Kalon, au Juch)."""
    assert _found(_ty_kalon()) == [(32311, 21292, duplicates.SAME_PLACE)]


def test_a_twin_without_a_sheet_already_decided_by_a_human_is_a_doubt():
    """Si un humain a déjà tranché le jumeau sans fiche, la règle ne le masque pas : c'est un doute."""
    assert _found(_ty_kalon(osm_decided=True)) == [(32311, 21292, duplicates.DOUBT)]


def test_shops_drawn_twice_in_osm_are_merged():
    """Un commerce dessiné deux fois dans OSM, à 1 m, est fusionné (Boulangerie Lemaire)."""
    bakeries = [_place(3203, "Boulangerie Lemaire", categories=("bakery",)),
                _place(10547, "Boulangerie Lemaire", metres=1, categories=("bakery",))]
    assert _found(bakeries) == [(3203, 10547, duplicates.SAME_PLACE)]


def test_a_restaurant_and_a_farm_at_one_address_are_left_to_a_human():
    """Un restaurant et une ferme du même nom, chacun avec sa fiche d'agent, restent un doute pour un humain (Maison Legris)."""
    places = [_place(32006, "Maison Legris", "20 Kastell Ac'h, 29880 Plouguerneau", categories=("restaurant",),
                     source="agent_restaurants", sheet=True, restaurant=True),
              _place(38263, "Maison Legris", "20 Kastell Ac'h, 29880 Plouguerneau", categories=("farm",),
                     source="agent_commerces", sheet=True)]
    assert [found for _, _, found in _found(places)] == [duplicates.DOUBT]


def test_a_place_a_human_has_decided_on_stays():
    """Entre deux jumeaux, celui qu'un humain a déjà tranché reste ; deux services d'onglets différents ne font pas une paire."""
    places = [_place(1, "Lavoir de Benniget", categories=("lavoir",)), _place(2, "Lavoir de Benniget", metres=4, categories=("viewpoint",), decided=True)]
    assert _found(places) == []  # deux services, deux onglets
    places = [_place(1, "Lavoir de Benniget", categories=("lavoir",)), _place(2, "Lavoir de Benniget", metres=4, categories=("lavoir",), decided=True)]
    assert _found(places) == [(2, 1, duplicates.SAME_PLACE)]


def test_two_places_both_decided_by_a_human_are_only_a_doubt():
    """Deux lieux déjà tranchés par un humain ne sont jamais fusionnés par la règle : un doute (Akira, à Quimper)."""
    places = [_place(1, "Akira", decided=True), _place(2, "Akira", metres=1, decided=True)]
    assert _found(places) == [(1, 2, duplicates.DOUBT)]


def test_another_street_number_is_a_doubt_never_a_merge():
    """Dans une même source, le même nom à un autre numéro de rue est un doute, jamais une fusion (Café de la place, Camaret)."""
    places = [_place(4651, "Café de la place", "7 place Saint-Thomas, 29570 Camaret-sur-Mer", categories=("cafe",)),
              _place(4652, "Café de la place", "2 Rue Alsace-Lorraine, 29570 Camaret-sur-Mer", 1, ("cafe",))]
    assert _found(places) == [(4651, 4652, duplicates.DOUBT)]


def test_the_same_name_and_category_up_to_50_m_is_merged():
    """Le même nom et la même catégorie à moins de 50 m sont fusionnés par la règle (Le petit Chamarel, deux restaurants d'OSM à 35 m)."""
    restaurants = ("restaurant",)
    assert _found([_place(6498, "Le petit Chamarel", categories=restaurants),
                   _place(6501, "Le petit Chamarel", metres=35, categories=restaurants)]) == [(6498, 6501, duplicates.SAME_PLACE)]


def test_the_same_name_in_another_category_beyond_25_m_is_a_doubt():
    """Au-delà de 25 m, le même nom sans catégorie commune reste un doute (château de Bricquebec : fortification de Wikidata, attraction d'OSM, à 38 m)."""
    places = [_place(70286, "Château de Bricquebec", categories=("attraction",)),
              _place(65757, "château de Bricquebec", metres=38, categories=("fortification",), source="wikidata")]
    assert _found(places) == [(70286, 65757, duplicates.DOUBT)]


def test_heritage_names_beyond_25_m_stay_with_a_human():
    """Deux lieux de petit patrimoine du même nom à 25-50 m restent à l'humain (deux « Cabane en pierres sèches » à 35 m, un « Ancien vendangeoir »)."""
    for name in ("Cabane en pierres sèches", "Ancien vendangeoir", "Vestiges gallo-romains", "Capitainerie"):
        assert _found([_place(1, name), _place(2, name, metres=35)]) == [(1, 2, duplicates.DOUBT)]
    # Au même endroit, c'est toujours le même lieu.
    assert _found([_place(1, "Ancien vendangeoir"), _place(2, "Ancien vendangeoir", metres=10)]) == [(1, 2, duplicates.SAME_PLACE)]


def test_the_state_pharmacy_stays_and_the_osm_one_is_masked():
    """Entre la pharmacie du registre de l'État et celle d'OSM à 40 m, celle du registre reste, même si celle d'OSM a un lien."""
    pharmacies = [_place(5001, "Pharmacie des Halles", categories=("pharmacy",), url="https://osm.example"),
                  _place(90001, "Pharmacie des Halles", metres=40, categories=("pharmacy",), source="finess")]
    assert _found(pharmacies) == [(90001, 5001, duplicates.SAME_PLACE)]


def _pharmacy(id, name, source, metres=0.0, decided=False):
    return _place(id, name, metres=metres, categories=("pharmacy",), source=source, decided=decided)


def test_a_state_pharmacy_and_its_osm_twin_are_never_a_doubt():
    """La pharmacie du registre et sa jumelle d'OSM ne vont jamais en relecture, même déjà tranchées (Pharmacie de l'Ocean / de l'Océan, à 41 m, à Guidel)."""
    for decided in (False, True):
        pharmacies = [_pharmacy(49767, "Pharmacie de l'Océan", "osm", decided=decided),
                      _pharmacy(49852, "Pharmacie de l'Ocean", "finess", metres=41, decided=decided)]
        assert _found(pharmacies) == [(49852, 49767, duplicates.SAME_PLACE)]


def test_an_osm_pharmacy_at_49_m_is_merged_into_the_state_one():
    """Une pharmacie d'OSM à 49 m de la pharmacie du registre de même nom est masquée, pas relue (Pharmacie Davso, à Marseille)."""
    pharmacies = [_pharmacy(49018, "Pharmacie Davso", "finess"), _pharmacy(6506, "Pharmacie Davso", "osm", metres=49)]
    assert _found(pharmacies) == [(49018, 6506, duplicates.SAME_PLACE)]


def test_two_state_pharmacies_of_the_same_name_stay_a_doubt():
    """Deux pharmacies du registre du même nom à deux adresses restent un doute à relire (Pharmacie S. Fayet, à Nice)."""
    pharmacies = [_place(110066, "Pharmacie S. Fayet", "23 Rue de Belgique, 06000 Nice", categories=("pharmacy",), source="finess"),
                  _place(110170, "Pharmacie S. Fayet", "10 Avenue Thiers, 06000 Nice", 36, ("pharmacy",), "finess")]
    assert _found(pharmacies) == [(110066, 110170, duplicates.DOUBT)]


def test_a_state_pharmacy_with_a_company_name_does_not_pair_with_its_osm_sign():
    """Une pharmacie du registre au nom de société ne fait pas de paire avec l'enseigne d'OSM : celle-ci reste là pour lui donner son nom."""
    pharmacies = [_pharmacy(90001, "SELARL Pharmacie Kerros", "finess"), _pharmacy(5001, "Pharmacie des Halles", "osm", metres=5)]
    assert _found(pharmacies) == []


def test_public_toilets_merge_only_at_the_same_spot():
    """Un nom passe-partout (« Toilettes publiques ») ne fusionne qu'au même endroit : deux blocs à 15 m restent deux lieux."""
    toilets = ("toilets",)
    assert _found([_place(1, "Toilettes publiques", categories=toilets),
                   _place(2, "Toilettes publiques", metres=1, categories=toilets)]) == [(1, 2, duplicates.SAME_PLACE)]
    # Deux blocs sur une même plage restent deux lieux.
    assert _found([_place(1, "Toilettes publiques", categories=toilets),
                   _place(2, "Toilettes publiques", metres=15, categories=toilets)]) == []


def test_other_services_or_names_make_no_pair():
    """Un autre service (la pompe et le supermarché Intermarché), un autre nom ou plus de 50 m : pas de paire."""
    assert _found([_place(1, "Intermarché", categories=("fuel",)), _place(2, "Intermarché", metres=20, categories=("supermarket",))]) == []
    assert _found([_place(1, "Le Caïman"), _place(2, "Glenn Café", metres=2)]) == []
    assert _found([_place(1, "2 pignons de Kéravel"), _place(2, "2 pignons de Kéravel", metres=60)]) == []


def test_wikidata_and_osm_name_the_service_differently():
    """Wikidata et OSM ne rangent pas un lieu sous le même service : le même nom au même endroit suffit (Fort Montbarey)."""
    places = [_place(33148, "Fort Montbarey", categories=("fortification",)),
              _place(18314, "fort Montbarey", categories=("museum",), source="wikidata")]
    assert _found(places) == [(33148, 18314, duplicates.SAME_PLACE)]


def test_two_restaurant_sheets_are_left_to_the_restaurant_rule():
    """Deux restaurants qui ont chacun leur fiche sont laissés à la règle des doublons de restaurants."""
    places = [_place(1, "Racines", sheet=True, restaurant=True, categories=("restaurant",), source="agent_restaurants"),
              _place(2, "Racines", metres=2, sheet=True, restaurant=True, categories=("restaurant",), source="agent_restaurants")]
    assert _found(places) == []


def test_a_masked_place_masks_nobody_so_a_chain_does_not_vanish():
    """Quatre lieux à 20 m l'un de l'autre : les deux suivants sont masqués au profit du premier, le quatrième, à 60 m de lui, reste."""
    places = [_place(id, "Base canon", metres=metres) for id, metres in ((1, 0), (2, 20), (3, 40), (4, 60))]
    actions = {place["id"]: found for found, place, _ in duplicates.plan(duplicates.find_pairs(places))}
    assert actions == {2: duplicates.SAME_PLACE, 3: duplicates.SAME_PLACE}


def test_a_group_keeps_a_single_place():
    """Dans un groupe, un seul lieu reste et tous les autres sont masqués à son profit (3 « Toilettes publiques », rampe de Quimper)."""
    places = [_place(id, "Toilettes publiques", metres=metres, categories=("toilets",))
              for id, metres in ((16907, 0), (16913, 1), (16914, 2))]
    actions = duplicates.plan(duplicates.find_pairs(places))
    assert [(found, place["id"]) for found, place, _ in actions] == [(duplicates.SAME_PLACE, 16913), (duplicates.SAME_PLACE, 16914)]
    assert {detail["autre_id"] for _, _, details in actions for detail in details} == {16907}


def test_the_signal_is_reviewed_in_the_duplicates_tab():
    """Le signal d'un doute se relit dans la file « Doublons », avec « Garder ce lieu » sous chacun des deux et « Deux lieux »."""
    signal = {"id": 9, "signal_type": "doublon_service", "source": "doublons",
              "detail": {"autre_id": 9690, "autre_nom": "2 pignons de Kéravel", "autre_adresse": "Route de Saint-Mathieu",
                         "distance_m": 12, "raison": "même nom, même service"}}
    card = review.build_card("doublons", {"id": 9691, "name": "2 pignons de Kéravel"}, [signal])
    assert card["actions"][:3] == ["garder_celui_ci", "fusionner", "deux_lieux"] and "à 12 m" in card["preuves"][0]["texte"]
    assert review.applied_fields("fusionner", card, None) == {"masque": 1}


# --- Stations de l'État, adresses et positions d'une source à l'autre ---

def _agent(id, name, address, metres=0.0, categories=("restaurant",), **more):
    source = "agent_commerces" if more.get("shop") else "agent_restaurants"
    return _place(id, name, address, metres, categories, source, sheet=True, restaurant=not more.get("shop"), **more)


def test_the_state_station_stays_and_the_osm_one_is_masked():
    """Entre la station de la source de l'État et celle d'OSM, celle de l'État reste, même à un autre numéro (Super U de Ploudalmézeau, 47 et 37 rue de Brest)."""
    stations = [_place(1059, "Super U", "37 Rue de Brest, 29830 Ploudalmézeau", categories=("fuel",), url="https://osm.example"),
                _place(48543, "Super U", "47 Rue de Brest, 29830 Ploudalmézeau", categories=("fuel",), source="prix-carburants")]
    assert _found(stations) == [(48543, 1059, duplicates.SAME_PLACE)]


def test_a_station_and_the_shop_of_the_same_name_are_two_services():
    """La pompe du Spar et la supérette Spar créée par un agent, à 44 m, ne font pas une paire."""
    places = [_place(9374, "Spar", categories=("fuel",)), _agent(47940, "Spar", "2 rue du Port, 29217 Plougonvelin", 44, ("convenience",), shop="epicerie")]
    assert _found(places) == []


def test_between_osm_and_an_agent_the_street_number_is_no_doubt():
    """L'adresse d'OSM est souvent celle du point voisin : face à un service d'agent, un autre numéro ne fait pas un doute (Kafé Kanggui, 5 et 3 rue Louis Pasteur, à 3 m)."""
    places = [_place(450, "Kafé Kanggui", "5 Rue Louis Pasteur, 29200 Brest", categories=("cafe",)),
              _agent(32050, "Kafé Kanggui", "3 rue Louis Pasteur, 29200 Brest", 3)]
    assert _found(places) == [(32050, 450, duplicates.SAME_PLACE)]


def test_an_agent_service_is_the_same_place_up_to_50_m():
    """Un agent place un service à son adresse, pas sur son bâtiment : à 29 m du service d'OSM, c'est le même lieu (Biocoop Biogastell)."""
    places = [_place(8590, "Biocoop Biogastell", "Rue Van Gogh, 29470 Plougastel-Daoulas", categories=("supermarket",)),
              _agent(47861, "Biocoop Biogastell", "45 rue Jean Fournier, 29470 Plougastel-Daoulas", 29, ("convenience",), shop="epicerie")]
    assert _found(places) == [(47861, 8590, duplicates.SAME_PLACE)]


def test_the_cafe_of_the_shops_gives_way_to_the_restaurant_sheet():
    """Un café des commerces qui a aussi sa fiche restaurant est masqué, le restaurant reste (Dek et DEK Café)."""
    places = [_agent(32295, "DEK Café", "1 place de la Mairie, 29217 Plougonvelin"),
              _agent(47923, "Dek", "1 place de la Mairie, 29217 Plougonvelin", categories=("cafe",), shop="cafe")]
    assert _found(places) == [(32295, 47923, duplicates.SAME_PLACE)]


def test_duplicates_cancelled_for_deadlock_are_handled_again(deadlocked_base, monkeypatch):
    """Le traitement des doublons d'une ville, annulé pour interblocage après le chargement OSM, est refait au second essai."""
    monkeypatch.setattr(duplicates, "_visible_places", lambda cursor: [])
    monkeypatch.setattr(duplicates, "_city_ids", lambda cursor, city_id: set())

    assert duplicates.run(trial=False, city_id=3)["paires"] == 0
    assert deadlocked_base.commit.call_count == 2


class _Cursor:
    """Un faux curseur : il rend ses lignes une à une, une par requête (None pour « rien trouvé »)."""

    def __init__(self, *rows):
        self.rows = list(rows)

    def execute(self, sql, params=None):
        pass

    def fetchone(self):
        return self.rows.pop(0)


def test_a_doubt_carried_by_the_kept_place_is_settled_by_keeping_it(monkeypatch):
    """Quand la pharmacie du registre portait le doute face à celle d'OSM, la règle applique son « Garder ce lieu » : l'autre est masquée."""
    calls = []
    monkeypatch.setattr(review, "keep_this_place", lambda cursor, poi_id, card, signals, note, by: calls.append((poi_id, card, by)))
    monkeypatch.setattr(review, "decide_one", lambda *args, **kwargs: calls.append("fusionner"))
    on_kept = {"id": 7, "poi_id": 90001, "signal_type": "doublon_service", "statut": "a_relire", "detail": "{}"}
    duplicates.merge(_Cursor(on_kept), {"id": 5001}, [{"autre_id": 90001}])
    assert calls == [(90001, {"autre_id": 5001}, duplicates.RULE_AUTHOR)]


def test_without_a_doubt_on_the_kept_place_the_other_is_merged(monkeypatch):
    """Sans doute porté par le lieu qui reste, la règle note le doublon sur l'autre lieu et le fusionne, sous son nom de règle."""
    calls = []
    monkeypatch.setattr(duplicates, "save_signal", lambda cursor, poi_id, *args: calls.append(("signal", poi_id)))
    monkeypatch.setattr(review, "decide_one", lambda cursor, tab, poi_id, action, note, by, months: calls.append((action, poi_id, by)))
    duplicates.merge(_Cursor(None), {"id": 5001}, [{"autre_id": 90001}])
    assert calls == [("signal", 5001), ("fusionner", 5001, duplicates.RULE_AUTHOR)]


def test_a_doubt_settled_by_a_human_on_the_kept_place_is_not_taken_back():
    """Un doute qu'un humain a tranché sur le lieu qui reste (« Deux lieux ») n'est pas repris par la règle."""
    # Rien de tranché sur la pharmacie d'OSM ; le doute de la pharmacie du registre a été tranché « Deux lieux ».
    assert duplicates._already_handled(_Cursor(None, {"id": 7, "statut": "rejete"}), 5001, 90001)


def _after_shown(monkeypatch, city_ids, failing=False):
    """Appelle after_shown avec ces villes en base ; rend (les villes passées à la règle, la requête lue)."""
    from unittest.mock import MagicMock
    cursor = MagicMock()
    if failing:
        cursor.execute.side_effect = RuntimeError("base injoignable")
    cursor.fetchall.return_value = [{"city_id": city_id} for city_id in city_ids]
    connection = MagicMock()
    connection.cursor.return_value = cursor
    monkeypatch.setattr(duplicates.MySQLUtils, "connect", lambda: connection)
    monkeypatch.setattr(duplicates.MySQLUtils, "disconnect", lambda connection: None)
    ran = []
    monkeypatch.setattr(duplicates, "after_load", ran.append)
    duplicates.after_shown([65099, 64634])
    return ran, cursor.execute.call_args


def test_a_shown_service_runs_the_rule_on_each_of_its_cities(monkeypatch):
    """Un service affiché après coup fait repasser la règle des doublons sur chaque ville d'où un passage l'a créé (issue #508)."""
    ran, call = _after_shown(monkeypatch, [262, 290])
    assert ran == [262, 290]
    assert "histo_poi" in call.args[0] and call.args[1] == (65099, 64634)


def test_unreadable_cities_do_not_undo_the_display(monkeypatch):
    """Si les villes ne se lisent pas, l'erreur est notée et rien ne remonte : l'affichage, déjà enregistré, reste."""
    ran, _ = _after_shown(monkeypatch, [], failing=True)
    assert ran == []


def test_no_service_reads_no_city():
    """Sans service, aucune ville n'est lue."""
    assert duplicates.cities_of(None, []) == []
