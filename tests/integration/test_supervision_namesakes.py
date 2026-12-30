"""
Deux villes du même nom dans la supervision : Saint-Aignan est dans le Morbihan et en Gironde. La ville était cherchée
par son nom seul (28 décembre 2026) : une erreur 500 sur la page Services, des spots et des nombres mélangés dans les
pages Spots, Services et Bilan.
"""
from datetime import datetime

import pytest


@pytest.fixture
def namesakes(base) -> dict:
    """Les deux Saint-Aignan et Quimper, avec un service à relire dans chacune : {département : identifiant de la ville}."""
    source = base.insert("sources", name="osm")
    places = [("Saint-Aignan", "56203", "Morbihan", 48.1831, -3.01364, "Le Saint Aignan", "56480 Saint-Aignan"),
              ("Saint-Aignan", "33365", "Gironde", 44.9445, -0.29865, "Le Fronsac", "33126 Saint-Aignan"),
              ("Quimper", "29232", "Finistère", 47.996, -4.102, "Akira", "29000 Quimper")]
    cities = {}
    for name, insee, department, latitude, longitude, service, address in places:
        city = base.insert("cities", name=name, commune=name, insee=insee, department=department,
                           latitude=latitude, longitude=longitude)
        poi = base.insert("poi", name=service, address=address, latitude=latitude, longitude=longitude, source_id=source)
        base.insert("histo_poi", poi_id=poi, city_id=city)
        base.insert("poi_signals", poi_id=poi, source="agent", signal_type="a_confirmer", statut="a_relire",
                    detected_at=datetime.now(), detail="{}")
        cities[department] = city
    return cities


def reviews(admin_api, city) -> dict:
    """Ce que reçoit la page Services pour cette ville (son identifiant ou son nom), toutes files réunies."""
    response = admin_api.get("/api/supervision/reviews/services", params={"file": "tous", "ville": city})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("department, service", [("Morbihan", "Le Saint Aignan"), ("Gironde", "Le Fronsac")])
def test_each_namesake_shows_only_its_own_services(namesakes, admin_api, department, service):
    """Chaque Saint-Aignan montre ses services à relire et pas ceux de l'autre ; la réponse dit laquelle est choisie."""
    data = reviews(admin_api, namesakes[department])
    assert [card["nom"] for card in data["cards"]] == [service]
    assert data["ville"] == {"id": namesakes[department], "name": "Saint-Aignan", "departement": department}


def test_the_filter_tells_the_namesakes_apart(namesakes, admin_api):
    """Le filtre propose les deux Saint-Aignan avec leur département et leur code postal ; Quimper, seule de son nom, reste sans département."""
    offered = {city["id"]: (city["name"], city["departement"], city["codes"]) for city in reviews(admin_api, "")["cities"]}
    assert offered == {namesakes["Morbihan"]: ("Saint-Aignan", "Morbihan", ["56480"]),
                       namesakes["Gironde"]: ("Saint-Aignan", "Gironde", ["33126"]),
                       namesakes["Finistère"]: ("Quimper", "", ["29000"])}


def test_an_old_link_with_a_city_name_still_works(namesakes, admin_api):
    """Un ancien lien garde le nom de la ville (?ville=Quimper) : il ouvre toujours ses services."""
    assert [card["nom"] for card in reviews(admin_api, "Quimper")["cards"]] == ["Akira"]


@pytest.mark.parametrize("city, reason", [("Saint-Aignan", "Plusieurs villes s'appellent Saint-Aignan"),
                                          ("Atlantide", "Ville inconnue"), ("999999", "Ville inconnue")])
def test_a_city_that_cannot_be_told_is_refused(namesakes, admin_api, city, reason):
    """Un nom porté par deux villes, ou une ville inconnue, est refusé (422) avec son motif, au lieu d'une erreur 500."""
    response = admin_api.get("/api/supervision/reviews/services", params={"file": "tous", "ville": city})
    assert response.status_code == 422
    assert response.json()["detail"].startswith(reason)


@pytest.mark.parametrize("department, service", [("Morbihan", "Le Saint Aignan"), ("Gironde", "Le Fronsac")])
def test_the_full_list_shows_the_services_of_the_right_namesake(namesakes, admin_api, department, service):
    """Le lien vers « Tous les services » ouvre la bonne ville : avant, chaque Saint-Aignan y montrait aussi les services de l'autre."""
    data = admin_api.get("/api/supervision/search/services", params={"ville": namesakes[department]}).json()
    assert [card["nom"] for card in data["cards"]] == [service]


def test_the_summary_counts_the_services_of_one_namesake(namesakes, admin_api):
    """Le bilan d'un Saint-Aignan compte ses services à relire, comme la page Services, sans ceux de l'autre."""
    data = admin_api.get("/api/supervision/reviews/summary", params={"ville": namesakes["Morbihan"]}).json()
    assert data["services"]["a_relire"] == 1


@pytest.fixture
def namesake_spots(base, namesakes) -> dict:
    """Un spot non vérifié étiqueté « Saint-Aignan » près de chacune des deux villes : {département : numéro du spot}."""
    positions = {"Morbihan": (48.201, -3.0695), "Gironde": (44.95, -0.30)}
    return {department: base.insert("spots", name=f"Parking {department}", type="PARKING JOUR ET NUIT",
                                    city_label="Saint-Aignan", latitude=latitude, longitude=longitude, verifie=False)
            for department, (latitude, longitude) in positions.items()}


def summary_of(admin_api, city_id: int | None = None) -> dict:
    """Ce que reçoit la page Bilan, pour une ville ou pour toute la base."""
    response = admin_api.get("/api/supervision/reviews/summary", params={"ville": city_id} if city_id else {})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("department", ["Morbihan", "Gironde"])
def test_the_spots_page_shows_the_spots_of_the_right_namesake(namesakes, namesake_spots, admin_api, department):
    """La page Spots d'un Saint-Aignan montre son seul spot, et propose les deux villes avec leur département."""
    data = admin_api.get("/api/supervision/reviews/spots", params={"ville": namesakes[department]}).json()
    assert [review["objet_id"] for review in data["reviews"]] == [namesake_spots[department]]
    assert {city["departement"] for city in data["cities"]} == {"Morbihan", "Gironde"}


@pytest.mark.parametrize("department", ["Morbihan", "Gironde"])
def test_the_full_list_shows_the_spots_of_the_right_namesake(namesakes, namesake_spots, admin_api, department):
    """La liste des spots montrait dans le Saint-Aignan de la Gironde les 4 spots du Morbihan : chacun a maintenant les siens."""
    data = admin_api.get("/api/supervision/search/spots", params={"ville": namesakes[department]}).json()
    assert [card["spot_id"] for card in data["cards"]] == [namesake_spots[department]]
    assert {city["id"]: city["departement"] for city in data["cities"]} == {
        namesakes["Morbihan"]: "Morbihan", namesakes["Gironde"]: "Gironde", namesakes["Finistère"]: ""}


@pytest.mark.parametrize("page", ["search/spots", "search/services", "reviews/services", "reviews/summary"])
def test_every_page_gives_the_postcode_without_any_address(base, namesakes, admin_api, page):
    """Spots, Services, leurs listes complètes et le Bilan donnent le code postal de chaque ville, même sans adresse de service (cas de Pont-Aven)."""
    base.cursor.execute("UPDATE poi SET address = NULL")
    data = admin_api.get(f"/api/supervision/{page}").json()
    assert {city["id"]: city["codes"] for city in data["cities"]} == {
        namesakes["Morbihan"]: ["56480"], namesakes["Gironde"]: ["33126"], namesakes["Finistère"]: ["29000"]}


def test_the_summary_offers_each_namesake(namesakes, namesake_spots, admin_api):
    """Le Bilan propose les deux Saint-Aignan avec leur département et leur code postal, et les compte sur deux lignes."""
    data = summary_of(admin_api)
    assert {city["id"]: (city["departement"], city["codes"]) for city in data["cities"]} == {
        namesakes["Morbihan"]: ("Morbihan", ["56480"]), namesakes["Gironde"]: ("Gironde", ["33126"]),
        namesakes["Finistère"]: ("", ["29000"])}
    assert {line["label"]: line["n"] for line in data["par_ville"]} == {
        "Saint-Aignan (Morbihan)": 2, "Saint-Aignan (Gironde)": 2, "Quimper": 1}


def test_the_summary_offers_a_namesake_for_a_service_of_another_commune(base, namesakes, admin_api):
    """Saint-Aignan (Gironde) est proposée pour Chez Carles, qu'elle a trouvé, même si La Rivière l'a trouvé aussi."""
    base.cursor.execute("UPDATE poi SET address = '33240 Saint-Germain-de-la-Rivière' WHERE name = 'Le Fronsac'")
    river = base.insert("cities", name="La Rivière", commune="La Rivière", insee="33356", department="Gironde",
                        latitude=44.95, longitude=-0.31)
    service = base.read("SELECT id FROM poi WHERE name = 'Le Fronsac'")[0]["id"]
    base.insert("histo_poi", poi_id=service, city_id=river)
    assert namesakes["Gironde"] in [city["id"] for city in summary_of(admin_api)["cities"]]


@pytest.mark.parametrize("department", ["Morbihan", "Gironde"])
def test_the_summary_counts_only_what_the_namesake_has(namesakes, namesake_spots, admin_api, department):
    """Le Bilan d'un Saint-Aignan dit de quel département il est, et ne compte que son spot et son service."""
    data = summary_of(admin_api, namesakes[department])
    assert data["ville"]["lieu"] == f"Saint-Aignan ({department})"
    assert (data["spots"]["non_verifies"], data["services"]["a_relire"], data["ville"]["spots"]["total"]) == (1, 1, 1)


def test_the_summary_keeps_apart_the_masked_and_unproven_services(base, namesakes, admin_api):
    """Un service masqué sans trace et un supermarché sans preuve du Morbihan ne comptent pas dans le Bilan de la Gironde."""
    kind = base.insert("services", name="Supermarché", category="supermarket")
    source = base.read("SELECT id FROM sources")[0]["id"]
    for name, masked in (("Bar masqué", 1), ("Supermarché sans preuve", 0)):
        poi = base.insert("poi", name=name, address="56480 Saint-Aignan", latitude=48.18, longitude=-3.01,
                          source_id=source, masque=masked)
        base.insert("histo_poi", poi_id=poi, city_id=namesakes["Morbihan"])
        if not masked:
            base.insert("poi_service", poi_id=poi, service_id=kind)
    counts = {}
    for department in ("Morbihan", "Gironde"):
        data = summary_of(admin_api, namesakes[department])
        unproven = sum(part["n"] for parts in data["sans_preuve"].values() for part in parts)
        counts[department] = ([service["nom"] for service in data["masques_sans_trace"]], unproven)
    assert counts == {"Morbihan": (["Bar masqué"], 1), "Gironde": ([], 0)}


def test_a_service_found_by_two_cities_is_offered_in_both_and_counted_once(base, namesakes, admin_api):
    """Akira, à Quimper, trouvé aussi par Plomelin : les deux villes sont proposées et le comptent, le Bilan complet ne le compte qu'une fois."""
    plomelin = base.insert("cities", name="Plomelin", commune="Plomelin", insee="29170", department="Finistère",
                           latitude=47.935, longitude=-4.151)
    service = base.read("SELECT id FROM poi WHERE name = 'Akira'")[0]["id"]
    base.insert("histo_poi", poi_id=service, city_id=plomelin)
    everywhere = summary_of(admin_api)
    assert {plomelin, namesakes["Finistère"]} <= {city["id"] for city in everywhere["cities"]}
    assert everywhere["services"]["a_relire"] == sum(line["n"] for line in everywhere["par_ville"]) == 3
    for city_id, name in ((plomelin, "Plomelin"), (namesakes["Finistère"], "Quimper")):
        data = summary_of(admin_api, city_id)
        assert (data["services"]["a_relire"], data["par_ville"]) == (1, [{"label": name, "n": 1}])


@pytest.fixture
def namesake_pepites(base, namesakes) -> dict:
    """Une pépite dans chaque Saint-Aignan, et une fête terminée dans le Morbihan : {département : nom de la pépite}."""
    places = [("Chapelle Sainte-Tréphine", "lieu", 48.19, -3.02, None), ("Moulin du Fronsadais", "lieu", 44.95, -0.30, None),
              ("Fête du lac", "evenement", 48.19, -3.02, "2020-08-15")]
    for name, category, latitude, longitude, end in places:
        base.insert("pepites", nom=name, categorie=category, commune="Saint-Aignan", latitude=latitude, longitude=longitude,
                    date_fin=end, creneau="libre", permanent=1, found_at=datetime.now(), verified_at=datetime.now())
    return {"Morbihan": "Chapelle Sainte-Tréphine", "Gironde": "Moulin du Fronsadais"}


@pytest.mark.parametrize("department", ["Morbihan", "Gironde"])
def test_the_pepites_list_has_the_number_shown_in_the_cities_tab(namesakes, namesake_pepites, admin_api, department):
    """« Voir la liste » d'un Saint-Aignan ouvre ses pépites à lui, sans la fête terminée, et le nombre est celui de Villes."""
    data = admin_api.get("/api/supervision/search/pepites", params={"ville": namesakes[department]}).json()
    assert [card["nom"] for card in data["cards"]] == [namesake_pepites[department]]
    assert data["total"] == summary_of(admin_api, namesakes[department])["pepites"] == 1


def test_a_finished_pepite_is_found_by_its_name_without_accents(namesakes, namesake_pepites, admin_api):
    """« fete » trouve la « Fête du lac » parmi les pépites terminées, avec sa date de fin."""
    data = admin_api.get("/api/supervision/search/pepites", params={"etat": "terminees", "nom": "fete"}).json()
    assert [(card["nom"], card["terminee_le"]) for card in data["cards"]] == [("Fête du lac", "15/08/2020")]


def test_the_last_found_pepite_comes_first(base, namesakes, admin_api):
    """La liste montre d'abord la dernière pépite trouvée, même quand une plus ancienne vient d'être revérifiée."""
    for name, found_at in (("Lavoir", datetime(2026, 11, 1)), ("Dolmen", datetime(2026, 12, 1)), ("Cascade", datetime(2026, 10, 1))):
        base.insert("pepites", nom=name, categorie="lieu", commune="Quimper", latitude=47.99, longitude=-4.1, creneau="libre",
                    permanent=1, found_at=found_at, verified_at=datetime.now())
    data = admin_api.get("/api/supervision/search/pepites", params={"ville": namesakes["Finistère"]}).json()
    assert [card["nom"] for card in data["cards"]] == ["Dolmen", "Lavoir", "Cascade"]
