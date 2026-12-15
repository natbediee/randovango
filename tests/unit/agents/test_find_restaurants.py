import json

import pytest

from agents import find_restaurants, find_service_links, service_chain
from agents.find_restaurants import RESTAURANTS, registered_since
from agents.llm_service import etape_courante, passage_courant
from agents.service_chain import build_message, clean_name
from api.routers.step4 import display_rank, keep_checked_restaurants
from services import service_store


def merge_answers(*answers):
    return service_chain.merge_answers(RESTAURANTS, *answers)


def add_proofs(row, proof, commune):
    service_chain.add_proofs(RESTAURANTS, row, proof, commune)


def has_accepted_page(row, commune):
    return service_chain.has_accepted_page(RESTAURANTS, row, commune)


def _trace(tmp_path):
    """Le fichier JSON du passage : dans le dossier de la catégorie, sous le dossier des journaux."""
    return json.loads(next((tmp_path / RESTAURANTS.source).iterdir()).read_text())


def _answer(restaurants=(), closed=(), set_aside=()):
    return {"restaurants": [_found(name, f"https://exemple.fr/{name}") for name in restaurants],
            "ecartes": [{"nom": name, "ferme": True} for name in closed] + [{"nom": name, "ferme": False} for name in set_aside]}


def _names(merged):
    return [row["nom"] for row in merged["restaurants"]]


def test_merge_keeps_each_restaurant_once():
    """Un restaurant trouvé par deux recherches n'est gardé qu'une fois."""
    assert _names(merge_answers(_answer(["La Cabane"]), _answer(["la cabane", "La Balise"]))) == ["La Cabane", "La Balise"]


def test_a_place_found_by_any_search_is_kept():
    """Un restaurant trouvé par une seule des recherches est gardé."""
    merged = merge_answers(_answer(["Spiaggia"]), _answer(["Riboul"]), _answer(["Ti Mad Eo"]), _answer(["La Balise"]))
    assert _names(merged) == ["Spiaggia", "Riboul", "Ti Mad Eo", "La Balise"]


def test_the_same_place_under_close_names_stays_once():
    """« Crêperie Riboul » et « Riboul » sont le même restaurant : le premier nom trouvé reste."""
    merged = merge_answers(_answer(["Crêperie Riboul", "Spiaggia Restaurant", "Ti Madeo"]), _answer(["Riboul", "Spiaggia", "Ti Mad Eo"]))
    assert _names(merged) == ["Crêperie Riboul", "Spiaggia Restaurant", "Ti Madeo"]


def test_a_place_said_closed_by_another_search_goes_to_the_analyst():
    """Un restaurant retenu par une recherche et dit fermé par une autre est signalé à l'analyste, qui tranchera."""
    merged = merge_answers(_answer(["Crêperie de la plage", "Spiaggia"]), _answer(closed=["La Crêperie de la Plage"]))
    assert _names(merged) == ["Crêperie de la plage", "Spiaggia"]
    assert merged["restaurants"][0]["dit_ferme"]["nom"] == "La Crêperie de la Plage"
    assert "dit_ferme" not in merged["restaurants"][1]


def test_the_pages_of_every_search_are_kept():
    """L'Hostellerie : la première recherche ne citait que des sites exclus, la deuxième avait la page de l'office de tourisme."""
    first = {**_found("Hostellerie", "https://guide.michelin.com/hostellerie")}
    second = {**_found("Hostellerie", "https://iroise-bretagne.bzh/hostellerie"), "type_lien": "office_tourisme", "type_preuve": "office_tourisme"}
    merged = merge_answers({"restaurants": [first], "ecartes": []}, {"restaurants": [second], "ecartes": []})
    assert {page["url"] for page in merged["restaurants"][0]["pages_vues"]} == {first["lien"], second["lien"]}


def test_every_kept_page_is_controlled_once_with_its_citation(monkeypatch):
    """Chaque page d'un restaurant est contrôlée une seule fois, avec la citation et la date de sa preuve."""
    monkeypatch.setattr(service_chain, "check_links_of", lambda row, place: [dict(link, verdict="ok") for link in row["liens"]])
    monkeypatch.setattr(service_chain, "citation_found", lambda citation, url: True)
    row = {"nom": "Riboul", "adresse": None, "pages_vues": [
        {"url": "https://a.fr", "type_page": "site"},
        {"url": "https://a.fr ", "type_page": "site", "citation": "Crêperie", "date_page": "2026-09"},
        {"url": "https://b.fr", "type_page": "office_tourisme"}]}
    pages = service_chain.control_row(RESTAURANTS, row, "Plougonvelin")
    assert [page["url"] for page in pages] == ["https://a.fr", "https://b.fr"]
    assert pages[0]["citation"] == "Crêperie" and pages[0]["date_page"] == "2026-09" and "citation" not in pages[1]


def test_a_proof_controls_only_its_own_pages(monkeypatch):
    """Une preuve ajoutée après coup ne fait contrôler que sa propre page, pas celles déjà vues."""
    monkeypatch.setattr(service_chain, "check_links_of", lambda row, place: [dict(link, verdict="ok") for link in row["liens"]])
    row = {**_row(), "pages_vues": [{"url": "https://deja-vue.fr", "type_page": "site"}]}
    add_proofs(row, {"preuve_url": "https://nous.fr", "type_preuve": "site"}, "Plougonvelin")
    assert [page["url"] for page in row["pages"]] == ["https://annuaire.fr/nous", "https://nous.fr"]


def test_the_register_date_goes_by_name_and_keeps_the_oldest():
    """La date du registre se lit au nom du restaurant, et la plus ancienne est gardée s'il y a deux lignes."""
    register = {"actifs": [{"nom": "CAFE KONK", "actif_depuis": "2026-06-15"},
                           {"nom": "LES PANIERS DE MARIE.K", "actif_depuis": "2025-07-01"},
                           {"nom": "LES PANIERS DE MARIE.K", "actif_depuis": "2023-11-01"},
                           {"nom": None, "actif_depuis": "2026-01-01"}]}
    assert registered_since("Café Konk", register) == "2026-06-15"
    assert registered_since("Les Paniers de Marie.K", register) == "2023-11-01"
    assert registered_since("Autre nom", register) is None
    assert registered_since("Café Konk", None) is None


REGISTER = {"actifs": [{"nom": "CAFE KONK", "adresse": "18 RUE SAINT CHRISTOPHE 29217 LE CONQUET", "activite": "56.10A"},
                       {"nom": None, "adresse": "9 RUE LIEUTENANT JOURDEN 29217 LE CONQUET", "activite": "56.10A"},
                       {"nom": "SPIAGGIA", "adresse": "LIEUDIT LE TREZ HIR BOULEVARD DE LA MER 29217 PLOUGONVELIN", "activite": "56.10A"},
                       {"nom": "HOTEL DU LARGE", "adresse": "30 RUE SAINT MATHIEU 29217 PLOUGONVELIN", "activite": "55.10Z"}]}


def test_the_register_shows_a_restaurant_by_name_or_address():
    """Le registre prouve un restaurant par son nom ou par son adresse."""
    assert find_restaurants.in_register({"nom": "Café Konk", "adresse": None}, REGISTER)
    assert find_restaurants.in_register({"nom": "L'Armen", "adresse": "9 rue du Lieutenant Jourden, 29217 Le Conquet"}, REGISTER)


def test_a_bar_in_the_register_is_no_proof_of_a_restaurant():
    """Une ligne de bar au registre ne prouve pas un restaurant."""
    register = {"actifs": [{"nom": "L'UNIVERS", "adresse": "PLACE DE L'EGLISE 29217 PLOUGONVELIN", "activite": "56.30Z"}]}
    assert not find_restaurants.in_register({"nom": "L'Univers", "adresse": "Place de l'Église, 29217 Plougonvelin"}, register)


def test_a_street_without_number_or_a_hotel_shows_no_restaurant():
    """Une rue sans numéro, un hôtel ou un registre absent ne prouvent pas un restaurant."""
    assert not find_restaurants.in_register({"nom": "La Balise", "adresse": "Boulevard de la Mer, 29217 Plougonvelin"}, REGISTER)
    assert not find_restaurants.in_register({"nom": "L'Archipel", "adresse": "30 rue Saint-Mathieu, 29217 Plougonvelin"}, REGISTER)
    assert not find_restaurants.in_register({"nom": "Autre", "adresse": "18 rue du Port, 29217 Le Conquet"}, REGISTER)
    assert not find_restaurants.in_register({"nom": "Autre", "adresse": None}, None)


def test_a_cafe_and_a_creperie_of_the_same_port_stay_two():
    """« Le Café du Port » et « Crêperie du Port » (Sainte-Marine) sont deux tables ; « Bzzzt » et « Bzzzt Café », une seule."""
    merged = merge_answers(_answer(["Le Café du Port", "Bzzzt"]), _answer(["Crêperie du Port", "Bzzzt Café"]))
    assert _names(merged) == ["Le Café du Port", "Bzzzt", "Crêperie du Port"]


def test_a_place_only_said_closed_is_not_retained():
    """Un lieu qu'une recherche dit seulement fermé n'entre pas dans la liste."""
    assert _names(merge_answers(_answer(["Spiaggia"]), _answer(closed=["La Marina"]))) == ["Spiaggia"]


def test_a_place_set_aside_for_another_reason_stays():
    """Un restaurant écarté par une recherche pour une autre raison que la fermeture reste retenu."""
    assert _names(merge_answers(_answer(["La Cabane"]), _answer(set_aside=["La Cabane"]))) == ["La Cabane"]


def test_name_loses_its_details():
    """Le nom perd ses parenthèses et ce qui suit un tiret : il reste le nom seul du restaurant."""
    assert clean_name("Le Pêcheur (18 rue Saint-Yves)") == "Le Pêcheur"
    assert clean_name("L'Archipel – Hôtel du Large") == "L'Archipel"
    assert clean_name("L'Archipel - Hôtel du Large") == "L'Archipel"
    assert clean_name("Hostellerie de la Pointe Saint-Mathieu") == "Hostellerie de la Pointe Saint-Mathieu"
    assert clean_name("La Cabane") == "La Cabane"


def test_the_message_holds_the_register_only_when_there_is_one():
    """Le message envoyé à l'agent ne contient le registre que s'il a été lu."""
    city = {"name": "Le Conquet", "department": "Finistère"}
    assert "REGISTRE" not in build_message(city, None)
    assert "CAFE KONK" in build_message(city, {"actifs": [{"nom": "CAFE KONK"}]})


def test_the_message_names_the_department_of_the_commune():
    """L'agent des services cherche « Champagne, Charente-Maritime », pas l'homonyme qu'il trouverait avec « France » (issue #318)."""
    assert build_message({"name": "Champagne", "commune": "Champagne", "department": "Charente-Maritime"}, None) \
        == "COMMUNE : Champagne, Charente-Maritime"


def _row():
    return {"nom": "NOUS", "adresse": None, "lien": "https://annuaire.fr/nous", "preuve_url": "https://annuaire.fr/nous",
            "pages": [{"url": "https://annuaire.fr/nous", "type_page": "agregateur", "verdict": "agregateur"}]}


def test_a_page_already_found_is_never_lost(monkeypatch):
    """La page trouvée par la recherche reste quand l'agent de preuve en ajoute une meilleure."""
    monkeypatch.setattr(service_chain, "control_row", lambda category, row, commune: [
        {"url": row["preuve_url"], "type_page": row["type_preuve"], "verdict": "ok"}])
    row = _row()
    add_proofs(row, {"preuve_url": "https://nous.fr", "type_preuve": "site", "adresse": "10 rue Saint-Yves"}, "Plougonvelin")
    assert [page["url"] for page in row["pages"]] == ["https://annuaire.fr/nous", "https://nous.fr"]
    assert row["adresse"] == "10 rue Saint-Yves" and has_accepted_page(row, "Plougonvelin")


def test_the_place_page_of_the_proof_is_controlled_without_a_proof_url(monkeypatch):
    """La page du lieu rendue par l'agent de preuve est contrôlée même sans « preuve_url », et acceptée si c'est le site de l'enseigne (Carrefour Contact de Locmaria-Plouzané : sa page carrefour.fr était jetée au passage des supermarchés du 13 novembre 2026)."""
    monkeypatch.setattr(service_chain, "check_links_of", lambda row, place: [dict(link, verdict="ok") for link in row["liens"]])
    row = _row()
    page = "https://www.carrefour.fr/magasin/contact-locmaria-plouzane"
    add_proofs(row, {"preuve_url": None, "type_preuve": None, "lien": page, "type_lien": "site"}, "Plougonvelin")
    assert [page["url"] for page in row["pages"]] == ["https://annuaire.fr/nous", page]
    assert has_accepted_page(row, "Plougonvelin")


def test_no_proof_found_changes_nothing(monkeypatch):
    """Sans preuve trouvée, les pages du restaurant ne changent pas."""
    row = _row()
    add_proofs(row, {}, "Plougonvelin")
    assert len(row["pages"]) == 1 and not has_accepted_page(row, "Plougonvelin")


def _poi(name, category, genre=None, address=None):
    return {"name": name, "service_category": category, "genre": genre, "address": address}


def test_restaurants_stay_while_the_commune_is_not_treated():
    """À l'étape 4, les restaurants d'OSM restent tant que l'agent n'est pas passé sur la commune."""
    pois = [_poi("Mary Stuart", "restaurant"), _poi("Toilettes", "toilets")]
    assert keep_checked_restaurants(pois) == pois


def test_only_checked_restaurants_remain_once_treated():
    """À l'étape 4, là où l'agent est passé, seuls les restaurants qui ont une fiche restent ; les autres services ne bougent pas."""
    kept = keep_checked_restaurants([_poi("La Cabane", "restaurant", "bistrot", "1 bd de la Mer, 29217 Plougonvelin"),
                                     _poi("Ancien", "restaurant", None, "2 bd de la Mer, 29217 Plougonvelin"),
                                     _poi("Sans adresse", "restaurant"),
                                     _poi("Toilettes", "toilets"), _poi("Café du port", "cafe")])
    assert [poi["name"] for poi in kept] == ["La Cabane", "Toilettes", "Café du port"]


def test_a_neighbour_with_sheets_does_not_hide_a_commune_not_yet_treated():
    """Les fiches d'une commune voisine ne font pas disparaître les restaurants d'une commune pas encore traitée."""
    kept = keep_checked_restaurants([_poi("La Cabane", "restaurant", "bistrot", "1 bd de la Mer, 29217 Plougonvelin"),
                                     _poi("La Cormorandière", "restaurant", None, "Place Henri Gestin, 29280 Locmaria-Plouzané")])
    assert [poi["name"] for poi in kept] == ["La Cabane", "La Cormorandière"]


def test_the_commune_sheets_come_first_then_the_nearest():
    """À l'étape 4, les fiches de la commune passent d'abord, puis les services les plus proches."""
    pois = [{"name": "Café", "genre": None, "address": None, "distance_km": 1},
            {"name": "Voisin", "genre": "x", "address": "1 rue, 29217 Le Conquet", "distance_km": 3},
            {"name": "Hostellerie", "genre": "x", "address": "7 place, 29217 Plougonvelin", "distance_km": 5.2}]
    pois.sort(key=lambda poi: display_rank(poi, "Plougonvelin"))
    assert [poi["name"] for poi in pois] == ["Hostellerie", "Café", "Voisin"]


def _found(name, url):
    return {"nom": name, "genre": "x", "adresse": None, "ancien_nom": None, "pourquoi": "p", "lien": url, "type_lien": "agregateur",
            "preuve_url": url, "type_preuve": "agregateur", "preuve_citation": None, "preuve_date": None}


class _Agent:
    """Répond selon le schéma demandé, comme les trois agents de la chaîne."""
    last_run = {}

    def __init__(self, fail_on_analysis=False):
        self.fail_on_analysis = fail_on_analysis

    def complete_json(self, system, message, schema):
        if "restaurants" in schema["properties"]:
            return {"restaurants": [_found("NOUS", "https://tripadvisor.fr/nous"), {**_found("Riboul", "https://riboul.fr"), "type_lien": "site", "type_preuve": "site"},
                                    _found("La Vinotière", "https://vinotiere.fr")], "ecartes": []}
        if "preuve_url" in schema["properties"]["lieux"]["items"]["properties"]:
            return {"lieux": [{"numero": 1, "preuve_url": "https://nous.fr", "type_preuve": "site", "adresse": "10 rue Saint-Yves"}]}
        if self.fail_on_analysis:
            raise RuntimeError("quota")
        # L'analyste juge chaque lieu par son nom, quel que soit son numéro : la seconde zone d'une grande ville ne
        # lui envoie que les lieux que la première n'a pas gardés, et les numéros changent.
        verdicts = {"NOUS": {"ferme": False}, "Riboul": {"ferme": False, "adresse": "2 bd de la Mer"},
                    "La Vinotière": {"ferme": False, "pas_un_restaurant": True}}
        places = json.loads(message.split("LIEUX : ", 1)[1].split("\n", 1)[0])
        return {"lieux": [{"numero": place["numero"], **verdicts[place["nom"]]} for place in places]}


CITY = {"name": "Plougonvelin", "department": "Finistère", "latitude": 48.3, "longitude": -4.7}


def _chain(monkeypatch, tmp_path, agent, registered="AUTRE LIEU"):
    monkeypatch.setenv("RANDOVANGO_LOG_DIR", str(tmp_path))
    monkeypatch.setattr(service_chain, "make_llm_service", lambda name: agent)
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: {"actifs": [{"nom": registered, "activite": "56.10A"}]})
    monkeypatch.setattr(find_service_links, "read_page", lambda url: {
        "statut": 200, "final": url, "texte": "nous riboul la vinotiere plougonvelin " + "x " * 200, "brut": ""})


def test_the_chain_keeps_found_pages_and_looks_for_the_missing_proof(monkeypatch, tmp_path):
    """Le cas du pilote : une page acceptée reste, l'analyste ne cherche que pour NOUS, La Vinotière sort."""
    agent = _Agent()
    _chain(monkeypatch, tmp_path, agent)
    answer = service_chain.search_commune(RESTAURANTS, CITY)
    by_name = {row["nom"]: row for row in answer["restaurants"]}
    assert set(by_name) == {"NOUS", "Riboul"}
    assert [page["url"] for page in by_name["NOUS"]["pages"]] == ["https://tripadvisor.fr/nous", "https://nous.fr"]
    assert has_accepted_page(by_name["NOUS"], "Plougonvelin") and by_name["NOUS"]["adresse"] == "10 rue Saint-Yves"
    trace = _trace(tmp_path)
    assert trace["registre"] and [row["nom"] for row in trace["preuves"]] == ["NOUS"]


def test_a_place_in_the_register_needs_no_proof_search(monkeypatch, tmp_path):
    """Un restaurant au registre n'est pas envoyé à l'agent de preuve."""
    _chain(monkeypatch, tmp_path, _Agent(), registered="NOUS")
    answer = service_chain.search_commune(RESTAURANTS, CITY)
    by_name = {row["nom"]: row for row in answer["restaurants"]}
    assert by_name["NOUS"]["au_registre"] and not by_name["Riboul"]["au_registre"]
    trace = _trace(tmp_path)
    assert "preuves" not in trace


def test_a_category_with_notice_words_reads_the_bodacc_notices(monkeypatch, tmp_path):
    """Une catégorie qui a des mots d'activité reçoit les annonces du BODACC avec son registre ; elles restent dans le fichier du passage."""
    import dataclasses
    _chain(monkeypatch, tmp_path, _Agent())
    asked = []
    notice = {"nom": "CIRCEA", "adresse": "6 rue Allende 29100 Douarnenez", "activite_declaree": "laverie", "annonce": "Créations"}
    monkeypatch.setattr(service_chain.api_registre, "load_notices", lambda city, words: asked.append(words) or [notice])
    service_chain.search_commune(dataclasses.replace(RESTAURANTS, notice_words=("laverie",)), CITY)
    assert asked == [("laverie",)] and _trace(tmp_path)["registre"]["annonces"] == [notice]


def test_a_category_without_notice_words_reads_no_notice(monkeypatch, tmp_path):
    """Les restaurants n'ont pas de mots d'activité : aucune annonce n'est demandée au BODACC."""
    _chain(monkeypatch, tmp_path, _Agent())
    monkeypatch.setattr(service_chain.api_registre, "load_notices", lambda city, words: pytest.fail("aucune annonce attendue"))
    service_chain.search_commune(RESTAURANTS, CITY)
    assert "annonces" not in _trace(tmp_path)["registre"]


def test_the_notices_are_given_whole_to_each_zone():
    """Une annonce n'a pas de position : chaque zone d'une grande ville la reçoit, l'agent lit son adresse."""
    zone = {"latitude": 48.38, "longitude": -4.49, "repere": "le port"}
    register = {"actifs": [], "annonces": [{"nom": "SIAA", "adresse": "20 rue Thubaneau 13001 Marseille"}]}
    assert service_chain.register_for_agent(RESTAURANTS, register, zone)["annonces"] == register["annonces"]


def test_the_services_already_known_are_read_as_a_hint(monkeypatch):
    """Les services déjà en base dans la commune deviennent des lignes d'indice ; un service masqué, sans position ou d'une commune voisine n'en fait pas partie (la cabine de l'Intermarché de Douarnenez jugée « hors commune »)."""
    from unittest.mock import MagicMock
    import dataclasses
    rows = [{"name": "Laverie", "address": None, "latitude": 48.0749, "longitude": -4.30688, "masque": 0},
            {"name": "Masquée", "address": None, "latitude": 48.07, "longitude": -4.30, "masque": 1},
            {"name": "Sans position", "address": None, "latitude": None, "longitude": None, "masque": 0}]
    monkeypatch.setattr(service_chain.MySQLUtils, "connect", lambda: MagicMock())
    monkeypatch.setattr(service_chain.MySQLUtils, "disconnect", lambda connection: None)
    rows.append({"name": "Voisine", "address": None, "latitude": 48.08, "longitude": -4.40, "masque": 0})
    monkeypatch.setattr(service_chain.service_store, "known_services", lambda cursor, city, services: rows)
    monkeypatch.setattr(service_chain.api_registre, "commune_code", lambda lat, lon: "29046" if lon > -4.35 else "29225")
    city = {**CITY, "insee": "29046"}
    hints = service_chain.known_hints(dataclasses.replace(RESTAURANTS, hint_services=("laundry",)), city)
    assert hints == [{"nom": "Laverie", "adresse": None, "position": [48.0749, -4.30688], "lat_lon": "48.07490, -4.30688"}]


def test_a_hint_is_kept_when_the_commune_service_does_not_answer(monkeypatch):
    """Si le service de l'État ne dit pas dans quelle commune est un point, l'indice est gardé : ce n'est qu'un indice."""
    def broken(lat, lon):
        raise service_chain.api_registre.requests.ConnectionError("hors ligne")
    monkeypatch.setattr(service_chain.api_registre, "commune_code", broken)
    assert service_chain.in_commune(48.07, -4.30, "29046")


def test_a_category_with_hint_services_gives_them_to_the_agent(monkeypatch, tmp_path):
    """Une catégorie qui a des services d'indice les reçoit avec son registre ; les restaurants n'en demandent aucun."""
    import dataclasses
    _chain(monkeypatch, tmp_path, _Agent())
    hint = {"nom": "Laverie", "adresse": None, "position": [48.07, -4.30], "lat_lon": "48.07000, -4.30000"}
    monkeypatch.setattr(service_chain, "known_hints", lambda category, city: [hint])
    service_chain.search_commune(dataclasses.replace(RESTAURANTS, hint_services=("laundry",)), CITY)
    assert _trace(tmp_path)["registre"]["en_base"] == [hint]


def test_in_a_zone_only_the_nearby_hints_are_given_without_their_position():
    """Dans une zone d'une grande ville, l'agent ne reçoit que les services en base proches du repère, sans le champ « position » réservé au code."""
    zone = {"latitude": 48.38, "longitude": -4.49, "repere": "le port"}
    near = {"nom": "Laverie", "adresse": None, "position": [48.381, -4.49], "lat_lon": "48.38100, -4.49000"}
    far = {"nom": "Loin", "adresse": None, "position": [48.50, -4.49], "lat_lon": "48.50000, -4.49000"}
    seen = service_chain.register_for_agent(RESTAURANTS, {"actifs": [], "en_base": [near, far]}, zone)
    assert seen["en_base"] == [{"nom": "Laverie", "adresse": None, "lat_lon": "48.38100, -4.49000"}]


def _cabins():
    """Trois réponses de recherche au même nom : deux cabines dans deux rues, et la première redite sans adresse."""
    row = {"genre": "laverie", "categorie": "laverie", "pourquoi": "", "lien": "", "type_lien": "site", "preuve_url": "",
           "type_preuve": "site", "preuve_citation": None, "preuve_date": None, "ancien_nom": None}
    return {"restaurants": [{**row, "nom": "Revolution Laundry", "adresse": "Leclerc Express, rue de Toubalan, 29100 Douarnenez"},
                            {**row, "nom": "Revolution Laundry", "adresse": "Weldom, rue Breizh Izel, 29100 Douarnenez"},
                            {**row, "nom": "Revolution Laundry", "adresse": None}], "ecartes": []}


def test_an_enseigne_in_two_streets_stays_two_places():
    """Une enseigne à plusieurs lieux : deux réponses au même nom dans deux rues restent deux lieux ; sans adresse, la réponse rejoint la première (trois cabines Revolution Laundry à Douarnenez, 14 novembre 2026)."""
    import dataclasses
    merged = service_chain.merge_answers(dataclasses.replace(RESTAURANTS, several_per_name=True), _cabins())
    assert [row["adresse"] for row in merged["restaurants"]] == ["Leclerc Express, rue de Toubalan, 29100 Douarnenez",
                                                               "Weldom, rue Breizh Izel, 29100 Douarnenez"]


def test_without_several_places_per_name_the_same_name_is_one_place():
    """Pour les restaurants, le même nom rendu par plusieurs recherches reste un seul lieu, quelle que soit l'adresse donnée."""
    assert len(service_chain.merge_answers(RESTAURANTS, _cabins())["restaurants"]) == 1


def test_two_streets_needs_two_known_addresses_without_a_common_word():
    """Deux rues différentes : deux adresses connues sans mot de rue commun ; une adresse absente ou la même rue ne concluent pas."""
    assert service_chain.two_streets("rue de Toubalan, 29100 Douarnenez", "rue Breizh Izel, 29100 Douarnenez")
    assert not service_chain.two_streets("12 rue de Toubalan", "Leclerc Express, rue de Toubalan")
    assert not service_chain.two_streets(None, "rue Breizh Izel")


def test_what_was_paid_stays_readable_when_a_step_fails(monkeypatch, tmp_path):
    """Si l'analyse échoue, le fichier de trace garde quand même les recherches déjà payées."""
    _chain(monkeypatch, tmp_path, _Agent(fail_on_analysis=True))
    with pytest.raises(RuntimeError):
        service_chain.search_commune(RESTAURANTS, CITY)
    trace = _trace(tmp_path)
    assert len(trace["recherches"]) == len(RESTAURANTS.searches) and "final" not in trace


def test_control_row_puts_the_citation_on_the_proof_page(monkeypatch):
    """La citation et la date vont sur la page de preuve, pas sur le lien montré."""
    monkeypatch.setattr(service_chain, "check_links_of", lambda row, place: [dict(link, verdict="ok") for link in row["liens"]])
    monkeypatch.setattr(service_chain, "citation_found", lambda citation, url: True)
    row = {**_found("Riboul", "https://riboul.fr"), "preuve_url": "https://iroise.bzh/riboul", "type_preuve": "office_tourisme",
           "preuve_citation": "Crêperie", "preuve_date": "2026-09"}
    pages = service_chain.control_row(RESTAURANTS, row, "Plougonvelin")
    assert [page.get("citation") for page in pages] == [None, "Crêperie"] and pages[1]["date_page"] == "2026-09"


# --- Grandes villes : une recherche par zone autour des spots ---

def _line(name, latitude, activity="56.10A"):
    return {"nom": name, "adresse": "1 rue", "activite": activity, "actif_depuis": "2020-01-01", "position": [latitude, -4.5]}


def test_close_spots_share_a_zone_and_a_far_one_has_its_own():
    """Deux spots proches font une seule zone de recherche, un spot éloigné a la sienne."""
    spots = [{"latitude": 48.380, "longitude": -4.5, "address": "A"}, {"latitude": 48.385, "longitude": -4.5, "address": "B"},
             {"latitude": 48.420, "longitude": -4.5, "address": "C"}]
    assert [zone["repere"] for zone in service_chain.commune_zones(CITY, spots)] == ["A", "C"]


def test_a_big_city_without_spot_is_searched_around_its_centre():
    """Une grande ville sans spot est cherchée autour de son centre."""
    assert service_chain.commune_zones(CITY, []) == [{"latitude": 48.3, "longitude": -4.7, "repere": "le centre de la commune"}]


def test_the_agent_never_reads_the_positions():
    """L'agent ne lit jamais les positions du registre."""
    register = {"actifs": [_line("NOUS", 48.38)], "enseignes_fermees": [], "radies": []}
    assert service_chain.register_for_agent(RESTAURANTS, register)["actifs"] == [{key: value for key, value in _line("NOUS", 48.38).items() if key != "position"}]


def test_a_zone_reads_only_the_nearest_restaurants_of_the_register():
    """Dans une zone, l'agent ne lit que les 40 restaurants du registre les plus proches, sans les bars ni ce qui est hors zone."""
    zone = {"latitude": 48.38, "longitude": -4.5, "repere": "A"}
    lines = [_line(f"Loin {number}", 48.38 + 0.0001 * number) for number in range(60)]
    register = {"actifs": [_line("Bar", 48.38, "56.30Z"), _line("Hors zone", 48.42), *reversed(lines)], "enseignes_fermees": [], "radies": []}
    kept = service_chain.register_for_agent(RESTAURANTS, register, zone)["actifs"]
    assert [line["nom"] for line in kept] == [f"Loin {number}" for number in range(service_chain.ZONE_LINES)]
    assert all("position" not in line for line in kept)


def test_the_message_of_a_zone_gives_its_landmark():
    """Le message d'une zone donne son repère, sa position et son rayon."""
    zone = {"latitude": 48.38, "longitude": -4.5, "repere": "Rue Jim Sévellec, 29200 Brest"}
    assert "ZONE : à moins de 1.5 km de Rue Jim Sévellec, 29200 Brest (48.38000, -4.50000)" in build_message(CITY, None, zone)


class _ZoneAgent(_Agent):
    def __init__(self):
        super().__init__()
        self.messages = []

    def complete_json(self, system, message, schema):
        self.messages.append(message)
        return super().complete_json(system, message, schema)


def test_a_big_city_is_searched_zone_by_zone_and_keeps_each_place_once(monkeypatch, tmp_path):
    """Une grande ville est cherchée zone par zone, chaque recherche ne lit que les lignes de sa zone, et un restaurant vu de deux zones n'est gardé qu'une fois."""
    agent = _ZoneAgent()
    _chain(monkeypatch, tmp_path, agent, registered="NOUS")
    big = {"actifs": [_line("NOUS", 48.38), *[_line(f"Table {number}", 48.38) for number in range(RESTAURANTS.zone_from)]],
           "enseignes_fermees": [], "radies": []}
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: big)
    monkeypatch.setattr(service_store, "commune_spots", lambda name: [
        {"latitude": 48.38, "longitude": -4.5, "address": "A"}, {"latitude": 48.42, "longitude": -4.5, "address": "C"}])
    answer = service_chain.search_commune(RESTAURANTS, CITY)
    assert [row["nom"] for row in answer["restaurants"]] == ["NOUS", "Riboul"]
    searches = [message for message in agent.messages if "ZONE" in message]
    assert len(searches) == 2 * (service_chain.YEAR_SEARCHES + 1)
    # La recherche comme l'analyste ne lisent que les lignes de la zone : 40 sur 101, et aucune pour la zone sans restaurant.
    assert sorted(message.count('"Table ') for message in searches) == [0] * 3 + [service_chain.ZONE_LINES - 1] * 3
    assert all(message.count('"Table ') <= service_chain.ZONE_LINES for message in agent.messages)
    trace = _trace(tmp_path)
    assert len(trace["zones"]) == 2 and "final" in trace


def test_an_ordinary_commune_does_not_look_for_zones(monkeypatch, tmp_path):
    """Une commune ordinaire n'est pas découpée en zones."""
    _chain(monkeypatch, tmp_path, _Agent())
    monkeypatch.setattr(service_store, "commune_spots", lambda name: pytest.fail("pas de zone ici"))
    assert service_chain.search_commune(RESTAURANTS, CITY)["restaurants"]


def test_the_register_name_of_a_creperie_is_the_name_found():
    """« La Crêperie du Château d'Eau » au registre est « Le Château d'Eau » des recherches."""
    assert service_store.place_key("LA CREPERIE DU CHATEAU D'EAU") == service_store.place_key("Le Château d'Eau")


def test_a_bar_said_to_serve_meals_waits_for_a_review():
    """Un bar au registre dont le genre dit brasserie est repéré ; un pub, ou un registre absent, ne le sont pas."""
    register = {"actifs": [{"nom": "LE NEUF", "adresse": "9 RUE DE BREST 29830 PLOUDALMEZEAU", "activite": "56.30Z"}]}
    brasserie = {"nom": "Le Neuf", "genre": "bar-tabac-brasserie", "adresse": "9 rue de Brest, 29830 Ploudalmézeau"}
    pub = {"nom": "Le Neuf", "genre": "pub irlandais", "adresse": "9 rue de Brest, 29830 Ploudalmézeau"}
    assert find_restaurants.bar_said_restaurant(brasserie, register)
    assert not find_restaurants.bar_said_restaurant(pub, register)
    assert not find_restaurants.bar_said_restaurant(brasserie, None)


def test_a_proof_without_answer_in_time_sends_the_place_to_review():
    """Une preuve restée sans réponse à temps envoie le restaurant en relecture."""
    row = _row()
    add_proofs(row, {"a_relire": "preuve : l'agent n'a pas répondu à temps"}, "Plougonvelin")
    assert row["a_relire"] == "preuve : l'agent n'a pas répondu à temps" and not has_accepted_page(row, "Plougonvelin")


class _BarAgent(_Agent):
    def complete_json(self, system, message, schema):
        answer = super().complete_json(system, message, schema)
        for row in answer.get("restaurants", []):
            row["genre"] = "bar-tabac-brasserie"
        return answer


def test_a_bar_said_to_serve_meals_needs_no_proof_search(monkeypatch, tmp_path):
    """Un bar dit servir des repas part en relecture sans passer par l'agent de preuve."""
    _chain(monkeypatch, tmp_path, _BarAgent())
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: {"actifs": [{"nom": "NOUS", "activite": "56.30Z"}]})
    answer = service_chain.search_commune(RESTAURANTS, CITY)
    by_name = {row["nom"]: row for row in answer["restaurants"]}
    assert by_name["NOUS"]["a_relire"] == find_restaurants.BAR_SAID_RESTAURANT and not by_name["NOUS"]["au_registre"]
    assert "a_relire" not in by_name["Riboul"]
    trace = _trace(tmp_path)
    assert "preuves" not in trace


# --- Un passage se relit de bout en bout ---

class _TracedAgent(_ZoneAgent):
    """Note, à chaque appel, le passage et l'étape que llm_service écrirait dans llm_calls."""
    def __init__(self):
        super().__init__()
        self.calls = []

    def complete_json(self, system, message, schema):
        self.calls.append((passage_courant(), etape_courante()))
        return super().complete_json(system, message, schema)


def test_every_call_of_a_commune_carries_the_same_passage_and_its_step(monkeypatch, tmp_path):
    """Tous les appels d'une commune portent le même identifiant de passage et leur étape, et la trace porte cet identifiant."""
    agent = _TracedAgent()
    _chain(monkeypatch, tmp_path, agent)
    service_chain.search_commune(RESTAURANTS, CITY)
    passages = {passage for passage, _ in agent.calls}
    assert len(passages) == 1 and len(next(iter(passages))) == 32
    assert sorted(step for _, step in agent.calls) == ["analyse", "preuves, lot 1", "toute l'année (1/2)",
                                                            "toute l'année (2/2)", "été"]
    assert _trace(tmp_path)["passage"] == next(iter(passages))
    assert passage_courant() is None


def test_the_steps_of_a_big_city_name_their_zone(monkeypatch, tmp_path):
    """Dans une grande ville, l'étape de chaque appel nomme sa zone."""
    agent = _TracedAgent()
    _chain(monkeypatch, tmp_path, agent, registered="NOUS")
    big = {"actifs": [_line("NOUS", 48.38), *[_line(f"Table {number}", 48.38) for number in range(RESTAURANTS.zone_from)]],
           "enseignes_fermees": [], "radies": []}
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: big)
    monkeypatch.setattr(service_store, "commune_spots", lambda name: [
        {"latitude": 48.38, "longitude": -4.5, "address": "A"}, {"latitude": 48.42, "longitude": -4.5, "address": "C"}])
    service_chain.search_commune(RESTAURANTS, CITY)
    steps = {step for _, step in agent.calls}
    assert {"zone 1 / 2, toute l'année (1/2)", "zone 2 / 2, été", "zone 1 / 2, analyse", "zone 2 / 2, analyse"} <= steps
    assert len({passage for passage, _ in agent.calls}) == 1


# --- Une grande ville : jamais sans registre, et un passage arrêté se reprend ---

MARSEILLE = {"name": "Marseille", "insee": "13055", "department": "Bouches-du-Rhône", "latitude": 43.27, "longitude": 5.44}


def test_a_city_with_boroughs_is_not_searched_without_its_register(monkeypatch, tmp_path):
    """Marseille n'est pas cherchée si son registre n'a pas pu être lu : sans lui elle le serait comme un village, 34 restaurants pour toute la ville (6 novembre 2026). Aucun agent n'est appelé."""
    agent = _ZoneAgent()
    _chain(monkeypatch, tmp_path, agent)
    monkeypatch.setattr(service_store, "commune_spots", lambda name: [])
    monkeypatch.setattr(service_chain.api_registre, "load_zone_register", lambda *args: None)
    with pytest.raises(service_chain.RegisterUnavailable):
        service_chain.search_commune(RESTAURANTS, MARSEILLE)
    assert agent.messages == []


def test_a_small_commune_is_still_searched_without_its_register(monkeypatch, tmp_path):
    """Une petite commune dont le registre ne répond pas est cherchée quand même, sans lui."""
    _chain(monkeypatch, tmp_path, _Agent())
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: None)
    assert service_chain.search_commune(RESTAURANTS, CITY)["restaurants"]


def _two_zones(monkeypatch, tmp_path, agent):
    """Une grande ville de deux zones, à 4 km l'une de l'autre. Rend son registre."""
    _chain(monkeypatch, tmp_path, agent, registered="NOUS")
    big = {"actifs": [_line("NOUS", 48.38), *[_line(f"Table {number}", 48.38) for number in range(RESTAURANTS.zone_from)]],
           "enseignes_fermees": [], "radies": []}
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: big)
    monkeypatch.setattr(service_store, "commune_spots", lambda name: [
        {"latitude": 48.38, "longitude": -4.5, "address": "A"}, {"latitude": 48.42, "longitude": -4.5, "address": "C"}])
    return big


def test_a_stopped_passage_resumes_without_paying_its_finished_zones_again(monkeypatch, tmp_path):
    """Un passage arrêté après sa première zone reprend à la seconde : la zone finie est relue dans son fichier, le registre aussi, et seules les recherches de la zone restante sont payées."""
    first = _ZoneAgent()
    _two_zones(monkeypatch, tmp_path, first)
    service_chain.search_commune(RESTAURANTS, CITY)
    stopped = _trace(tmp_path)
    # Le passage s'est arrêté au tout début de la seconde zone : rien n'y était encore payé.
    del stopped["final"]
    stopped["zones"][1] = {"zone": stopped["zones"][1]["zone"]}
    again = _ZoneAgent()
    monkeypatch.setattr(service_chain, "make_llm_service", lambda name: again)
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: pytest.fail("le registre du passage arrêté est repris"))
    answer = service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert [row["nom"] for row in answer["restaurants"]] == ["NOUS", "Riboul"]
    searches = [message for message in again.messages if "ZONE" in message and "LIEUX : " not in message]
    assert len(searches) == service_chain.YEAR_SEARCHES + 1 and len(first.messages) > len(again.messages)


def test_only_a_passage_stopped_on_the_way_can_be_resumed(monkeypatch, tmp_path):
    """Seul le dernier fichier d'une commune se reprend, et seulement s'il s'est arrêté en route : un passage allé au bout n'a rien à reprendre."""
    _two_zones(monkeypatch, tmp_path, _ZoneAgent())
    service_chain.search_commune(RESTAURANTS, CITY)
    assert service_chain.interrupted_trace(RESTAURANTS, CITY) is None
    path = next((tmp_path / RESTAURANTS.source).iterdir())
    trace = json.loads(path.read_text())
    del trace["final"]
    path.write_text(json.dumps(trace))
    assert service_chain.interrupted_trace(RESTAURANTS, CITY)["zones"][0]["final"] is not None
    assert service_chain.interrupted_trace(RESTAURANTS, MARSEILLE) is None


class _CountingAgent(_Agent):
    """Note chaque appel par son genre : recherche, analyse ou preuve."""
    def __init__(self):
        super().__init__()
        self.kinds = []

    def complete_json(self, system, message, schema):
        if "restaurants" in schema["properties"]:
            self.kinds.append("recherche")
        elif "preuve_url" in schema["properties"]["lieux"]["items"]["properties"]:
            self.kinds.append("preuve")
        else:
            self.kinds.append("analyse")
        return super().complete_json(system, message, schema)


def _cut_small_commune(monkeypatch, tmp_path, *removed):
    """Un passage de Plougonvelin allé au bout, dont on retire la fin et les étapes nommées : un passage coupé en route."""
    _chain(monkeypatch, tmp_path, _Agent())
    service_chain.search_commune(RESTAURANTS, CITY)
    stopped = _trace(tmp_path)
    for key in ("final", *removed):
        del stopped[key]
    again = _CountingAgent()
    monkeypatch.setattr(service_chain, "make_llm_service", lambda name: again)
    return stopped, again


def test_each_paid_step_is_written_to_the_file_at_once(monkeypatch, tmp_path):
    """Les recherches payées sont dans le fichier du passage avant même l'analyse : un serveur coupé ensuite ne les perd plus (Digne-les-Bains, 28 novembre 2026, aucun fichier laissé)."""
    seen = {}

    class _Reader(_Agent):
        def complete_json(self, system, message, schema):
            if "restaurants" not in schema["properties"] and "preuve_url" not in schema["properties"]["lieux"]["items"]["properties"]:
                seen["fichier"] = _trace(tmp_path)
            return super().complete_json(system, message, schema)

    _chain(monkeypatch, tmp_path, _Reader())
    service_chain.search_commune(RESTAURANTS, CITY)
    assert len(seen["fichier"]["recherches_faites"]) == service_chain.YEAR_SEARCHES + 1 and "final" not in seen["fichier"]
    assert [path.suffix for path in (tmp_path / RESTAURANTS.source).iterdir()] == [".json"]


def test_a_small_commune_cut_during_its_proofs_only_pays_the_proofs_again(monkeypatch, tmp_path):
    """Une petite commune coupée pendant ses preuves : la reprise relit ses recherches et son analyse, et ne paie que les preuves."""
    stopped, again = _cut_small_commune(monkeypatch, tmp_path, "preuves", "preuves_faites")
    answer = service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert again.kinds == ["preuve"] and {row["nom"] for row in answer["restaurants"]} == {"NOUS", "Riboul"}


def test_a_finished_proof_batch_is_not_asked_again(monkeypatch, tmp_path):
    """Un lot de preuves déjà payé par le passage coupé n'est pas redemandé : la reprise ne rappelle aucun agent."""
    stopped, again = _cut_small_commune(monkeypatch, tmp_path)
    answer = service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert again.kinds == [] and has_accepted_page({row["nom"]: row for row in answer["restaurants"]}["NOUS"], "Plougonvelin")


def test_a_search_paid_again_makes_the_analysis_paid_again(monkeypatch, tmp_path):
    """Une recherche qui n'avait pas répondu est refaite, seule ; l'analyse est alors refaite aussi, car la liste des lieux peut changer."""
    stopped, again = _cut_small_commune(monkeypatch, tmp_path, "recherches", "analyse", "preuves", "preuves_faites")
    del stopped["recherches_faites"]["été"]
    service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert again.kinds == ["recherche", "analyse", "preuve"]


def test_a_file_from_before_the_new_search_names_is_resumed_without_paying_again(monkeypatch, tmp_path):
    """Un passage arrêté avant le changement de nom (« année 1 », « année 2 ») est repris sans repayer ses recherches ; l'ancienne « année 3 » est ignorée."""
    stopped, again = _cut_small_commune(monkeypatch, tmp_path, "recherches", "analyse", "preuves", "preuves_faites")
    done = stopped["recherches_faites"]
    stopped["recherches_faites"] = {"année 1": done["toute l'année (1/2)"], "année 2": done["toute l'année (2/2)"],
                                    "année 3": done["toute l'année (1/2)"], "été": done["été"]}
    service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert "recherche" not in again.kinds


def test_the_year_searches_say_what_they_look_for_and_how_many_there_are():
    """Les recherches des lieux ouverts toute l'année s'appellent « toute l'année (1/2) » et « toute l'année (2/2) », plus « année 1 »."""
    assert [name for name, _ in service_chain.year_searches("consignes")] == ["toute l'année (1/2)", "toute l'année (2/2)"]
    assert [name for name, _ in RESTAURANTS.searches] == ["toute l'année (1/2)", "toute l'année (2/2)", "été"]


def test_a_small_commune_stopped_on_the_way_can_be_resumed(monkeypatch, tmp_path):
    """Le fichier d'une petite commune arrêtée en route se reprend désormais aussi, pas seulement celui d'une grande ville par zones."""
    _chain(monkeypatch, tmp_path, _Agent(fail_on_analysis=True))
    with pytest.raises(RuntimeError):
        service_chain.search_commune(RESTAURANTS, CITY)
    assert len(service_chain.interrupted_trace(RESTAURANTS, CITY)["recherches_faites"]) == service_chain.YEAR_SEARCHES + 1




def test_a_category_cut_while_saving_is_only_saved_again(monkeypatch, tmp_path):
    """Une catégorie coupée pendant l'enregistrement, après le dernier agent : la reprise reprend ses lieux sans rappeler aucun agent (le verrou d'écriture peut faire attendre 10 minutes)."""
    _chain(monkeypatch, tmp_path, _Agent())
    first = service_chain.search_commune(RESTAURANTS, CITY)
    finished = _trace(tmp_path)
    stopped = service_chain.interrupted_trace(RESTAURANTS, CITY, (finished["passage"],))
    again = _CountingAgent()
    monkeypatch.setattr(service_chain, "make_llm_service", lambda name: again)
    answer = service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert again.kinds == [] and answer["restaurants"] == first["restaurants"]


def test_a_finished_file_of_another_passage_is_not_resumed(monkeypatch, tmp_path):
    """Le fichier fini d'un passage que la reprise ne reprend pas a déjà été enregistré : il n'est pas repris, la catégorie est cherchée à nouveau."""
    _chain(monkeypatch, tmp_path, _Agent())
    service_chain.search_commune(RESTAURANTS, CITY)
    assert service_chain.interrupted_trace(RESTAURANTS, CITY, ("un autre passage",)) is None
    assert service_chain.interrupted_trace(RESTAURANTS, CITY) is None

def test_a_zone_cut_on_the_way_keeps_its_paid_searches(monkeypatch, tmp_path):
    """Une grande ville coupée pendant l'analyse de sa seconde zone : la reprise ne repaie ni la première zone ni les recherches de la seconde."""
    _two_zones(monkeypatch, tmp_path, _ZoneAgent())
    service_chain.search_commune(RESTAURANTS, CITY)
    stopped = _trace(tmp_path)
    del stopped["final"], stopped["zones"][1]["final"], stopped["zones"][1]["analyse"]
    again = _CountingAgent()
    monkeypatch.setattr(service_chain, "make_llm_service", lambda name: again)
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: pytest.fail("le registre du passage arrêté est repris"))
    answer = service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert again.kinds == ["analyse"] and [row["nom"] for row in answer["restaurants"]] == ["NOUS", "Riboul"]


# --- Un service déjà traité par une zone n'est pas retraité par la zone voisine ---

class _NeighbourAgent(_ZoneAgent):
    """
    La seconde zone (repère « C », à 48,42) retrouve les restaurants de la première, comme deux zones voisines qui se
    chevauchent. `only_known` : elle ne trouve que NOUS et Riboul ; `says_closed` : une de ses recherches dit NOUS fermé.
    """
    def __init__(self, only_known=False, says_closed=False):
        super().__init__()
        self.only_known, self.says_closed = only_known, says_closed
        self.places = []

    def complete_json(self, system, message, schema):
        answer = super().complete_json(system, message, schema)
        if "lieux" in schema["properties"]:
            # Chaque appel à l'analyste ou à la preuve, avec les noms des restaurants reçus.
            kind = "preuve" if "preuve_url" in schema["properties"]["lieux"]["items"]["properties"] else "analyse"
            names = [place["nom"] for place in json.loads(message.split("LIEUX : ", 1)[1].split("\n", 1)[0])]
            self.places.append((kind, names))
        if "restaurants" in schema["properties"] and "(48.42000" in message:
            if self.only_known:
                answer["restaurants"] = [row for row in answer["restaurants"] if row["nom"] != "La Vinotière"]
            if self.says_closed:
                answer["ecartes"] = [{"nom": "NOUS", "ferme": True}]
        return answer


def _sent(agent, kind, name):
    """Le nombre d'appels à l'analyste (« analyse ») ou à la preuve (« preuve ») qui ont reçu ce restaurant."""
    return sum(1 for call, names in agent.places if call == kind and name in names)


def test_a_place_kept_by_a_previous_zone_is_neither_analysed_nor_proved_again(monkeypatch, tmp_path):
    """Un restaurant gardé par la première zone et retrouvé par la seconde n'est ni réanalysé ni reprouvé, et garde la fiche de la première (Nice, 11 zones qui se chevauchent, 30 novembre 2026)."""
    agent = _NeighbourAgent()
    _two_zones(monkeypatch, tmp_path, agent)
    # Ni NOUS ni Riboul au registre : NOUS part chercher sa preuve dans la première zone.
    no_nous = {"actifs": [_line(f"Table {number}", 48.38) for number in range(RESTAURANTS.zone_from + 1)],
               "enseignes_fermees": [], "radies": []}
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: no_nous)
    answer = service_chain.search_commune(RESTAURANTS, CITY)
    assert _sent(agent, "analyse", "NOUS") == 1 and _sent(agent, "analyse", "Riboul") == 1
    assert _sent(agent, "preuve", "NOUS") == 1
    trace = _trace(tmp_path)
    by_name = {row["nom"]: row for row in answer["restaurants"]}
    assert list(by_name) == ["NOUS", "Riboul"] and by_name["NOUS"]["adresse"] == "10 rue Saint-Yves"
    assert trace["zones"][1]["deja_traites"] == ["NOUS", "Riboul"]


def test_the_log_counts_the_places_already_treated_zone_by_zone(monkeypatch, tmp_path, caplog):
    """Le journal dit, zone par zone, combien de restaurants une zone précédente avait déjà traités, et lesquels."""
    _two_zones(monkeypatch, tmp_path, _NeighbourAgent())
    with caplog.at_level("INFO"):
        service_chain.search_commune(RESTAURANTS, CITY)
    assert "(zone 1 / 2, déjà traités) : 0 services déjà traités par une zone précédente []" in caplog.text
    assert "(zone 2 / 2, déjà traités) : 2 services déjà traités par une zone précédente ['NOUS', 'Riboul']" in caplog.text


def test_a_zone_whose_places_are_all_treated_does_not_call_the_analyst(monkeypatch, tmp_path):
    """Une zone qui ne retrouve que des restaurants déjà gardés par la précédente n'appelle pas l'analyste."""
    agent = _NeighbourAgent(only_known=True)
    _two_zones(monkeypatch, tmp_path, agent)
    answer = service_chain.search_commune(RESTAURANTS, CITY)
    assert [call for call, _ in agent.places].count("analyse") == 1
    assert [row["nom"] for row in answer["restaurants"]] == ["NOUS", "Riboul"]


def test_a_closure_seen_by_the_next_zone_is_logged_and_the_first_result_kept(monkeypatch, tmp_path, caplog):
    """Une recherche de la seconde zone qui dit fermé un restaurant gardé par la première : la fiche de la première reste, et le doute est écrit au journal."""
    _two_zones(monkeypatch, tmp_path, _NeighbourAgent(says_closed=True))
    with caplog.at_level("INFO"):
        answer = service_chain.search_commune(RESTAURANTS, CITY)
    assert [row["nom"] for row in answer["restaurants"]] == ["NOUS", "Riboul"]
    assert "(zone 2 / 2, déjà traités) : NOUS dit fermé par une recherche de cette zone" in caplog.text


def _cut_second_zone(monkeypatch, tmp_path, *removed):
    """Une grande ville de deux zones coupée après l'analyse de la seconde, dont on retire aussi les clés nommées. Rend le fichier et l'agent de la reprise."""
    _two_zones(monkeypatch, tmp_path, _ZoneAgent())
    service_chain.search_commune(RESTAURANTS, CITY)
    stopped = _trace(tmp_path)
    del stopped["final"]
    for key in ("final", *removed):
        del stopped["zones"][1][key]
    again = _CountingAgent()
    monkeypatch.setattr(service_chain, "make_llm_service", lambda name: again)
    return stopped, again


def test_a_resumed_zone_keeps_its_analysis_when_the_same_places_were_skipped(monkeypatch, tmp_path):
    """Reprise d'une zone coupée après son analyse : les mêmes restaurants sont reconnus comme déjà traités, l'analyse payée est reprise sans rappeler l'agent."""
    stopped, again = _cut_second_zone(monkeypatch, tmp_path)
    answer = service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert again.kinds == [] and [row["nom"] for row in answer["restaurants"]] == ["NOUS", "Riboul"]


def test_a_resumed_zone_written_before_the_skip_rule_is_analysed_again(monkeypatch, tmp_path):
    """Un fichier écrit avant cette règle n'a pas la liste des déjà traités : son analyse portait sur la liste entière, ses numéros ne correspondent plus, elle est refaite."""
    stopped, again = _cut_second_zone(monkeypatch, tmp_path, "deja_traites")
    answer = service_chain.search_commune(RESTAURANTS, CITY, stopped)
    assert again.kinds == ["analyse"] and [row["nom"] for row in answer["restaurants"]] == ["NOUS", "Riboul"]


def test_a_commune_without_zones_counts_nothing(monkeypatch, tmp_path, caplog):
    """Une petite commune, sans zones, n'a aucun restaurant déjà traité ni ligne de journal à ce sujet."""
    _chain(monkeypatch, tmp_path, _Agent())
    with caplog.at_level("INFO"):
        service_chain.search_commune(RESTAURANTS, CITY)
    assert "déjà traités" not in caplog.text and _trace(tmp_path)["deja_traites"] == []


def _zone_register(asked, agent, latitude):
    """Le registre d'une zone, qui note quelle zone est lue, à quel rayon, et combien de messages l'agent avait déjà reçus."""
    def read(city, activities, zone, radius_km, notices):
        asked.append((zone["repere"], radius_km, len(agent.messages)))
        return {"actifs": [_line("NOUS", latitude)], "enseignes_fermees": [], "radies": []}
    return read


def test_a_city_with_boroughs_reads_its_register_around_its_zones_only(monkeypatch, tmp_path):
    """Marseille est toujours cherchée par zones autour de ses spots, et son registre n'est lu qu'autour de ces zones, à 1,5 km : inutile de remonter tous les restaurants de la ville."""
    asked, agent = [], _ZoneAgent()
    _chain(monkeypatch, tmp_path, agent)
    spots = [{"latitude": 43.24, "longitude": 5.37, "address": "Avenue de la Pointe Rouge, 13008 Marseille"},
             {"latitude": 43.36, "longitude": 5.31, "address": "Plage de l'Estaque, 13016 Marseille"}]
    monkeypatch.setattr(service_store, "commune_spots", lambda name: spots)
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda *args: pytest.fail("Marseille n'est jamais lue en entier"))
    monkeypatch.setattr(service_chain.api_registre, "load_zone_register", _zone_register(asked, agent, 43.24))
    service_chain.search_commune(RESTAURANTS, MARSEILLE)
    assert [(repere, radius) for repere, radius, _ in asked] == [(spot["address"], service_chain.ZONE_KM) for spot in spots]
    trace = _trace(tmp_path)
    assert len(trace["zones"]) == 2 and len(trace["registre"]["actifs"]) == 1


NICE = {"name": "Nice", "insee": "06088", "department": "Alpes-Maritimes", "latitude": 43.70, "longitude": 7.27}
NICE_SPOTS = [{"latitude": 43.69, "longitude": 7.25, "address": "Promenade des Anglais, 06000 Nice"},
              {"latitude": 43.72, "longitude": 7.29, "address": "Port Lympia, 06300 Nice"}]


def test_a_crowded_city_starts_searching_after_reading_its_first_zone(monkeypatch, tmp_path):
    """Nice, trop riche en sociétés pour une seule recherche, n'est lue qu'autour de ses spots, zone par zone : la première zone est cherchée avant que la seconde soit lue (il fallait 1 h 30 pour lire tout Nice avant la première recherche, 29 novembre 2026)."""
    asked, agent = [], _ZoneAgent()
    _chain(monkeypatch, tmp_path, agent)
    monkeypatch.setattr(service_chain.api_registre, "is_crowded", lambda city, activities, cap: city["name"] == "Nice")
    monkeypatch.setattr(service_store, "commune_spots", lambda name: NICE_SPOTS)
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda *args: pytest.fail("Nice n'est jamais lue en entier"))
    monkeypatch.setattr(service_chain.api_registre, "load_zone_register", _zone_register(asked, agent, 43.69))
    service_chain.search_commune(RESTAURANTS, NICE)
    (first, _, before_first), (second, _, before_second) = asked
    assert (first, second) == (NICE_SPOTS[0]["address"], NICE_SPOTS[1]["address"])
    assert before_first == 0 and before_second > 0


def test_a_crowded_city_does_not_pay_a_zone_without_its_register(monkeypatch, tmp_path):
    """Si le registre de Nice ne répond pas autour de sa seconde zone, celle-ci n'est pas payée, et la première, finie, reste dans le fichier pour la reprise."""
    agent = _ZoneAgent()
    _chain(monkeypatch, tmp_path, agent)
    monkeypatch.setattr(service_chain.api_registre, "is_crowded", lambda city, activities, cap: True)
    monkeypatch.setattr(service_store, "commune_spots", lambda name: NICE_SPOTS)
    lines = {"actifs": [_line("NOUS", 43.69)], "enseignes_fermees": [], "radies": []}
    monkeypatch.setattr(service_chain.api_registre, "load_zone_register",
                        lambda city, activities, zone, radius_km, notices: lines if zone["repere"] == NICE_SPOTS[0]["address"] else None)
    with pytest.raises(service_chain.RegisterUnavailable):
        service_chain.search_commune(RESTAURANTS, NICE)
    zones = _trace(tmp_path)["zones"]
    assert zones[0]["final"] is not None and "final" not in zones[1]
    assert not any(NICE_SPOTS[1]["address"] in message for message in agent.messages)


def test_a_big_city_stops_before_the_next_zone_when_the_budget_is_reached(monkeypatch, tmp_path):
    """Budget atteint après la première zone : la recherche s'arrête, et le fichier garde la zone finie pour la reprise (#211, Rennes)."""
    agent = _ZoneAgent()
    _chain(monkeypatch, tmp_path, agent, registered="NOUS")
    big = {"actifs": [_line("NOUS", 48.38), *[_line(f"Table {number}", 48.38) for number in range(RESTAURANTS.zone_from)]],
           "enseignes_fermees": [], "radies": []}
    monkeypatch.setattr(service_chain.api_registre, "load_register", lambda city, codes, *zones: big)
    monkeypatch.setattr(service_store, "commune_spots", lambda name: [
        {"latitude": 48.38, "longitude": -4.5, "address": "A"}, {"latitude": 48.42, "longitude": -4.5, "address": "C"}])
    checks = []

    def check_budget():
        checks.append(1)
        if len(checks) == 2:
            raise RuntimeError("plafond du jour atteint")
    with pytest.raises(RuntimeError, match="plafond du jour atteint"):
        service_chain.search_commune(RESTAURANTS, CITY, check_budget=check_budget)
    trace = _trace(tmp_path)
    assert "final" not in trace or trace["final"] is None
    assert [zone.get("final") is not None for zone in trace["zones"]] == [True, False]


def test_a_restaurant_proved_by_its_link_stays_where_the_agent_went():
    """À l'étape 4, un restaurant sans fiche que son lien prouve reste montré là où l'agent est passé, sauf si un doute attend une relecture (Akira à Quimper)."""
    sheet = _poi("Akira", "restaurant", "restaurant japonais", "4 bis avenue de la Libération, 29000 Quimper")
    proved = {**_poi("Le Saint-Co", "restaurant", None, "1 rue, 29000 Quimper"), "lien_prouve": 1, "doute": 0}
    doubted = {**_poi("Akira", "restaurant", None, "1 Place Louis Armand, 29000 Quimper"), "lien_prouve": 1, "doute": 1}
    kept = keep_checked_restaurants([sheet, proved, doubted])
    assert [poi["name"] for poi in kept] == ["Akira", "Le Saint-Co"] and doubted not in kept
