"""
Le bilan compte avec les règles des pages Spots et Services : un chiffre du bilan doit être
celui que la page montre.
"""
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
    cities, towns = summary.city_search_choices(places, [8], pois, CITIES)
    assert cities == [{"id": 1, "name": "Le Conquet", "codes": ["29217"]}]
    assert towns == [{"nom": "Guilvinec", "codes": []}]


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
    """L'accueil reçoit ses neuf tuiles de spots et de services, dans l'ordre de la maquette validée."""
    tiles = summary.home_tiles(build(), {}, 0, {})
    assert [item["key"] for item in tiles] == ["retrait", "non_verifie", "confirmer", "doublons", "nom", "fermeture",
                                               "sans_preuve", "liens", "saison"]
    assert all(item["n"] == 0 for item in tiles)


def test_approximate_pepites_are_counted_to_confirm_with_the_services() -> None:
    """Les pépites à la position approximative (31 « base_partiel » au 28 novembre) s'ajoutent aux services à confirmer."""
    groups = {("confirmer", 7): [], ("confirmer", 8): []}
    tiles = {item["key"]: item for item in summary.home_tiles(build(groups=groups), groups, 31, {})}
    assert tiles["confirmer"]["n"] == 33
    assert tiles["confirmer"]["parts"] == [{"label": "Services", "n": 2}, {"label": "Pépites", "n": 31}]


def test_a_name_doubt_and_a_closure_are_counted_apart() -> None:
    """Un renommage d'OSM va dans « Doute sur le nom », une absence d'OSM dans « Fermeture ou absence », un lieu qui a les deux dans chacune."""
    groups = {("fermetures", 1): [{"signal_type": "renommage_osm"}],
              ("fermetures", 2): [{"signal_type": "absent_osm"}],
              ("fermetures", 3): [{"signal_type": "renommage_osm"}, {"signal_type": "fermeture_agent"}],
              ("liens", 4): [{"signal_type": "lien_osm"}]}
    assert summary.closure_counts(groups) == (2, 2)


def test_unproven_supermarkets_and_laundries_are_counted_apart() -> None:
    """Les supermarchés et les laveries cachés faute de preuve forment la tuile « Sans preuve », chacun avec son nombre."""
    unproven = {"supermarche": 370, "laverie": 216}
    tiles = {item["key"]: item for item in summary.home_tiles(build(), {}, 0, unproven)}
    assert tiles["sans_preuve"]["n"] == 586
    assert tiles["sans_preuve"]["parts"] == [{"label": "Supermarchés", "n": 370}, {"label": "Laveries", "n": 216}]


class RowsCursor:
    """Un curseur qui rend les lignes données à chaque requête, et garde les requêtes et leurs paramètres."""
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def execute(self, query, params=()):
        self.calls.append((query, params))

    def fetchall(self):
        return self.rows


def test_unproven_services_keep_the_chosen_town() -> None:
    """Choisir Plougonvelin ne compte que les lieux sans preuve dont l'adresse est à Plougonvelin, sans le Leclerc de Guilers."""
    rows = [{"id": 9659, "address": "Rue du Stade, 29217 Plougonvelin"},
            {"id": 12, "address": "Route de Brest, 29820 Guilers"}]
    cursor = RowsCursor(rows)
    assert summary.unproven_services(cursor, None, "Plougonvelin") == {"supermarche": 1, "laverie": 1}
    query, params = cursor.calls[0]
    assert params[-3:] == ("supermarche", None, None)
    assert summary.unproven_services(RowsCursor(rows), None, None) == {"supermarche": 2, "laverie": 2}


def test_approximate_pepites_keep_the_chosen_commune() -> None:
    """Les pépites à la position approximative se rangent par leur commune : Plougonvelin ne compte que les siennes."""
    rows = [{"commune": "Plougonvelin"}, {"commune": "Le Conquet"}, {"commune": None}]
    cursor = RowsCursor(rows)
    assert summary.approximate_pepites(cursor, "plougonvelin") == 1
    assert cursor.calls[0][1] == ("agent", "base_partiel")
    assert summary.approximate_pepites(RowsCursor(rows), None) == 3


def test_the_season_queue_is_called_seasonality_like_on_the_mockup() -> None:
    """La file des saisons s'appelle « Saisonnalité » dans le bilan et sur sa tuile, comme sur la maquette de l'accueil."""
    assert summary.SERVICE_TABS["saison"] == "Saisonnalité"
    tiles = {item["key"]: item for item in summary.home_tiles(build(), {}, 0, {})}
    assert tiles["saison"]["label"] == "Saisonnalité"
