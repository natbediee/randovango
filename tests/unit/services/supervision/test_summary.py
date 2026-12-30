"""
Le bilan compte avec les règles des pages Spots et Services : un chiffre du bilan doit être
celui que la page montre.
"""
from datetime import date

from services.commerce_selection_service import LAUNDRY_SERVICES, SUPERMARKET_SERVICES
from services.supervision import services_review
from services.supervision import summary as summary
from utils.service_utils import POI_FRONTEND_CATEGORY_MAP

# Dernière vérification d'un spot : "non" = l'agent propose de le retirer.
REMOVE = {"id": 1, "utilisable": "non"}
KEEP = {"id": 2, "utilisable": "oui"}


def build(states=None, spot_cities=None, groups=None, pois=None, openings=0, decisions=0):
    return summary.summarize(states or {}, spot_cities or {}, groups or {}, pois or {}, openings, decisions)


def test_only_unanswered_removal_proposals_are_left_to_review() -> None:
    states = {
        10: (REMOVE, None),                                                      # proposé, à relire
        11: (REMOVE, {"decision": "garder", "verification_id": 1}),              # gardé pour cette vérification
        12: ({"id": 3, "utilisable": "non"}, {"decision": "garder", "verification_id": 1}),  # nouvelle proposition
        13: (KEEP, {"decision": "retirer", "verification_id": 2}),               # retiré par l'admin
        14: (KEEP, None),                                                        # rien à faire
    }

    spots = build(states=states, openings=4)["spots"]

    assert spots == {"a_relire": 2, "gardes": 1, "retires": 1, "non_verifies": 0, "ouvertures": 4}


def test_a_place_counts_once_in_each_queue_like_the_tabs() -> None:
    groups = {("liens", 7): [], ("fermetures", 7): [], ("liens", 8): []}
    pois = {7: {"service": "Restaurant"}, 8: {"service": None}}

    services = build(groups=groups, pois=pois)["services"]

    assert services["a_relire"] == 3
    assert [(file["tab"], file["n"]) for file in services["files"]] == [
        ("fermetures", 1), ("liens", 2), ("saison", 0), ("doublons", 0), ("confirmer", 0)]
    assert services["par_type"] == [{"label": "Restaurant", "n": 2}, {"label": "Type inconnu", "n": 1}]


def test_cities_add_spots_and_services_most_loaded_first() -> None:
    data = build(states={10: (REMOVE, None), 11: (REMOVE, None)},
                 spot_cities={10: "Le Conquet", 11: None},
                 groups={("liens", 7): [], ("saison", 8): []},
                 pois={7: {"commune": "Le Conquet"}, 8: {"commune": "Brest"}},
                 decisions=12)

    assert data["total"] == 4
    assert data["decisions"] == 12
    assert data["par_ville"] == [{"label": "Le Conquet", "n": 2}, {"label": "Brest", "n": 1},
                                 {"label": "Ville inconnue", "n": 1}]


def test_nothing_to_review_gives_zeros_and_every_queue() -> None:
    data = build()

    assert data["total"] == 0
    assert [file["n"] for file in data["services"]["files"]] == [0] * len(summary.SERVICE_TABS)
    assert data["par_ville"] == []


def test_the_summary_has_every_queue_of_the_services_page() -> None:
    # Une file ajoutée ou renommée dans services_review doit l'être aussi dans le bilan.
    assert set(summary.SERVICE_TABS) == set(services_review.TAB_SIGNALS) - set(services_review.HIDDEN_TABS)


def test_ratings_are_counted_by_category_then_by_pertinence_and_reason() -> None:
    """Les notes des propositions se comptent par catégorie (spots, puis onglets des services), puis par pertinence et raison."""
    rows = [
        {"objet_type": "poi", "pertinence": "fausse", "raison": "ferme_non_vu", "service_category": "restaurant"},
        {"objet_type": "poi", "pertinence": "a_corriger", "raison": "ferme_non_vu", "service_category": "restaurant"},
        {"objet_type": "poi", "pertinence": "juste", "raison": None, "service_category": "restaurant"},
        {"objet_type": "spot", "pertinence": "fausse", "raison": "preuve_faible", "service_category": None},
    ]
    counts = summary.count_ratings(rows)
    assert [(category["label"], category["n"]) for category in counts] == [("Spots", 1), ("Restauration", 3)]
    restaurants = counts[1]
    assert [(item["label"], item["n"]) for item in restaurants["pertinences"]] == [("juste", 1), ("à corriger", 1), ("fausse", 1)]
    assert restaurants["raisons"] == [{"label": "fermé non vu", "n": 2}]


def test_no_rating_gives_an_empty_count() -> None:
    """Sans aucune décision notée, le compte est vide : la page Bilan n'affiche pas le bloc."""
    assert summary.count_ratings([]) == []


def test_every_service_tab_has_a_rating_category() -> None:
    """Chaque onglet de l'étape 4 a son libellé dans le compte des notes : un nouvel onglet doit y être ajouté."""
    tabs = set(POI_FRONTEND_CATEGORY_MAP.values()) | {services_review.NO_TAB}
    assert tabs <= set(summary.RATING_CATEGORIES)


# Le filtre du Bilan (carte #186) : une ville de l'appli ou une commune.
CITIES = [{"id": 1, "name": "Le Conquet", "commune": "Le Conquet", "latitude": 48.36, "longitude": -4.77},
          {"id": 2, "name": "Plougonvelin", "commune": "Plougonvelin", "latitude": 48.34, "longitude": -4.72}]


def test_a_spot_takes_its_place_like_on_the_spots_page() -> None:
    """Un spot se range comme sur la page Spots : la ville de son adresse, sinon sa commune quand ce n'en est pas une."""
    labels = {7: {"type": "CAMPING", "address": "Rue du Port, 29217 Le Conquet", "latitude": 48.34, "longitude": -4.72},
              8: {"type": "CAMPING", "address": "Port, 29730 Guilvinec", "latitude": 47.8, "longitude": -4.28}}
    assert summary.spot_places(labels, CITIES) == {7: (1, "Le Conquet"), 8: (None, "Guilvinec")}


def test_the_city_filter_keeps_the_spots_of_the_chosen_place() -> None:
    """Choisir Le Conquet garde ses spots ; choisir Guilvinec garde les siens ; sans filtre, tout reste."""
    conquet, guilvinec = (1, "Le Conquet"), (None, "Guilvinec")
    assert summary.spot_in_place(conquet, CITIES[0], None)
    assert not summary.spot_in_place(guilvinec, CITIES[0], None)
    assert summary.spot_in_place(guilvinec, None, "guilvinec")
    assert not summary.spot_in_place(conquet, None, "Guilvinec")
    assert summary.spot_in_place(guilvinec, None, None)


def test_the_city_search_offers_places_with_spots_or_services_to_settle() -> None:
    """La recherche propose Le Conquet (un service à relire) et Guilvinec (un spot), pas Plougonvelin, sans rien à trancher."""
    places = {8: (None, "Guilvinec")}
    pois = {5: {"commune": "Le Conquet", "address": "Quai, 29217 Le Conquet"}}
    cities, towns = summary.city_search_choices(places, [8], pois, CITIES, [{"poi_id": 5, "city_id": 1}],
                                                {8: "29730"})
    assert cities == [{"id": 1, "name": "Le Conquet", "departement": "", "codes": ["29217"], "pays": ""}]
    assert towns == [{"nom": "Guilvinec", "codes": ["29730"]}]


def test_a_city_without_service_address_still_gives_its_postcode() -> None:
    """Pont-Aven, dont le service à relire n'a pas d'adresse, est proposée avec 29930 (cas du 29 décembre 2026)."""
    pont_aven = {"id": 3, "name": "Pont-Aven", "commune": "Pont-Aven", "insee": "29217", "latitude": 47.85, "longitude": -3.74}
    pois = {5: {"commune": "Pont-Aven", "address": None}}
    cities, _ = summary.city_search_choices({}, [], pois, [pont_aven], [{"poi_id": 5, "city_id": 3}], {})
    assert cities[0]["codes"] == ["29930"]


def test_the_city_search_offers_every_city_that_found_the_service() -> None:
    """Un service trouvé par Le Conquet et Plougonvelin fait proposer les deux villes, même rangé sous la première (cas de Quimper et Plomelin)."""
    pois = {5: {"commune": "Le Conquet", "address": None}}
    found = [{"poi_id": 5, "city_id": 1}, {"poi_id": 5, "city_id": 2}]
    cities, _ = summary.city_search_choices({}, [], pois, CITIES, found, {})
    assert [city["name"] for city in cities] == ["Le Conquet", "Plougonvelin"]


def test_the_city_search_ignores_a_locality_and_a_service_out_of_the_queues() -> None:
    """Un lieu-dit (l'Aber-Wrac'h, absent des villes de l'appli) et un service sans file de relecture ne font rien proposer."""
    found = [{"poi_id": 5, "city_id": 99}, {"poi_id": 6, "city_id": 2}]
    cities, _ = summary.city_search_choices({}, [], {5: {"commune": "Aber-Wrac'h", "address": None}}, CITIES, found, {})
    assert cities == []


def test_the_services_of_the_chosen_city_carry_its_name() -> None:
    """Le bilan de Plougonvelin range sous Plougonvelin un service que Le Conquet a trouvé aussi (celui de Quimper disait « Plomelin »)."""
    pois = {5: {"commune": "Le Conquet", "address": None}}
    assert summary.label_chosen_city(pois, CITIES[1], CITIES) == {5: {"commune": "Plougonvelin", "address": None}}


def test_the_city_summary_counts_what_the_city_has() -> None:
    """Le bilan du Conquet compte ses spots proposés par catégorie, ses spots masqués par raison, ses services par état."""
    spot_rows = [{"id": 1, "type": "PARKING JOUR ET NUIT", "verifie": 1, "nuit_interdite": 0},
                 {"id": 2, "type": "CAMPING", "verifie": 0, "nuit_interdite": 0},
                 {"id": 3, "type": "SERVICES D'APPOINT", "verifie": 1, "nuit_interdite": 0},
                 {"id": 4, "type": "CAMPING", "verifie": 1, "nuit_interdite": 1},
                 {"id": 5, "type": "CAMPING", "verifie": 0, "nuit_interdite": 0}]
    service_rows = [{"service_category": "drinking_water", "masque": 0, "statut_saison": None},
                    {"service_category": "drinking_water", "masque": 1, "statut_saison": "confirmee"}]
    place = summary.inventory(spot_rows, service_rows, "Le Conquet", hidden_ids={5})
    spots = place["spots"]
    assert (spots["total"], spots["proposes"], spots["verifies"], spots["non_verifies"], spots["masques"]) == (5, 2, 1, 1, 3)
    assert [item["n"] for item in spots["par_categorie"]] == [1, 1]
    assert [item["n"] for item in spots["masques_par_raison"]] == [1, 1, 1]
    assert {key: place["services"][key] for key in ("total", "affiches", "masques", "saisonniers")} == \
        {"total": 2, "affiches": 1, "masques": 1, "saisonniers": 1}


def test_a_service_point_is_a_spot_where_one_does_not_sleep() -> None:
    """Un point de services d'appoint, ou un spot sans type, n'est pas proposé : on n'y dort pas (comme à l'étape 3)."""
    assert summary.spot_hidden_reason({"id": 1, "type": "SERVICES D'APPOINT"}, set()) == "sans_nuit"
    assert summary.spot_hidden_reason({"id": 1, "type": None}, set()) == "sans_nuit"
    assert summary.spot_hidden_reason({"id": 1, "type": "PARKING JOUR ET NUIT"}, set()) is None


def test_a_service_outside_step_4_counts_as_masked() -> None:
    """Un lavoir, rangé hors de l'étape 4, n'est jamais montré au voyageur : il compte dans les services masqués."""
    service_rows = [{"service_category": "lavoir", "masque": 0, "statut_saison": None},
                    {"service_category": "drinking_water", "masque": 0, "statut_saison": None}]
    services = summary.inventory([], service_rows, "Le Conquet", set())["services"]
    assert (services["affiches"], services["masques"]) == (1, 1)


def test_an_unproven_supermarket_or_laundry_counts_as_masked() -> None:
    """Un supermarché ou une laverie d'OSM sans preuve, que l'étape 4 cache, compte dans les services masqués (#459)."""
    service_rows = [{"service_category": SUPERMARKET_SERVICES[0], "masque": 0, "shop_categorie": None},
                    {"service_category": LAUNDRY_SERVICES[0], "masque": 0, "shop_categorie": None},
                    {"service_category": "drinking_water", "masque": 0, "shop_categorie": None}]
    services = summary.inventory([], service_rows, "Le Conquet", set())["services"]
    assert (services["total"], services["affiches"], services["masques"]) == (3, 1, 2)


def test_a_supermarket_with_its_sheet_or_a_proving_page_counts_as_shown() -> None:
    """Un supermarché qui a sa fiche d'agent, ou une page qui le prouve sans doute en attente, est affiché au voyageur."""
    service_rows = [{"service_category": SUPERMARKET_SERVICES[0], "masque": 0, "shop_categorie": "supermarche"},
                    {"service_category": SUPERMARKET_SERVICES[0], "masque": 0, "lien_prouve": 1, "doute": 0},
                    {"service_category": SUPERMARKET_SERVICES[0], "masque": 0, "lien_prouve": 1, "doute": 1}]
    services = summary.inventory([], service_rows, "Le Conquet", set())["services"]
    assert (services["total"], services["affiches"], services["masques"]) == (3, 2, 1)


def test_a_masked_supermarket_with_its_sheet_counts_as_masked() -> None:
    """Un supermarché prouvé mais masqué par une décision reste compté une seule fois, avec les masqués."""
    service_rows = [{"service_category": SUPERMARKET_SERVICES[0], "masque": 1, "shop_categorie": "supermarche"}]
    services = summary.inventory([], service_rows, "Le Conquet", set())["services"]
    assert (services["total"], services["affiches"], services["masques"]) == (1, 0, 1)


def test_unverified_spots_are_counted_as_left_to_settle() -> None:
    """Deux spots non vérifiés au Conquet s'ajoutent à ce qui reste à trancher, et à la ligne de leur ville."""
    data = summary.summarize({}, {7: "Le Conquet", 8: "Le Conquet"}, {}, {}, 0, 0, unverified=[7, 8])
    assert data["spots"]["non_verifies"] == 2
    assert data["total"] == 2
    assert data["par_ville"] == [{"label": "Le Conquet", "n": 2}]



class UntracedCursor:
    """Un curseur qui rend les services masqués donnés, et garde les paramètres de la requête."""
    def __init__(self, rows):
        self.rows, self.params = rows, None

    def execute(self, query, params=()):
        self.params = params

    def fetchall(self):
        return self.rows


def test_masked_services_without_trace_are_listed_for_the_guard() -> None:
    """Les services masqués sans décision ni signal (les six du 5 novembre 2026) sont listés, filtrés par commune."""
    rows = [{"id": 32010, "name": "L'Univers", "address": "Le Bourg, 29217 Plougonvelin"},
            {"id": 48147, "name": "La Ferme de Kerdalar", "address": "Kerdalar, 29810 Plouarzel"}]
    cursor = UntracedCursor(rows)
    assert summary.masked_without_trace(cursor, None, "Plougonvelin") == [{"id": 32010, "nom": "L'Univers"}]
    assert cursor.params == ("poi", None, None)
    assert len(summary.masked_without_trace(UntracedCursor(rows), "Plougonvelin", None)) == 2


# Les comptes de l'accueil (issue #383) : une tuile par type de problème, dans l'ordre de la maquette.
def test_the_home_has_one_tile_per_problem_in_the_order_of_the_mockup() -> None:
    """L'accueil reçoit ses huit tuiles de spots et de services, dans l'ordre de la maquette validée."""
    tiles = summary.home_tiles(build(), {})
    assert [item["key"] for item in tiles] == ["retrait", "non_verifie", "confirmer", "doublons", "nom", "fermeture",
                                               "liens", "saison"]
    assert all(item["n"] == 0 for item in tiles)


def test_unproven_services_are_no_longer_a_tile_to_decide() -> None:
    """Les supermarchés et les laveries sans preuve (3 440 le 6 décembre) ne sont plus une tuile « À décider » : rien n'y est à trancher."""
    assert "sans_preuve" not in [item["key"] for item in summary.home_tiles(build(), {})]


def test_the_to_confirm_tile_counts_only_the_services() -> None:
    """La tuile « À confirmer » ne compte que les services : les 1 657 pépites approximatives du 6 décembre n'y sont plus."""
    groups = {("confirmer", 7): [], ("confirmer", 8): []}
    tiles = {item["key"]: item for item in summary.home_tiles(build(groups=groups), groups)}
    assert tiles["confirmer"]["n"] == 2
    assert tiles["confirmer"]["parts"] == []


def test_a_name_doubt_and_a_closure_are_counted_apart() -> None:
    """Un renommage d'OSM va dans « Doute sur le nom », une absence d'OSM dans « Fermeture ou absence », un lieu qui a les deux dans chacune."""
    groups = {("fermetures", 1): [{"signal_type": "renommage_osm"}],
              ("fermetures", 2): [{"signal_type": "absent_osm"}],
              ("fermetures", 3): [{"signal_type": "renommage_osm"}, {"signal_type": "fermeture_agent"}],
              ("liens", 4): [{"signal_type": "lien_osm"}]}
    assert summary.closure_counts(groups) == (2, 2)


# Le jour des tests des pépites : celui de l'analyse des tuiles « À décider ».
TODAY = date(2026, 12, 6)


class RowsCursor:
    """Un curseur qui rend les lignes données à chaque requête, et garde les requêtes et leurs paramètres."""
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def execute(self, query, params=()):
        self.calls.append((query, params))

    def fetchall(self):
        return self.rows


# Les villes de l'appli des tests des lieux sans preuve : Plougonvelin, où l'agent est passé, et Lanildut, où il
# n'est pas passé.
PLOUGONVELIN = {"id": 1, "name": "Plougonvelin", "commune": "Plougonvelin", "latitude": 48.34, "longitude": -4.72}
LANILDUT = {"id": 2, "name": "Lanildut", "commune": "Lanildut", "latitude": 48.47, "longitude": -4.75}
APP_CITIES = [PLOUGONVELIN, LANILDUT]
# Les communes où un passage peut être lancé : celles des deux villes de l'appli.
LAUNCHABLE = {"plougonvelin", "lanildut"}


def test_an_unproven_place_follows_the_commune_of_its_address() -> None:
    """Un supermarché sans preuve se range par la commune de son adresse : passé à Plougonvelin, pas à Lanildut."""
    rows = [{"address": "Rue du Stade, 29217 Plougonvelin"}, {"address": "Le Port, 29840 Lanildut"}]
    assert summary.split_unproven(rows, {"plougonvelin"}, LAUNCHABLE, APP_CITIES) == {"ecartes_agent": 1, "en_attente": 1}


def test_an_unproven_place_without_town_takes_the_nearest_city() -> None:
    """Un lieu d'OSM sans commune dans son adresse (2 471 le 6 décembre) prend la commune de la ville de l'appli la plus proche."""
    near_plougonvelin = {"address": None, "latitude": 48.341, "longitude": -4.721}
    near_lanildut = {"address": "Route de Brest", "latitude": 48.471, "longitude": -4.751}
    assert summary.split_unproven([near_plougonvelin, near_lanildut], {"plougonvelin"}, LAUNCHABLE,
                                  APP_CITIES) == {"ecartes_agent": 1, "en_attente": 1}
    assert summary.split_unproven([{"address": None, "latitude": None, "longitude": None}], {"plougonvelin"},
                                  LAUNCHABLE, APP_CITIES) == {"en_attente": 1}


def test_an_unproven_place_outside_the_app_cities_waits_for_no_passage() -> None:
    """Un supermarché sans preuve de Saint-Avé, commune qui n'est pas une ville de l'appli, est compté hors des villes et non en attente d'un passage (348 lieux le 15 décembre)."""
    rows = [{"address": "Rue de Vannes, 56890 Saint-Avé"}, {"address": "Le Port, 29840 Lanildut"}]
    assert summary.split_unproven(rows, {"plougonvelin"}, LAUNCHABLE, APP_CITIES) == {"hors_villes": 1, "en_attente": 1}


def test_a_city_gives_its_name_and_its_commune_as_launchable() -> None:
    """Un passage peut se lancer dans le nom d'une ville de l'appli comme dans sa commune : Morgat comme Crozon."""
    cities = [{"id": 1, "name": "Morgat", "commune": "Crozon"}, {"id": 3, "name": "Le Conquet", "commune": None}]
    assert summary.app_towns(cities) == {"morgat", "crozon", "le conquet"}


def test_a_searched_city_gives_its_commune(monkeypatch) -> None:
    """Une recherche finie à Morgat vaut pour Crozon, et une trace d'avant les passages compte comme un passage fini."""
    monkeypatch.setattr(summary.never_run_service, "traced_cities", lambda chain, part, cities: {3})
    cities = [{"id": 1, "name": "Morgat", "commune": "Crozon"}, {"id": 2, "name": "Brest", "commune": "Brest"},
              {"id": 3, "name": "Le Conquet", "commune": None}]
    cursor = RowsCursor([{"city_id": 1}])
    assert summary.searched_towns(cursor, "supermarches", cities) == {"morgat", "crozon", "le conquet"}
    assert cursor.calls[0][1] == ("supermarches", "fini")


class QueryCursor:
    """Un curseur qui rend les lieux sans preuve, ou les villes déjà cherchées, selon la requête reçue."""
    def __init__(self, places, searched_ids):
        self.places, self.searched_ids, self.calls, self.last = places, searched_ids, [], ""

    def execute(self, query, params=()):
        self.calls.append((query, params))
        self.last = query

    def fetchall(self):
        if "passage_parts" in self.last:
            return [{"city_id": city_id} for city_id in self.searched_ids]
        return self.places


def test_unproven_services_are_split_between_discarded_and_waiting(monkeypatch) -> None:
    """Le bilan dit, par onglet, les lieux sans preuve écartés par l'agent, ceux qui attendent son passage et ceux hors des villes de l'appli."""
    monkeypatch.setattr(summary.never_run_service, "traced_cities", lambda chain, part, cities: set())
    places = [{"address": "Rue du Stade, 29217 Plougonvelin"}, {"address": "Le Port, 29840 Lanildut"},
              {"address": "Place de l'Église, 29217 Plougonvelin"}, {"address": "Rue de Vannes, 56890 Saint-Avé"}]
    unproven = summary.unproven_services(QueryCursor(places, [1]), None, None, APP_CITIES, APP_CITIES)
    assert unproven == {"ecartes_agent": [{"label": "Supermarchés", "n": 2}, {"label": "Laveries", "n": 2}],
                        "en_attente": [{"label": "Supermarchés", "n": 1}, {"label": "Laveries", "n": 1}],
                        "hors_villes": [{"label": "Supermarchés", "n": 1}, {"label": "Laveries", "n": 1}]}


def test_unproven_services_keep_the_chosen_town(monkeypatch) -> None:
    """Choisir Plougonvelin ne compte que les lieux sans preuve dont l'adresse est à Plougonvelin, sans le Leclerc de Guilers."""
    monkeypatch.setattr(summary.never_run_service, "traced_cities", lambda chain, part, cities: set())
    places = [{"id": 9659, "address": "Rue du Stade, 29217 Plougonvelin"},
              {"id": 12, "address": "Route de Brest, 29820 Guilers"}]
    cursor = QueryCursor(places, [])
    unproven = summary.unproven_services(cursor, None, "Plougonvelin", APP_CITIES, APP_CITIES)
    assert unproven["en_attente"] == [{"label": "Supermarchés", "n": 1}, {"label": "Laveries", "n": 1}]
    query, params = cursor.calls[0]
    assert params[-3:] == ("supermarche", None, None)


def test_approximate_pepites_keep_the_chosen_commune() -> None:
    """Les pépites à la position approximative se rangent par leur commune : Plougonvelin ne compte que les siennes."""
    rows = [{"commune": "Plougonvelin", "date_fin": None}, {"commune": "Le Conquet", "date_fin": None},
            {"commune": None, "date_fin": None}]
    cursor = RowsCursor(rows)
    assert summary.approximate_pepites(cursor, "plougonvelin", TODAY) == 1
    assert cursor.calls[0][1] == ("agent", "base_partiel")
    assert summary.approximate_pepites(RowsCursor(rows), None, TODAY) == 3


def test_past_events_are_not_counted_among_approximate_pepites() -> None:
    """Un évènement fini (28 parmi les pépites approximatives le 6 décembre) n'est pas compté ; un évènement à venir, si."""
    rows = [{"commune": "Plougonvelin", "date_fin": date(2026, 8, 15)},    # fini cet été
            {"commune": "Plougonvelin", "date_fin": TODAY},                 # finit aujourd'hui : encore proposé
            {"commune": "Plougonvelin", "date_fin": date(2027, 7, 14)}]     # à venir
    assert summary.approximate_pepites(RowsCursor(rows), None, TODAY) == 2


def test_the_season_queue_is_called_seasonality_like_on_the_mockup() -> None:
    """La file des saisons s'appelle « Saisonnalité » dans le bilan et sur sa tuile, comme sur la maquette de l'accueil."""
    assert summary.SERVICE_TABS["saison"] == "Saisonnalité"
    tiles = {item["key"]: item for item in summary.home_tiles(build(), {})}
    assert tiles["saison"]["label"] == "Saisonnalité"


# Les deux Saillans (Drôme et Gironde), et Crozon.
SAILLANS_DROME = {"id": 622, "name": "Saillans", "commune": "Saillans", "insee": "26289", "latitude": 44.69, "longitude": 5.19}
SAILLANS_GIRONDE = {"id": 1198, "name": "Saillans", "commune": "Saillans", "insee": "33364", "latitude": 44.97, "longitude": -0.28}
CROZON = {"id": 11, "name": "Crozon", "commune": "Crozon", "insee": "29042", "latitude": 48.24, "longitude": -4.49}
PEPITE_CITIES = [SAILLANS_DROME, SAILLANS_GIRONDE, CROZON]


def pepite(commune, latitude, longitude, end=None) -> dict:
    """Une pépite telle que la base la donne : sa commune, sa position et sa date de fin s'il s'agit d'un évènement."""
    return {"commune": commune, "latitude": latitude, "longitude": longitude, "date_fin": end}


def test_each_namesake_counts_its_own_pepites() -> None:
    """Chaque Saillans compte ses pépites, pas celles de l'autre : la plus proche les prend."""
    rows = [pepite("Saillans", 44.70, 5.20), pepite("Saillans", 44.96, -0.27), pepite("Saillans", 44.68, 5.18)]
    assert summary.count_pepites(RowsCursor(rows), SAILLANS_DROME, None, PEPITE_CITIES, TODAY) == 2
    assert summary.count_pepites(RowsCursor(rows), SAILLANS_GIRONDE, None, PEPITE_CITIES, TODAY) == 1


def test_a_pepite_without_commune_goes_to_the_nearest_city() -> None:
    """Une pépite dont la commune est inconnue compte dans la ville la plus proche."""
    rows = [pepite(None, 48.25, -4.50)]
    assert summary.count_pepites(RowsCursor(rows), CROZON, None, PEPITE_CITIES, TODAY) == 1
    assert summary.count_pepites(RowsCursor(rows), SAILLANS_DROME, None, PEPITE_CITIES, TODAY) == 0


def test_finished_events_are_not_counted_among_the_pepites() -> None:
    """Un évènement fini n'est plus une pépite à montrer : il ne compte ni dans la ville, ni dans la commune, ni dans toute la base."""
    rows = [pepite("Crozon", 48.24, -4.49, end=date(2020, 1, 1)), pepite("Crozon", 48.24, -4.49)]
    assert summary.count_pepites(RowsCursor(rows), CROZON, None, PEPITE_CITIES, TODAY) == 1
    assert summary.count_pepites(RowsCursor(rows), None, "crozon", PEPITE_CITIES, TODAY) == 1
    assert summary.count_pepites(RowsCursor(rows), None, None, PEPITE_CITIES, TODAY) == 1


def test_each_type_of_a_place_carries_its_category_code():
    """Chaque type de service d'une ville porte le code de sa catégorie : l'onglet Villes ouvre « Tous les services » sur elle."""
    by_type = summary.inventory([], [{"service_category": None, "masque": 0}], "Le Conquet", set())["services"]["par_type"]
    assert by_type == [{"onglet": "hors_etape4", "label": "Hors étape 4", "n": 1}]
