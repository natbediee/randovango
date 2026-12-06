"""
Les mises à jour jamais lancées dans une ville (services/never_run_service.py, issue #382).

Aucune base : les villes, les passages et les traces sont écrits à la main, et les lectures en base sont remplacées.
"""
from services import never_run_service

PENMARCH = {"id": 140, "name": "Penmarch", "commune": "Penmarch", "insee": "29158",
            "latitude": 47.81, "longitude": -4.34}
LE_CONQUET = {"id": 33, "name": "Le Conquet", "commune": "Le Conquet", "insee": "29040",
              "latitude": 48.36, "longitude": -4.77}
LOCHRIST = {"id": 34, "name": "Lochrist", "commune": "Le Conquet", "insee": "29040",     # un lieu-dit du Conquet
            "latitude": 48.35, "longitude": -4.74}

ALL_PARTS = [("services", "restaurants"), ("services", "commerces"), ("services", "supermarches"),
             ("services", "laveries"), ("spots", "source"), ("spots", "harmonisation"), ("spots", "ouvertures"),
             ("spots", "verification"), ("pepites", "lieux"), ("osm", "osm"), ("finess", "finess"),
             ("carburants", "carburants")]


def all_done(*city_ids, but=()) -> dict:
    """Toutes les parties faites dans ces villes, sauf celles de `but`."""
    return {part: set(city_ids) for part in ALL_PARTS if part not in but}


def keys_of(row: dict) -> list:
    """Les mises à jour d'une ville, en (chaîne, partie)."""
    return [(update["chaine"], update["cle"]) for update in row["mises_a_jour"]]


def test_a_search_never_run_in_a_commune_is_listed_with_its_name_and_price():
    """La recherche des supermarchés jamais faite à Penmarch est donnée, avec son libellé, payante, et de quoi la lancer."""
    rows = never_run_service.never_run([PENMARCH], all_done(140, but=[("services", "supermarches")]), {})
    assert rows == [{"ville": {"id": 140, "nom": "Penmarch", "commune": "Penmarch"},
                     "mises_a_jour": [{"chaine": "services", "libelle_chaine": "Recherche des services",
                                       "cle": "supermarches", "libelle": "Recherche des supermarchés",
                                       "payant": True}]}]


def test_a_free_update_says_it_is_free():
    """Les lieux d'OpenStreetMap et la source des spots, jamais lancés, sont dits gratuits."""
    rows = never_run_service.never_run([PENMARCH], all_done(140, but=[("osm", "osm"), ("spots", "source")]), {})
    assert [(update["cle"], update["payant"]) for update in rows[0]["mises_a_jour"]] == [("source", False),
                                                                                       ("osm", False)]


def test_a_city_with_everything_run_is_not_listed():
    """Une ville où chaque mise à jour a tourné n'est pas dans la liste."""
    assert never_run_service.never_run([PENMARCH], all_done(140), {}) == []


def test_the_services_search_of_a_commune_is_given_once_on_the_city_named_after_it():
    """La recherche des restaurants jamais faite au Conquet n'est donnée qu'au Conquet, pas une seconde fois à Lochrist."""
    done = all_done(33, 34, but=[("services", "restaurants")])
    rows = never_run_service.never_run([LE_CONQUET, LOCHRIST], done, {})
    assert [(row["ville"]["nom"], keys_of(row)) for row in rows] == [("Le Conquet", [("services", "restaurants")])]


def test_a_services_search_run_from_another_city_of_the_commune_counts():
    """Une recherche des services lancée depuis Lochrist vaut pour Le Conquet : elle ne lui est pas proposée."""
    done = all_done(33, 34, but=[("services", "laveries")])
    done[("services", "laveries")] = {34}
    assert never_run_service.never_run([LE_CONQUET, LOCHRIST], done, {}) == []


def test_other_chains_look_at_the_city_alone():
    """L'OSM du Conquet ne vaut pas pour Lochrist : chaque ville a ses lieux d'OpenStreetMap."""
    done = all_done(33, 34, but=[("osm", "osm")])
    done[("osm", "osm")] = {33}
    rows = never_run_service.never_run([LE_CONQUET, LOCHRIST], done, {})
    assert [(row["ville"]["nom"], keys_of(row)) for row in rows] == [("Lochrist", [("osm", "osm")])]


def test_a_spot_agent_with_nothing_to_do_is_not_proposed():
    """Une ville sans spot à harmoniser (comme Landéda, un seul spot sans description) ne se voit pas proposer l'harmonisation."""
    done = all_done(140, but=[("spots", "harmonisation")])
    assert never_run_service.never_run([PENMARCH], done, {("spots", "harmonisation"): {140}}) == []


def test_the_list_joins_passages_and_traces(monkeypatch):
    """Une partie demandée dans un passage, ancien compris, ou laissée en trace en base compte comme lancée."""
    monkeypatch.setattr(never_run_service.service_store, "load_cities", lambda: [PENMARCH])
    # Un passage ancien (finess) compte comme les autres : launched_parts lit tous les passages.
    monkeypatch.setattr(never_run_service, "launched_parts", lambda: {("osm", "osm"): {140}, ("finess", "finess"): {140}})
    traced = {part: {140} for part in ALL_PARTS if part not in [("osm", "osm"), ("finess", "finess"),
                                                                ("carburants", "carburants")]}
    monkeypatch.setattr(never_run_service, "traced_cities", lambda chain, part, cities: traced.get((chain, part), set()))
    monkeypatch.setattr(never_run_service, "idle_cities", lambda chain, part, cities: set())
    rows = never_run_service.list_never_run()
    assert keys_of(rows[0]) == [("carburants", "carburants")]


def test_a_services_trace_is_an_agent_call_or_a_place_it_found(monkeypatch):
    """Avant les passages, une recherche des services se lit dans les appels de son agent ou dans les lieux qu'il a trouvés."""
    monkeypatch.setattr(never_run_service, "cities_with_city_calls", lambda agent: {1} if agent == "find_laveries" else set())
    monkeypatch.setattr(never_run_service, "cities_with_source",
                        lambda source: {2} if source == "agent_laveries" else set())
    assert never_run_service.traced_cities("services", "laveries", []) == {1, 2}


def test_a_spot_agent_trace_is_what_it_wrote_on_a_spot(monkeypatch):
    """Plougonvelin, harmonisée en octobre sans appel gardé, compte comme faite : on lit la date d'harmonisation de ses spots."""
    queries = []

    def read_city_ids(sql, params=()):
        queries.append(sql)
        return {2}
    monkeypatch.setattr(never_run_service, "read_city_ids", read_city_ids)
    assert never_run_service.traced_cities("spots", "harmonisation", []) == {2}
    assert "harmonized_at IS NOT NULL" in queries[0]


def test_a_spot_agent_is_idle_where_no_spot_needs_it(monkeypatch):
    """Les villes sans aucun spot que l'agent regarde sont celles où il n'a rien à faire ; les autres parties en ont toujours."""
    monkeypatch.setattr(never_run_service, "cities_with_spot_work", lambda part: {33})
    assert never_run_service.idle_cities("spots", "ouvertures", [PENMARCH, LE_CONQUET]) == {140}
    assert never_run_service.idle_cities("osm", "osm", [PENMARCH, LE_CONQUET]) == set()


def test_a_places_search_nearby_covers_the_city():
    """Une recherche des lieux faite à 3 km couvre la ville, comme pour la chaîne des pépites ; une à 30 km, non."""
    near = (PENMARCH["latitude"] + 0.027, PENMARCH["longitude"])       # environ 3 km au nord
    far = (PENMARCH["latitude"] + 0.27, PENMARCH["longitude"])         # environ 30 km au nord
    assert never_run_service.covered_by_search(PENMARCH, [far, near])
    assert not never_run_service.covered_by_search(PENMARCH, [far])


def test_a_fuel_trace_is_a_station_of_the_state_file_not_the_osm_date(monkeypatch):
    """Les carburants se lisent dans les stations de l'État rattachées à la ville, pas dans la date écrite par l'étape OSM (Loqueffret, 30 novembre)."""
    sources = []
    monkeypatch.setattr(never_run_service, "cities_with_source", lambda source: sources.append(source) or {7})
    monkeypatch.setattr(never_run_service, "read_city_ids", lambda sql, params=(): {99})
    assert never_run_service.traced_cities("carburants", "carburants", []) == {7}
    assert sources == ["prix-carburants"]
