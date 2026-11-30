import pytest

from etl.extract import api_registre
from etl.extract.api_registre import add_establishment, place_name


def _register():
    return {"actifs": [], "enseignes_fermees": [], "radies": []}


def _place(state="A", **fields):
    return {"etat_administratif": state, "adresse": "1 QUAI", "activite_principale": "56.10A", "date_creation": "2024-11-28", **fields}


COMPANY = {"nature_juridique": "5710", "nom_raison_sociale": "SARL AR DAGENTA"}
PERSON = {"nature_juridique": "1000", "nom_complet": "Prénom NOM"}


def test_the_sign_comes_first():
    """Le nom gardé est d'abord l'enseigne de l'établissement (NOUS)."""
    assert place_name({"liste_enseignes": ["NOUS"]}, COMPANY) == "NOUS"


def test_a_company_gives_its_name():
    """Sans enseigne, le nom gardé est celui de la société."""
    assert place_name({}, COMPANY) == "SARL AR DAGENTA"


def test_a_person_name_is_never_kept():
    """Le nom d'un entrepreneur individuel n'est jamais gardé : c'est celui d'une personne."""
    assert place_name({}, PERSON) is None


def test_a_strike_off_leaves_the_active_list():
    """Un établissement dont la société est radiée au BODACC sort des actifs, avec la date de sa radiation."""
    register = _register()
    add_establishment(register, _place(), COMPANY, {"famille": "Radiations", "date": "2023-02-24", "jugement": None}, "2021")
    assert register["actifs"] == [] and register["radies"][0]["radie_le"] == "2023-02-24"


def test_a_liquidation_stays_active_with_its_signal():
    """Une liquidation judiciaire laisse l'établissement dans les actifs, avec son annonce."""
    register = _register()
    notice = {"famille": "Procédures collectives", "date": "2026-09-27", "jugement": "Jugement d'ouverture de liquidation judiciaire"}
    add_establishment(register, _place(), COMPANY, notice, "2021")
    assert "liquidation" in register["actifs"][0]["derniere_annonce"]


def test_only_a_recent_closed_sign_is_kept():
    """Une enseigne fermée n'est gardée que si la fermeture est récente (La Marina, 2026)."""
    register = _register()
    add_establishment(register, _place("F", liste_enseignes=["LA MARINA"], date_fermeture="2026-03-12"), COMPANY, {}, "2021")
    add_establishment(register, _place("F", liste_enseignes=["TROP VIEUX"], date_fermeture="2006-01-01"), COMPANY, {}, "2021")
    assert [line["nom"] for line in register["enseignes_fermees"]] == ["LA MARINA"]


def test_an_unreadable_register_does_not_stop_the_search(monkeypatch):
    """Un registre qui ne répond pas rend None : la recherche continue sans lui."""
    def broken(*args):
        raise api_registre.requests.ConnectionError("hors ligne")

    monkeypatch.setattr(api_registre, "commune_code", broken)
    assert api_registre.load_register({"name": "X", "latitude": 48, "longitude": -4}) is None


def test_only_this_commune_and_these_activities_are_read(monkeypatch):
    """Une société peut avoir des établissements ailleurs, ou une autre activité. Une société à deux établissements actifs n'est demandée qu'une fois au BODACC."""
    pages = {1: {"total_pages": 2, "results": [{"siren": "1", "nature_juridique": "5710", "nom_raison_sociale": "SARL A", "matching_etablissements": [
                 _place(commune="29190", liste_enseignes=["ICI"]),
                 _place(commune="29190", liste_enseignes=["AUSSI ICI"]),
                 _place(commune="75101", liste_enseignes=["AILLEURS"]),
                 _place(commune="29190", liste_enseignes=["GARAGE"], activite_principale="45.20A")]}]},
             2: {"total_pages": 2, "results": [{"siren": "2", "nature_juridique": "1000", "nom_complet": "Prénom NOM", "matching_etablissements": [
                 _place(commune="29190")]}]}}
    notices = []
    monkeypatch.setattr(api_registre, "_get", lambda url, params: pages[params["page"]])
    monkeypatch.setattr(api_registre, "last_notice", lambda siren: notices.append(siren) or {})
    register = api_registre.read_register("29190")
    assert [line["nom"] for line in register["actifs"]] == ["ICI", "AUSSI ICI", None]
    assert notices == ["1", "2"]


def test_the_last_notice_gives_the_judgment(monkeypatch):
    """La dernière annonce du BODACC donne sa famille, sa date et la nature du jugement."""
    row = {"familleavis_lib": "Procédures collectives", "dateparution": "2026-09-27", "jugement": '{"nature": "Liquidation judiciaire"}'}
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"results": [row]})
    assert api_registre.last_notice("1") == {"famille": "Procédures collectives", "date": "2026-09-27", "jugement": "Liquidation judiciaire"}


def test_no_notice_says_nothing(monkeypatch):
    """Une société sans annonce au BODACC ne donne rien."""
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"results": []})
    assert api_registre.last_notice("1") == {}


def test_a_closed_place_needs_no_notice(monkeypatch):
    """Le BODACC n'est pas interrogé pour un établissement déjà fermé."""
    called = []
    firm = {"siren": "1", "nature_juridique": "5710", "matching_etablissements": [
        _place("F", commune="29190", liste_enseignes=["LA MARINA"], date_fermeture="2026-03-12")]}
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"total_pages": 1, "results": [firm]})
    monkeypatch.setattr(api_registre, "last_notice", lambda siren: called.append(siren) or {})
    assert [line["nom"] for line in api_registre.read_register("29190")["enseignes_fermees"]] == ["LA MARINA"]
    assert called == []


def test_the_position_is_kept_for_the_zones():
    """La position de l'établissement est gardée : elle découpe une grande ville en zones."""
    register = _register()
    add_establishment(register, _place(latitude="48.413256461", longitude="-4.478869501"), COMPANY, {}, "2021")
    assert register["actifs"][0]["position"] == [48.413256461, -4.478869501]


def test_a_hidden_position_leaves_the_line_without_position():
    """Un établissement non diffusible garde sa ligne, sans position (Brest)."""
    register = _register()
    add_establishment(register, _place(latitude="[NON-DIFFUSIBLE]", longitude="[NON-DIFFUSIBLE]"), COMPANY, {}, "2021")
    assert register["actifs"] and "position" not in register["actifs"][0]


def test_a_known_insee_code_and_the_asked_activities_read_the_register(monkeypatch):
    """La commune connue de cities (Trézien → 29177) évite une question à geo.api.gouv.fr ; les commerces lisent leurs codes."""
    monkeypatch.setattr(api_registre, "commune_code", lambda *args: pytest.fail("code INSEE déjà connu"))
    asked = []
    monkeypatch.setattr(api_registre, "read_register", lambda code, activities, near=None: asked.append((code, activities)) or _register())
    api_registre.load_register({"name": "Trézien", "insee": "29177", "latitude": 48.42, "longitude": -4.77}, ("47.24Z",))
    assert asked == [("29177", ("47.24Z",))]


def _read_zones(city, zones):
    """Lit le registre d'une grande ville zone après zone, comme la chaîne des services, et rend le registre réuni."""
    register, notices = api_registre.empty_register(), {}
    for zone in zones:
        api_registre.add_lines(register, api_registre.load_zone_register(city, api_registre.ACTIVITIES, zone, 1.5, notices))
    return register


def test_a_city_with_boroughs_is_read_around_its_zones(monkeypatch):
    """Le registre de Marseille est lu autour de chaque zone de recherche, à 1,5 km, et réuni : un établissement vu de deux zones voisines n'est gardé qu'une fois, et la ville entière (20 900 sociétés) n'est jamais lue."""
    asked = []

    def read(code, activities, near=None, notices=None):
        asked.append((code, near))
        return {"actifs": [{"nom": "CHEZ FONFON"}, {"nom": f"TABLE {near[0]}"}], "enseignes_fermees": [], "radies": []}

    monkeypatch.setattr(api_registre, "read_register", read)
    monkeypatch.setattr(api_registre, "near_radius", lambda zone, activities, radius_km: radius_km)
    zones = [{"latitude": 43.24, "longitude": 5.37, "repere": "A"}, {"latitude": 43.29, "longitude": 5.36, "repere": "B"}]
    register = _read_zones({"name": "Marseille", "insee": "13055", "latitude": 43.27, "longitude": 5.44}, zones)
    assert asked == [("13055", (43.24, 5.37, 1.5)), ("13055", (43.29, 5.36, 1.5))]
    assert [line["nom"] for line in register["actifs"]] == ["CHEZ FONFON", "TABLE 43.24", "TABLE 43.29"]


def test_around_a_point_the_borough_codes_are_those_of_the_commune(monkeypatch):
    """Autour d'un point, le registre garde les établissements des arrondissements de la commune (13208 pour Marseille) et laisse ceux d'une commune voisine."""
    asked = []
    firm = {"siren": "1", "nature_juridique": "5710", "matching_etablissements": [
        _place(commune="13208", liste_enseignes=["CHEZ FONFON"]), _place(commune="13119", liste_enseignes=["A CASSIS"])]}
    monkeypatch.setattr(api_registre, "_get", lambda url, params: asked.append((url, params)) or {"total_pages": 1, "results": [firm]})
    monkeypatch.setattr(api_registre, "last_notice", lambda siren: {})
    register = api_registre.read_register("13055", near=(43.24, 5.37, 1.5))
    assert [line["nom"] for line in register["actifs"]] == ["CHEZ FONFON"]
    url, params = asked[0]
    assert url == api_registre.NEAR_URL and (params["lat"], params["long"], params["radius"]) == (43.24, 5.37, 1.5) and "code_commune" not in params


LIDL = {"siren": "343262622", "nature_juridique": "5202", "nom_raison_sociale": "LIDL", "nombre_etablissements": 2810}
OLD_LIDL = _place("F", siret="34326262200001", commune="29260", activite_principale="47.11D", liste_enseignes=["LIDL"],
                  date_fermeture="2024-01-20")
NEW_LIDL = _place(siret="34326262200002", commune="29260", activite_principale="47.11D", liste_enseignes=["LIDL"],
                  date_creation="2024-09-25")


def test_a_firm_with_several_places_is_asked_again_by_its_name(monkeypatch):
    """Une société à plusieurs établissements est redemandée à son nom : le registre voit le nouveau Lidl de Saint-Renan, ouvert en septembre 2024, à côté de l'ancien fermé, que l'API seule rendait (passage des supermarchés du 13 novembre 2026)."""
    asked = []

    def get(url, params):
        asked.append(params)
        places = [OLD_LIDL, NEW_LIDL] if "q" in params else [OLD_LIDL]
        return {"total_pages": 1, "results": [{**LIDL, "matching_etablissements": places}]}

    monkeypatch.setattr(api_registre, "_get", get)
    monkeypatch.setattr(api_registre, "last_notice", lambda siren: {})
    register = api_registre.read_register("29260", ("47.11D", "47.11F"))
    assert [(line["nom"], line["actif_depuis"]) for line in register["actifs"]] == [("LIDL", "2024-09-25")]
    assert [line["ferme_le"] for line in register["enseignes_fermees"]] == ["2024-01-20"]
    assert (asked[1]["q"], asked[1]["code_commune"]) == ("LIDL", "29260")


def test_a_firm_with_a_single_place_is_not_asked_again(monkeypatch):
    """Une société à un seul établissement n'est pas redemandée : la première réponse l'a déjà tout entière."""
    asked = []
    firm = {"siren": "1", "nature_juridique": "5710", "nom_raison_sociale": "FINIS TERRA", "nombre_etablissements": 1,
            "matching_etablissements": [_place(commune="29260", activite_principale="47.11D")]}
    monkeypatch.setattr(api_registre, "_get", lambda url, params: asked.append(params) or {"total_pages": 1, "results": [firm]})
    monkeypatch.setattr(api_registre, "last_notice", lambda siren: {})
    assert len(api_registre.read_register("29260", ("47.11D",))["actifs"]) == 1 and len(asked) == 1


def test_around_a_point_a_firm_asked_by_name_keeps_only_the_places_in_the_radius(monkeypatch):
    """Autour d'un point, l'API refuse un nom : la société est redemandée dans tous les arrondissements de Marseille, et seuls ses établissements du rayon sont gardés."""
    asked = []
    near_place = _place(siret="2", commune="13201", liste_enseignes=["LIDL"], latitude="43.2990", longitude="5.3790")
    far_place = _place(siret="3", commune="13204", liste_enseignes=["LIDL"], latitude="43.3080", longitude="5.4050")

    def get(url, params):
        asked.append((url, params))
        places = [near_place, far_place] if "q" in params else []
        return {"total_pages": 1, "results": [{**LIDL, "matching_etablissements": places}]}

    monkeypatch.setattr(api_registre, "_get", get)
    monkeypatch.setattr(api_registre, "last_notice", lambda siren: {})
    register = api_registre.read_register("13055", near=(43.2985, 5.3785, 0.5))
    assert len(register["actifs"]) == 1
    url, params = asked[1]
    assert url == api_registre.SIRENE_URL and params["code_commune"] == ",".join(api_registre.BOROUGHS["13055"])


def test_paris_and_lyon_have_their_boroughs_too():
    """Paris (20 arrondissements) et Lyon (9) ont le même défaut que Marseille : leurs codes d'arrondissement sont connus."""
    assert api_registre.BOROUGHS["75056"][0] == "75101" and len(api_registre.BOROUGHS["75056"]) == 20
    assert api_registre.BOROUGHS["69123"] == tuple(f"6938{number}" for number in range(1, 10))


# --- Une grande ville se reconnaît avant de lire son registre ---

NICE = {"name": "Nice", "insee": "06088", "latitude": 43.70, "longitude": 7.27}
PLOUGONVELIN = {"name": "Plougonvelin", "insee": "29190", "latitude": 48.34, "longitude": -4.72}


def test_a_city_with_many_firms_is_crowded_after_a_single_question(monkeypatch):
    """Nice, avec 4 901 sociétés actives aux codes des restaurants, est une grande ville dès la première question au registre, qui ne demande qu'une ligne."""
    asked = []
    monkeypatch.setattr(api_registre, "_get", lambda url, params: asked.append(params) or {"total_results": 4901})
    assert api_registre.is_crowded(NICE, api_registre.ACTIVITIES, 100)
    assert len(asked) == 1 and asked[0]["per_page"] == 1 and asked[0]["etat_administratif"] == "A"
    assert asked[0]["code_commune"] == "06088"


def test_a_small_commune_is_not_crowded(monkeypatch):
    """Plougonvelin, avec 27 sociétés actives aux codes des restaurants, reste une petite commune : son registre sera lu en entier."""
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"total_results": 27})
    assert not api_registre.is_crowded(PLOUGONVELIN, api_registre.ACTIVITIES, 100)


def test_a_city_with_boroughs_is_always_crowded(monkeypatch):
    """Marseille est une grande ville sans même compter ses sociétés : ses arrondissements suffisent."""
    monkeypatch.setattr(api_registre, "_get", lambda url, params: pytest.fail("Marseille n'a pas à être comptée"))
    assert api_registre.is_crowded({"name": "Marseille", "insee": "13055"}, api_registre.ACTIVITIES, 100)


def test_a_register_that_does_not_say_its_size_keeps_the_old_way(monkeypatch):
    """Si le registre ne dit pas combien la commune a de sociétés, elle n'est pas jugée grande d'avance : elle est lue en entier, comme avant."""
    def broken(url, params):
        raise api_registre.requests.ConnectionError("hors ligne")

    monkeypatch.setattr(api_registre, "_get", broken)
    assert not api_registre.is_crowded(NICE, api_registre.ACTIVITIES, 100)


def test_a_big_city_without_boroughs_is_read_around_its_zones(monkeypatch):
    """Nice est lue autour de ses zones, comme Marseille, et jamais en entier."""
    asked = []

    def read(code, activities, near=None, notices=None):
        asked.append((code, near))
        return _register()

    monkeypatch.setattr(api_registre, "read_register", read)
    monkeypatch.setattr(api_registre, "near_radius", lambda zone, activities, radius_km: radius_km)
    zones = [{"latitude": 43.69, "longitude": 7.25, "repere": "A"}, {"latitude": 43.72, "longitude": 7.29, "repere": "B"}]
    _read_zones(NICE, zones)
    assert asked == [("06088", (43.69, 7.25, 1.5)), ("06088", (43.72, 7.29, 1.5))]


def test_a_firm_seen_from_two_zones_is_asked_once_to_the_notices(monkeypatch):
    """Une société dont les établissements tombent dans deux zones voisines de Nice n'est demandée qu'une fois au BODACC pendant la lecture de la commune."""
    firm = {"siren": "1", "nature_juridique": "5710", "nom_raison_sociale": "SARL A", "matching_etablissements": [
        _place(siret="11", commune="06088", liste_enseignes=["ICI"]), _place(siret="12", commune="06088", liste_enseignes=["LA"])]}
    notices = []
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"total_pages": 1, "results": [firm]})
    monkeypatch.setattr(api_registre, "last_notice", lambda siren: notices.append(siren) or {})
    monkeypatch.setattr(api_registre, "near_radius", lambda zone, activities, radius_km: radius_km)
    zones = [{"latitude": 43.69, "longitude": 7.25, "repere": "A"}, {"latitude": 43.72, "longitude": 7.29, "repere": "B"}]
    register = _read_zones(NICE, zones)
    assert [line["nom"] for line in register["actifs"]] == ["ICI", "LA"]
    assert notices == ["1"]


def test_an_unreadable_zone_gives_no_register(monkeypatch):
    """Si le registre ne répond pas autour d'une zone, sa lecture rend None : la chaîne des services ne paie pas cette zone sans lui."""
    def broken(url, params):
        raise api_registre.requests.ConnectionError("hors ligne")

    monkeypatch.setattr(api_registre, "_get", broken)
    zone = {"latitude": 43.69, "longitude": 7.25, "repere": "A"}
    assert api_registre.load_zone_register(NICE, api_registre.ACTIVITIES, zone, 1.5, {}) is None


def test_a_refused_notice_keeps_the_rest_of_the_register(monkeypatch):
    """Si le BODACC refuse la demande d'une société, le registre de la commune est gardé, et seule cette société reste sans annonce (nuit du 29 au 30 novembre 2026, 58 villes qui perdaient tout leur registre)."""
    firms = [{"siren": "1", "nature_juridique": "5710", "matching_etablissements": [_place(siret="11", commune="29190", liste_enseignes=["REFUSEE"])]},
             {"siren": "2", "nature_juridique": "5710", "matching_etablissements": [_place(siret="21", commune="29190", liste_enseignes=["RADIEE"])]}]

    def notice(siren):
        if siren == "1":
            raise api_registre.requests.HTTPError("429 pour le BODACC")
        return {"famille": "Radiations", "date": "2023-02-24", "jugement": None}

    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"total_pages": 1, "results": firms})
    monkeypatch.setattr(api_registre, "last_notice", notice)
    register = api_registre.load_register(PLOUGONVELIN)
    assert [line["nom"] for line in register["actifs"]] == ["REFUSEE"]
    assert [line["nom"] for line in register["radies"]] == ["RADIEE"]


# --- Un appel qui échoue est repris ---

class _Response:
    def __init__(self, status):
        self.status_code = status

    def json(self):
        return {"total_pages": 1, "results": []}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise api_registre.requests.HTTPError(str(self.status_code), response=self)


def _calls(monkeypatch, answers):
    """Le registre répond tour à tour par ces réponses (un code HTTP, ou une erreur à lever). Rend les attentes faites."""
    waits, left = [], list(answers)

    def get(url, params, timeout, headers):
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return _Response(answer)

    monkeypatch.setattr(api_registre.requests, "get", get)
    monkeypatch.setattr(api_registre.time, "sleep", waits.append)
    return waits


def test_a_call_that_fails_is_tried_again(monkeypatch):
    """Un appel sans réponse, puis refusé (503), est repris après une attente plus longue à chaque fois : le registre de Marseille, ce sont des milliers d'appels."""
    waits = _calls(monkeypatch, [api_registre.requests.Timeout("lent"), 503, 200])
    assert api_registre._get("https://registre", {}) == {"total_pages": 1, "results": []}
    assert waits == [api_registre.PAUSE_SECONDS, 2, 10]


def test_a_register_that_never_answers_gives_up_after_the_last_wait(monkeypatch):
    """Un registre qui ne répond à aucune reprise finit par lever l'erreur : la lecture s'arrête, elle ne tourne pas sans fin."""
    waits = _calls(monkeypatch, [503, 503, 503, 503])
    with pytest.raises(api_registre.requests.HTTPError):
        api_registre._get("https://registre", {})
    assert waits == [api_registre.PAUSE_SECONDS, *api_registre.RETRY_PAUSES]


def test_a_wrong_request_is_not_tried_again(monkeypatch):
    """Une demande refusée pour de bon (404) n'est pas reprise : attendre n'y changerait rien."""
    waits = _calls(monkeypatch, [404])
    with pytest.raises(api_registre.requests.HTTPError):
        api_registre._get("https://registre", {})
    assert waits == [api_registre.PAUSE_SECONDS]


def test_a_very_dense_zone_is_read_closer_to_its_spot(monkeypatch):
    """Autour du Vieux-Port de Marseille (7 100 sociétés à 1,5 km), le registre est lu à 375 m, où il n'en reste que 480 : l'agent n'en lit de toute façon que les lignes les plus proches du spot. Une zone de la périphérie garde ses 1,5 km."""
    counts = {1.5: 7114, 0.75: 2974, 0.375: 480}
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"total_results": counts[params["radius"]]})
    centre = {"latitude": 43.2962, "longitude": 5.37, "repere": "Vieux-Port"}
    assert api_registre.near_radius(centre, ("56.10A",), 1.5) == 0.375
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"total_results": 450})
    assert api_registre.near_radius(centre, ("56.10A",), 1.5) == 1.5


def test_the_reading_radius_never_goes_under_its_floor(monkeypatch):
    """Même dans une zone où le registre déborde toujours, le rayon de lecture ne descend pas sous son plancher : il faut encore de quoi lire les lignes proches du spot."""
    monkeypatch.setattr(api_registre, "_get", lambda url, params: {"total_results": 99999})
    assert api_registre.MIN_RADIUS_KM / 2 < api_registre.near_radius({"latitude": 43.3, "longitude": 5.37}, ("56.10A",), 1.5) <= api_registre.MIN_RADIUS_KM


# --- Les annonces du BODACC qui déclarent une activité ---

def _notice(activity, person=None, **establishment):
    """Une annonce du BODACC, avec ses champs écrits en texte JSON comme l'API les rend."""
    import json
    person = person or {"typePersonne": "pm", "denomination": "CIRCEA"}
    place = {"activite": activity, "adresse": {"numeroVoie": "6", "typeVoie": "Rue", "nomVoie": "du Président Salvatore Allende",
                                                "codePostal": "29100", "ville": "Douarnenez"}, **establishment}
    return {"familleavis_lib": "Créations", "dateparution": "2025-09-12", "listepersonnes": json.dumps({"personne": person}),
            "listeetablissements": json.dumps({"etablissement": place})}


def test_a_notice_declaring_laundries_gives_a_line_for_the_agent():
    """Une société qui déclare « l'exploitation de laveries automatiques » donne une ligne : son nom, l'adresse de l'établissement et l'annonce (CIRCEA, Douarnenez, 2025)."""
    lines = api_registre.notice_lines(_notice("l'exploitation de laveries automatiques"), ("laverie",))
    assert lines == [{"nom": "CIRCEA", "adresse": "6 Rue du Président Salvatore Allende 29100 Douarnenez",
                      "activite_declaree": "l'exploitation de laveries automatiques", "annonce": "Créations (2025-09-12)"}]


def test_a_word_inside_another_word_is_not_a_declared_activity():
    """Le mot doit être écrit en entier : « Lavage du Cap » ou une étude de notaire « Lavergne » ne sont pas des laveries."""
    assert not api_registre.declares("station de lavage de véhicules", ("laverie",))
    assert not api_registre.declares("office notarial Lavergne", ("laverie",))
    assert api_registre.declares("Laverie libre-service", ("laverie",))


def test_the_sign_of_a_notice_comes_before_the_company_name():
    """L'enseigne de l'établissement passe avant la dénomination de la société."""
    lines = api_registre.notice_lines(_notice("laverie automatique", enseigne="Laver'Ys"), ("laverie",))
    assert lines[0]["nom"] == "Laver'Ys"


def test_a_person_name_from_a_notice_is_never_kept():
    """Une laverie créée par un entrepreneur individuel, sans enseigne, reste sans nom : c'est celui d'une personne."""
    person = {"typePersonne": "pp", "nom": "NOM", "prenom": "Prénom"}
    assert api_registre.notice_lines(_notice("laverie automatique", person), ("laverie",))[0]["nom"] is None


def test_the_notices_are_asked_by_postcode_among_the_opening_ones(monkeypatch):
    """Les annonces sont demandées aux codes postaux de la commune, parmi les créations, immatriculations et ventes ; une même ligne n'est gardée qu'une fois."""
    asked = []
    notice = _notice("laverie automatique")
    monkeypatch.setattr(api_registre, "_get", lambda url, params: asked.append(params) or {"results": [notice, notice]})
    lines = api_registre.read_notices(["13001", "13002"], ("laverie",))
    assert len(lines) == 1
    where = asked[0]["where"]
    assert 'cp="13001" OR cp="13002"' in where and 'familleavis_lib="Ventes et cessions"' in where and 'search("laverie")' in where


def test_unreadable_notices_do_not_stop_the_search(monkeypatch):
    """Si le BODACC ne répond pas, la commune est cherchée sans ses annonces : elles ne sont qu'un indice."""
    def broken(*args):
        raise api_registre.requests.ConnectionError("hors ligne")
    monkeypatch.setattr(api_registre, "commune_postcodes", broken)
    assert api_registre.load_notices({"name": "Douarnenez", "insee": "29046"}, ("laverie",)) == []
