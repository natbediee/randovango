from datetime import date, datetime, timedelta

import pytest

from services import pepite_service


@pytest.fixture(autouse=True)
def budget_left(monkeypatch):
    """
    Le budget laisse Vany chercher, sans lire la base ; un test qui veut un budget épuisé pose sa raison (issue #198).
    Aucun jour n'est en pause au départ : la note d'un test ne passe pas au suivant.
    """
    monkeypatch.setattr(pepite_service.budget_service, "vany_block", lambda: None)
    monkeypatch.setattr(pepite_service, "_paused_days", set())

NOW = datetime(2026, 11, 1, 12, 0)

# Dimanche 15/11/2026, rando de 5 h, spot à Morgat, pas de prévision météo.
DAY = {"day_date": date(2026, 11, 15), "hike_duration_h": 5, "weather_picto": None,
       "points": [(48.225, -4.50)]}


def idea(**fields) -> dict:
    """Une idée valable ce jour-là ; chaque test change seulement ce qu'il vérifie."""
    return {"id": 1, "nom": "Pointe de Dinan", "categorie": "point_de_vue", "latitude": 48.24,
            "longitude": -4.55, "date_debut": None, "date_fin": None, "jours_semaine": [],
            "creneau": "libre", "duree_h": 1, "exterieur": 1, "permanent": 1, "note": 9,
            "verified_at": NOW - timedelta(days=200)} | fields


def test_a_place_found_again_is_recognised_despite_punctuation_and_position() -> None:
    known = [idea(id=328, nom="Vallée du Queffleuth (boucle de Riboul Potic)", latitude=48.492, longitude=-3.83)]
    again = idea(nom="Vallée du Queffleuth, boucle de Riboul Potic", latitude=48.49, longitude=-3.86)  # 2,2 km
    assert pepite_service.same_place(again, known)["id"] == 328
    # Au-delà de 3 km, c'est un autre lieu du même nom.
    assert pepite_service.same_place(again | {"longitude": -3.90}, known) is None


def test_two_places_with_a_generic_name_must_be_very_close() -> None:
    known = [idea(id=5, nom="Lavoir", latitude=48.24, longitude=-4.55)]
    assert pepite_service.same_place(idea(nom="lavoir", latitude=48.241, longitude=-4.55), known)["id"] == 5
    assert pepite_service.same_place(idea(nom="Lavoir", latitude=48.25, longitude=-4.55), known) is None


def test_a_museum_of_the_agenda_found_again_under_a_shorter_name_is_the_same_place() -> None:
    """« Océanopolis » retrouvé par la recherche des lieux est le même lieu que « Océanopolis et son pavillon tropical rénové » de l'agenda (Brest, 29 novembre 2026)."""
    known = [idea(id=4971, nom="Océanopolis et son pavillon tropical rénové", lieu="Océanopolis", categorie="lieu")]
    assert pepite_service.same_place(idea(nom="Océanopolis", lieu="Océanopolis", categorie="lieu"), known)["id"] == 4971


def test_two_events_at_the_same_venue_are_two_ideas() -> None:
    """Deux séances au cinéma Le Dauphin de Plougonvelin ont le même lieu, mais sont deux pépites différentes."""
    known = [idea(id=984, nom="Projection « Le Corset »", lieu="Cinéma Le Dauphin", categorie="evenement")]
    again = idea(nom="Projection « Moulin »", lieu="Cinéma Le Dauphin", categorie="evenement")
    assert pepite_service.same_place(again, known) is None


def test_an_idea_on_the_site_of_another_day_is_not_a_new_outing() -> None:
    # Le Mémorial des marins (dimanche) et la pointe Saint-Mathieu sont à 74 m.
    memorial = {"latitude": 48.33072, "longitude": -4.77313}
    assert pepite_service.same_site_as(idea(latitude=48.33006, longitude=-4.7733), [memorial])
    assert not pepite_service.same_site_as(idea(latitude=48.3434, longitude=-4.7128), [memorial])  # Porsmilin
    assert not pepite_service.same_site_as(idea(), [])


def test_the_pepites_of_a_day_follow_the_day() -> None:
    # Le dimanche du voyage 301 : marché le matin, plage l'après-midi, mémorial au coucher du soleil.
    memorial = idea(nom="Mémorial", moment="coucher_soleil")
    plage = idea(nom="Porsmilin", moment="apres_midi")
    marche = idea(nom="Marché", moment="matin")
    cinema = idea(nom="Cinéma", moment=None, heure_debut=20.5, creneau="soiree")   # choisi avant les moments
    ordered = sorted([cinema, memorial, plage, marche], key=pepite_service.day_order)
    assert [p["nom"] for p in ordered] == ["Marché", "Porsmilin", "Mémorial", "Cinéma"]


def test_the_ideas_come_in_two_sections_each_with_its_favorite() -> None:
    far = idea(id=1, permanent=1, closeness=5, note=8)
    favorite = idea(id=2, permanent=1, closeness=9, note=7, coup_de_coeur=1)
    market = idea(id=3, permanent=0, closeness=7, note=8)
    concert = idea(id=4, permanent=0, closeness=9, note=9, coup_de_coeur=1)
    arranged = pepite_service.arrange_ideas([market, far, concert, favorite])
    assert [(i["id"], top) for i, top in arranged] == [(2, True), (1, False), (4, True), (3, False)]


def test_without_vany_only_the_timeless_section_gets_a_badge() -> None:
    # Vany n'a pas répondu : le badge « de Vany » va à la mieux notée des intemporels,
    # mais on n'en invente pas un pour une idée du séjour.
    arranged = pepite_service.arrange_ideas([idea(id=1, permanent=1, closeness=5, note=8),
                                             idea(id=2, permanent=1, closeness=9, note=9),
                                             idea(id=3, permanent=0, closeness=7, note=8)])
    assert [(i["id"], top) for i, top in arranged] == [(2, True), (1, False), (3, False)]


def test_a_search_only_runs_if_its_section_has_room() -> None:
    assert pepite_service.searches_to_run(["agenda", "lieux"], {"saison": 0, "sejour": 2}) == ["agenda"]
    assert pepite_service.searches_to_run(["agenda", "lieux"], {"saison": 3, "sejour": 0}) == ["lieux"]
    assert pepite_service.searches_to_run(["agenda"], {"saison": 0, "sejour": 0}) == []


def test_an_event_only_exists_between_its_dates() -> None:
    expo = idea(categorie="evenement", date_debut=date(2026, 11, 1), date_fin=date(2026, 11, 30))
    assert pepite_service.is_valid_on(expo, date(2026, 11, 15))
    assert not pepite_service.is_valid_on(expo, date(2026, 12, 1))


def test_a_sunday_market_is_not_proposed_on_a_monday() -> None:
    market = idea(categorie="marche", jours_semaine=[6])
    assert pepite_service.is_valid_on(market, date(2026, 11, 15))      # dimanche
    assert not pepite_service.is_valid_on(market, date(2026, 11, 16))  # lundi


def test_only_what_can_change_must_have_been_seen_recently() -> None:
    assert pepite_service.is_fresh(idea(permanent=1), NOW)              # vu il y a 200 jours
    assert not pepite_service.is_fresh(idea(permanent=0), NOW)
    assert pepite_service.is_fresh(idea(permanent=0, verified_at=NOW - timedelta(days=3)), NOW)


def test_a_long_hike_leaves_no_time_for_a_daytime_visit() -> None:
    museum = idea(creneau="journee", duree_h=2)
    assert pepite_service.fits_time(museum, hike_duration_h=5)          # 9 h + 5 h = 14 h, fini à 16 h
    assert not pepite_service.fits_time(museum, hike_duration_h=8)      # plus que 1 h avant 18 h


def test_a_fixed_start_must_come_after_the_end_of_the_hike() -> None:
    boat = idea(creneau="journee", duree_h=2, heure_debut=13.25)       # départ à 13 h 15
    assert pepite_service.fits_time(boat, hike_duration_h=4)            # rando finie à 13 h
    assert not pepite_service.fits_time(boat, hike_duration_h=5)        # ni après (14 h), ni avant (fini à 20 h 30)


def test_a_morning_visit_fits_when_the_hike_can_follow_it() -> None:
    visit = idea(creneau="journee", duree_h=1, heure_debut=11)          # 11 h - 12 h
    assert pepite_service.fits_time(visit, hike_duration_h=4)           # rando de 12 h 15 à 16 h 15
    assert not pepite_service.fits_time(visit, hike_duration_h=7)       # elle finirait à 19 h 15


def test_an_evening_event_always_fits_after_the_hike() -> None:
    assert pepite_service.fits_time(idea(creneau="soiree", duree_h=3), hike_duration_h=9)


def test_rain_rules_out_outdoor_ideas_only() -> None:
    assert not pepite_service.fits_weather(idea(exterieur=1), "rain")
    assert pepite_service.fits_weather(idea(exterieur=0), "rain")
    assert pepite_service.fits_weather(idea(exterieur=1), None)


def test_ice_rules_out_outdoor_ideas() -> None:
    """Un jour de verglas, les idées en extérieur sont écartées et Vany propose des idées à l'abri."""
    assert not pepite_service.fits_weather(idea(exterieur=1), "ice")
    assert pepite_service.fits_weather(idea(exterieur=0), "ice")
    assert pepite_service.is_rainy({"weather_picto": "ice"})


def test_drizzle_keeps_outdoor_ideas() -> None:
    """Un jour de crachin, la pointe Saint-Mathieu et les plages restent proposées : seule la vraie pluie les retire."""
    assert pepite_service.fits_weather(idea(exterieur=1), "drizzle")


def test_the_places_search_may_find_again_a_museum_of_the_agenda() -> None:
    """La recherche des lieux peut retrouver le musée Mémoires 39-45, trouvé par l'agenda, pour le ranger « en toute saison » (Plougonvelin)."""
    museum = idea(nom="Musée Mémoires 39-45", permanent=0, verified_at=datetime.now())
    church = idea(nom="Église Sainte-Croix", permanent=1)
    assert pepite_service.known_names_for("lieux", [museum, church]) == ["Église Sainte-Croix"]
    assert pepite_service.known_names_for("agenda", [museum, church]) == ["Musée Mémoires 39-45", "Église Sainte-Croix"]


# Plougonvelin (centre) et deux pépites de Brest, à 18 et 22 km.
PLOUGONVELIN = [(48.3407, -4.7186)]
BEAUX_ARTS = {"latitude": 48.3836, "longitude": -4.4860}
OCEANOPOLIS = {"latitude": 48.3904, "longitude": -4.4357}


def test_on_a_rainy_day_a_museum_of_brest_can_be_proposed_from_plougonvelin() -> None:
    """Un jour de pluie à Plougonvelin, le musée des Beaux-Arts et Océanopolis, à Brest, sont proposés jusqu'à 25 km."""
    rainy = DAY | {"points": PLOUGONVELIN, "weather_picto": "rain"}
    assert pepite_service.evaluate(idea(nom="Musée des Beaux-Arts de Brest", exterieur=0, **BEAUX_ARTS), rainy, NOW)
    assert pepite_service.evaluate(idea(nom="Océanopolis", exterieur=0, **OCEANOPOLIS), rainy, NOW)


def test_the_wider_radius_is_only_for_shelters_on_a_rainy_day() -> None:
    """Un jour sec, ou un jour de crachin, un musée de Brest reste trop loin de Plougonvelin ; la limite de 25 km tient sous la pluie."""
    museum = idea(nom="Musée des Beaux-Arts de Brest", exterieur=0, **BEAUX_ARTS)
    for picto in (None, "drizzle", "sun"):
        assert pepite_service.evaluate(museum, DAY | {"points": PLOUGONVELIN, "weather_picto": picto}, NOW) is None
    far = idea(nom="Musée de Morlaix", exterieur=0, latitude=48.577, longitude=-3.828)   # à 70 km
    assert pepite_service.evaluate(far, DAY | {"points": PLOUGONVELIN, "weather_picto": "rain"}, NOW) is None


def test_the_kind_of_an_idea_is_read_in_its_name() -> None:
    """Le genre d'une pépite se lit dans son nom : églises et chapelles sont des édifices religieux (Plougonvelin, 15 novembre 2026)."""
    assert pepite_service.idea_kind(idea(nom="Église Sainte-Croix et sa façade du XVe siècle")) == "edifice_religieux"
    assert pepite_service.idea_kind(idea(nom="Chapelle Notre-Dame de Rocamadour")) == "edifice_religieux"
    assert pepite_service.idea_kind(idea(nom="Musée Mémoires 39-45")) == "musee"
    assert pepite_service.idea_kind(idea(id=5, nom="Fort de Bertheaume")) == "idee_5"


def test_galleries_and_exhibitions_have_their_kind() -> None:
    """Ti Arzoù, la Maison des Arts, est une galerie comme la galerie Morinay, et une exposition a son genre (Le Conquet, 29 novembre 2026)."""
    assert pepite_service.idea_kind(idea(nom="Ti Arzoù, la Maison des Arts")) == "atelier_galerie"
    assert pepite_service.idea_kind(idea(nom="Galerie d'art Bernard Morinay")) == "atelier_galerie"
    assert pepite_service.idea_kind(idea(nom="Exposition d'Aimé Chauvet à la Bouquinerie à l'Encre")) == "exposition"
    assert pepite_service.idea_kind(idea(nom="Musée des Beaux-Arts de Brest")) == "musee"


def test_under_the_rain_a_section_keeps_one_idea_of_each_kind() -> None:
    """Sous la pluie, une section ne garde que l'église la plus proche, pas deux (Sainte-Croix et Lamber, Plougonvelin, 15 novembre 2026)."""
    ideas = [idea(id=1, nom="Église Sainte-Croix"), idea(id=2, nom="Église Saint-Pierre-aux-Liens de Lamber"),
             idea(id=3, nom="Musée Mémoires 39-45"), idea(id=4, nom="Fort de Bertheaume"), idea(id=5, nom="Phare du Créac'h")]
    assert [i["id"] for i in pepite_service.one_per_kind(ideas)] == [1, 3, 4, 5]


def test_a_kind_already_proposed_in_the_section_is_not_taken_again() -> None:
    """Une église déjà proposée dans la section écarte les autres églises et chapelles des places qui restent."""
    ideas = [idea(id=2, nom="Chapelle de Lochrist"), idea(id=3, nom="Musée Mémoires 39-45")]
    assert [i["id"] for i in pepite_service.one_per_kind(ideas, {"edifice_religieux"})] == [3]


def test_on_a_rainy_day_vany_chooses_among_varied_ideas(monkeypatch) -> None:
    """Un jour de pluie, Vany ne reçoit qu'une église parmi les idées possibles, et le musée voisin (Plougonvelin, 15 novembre 2026)."""
    from agents import choose_pepites

    received = []

    def choose(day, pool, slots, already, program):
        received.extend(i["id"] for i in pool)
        return None

    candidates = [idea(id=1, nom="Église Sainte-Croix", exterieur=0), idea(id=2, nom="Église de Lamber", exterieur=0),
                  idea(id=3, nom="Musée Mémoires 39-45", exterieur=0)]
    monkeypatch.setattr(choose_pepites, "choose_pepites", choose)
    monkeypatch.setattr(pepite_service, "day_links", lambda cursor, trip_day_id: [])
    monkeypatch.setattr(pepite_service, "ids_used_elsewhere", lambda cursor, day: set())
    monkeypatch.setattr(pepite_service, "program_elsewhere", lambda cursor, day: [])
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day, radius_km=10: candidates)
    monkeypatch.setattr(pepite_service, "evaluate", lambda candidate, day: candidate | {"closeness": candidate["id"]})

    pepite_service._top_up(RecordingCursor(), dict(DAY, trip_day_id=7, weather_picto="rain"), set(), "saison")
    assert received == [1, 3]


@pytest.mark.parametrize("name", ["Pompe de la rue Poncelin", "Cadran solaire de la mairie",
                                  "Lavoir de Prat ar C'halvez", "Les trois lavoirs de Lauris",
                                  "Lavoir et cadran solaire de Lévignacq",
                                  "Lavoir de Kerludu (Poul Milin an Aod)"])
def test_minor_heritage_is_recognised_by_its_name(name) -> None:
    """La pompe, le cadran solaire et le lavoir du Conquet sont du petit patrimoine courant, même à plusieurs dans un nom."""
    assert pepite_service.is_minor_heritage(idea(nom=name, categorie="lieu", note=7))


@pytest.mark.parametrize("name", ["Vallon du Bilou : lavoir et corps de garde de Porsfeunteun",
                                  "Lavoir communal et vestiges du donjon", "Église Sainte-Croix",
                                  "Chapelle Saint-Haran, sa fontaine et son lavoir"])
def test_a_place_that_only_mentions_minor_heritage_stays(name) -> None:
    """Un lieu qui ne fait que citer un lavoir ou une croix reste proposé (le vallon du Bilou, au Conquet)."""
    assert not pepite_service.is_minor_heritage(idea(nom=name, categorie="lieu", note=7))


def test_a_viewpoint_or_a_remarkable_washhouse_stays() -> None:
    """La Croix du Nivolet (un point de vue) et les Lavoirs de la Garenne, à Vannes (notés 8), valent le détour seuls."""
    assert not pepite_service.is_minor_heritage(idea(nom="Croix du Nivolet", categorie="point_de_vue", note=7))
    assert not pepite_service.is_minor_heritage(idea(nom="Lavoirs de la Garenne", categorie="lieu", note=8))


@pytest.mark.parametrize("name", ["Croix hosannière de Moëze", "Puits à neige de Florentich", "Puits Salé"])
def test_a_well_or_a_cross_out_of_the_ordinary_stays(name) -> None:
    """Une croix hosannière, un puits à neige ou le Puits Salé de Lons-le-Saunier restent proposés (relecture du pilote de 100 lieux)."""
    assert not pepite_service.is_minor_heritage(idea(nom=name, categorie="lieu", note=7))


def test_vany_does_not_receive_minor_heritage_among_the_ideas(monkeypatch) -> None:
    """Au Conquet, Vany choisit sans la pompe, le cadran solaire ni le lavoir ; le vallon du Bilou lui est toujours soumis."""
    from agents import choose_pepites

    received = []

    def choose(day, pool, slots, already, program):
        received.extend(i["nom"] for i in pool)
        return None

    names = ["Pompe de la rue Poncelin", "Cadran solaire de la mairie", "Lavoir de Prat ar C'halvez",
             "Vallon du Bilou : lavoir et corps de garde de Porsfeunteun"]
    candidates = [idea(id=rank, nom=name, categorie="lieu", note=7) for rank, name in enumerate(names, start=1)]
    monkeypatch.setattr(choose_pepites, "choose_pepites", choose)
    monkeypatch.setattr(pepite_service, "day_links", lambda cursor, trip_day_id: [])
    monkeypatch.setattr(pepite_service, "ids_used_elsewhere", lambda cursor, day: set())
    monkeypatch.setattr(pepite_service, "program_elsewhere", lambda cursor, day: [])
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day, radius_km=10: candidates)
    monkeypatch.setattr(pepite_service, "evaluate", lambda candidate, day: candidate | {"closeness": candidate["id"]})

    pepite_service._top_up(RecordingCursor(), dict(DAY, trip_day_id=7), set(), "saison")
    assert received == names[3:]


def test_evaluate_rejects_far_or_ordinary_ideas() -> None:
    assert pepite_service.evaluate(idea(latitude=48.5), DAY, NOW) is None   # ~30 km
    assert pepite_service.evaluate(idea(note=5), DAY, NOW) is None


def test_without_forecast_an_outdoor_idea_is_to_be_checked_the_day_before() -> None:
    result = pepite_service.evaluate(idea(), DAY, NOW)
    assert result["meteo_a_verifier"] is True
    assert pepite_service.evaluate(idea(exterieur=0), DAY, NOW)["meteo_a_verifier"] is False


def test_the_closest_ideas_come_first_but_an_event_gets_a_head_start() -> None:
    near_place = pepite_service.closeness(idea(categorie="lieu"), distance=2)
    far_place = pepite_service.closeness(idea(categorie="lieu"), distance=6)
    event = pepite_service.closeness(idea(categorie="evenement"), distance=4)
    assert near_place < far_place
    assert event < near_place          # 4 km - 3 km d'avance


# Tracé GPX vers le nord : un point tous les 110 m environ, de (48.24, -4.55) à (48.25, -4.55).
TRACE = [(48.24 + i * 0.001, -4.55) for i in range(11)]


def test_a_place_within_400_m_of_a_trace_is_on_the_hike() -> None:
    assert pepite_service.trace_position(idea(latitude=48.245, longitude=-4.552), TRACE) == 5   # ~150 m
    assert pepite_service.trace_position(idea(latitude=48.245, longitude=-4.56), TRACE) is None  # ~740 m


def test_what_a_hike_of_the_stay_passes_by_is_not_a_pepite() -> None:
    assert pepite_service.evaluate(idea(), DAY | {"trip_traces": [TRACE]}, NOW) is None
    assert pepite_service.evaluate(idea(), DAY | {"trip_traces": []}, NOW) is not None
    # Un concert au bourg traversé par la rando reste une sortie à part entière.
    concert = idea(categorie="evenement", creneau="soiree", permanent=0, verified_at=NOW)
    assert pepite_service.evaluate(concert, DAY | {"trip_traces": [TRACE]}, NOW) is not None


def test_trail_tips_are_places_on_the_way_in_walking_order() -> None:
    end = idea(id=2, nom="Menhir", latitude=48.2495)
    start = idea(id=3, nom="Calvaire", categorie="lieu", latitude=48.2405)
    market = idea(id=4, nom="Marché", categorie="marche", latitude=48.245)   # pas un lieu à voir en passant
    far = idea(id=5, nom="Phare", longitude=-4.60)
    tips = pepite_service.trail_tips([end, market, far, start], TRACE)
    assert [tip["nom"] for tip in tips] == ["Calvaire", "Menhir"]


def test_minor_heritage_is_still_a_tip_along_a_hike() -> None:
    """Le lavoir de Prat ar C'halvez, qui n'est plus proposé seul, reste un conseil « En chemin » de la rando qui le longe."""
    washhouse = idea(nom="Lavoir de Prat ar C'halvez", categorie="lieu", note=7, latitude=48.2405)
    assert pepite_service.trail_tips([washhouse], TRACE) == [washhouse]


# --- Position d'une idée (locate) ------------------------------------------------

# Cas réel de Plougonvelin : l'agent avait placé le cinéma à 740 m, en mer.
DAUPHIN = {"name": "Le Dauphin", "latitude": 48.3460, "longitude": -4.7050}
PARKING = {"name": "Parking du cinéma Le Dauphin", "latitude": 48.3470, "longitude": -4.7060}


class FakeCursor:
    """Curseur qui renvoie les POI de la base ETL donnés au test."""
    def __init__(self, pois):
        self.pois = pois

    def execute(self, query, params=None):
        pass

    def fetchall(self):
        return self.pois


def test_names_are_compared_without_accents_or_punctuation() -> None:
    assert pepite_service.name_key("Cinéma « Le Dauphin » !") == "cinema le dauphin"


def test_a_curly_apostrophe_counts_as_a_straight_one() -> None:
    """Un nom donne la même clé avec une apostrophe droite ou courbe, dans un sens ou dans l'autre (« L‘Auberge »)."""
    assert pepite_service.name_key("L'Atelier") == "l atelier"
    assert pepite_service.name_key("L’Atelier") == "l atelier"
    assert pepite_service.name_key("L‘Atelier") == "l atelier"


def test_the_place_is_found_in_the_etl_base_by_its_name() -> None:
    poi = pepite_service.match_poi("Cinéma Le Dauphin", 48.346, -4.695, [PARKING, DAUPHIN])
    assert poi is DAUPHIN       # nom contenu dans celui du lieu, et plus court écart qu'un parking
    assert pepite_service.match_poi("Le Dauphin", 48.346, -4.695, [PARKING, DAUPHIN]) is DAUPHIN  # nom identique


def test_a_short_or_distant_name_is_not_enough() -> None:
    assert pepite_service.match_poi("Port", 48.346, -4.695, [{"name": "Port de Melon", "latitude": 48.346,
                                                              "longitude": -4.70}]) is None
    assert pepite_service.match_poi("Le Dauphin", 48.50, -4.695, [DAUPHIN]) is None   # à 17 km


def test_locate_prefers_the_etl_base_then_the_address(monkeypatch) -> None:
    cinema = {"nom": "Séance au cinéma", "lieu": "Cinéma Le Dauphin", "adresse": "2 boulevard de la Mer, Plougonvelin",
              "latitude": 48.346, "longitude": -4.695}
    pepite_service.locate(FakeCursor([DAUPHIN]), cinema)
    # « Le Dauphin » est seulement contenu dans « Cinéma Le Dauphin » : position à faire revoir par l'agent.
    assert (cinema["latitude"], cinema["longitude"], cinema["position_source"]) == (48.3460, -4.7050, "base_partiel")

    monkeypatch.setattr(pepite_service, "geocode_address_ban", lambda address, lat, lon: (48.3459, -4.7049))
    cinema |= {"latitude": 48.346, "longitude": -4.695}
    pepite_service.locate(FakeCursor([]), cinema)
    assert (cinema["latitude"], cinema["position_source"]) == (48.3459, "adresse")


def test_the_transaction_ends_before_the_address_site_is_asked(monkeypatch) -> None:
    """Le site des adresses, parfois lent, est interrogé transaction terminée : la lecture des lieux ne retient rien."""
    cursor = RecordingCursor()
    seen = []
    monkeypatch.setattr(pepite_service, "geocode_address_ban",
                        lambda address, lat, lon: seen.append(last_query_is_commit(cursor)))
    pepite_service.locate(cursor, {"nom": "Cinéma", "adresse": "2 boulevard de la Mer", "latitude": 48.346, "longitude": -4.695})
    assert seen == [True]


def test_without_base_nor_address_the_agent_estimate_is_kept_as_approximate(monkeypatch) -> None:
    monkeypatch.setattr(pepite_service, "geocode_address_ban", lambda address, lat, lon: None)
    beach = {"nom": "Plage de Trégana", "lieu": "Plage de Trégana", "adresse": None,
             "latitude": 48.35, "longitude": -4.63}
    pepite_service.locate(FakeCursor([]), beach)
    assert (beach["latitude"], beach["position_source"]) == (48.35, "agent")


def test_a_generic_poi_name_is_not_taken_for_a_precise_place() -> None:
    generic = {"name": "Point de vue", "latitude": 48.627, "longitude": -4.566}
    precise = {"name": "Pointe de Kastell Ac'h", "latitude": 48.6265, "longitude": -4.5665}
    assert pepite_service.match_poi("Point de vue de la pointe de Kastell Ac'h", 48.62, -4.56, [generic]) is None
    assert pepite_service.match_poi("Point de vue de la pointe de Kastell Ac'h", 48.62, -4.56,
                                    [generic, precise]) is precise
    assert pepite_service.match_poi("Lavoir", 48.62, -4.56, [{"name": "Lavoir", "latitude": 48.62,
                                                               "longitude": -4.56}]) is None



# --- Rattrapage ------------------------------------------------------------------

CITIES = [{"name": f"Ville {i}"} for i in range(10)]


def test_the_catch_up_skips_covered_towns_and_stops_at_the_limit() -> None:
    answers = iter(["couverte", "faite", "couverte", "faite", "faite"])
    report = pepite_service.run_catch_up(CITIES, lambda city: next(answers), limit=2)
    assert report == {"faites": 2, "echecs": 0, "arret": False}


def test_the_catch_up_stops_when_the_agent_no_longer_answers() -> None:
    # Quota épuisé à la 3e ville : trois échecs d'affilée, on n'essaie pas les 7 suivantes.
    tried = []
    def search(city):
        tried.append(city["name"])
        return "faite" if len(tried) <= 2 else "echec"
    report = pepite_service.run_catch_up(CITIES, search)
    assert report == {"faites": 2, "echecs": 3, "arret": True}
    assert len(tried) == 5


def test_the_catch_up_says_how_many_cities_are_left(caplog) -> None:
    answers = iter(["couverte", "faite", "echec"] + ["faite"] * 7)
    with caplog.at_level("INFO", logger="pepite_service"):
        pepite_service.run_catch_up(CITIES, lambda city: next(answers), limit=2)
    # Une ville couverte par une voisine n'est pas annoncée, mais elle compte dans ce qui reste.
    lines = [r.getMessage() for r in caplog.records if "rattrapage ville" in r.getMessage()]
    assert lines[0].startswith("[pépites] rattrapage ville 2/10 :") and lines[0].endswith("faite, reste au plus 8 ville(s)")
    assert "ville 3/10" in lines[1] and "en échec, reste au plus 7" in lines[1]


def test_an_isolated_failure_does_not_stop_the_catch_up() -> None:
    answers = iter(["echec", "faite", "echec", "echec", "faite"] + ["couverte"] * 5)
    report = pepite_service.run_catch_up(CITIES, lambda city: next(answers))
    assert report == {"faites": 2, "echecs": 3, "arret": False}


# --- Un jour sans spot (carte #231) : hébergée chez des amis à Plougonvelin ---

PLOUGONVELIN_DAY = {"trip_day_id": 40, "has_spot": False, "spot_name": None, "spot_latitude": None,
                    "spot_longitude": None, "city_name": "Plougonvelin", "city_latitude": 48.3407,
                    "city_longitude": -4.7186, "day_date": date(2026, 11, 15), "hike_duration_h": 0,
                    "hike_mongo_id": None, "weather_picto": None, "points": [(48.3407, -4.7186)]}


class FakeConnection:
    """Connexion à la base remplacée : rien n'est lu ni écrit."""
    def cursor(self, dictionary=False):
        return self

    def commit(self):
        pass

    def close(self):
        pass


def no_database(monkeypatch, day: dict) -> None:
    """Remplace la base : le jour donné est celui que lit le service."""
    monkeypatch.setattr(pepite_service.MySQLUtils, "connect", lambda: FakeConnection())
    monkeypatch.setattr(pepite_service.MySQLUtils, "disconnect", lambda connection: None)
    monkeypatch.setattr(pepite_service, "load_day_context", lambda cursor, plan_id, day_number: dict(day))


def test_without_a_spot_vany_relies_on_the_town_centre() -> None:
    """Sans spot, Vany se base sur le centre de la commune ; avec un spot, sur le spot."""
    assert pepite_service.reference_point(PLOUGONVELIN_DAY) == {
        "is_spot": False, "name": "Plougonvelin", "latitude": 48.3407, "longitude": -4.7186,
        "label": "autour du centre de Plougonvelin"}
    with_spot = PLOUGONVELIN_DAY | {"has_spot": True, "spot_name": "Parking de Bertheaume",
                                    "spot_latitude": 48.3436, "spot_longitude": -4.6936}
    assert pepite_service.reference_point(with_spot)["is_spot"] is True
    assert pepite_service.reference_point(with_spot)["name"] == "Parking de Bertheaume"


def test_without_a_spot_the_pepites_around_the_town_centre_are_shown(monkeypatch) -> None:
    """Sans spot, l'étape 5 montre les pépites proposées autour du centre, avec la même règle de distance."""
    saint_mathieu = idea(id=1, nom="Pointe Saint-Mathieu", latitude=48.3301, longitude=-4.7733, statut="proposee")
    morgat = idea(id=2, nom="Plage de Morgat", latitude=48.2250, longitude=-4.5000, statut="proposee")  # à 20 km
    no_database(monkeypatch, PLOUGONVELIN_DAY)
    monkeypatch.setattr(pepite_service, "day_links", lambda cursor, trip_day_id: [saint_mathieu, morgat])
    monkeypatch.setattr(pepite_service, "recent_search_exists", lambda cursor, day, mode: True)
    monkeypatch.setattr(pepite_service, "fetch_trail_tips", lambda cursor, mongo_id: [])

    state = pepite_service.get_day_state(9001, 1)
    assert state["state"] == "propositions"
    assert [i["nom"] for i in state["ideas"]] == ["Pointe Saint-Mathieu"]
    assert state["reference"]["name"] == "Plougonvelin"
    assert "Vany a cherché autour du centre de Plougonvelin." in state["intro"]


def test_without_a_spot_no_paid_search_is_run(monkeypatch) -> None:
    """Sans spot, le second temps propose ce que la recherche de la ville a trouvé, sans appeler l'agent."""
    def paid_search(*args, **kwargs):
        raise AssertionError("aucune recherche de l'agent pour un jour sans spot")

    no_database(monkeypatch, PLOUGONVELIN_DAY)
    top_ups = []
    monkeypatch.setattr(pepite_service, "_still_proposed", lambda cursor, day: set())
    monkeypatch.setattr(pepite_service, "_top_up",
                        lambda cursor, day, proposed, section: top_ups.append(section) or 3)
    monkeypatch.setattr(pepite_service, "missing_searches", lambda cursor, day: ["agenda", "lieux"])
    monkeypatch.setattr(pepite_service, "search_and_store", paid_search)

    pepite_service.complete_day(9001, 1)
    assert "saison" in top_ups and "sejour" in top_ups


def test_each_action_of_a_traveler_gets_its_own_passage_id():
    """Ville choisie puis spot choisi : chaque action du voyageur porte son identifiant de passage, que ses appels à Vany notent dans llm_calls."""
    import threading

    from agents.llm_service import passage_courant

    seen, done = [], threading.Event()

    def task(plan_id, day_number):
        seen.append(passage_courant())
        if len(seen) == 2:
            done.set()

    lock = threading.Lock()
    pepite_service._start_in_background(task, set(), lambda plan_id: lock, 15, 1)
    pepite_service._start_in_background(task, set(), lambda plan_id: lock, 15, 2)
    assert done.wait(5)
    assert all(passage_id and len(passage_id) == 32 for passage_id in seen)
    assert seen[0] != seen[1]


def test_a_pepite_found_or_found_again_is_noted_in_the_journal():
    """Une pépite trouvée est notée ajoutée, une pépite retrouvée est notée modifiée, sous la recherche qui l'a apportée."""
    from unittest.mock import MagicMock

    from agents.llm_service import mesure_passage

    idea = {"nom": "Phare du Créac'h", "categorie": "site", "description": "…", "latitude": 48.46, "longitude": -5.13,
            "creneau": "journee", "exterieur": 1, "permanent": 1, "note": 4}
    cursor = MagicMock()
    cursor.lastrowid = 41
    with mesure_passage("p1"):
        pepite_service.save_pepite(cursor, dict(idea), [], 9, "modele", part="lieux")
        pepite_service.save_pepite(cursor, dict(idea), [{**idea, "id": 41, "position_source": None}], 9, "modele",
                                   part="agenda")
    noted = [call.args[1] for call in cursor.execute.call_args_list if "passage_items" in call.args[0]]
    assert [row[:5] for row in noted] == [("p1", "pepite", 41, "ajout", "lieux"), ("p1", "pepite", 41, "modification", "agenda")]


def test_a_position_found_by_the_agent_is_noted_in_the_journal(monkeypatch):
    """La position d'une pépite retrouvée par l'agent est notée dans le journal du passage, partie « position »."""
    from unittest.mock import MagicMock

    from agents import locate_pepites
    from agents.llm_service import mesure_passage

    monkeypatch.setattr(locate_pepites, "locate_places", lambda places: {41: (48.46, -5.13, "https://exemple.fr")})
    cursor = MagicMock()
    with mesure_passage("p1"):
        assert pepite_service.relocate(cursor, [{"id": 41}, {"id": 42}]) == 1
    noted = [call.args[1] for call in cursor.execute.call_args_list if "passage_items" in call.args[0]]
    assert [row[:5] for row in noted] == [("p1", "pepite", 41, "modification", "position")]


# =============================================================================
# La transaction se termine avant chaque appel de Vany (issue #296)
# =============================================================================

class RecordingCursor:
    """Curseur qui note les requêtes reçues, pour savoir si la transaction était terminée au moment de l'appel."""
    def __init__(self):
        self.queries = []
        self.lastrowid = 1

    def execute(self, query, params=None):
        self.queries.append(query)

    def fetchall(self):
        return []

    def fetchone(self):
        return None


def last_query_is_commit(cursor: RecordingCursor) -> bool:
    """La dernière requête envoyée avant l'appel de l'agent termine-t-elle la transaction ?"""
    return bool(cursor.queries) and cursor.queries[-1] == "COMMIT"


def test_the_transaction_ends_before_a_zone_search(monkeypatch) -> None:
    """Une recherche de Vany (agenda ou lieux) commence transaction terminée : un ajout de colonne n'attend pas ses minutes de recherche (20 novembre 2026, trip_plans)."""
    from agents import find_pepites

    cursor = RecordingCursor()
    seen = []

    def search_agenda(day, known_names):
        seen.append(last_query_is_commit(cursor))
        return [], "modele", 1

    monkeypatch.setattr(find_pepites, "search_agenda", search_agenda)
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day: cursor.execute("SELECT pepites") or [])
    monkeypatch.setattr(pepite_service, "record_search", lambda *args: None)

    assert pepite_service.search_and_store(cursor, dict(DAY), "agenda") == 0
    assert seen == [True]


def test_an_incomplete_setting_is_a_search_without_an_answer(monkeypatch) -> None:
    """Un réglage du .env incomplet compte comme un agent sans réponse : le voyageur voit la pause de Vany, pas « rien trouvé »."""
    from agents import find_pepites
    from agents.llm_config import LLMConfigError

    def search_agenda(day, known_names):
        raise LLMConfigError("LLM_MODEL_PERPLEXITY manque dans le .env")

    monkeypatch.setattr(find_pepites, "search_agenda", search_agenda)
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day: [])
    assert pepite_service.search_and_store(RecordingCursor(), dict(DAY), "agenda") is None


def test_the_transaction_ends_before_vany_chooses(monkeypatch) -> None:
    """Le choix des pépites du jour par Vany commence transaction terminée, après la lecture des idées possibles."""
    from agents import choose_pepites

    cursor = RecordingCursor()
    seen = []

    def choose(day, pool, slots, already, program):
        seen.append(last_query_is_commit(cursor))
        return None   # Vany ne répond pas : le code prend les plus proches

    monkeypatch.setattr(choose_pepites, "choose_pepites", choose)
    monkeypatch.setattr(pepite_service, "day_links", lambda cursor, trip_day_id: cursor.execute("SELECT liens") or [])
    monkeypatch.setattr(pepite_service, "ids_used_elsewhere", lambda cursor, day: set())
    monkeypatch.setattr(pepite_service, "program_elsewhere", lambda cursor, day: [])
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day, radius_km=10: [idea()])
    monkeypatch.setattr(pepite_service, "evaluate", lambda candidate, day: candidate | {"closeness": 1})
    monkeypatch.setattr(pepite_service, "pepite_section", lambda candidate: "saison")

    pepite_service._top_up(cursor, dict(DAY, trip_day_id=7), set(), "saison")
    assert seen == [True]
    assert "INSERT INTO trip_day_pepites" in cursor.queries[-1]   # la proposition est bien écrite après l'appel


def test_the_transaction_ends_before_positions_are_looked_up(monkeypatch) -> None:
    """La recherche des positions par l'agent (pages web, tout un lot) commence transaction terminée."""
    from agents import locate_pepites

    cursor = RecordingCursor()
    cursor.execute("SELECT lieux à recaler")
    seen = []

    def locate_places(places):
        seen.append(last_query_is_commit(cursor))
        return {}

    monkeypatch.setattr(locate_pepites, "locate_places", locate_places)
    assert pepite_service.relocate(cursor, [{"id": 41}]) == 0
    assert seen == [True]


def test_ideas_cancelled_for_deadlock_are_saved_again_without_a_new_search(monkeypatch) -> None:
    """Les idées de Vany, annulées par MySQL pendant qu'une autre étape écrit, sont réenregistrées sans relancer (ni repayer) la recherche."""
    import mysql.connector
    from agents import find_pepites
    from utils import db_utils

    cursor = RecordingCursor()
    searches, saved = [], []
    deadlocks = [mysql.connector.errors.InternalError(msg="Deadlock found", errno=1213)]

    def search_agenda(day, known_names):
        searches.append(1)
        return [{"nom": "Fest-noz du port"}], "modele", 1

    def save_pepite(cursor, idea, existing, version, model, part):
        saved.append(idea["nom"])
        if deadlocks:
            raise deadlocks.pop()

    monkeypatch.setattr(find_pepites, "search_agenda", search_agenda)
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day: [])
    monkeypatch.setattr(pepite_service, "locate", lambda cursor, idea: None)
    monkeypatch.setattr(pepite_service, "save_pepite", save_pepite)
    monkeypatch.setattr(pepite_service, "record_search", lambda *args: None)
    monkeypatch.setattr(db_utils.time, "sleep", lambda seconds: None)

    assert pepite_service.search_and_store(cursor, dict(DAY), "agenda") == 1
    assert searches == [1]
    assert saved == ["Fest-noz du port", "Fest-noz du port"]
    assert cursor.queries[-1] == "COMMIT"


def test_ideas_saved_without_the_lock_survive_a_deadlock(monkeypatch) -> None:
    """Le verrou n'est jamais venu : les idées payées s'enregistrent sans lui, même si MySQL annule le premier essai."""
    import mysql.connector
    from utils import db_utils

    cursor = RecordingCursor()
    saved = []
    deadlocks = [mysql.connector.errors.InternalError(msg="Deadlock found", errno=1213)]

    def busy(label, wait_s):
        """Une autre étape garde le verrou trop longtemps."""
        raise db_utils.WriteLockTimeout(f"verrou d'écriture : {wait_s} s d'attente")

    def save():
        """L'écriture des idées, annulée une fois par MySQL."""
        saved.append("Fest-noz du port")
        if deadlocks:
            raise deadlocks.pop()

    monkeypatch.setattr(db_utils.MySQLUtils, "write_lock", staticmethod(busy))
    monkeypatch.setattr(db_utils.time, "sleep", lambda seconds: None)
    pepite_service._save_even_if_busy(cursor, save, "les pépites du Conquet")
    assert len(saved) == 2
    assert cursor.queries == ["COMMIT"]


class PepitesTable(RecordingCursor):
    """Curseur qui garde en mémoire les pépites insérées, comme la table pepites, pour les relire ensuite."""
    def __init__(self):
        super().__init__()
        self.rows = []

    def execute(self, query, params=None):
        super().execute(query, params)
        if "INSERT INTO pepites" in query:
            # Dans l'ordre des valeurs de save_pepite : nom, categorie, …, lieu (5), latitude (7), longitude (8), position_source (9).
            self.rows.append({"id": len(self.rows) + 1, "nom": params[0], "categorie": params[1], "lieu": params[5],
                              "latitude": params[7], "longitude": params[8], "position_source": params[9]})


def new_place(nom: str, latitude: float, longitude: float) -> dict:
    """Un lieu tel que Vany le renvoie, avant son enregistrement."""
    return {"nom": nom, "categorie": "lieu", "description": "", "latitude": latitude, "longitude": longitude,
            "creneau": "libre", "exterieur": 1, "permanent": 1, "note": 8}


def use_pepites_table(monkeypatch, table: PepitesTable) -> None:
    """Fait lire à find_candidates les pépites de `table`, sans recaler leur position."""
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day: list(table.rows))
    monkeypatch.setattr(pepite_service, "locate", lambda cursor, idea: None)
    monkeypatch.setattr(pepite_service, "record_search", lambda *args: None)


def test_a_place_written_by_a_neighbour_search_during_ours_is_saved_once(monkeypatch) -> None:
    """La Tour de Moricq, écrite par la recherche d'une ville voisine pendant que Vany cherchait pour la nôtre, n'est enregistrée qu'une fois (×4 en base, 29 novembre 2026)."""
    from agents import discover_places

    table = PepitesTable()
    use_pepites_table(monkeypatch, table)
    neighbour = {"city_name": "Angles", "points": [(46.40, -1.40)]}

    def search_places(day, known_names):
        # Pendant notre recherche, celle de la ville voisine enregistre le même lieu, 1 km plus loin.
        pepite_service._save_ideas(table, neighbour, "lieux", [new_place("Tour de Moricq", 46.405, -1.41)], 1, "modele", None)
        return [new_place("Tour de Moricq", 46.40, -1.40)], "modele", 1

    monkeypatch.setattr(discover_places, "search_places", search_places)
    pepite_service.search_and_store(table, {"city_name": "Saint-Benoist-sur-Mer", "points": [(46.42, -1.34)]}, "lieux")
    assert [row["nom"] for row in table.rows] == ["Tour de Moricq"]


def test_a_place_given_twice_in_one_answer_is_saved_once(monkeypatch) -> None:
    """Un lieu que Vany donne deux fois dans la même réponse n'est enregistré qu'une fois."""
    table = PepitesTable()
    use_pepites_table(monkeypatch, table)
    ideas = [new_place("Dolmen de la Frébouchère", 46.48, -1.38), new_place("Dolmen de la Frébouchère", 46.49, -1.38)]
    pepite_service._save_ideas(table, {"points": [(46.48, -1.38)]}, "lieux", ideas, 1, "modele", None)
    assert len(table.rows) == 1


# --- L'encadré « Vany cherche… » sous « Pendant ton séjour » (issue #421) ---

def expo(id: int, nom: str) -> dict:
    """Une idée du séjour (pas permanente), ouverte le 15 novembre à Plougonvelin."""
    return idea(id=id, nom=nom, latitude=48.3410, longitude=-4.7190, permanent=0, statut="proposee",
                date_debut=date(2026, 11, 1), date_fin=date(2026, 11, 30), verified_at=datetime.now())


def day_state_with(monkeypatch, links: list, searching: bool) -> dict:
    """L'état de l'étape 5 pour le jour de Plougonvelin, avec ces idées et une recherche en cours ou non."""
    no_database(monkeypatch, PLOUGONVELIN_DAY)
    monkeypatch.setattr(pepite_service, "day_links", lambda cursor, trip_day_id: links)
    monkeypatch.setattr(pepite_service, "recent_search_exists", lambda cursor, day, mode: True)
    monkeypatch.setattr(pepite_service, "fetch_trail_tips", lambda cursor, mongo_id: [])
    monkeypatch.setattr(pepite_service, "_completing", {(9001, 1)} if searching else set())
    return pepite_service.get_day_state(9001, 1)


def test_full_sejour_section_hides_the_searching_box(monkeypatch) -> None:
    """Section du séjour pleine pendant une recherche : plus d'encadré « Vany cherche… » (cas réel du 29 novembre)."""
    state = day_state_with(monkeypatch, [expo(1, "Exposition photo"), expo(2, "Galerie du port")], searching=True)
    assert [i["section"] for i in state["ideas"]] == ["sejour", "sejour"]
    assert state["agenda_pending"] is True
    assert state["sejour_pending"] is False


def test_sejour_section_with_room_shows_the_searching_box(monkeypatch) -> None:
    """Une place libre dans la section du séjour pendant une recherche : l'encadré « Vany cherche… » reste."""
    state = day_state_with(monkeypatch, [expo(1, "Exposition photo")], searching=True)
    assert state["sejour_pending"] is True


def test_no_search_running_hides_the_searching_box(monkeypatch) -> None:
    """Aucune recherche en cours : pas d'encadré, même si la section du séjour a de la place."""
    state = day_state_with(monkeypatch, [expo(1, "Exposition photo")], searching=False)
    assert state["agenda_pending"] is False
    assert state["sejour_pending"] is False


# --- Vany en pause : budget du jour épuisé ou agent sans réponse (issue #198) ---

SPENT = "plafond du jour épuisé : 3.00 € dépensés sur 3.00 € (chaînes et Vany) ; Vany reprend demain"


def test_a_spent_budget_launches_no_search_and_pauses_the_day(monkeypatch) -> None:
    """Budget du jour épuisé : Vany ne lance pas de recherche, et le jour est noté en pause."""
    def paid_search(*args, **kwargs):
        raise AssertionError("aucune recherche de l'agent quand le budget est épuisé")

    monkeypatch.setattr(pepite_service.budget_service, "vany_block", lambda: SPENT)
    monkeypatch.setattr(pepite_service, "search_and_store", paid_search)
    pepite_service.trip_search(None, PLOUGONVELIN_DAY, "agenda")
    assert pepite_service.is_paused(40)


def test_an_agent_without_answer_pauses_the_day(monkeypatch) -> None:
    """L'agent ne répond pas (quota, délai, panne) : le jour est noté en pause, comme pour un budget épuisé (analyse du 16 novembre 2026)."""
    monkeypatch.setattr(pepite_service, "search_and_store", lambda cursor, day, mode, trip_day_id=None: None)
    pepite_service.trip_search(None, PLOUGONVELIN_DAY, "agenda")
    assert pepite_service.is_paused(40)


def test_a_search_that_succeeds_lifts_the_pause(monkeypatch) -> None:
    """Une recherche réussie le lendemain retire la pause du jour : Vany a pu chercher."""
    pepite_service._paused_days.add(40)
    monkeypatch.setattr(pepite_service, "search_and_store", lambda cursor, day, mode, trip_day_id=None: 2)
    pepite_service.trip_search(None, PLOUGONVELIN_DAY, "agenda")
    assert not pepite_service.is_paused(40)


def test_a_trip_search_for_places_is_measured_for_the_trip(monkeypatch) -> None:
    """La recherche des lieux lancée par un voyage est notée au nom de ce voyage dans llm_calls (4 appels restés sans voyage ni ville en novembre 2026)."""
    from agents import llm_service
    seen = []
    monkeypatch.setattr(pepite_service.budget_service, "vany_block", lambda: None)
    monkeypatch.setattr(pepite_service, "search_and_store",
                        lambda cursor, day, mode, trip_day_id=None: seen.append(llm_service._current_object.get()) or 1)
    pepite_service.trip_search(None, PLOUGONVELIN_DAY | {"plan_id": 371}, "lieux")
    assert seen == [("plan", 371)]


def test_without_any_idea_a_paused_day_says_vany_cannot_search(monkeypatch) -> None:
    """Sans idée et en pause, l'étape 5 reçoit l'état « pause », et non « Pas d'idée de Vany pour cette journée »."""
    pepite_service._paused_days.add(40)
    state = day_state_with(monkeypatch, [], searching=False)
    assert state["state"] == "pause"


def test_a_paused_day_keeps_the_ideas_already_found(monkeypatch) -> None:
    """En pause, les idées déjà trouvées restent affichées, et l'encadré « Vany cherche… » laisse la place au message de pause."""
    pepite_service._paused_days.add(40)
    state = day_state_with(monkeypatch, [expo(1, "Exposition photo")], searching=False)
    assert state["state"] == "propositions" and [i["nom"] for i in state["ideas"]] == ["Exposition photo"]
    assert state["vany_pause"] is True and state["sejour_pending"] is False


def test_a_day_not_paused_has_no_pause_message(monkeypatch) -> None:
    """Un jour où Vany a pu chercher n'affiche pas le message de pause."""
    state = day_state_with(monkeypatch, [expo(1, "Exposition photo")], searching=False)
    assert state["vany_pause"] is False


def test_a_spent_budget_skips_the_choice_of_vany(monkeypatch) -> None:
    """Budget épuisé : Vany ne choisit pas parmi les idées possibles, le code prend les plus proches sans appel payant."""
    from agents import choose_pepites

    def paid_choice(*args, **kwargs):
        raise AssertionError("aucun choix de Vany quand le budget est épuisé")

    monkeypatch.setattr(pepite_service.budget_service, "vany_block", lambda: SPENT)
    monkeypatch.setattr(choose_pepites, "choose_pepites", paid_choice)
    saint_mathieu = idea(id=1, nom="Pointe Saint-Mathieu", latitude=48.3301, longitude=-4.7733)
    monkeypatch.setattr(pepite_service, "day_links", lambda cursor, trip_day_id: [])
    monkeypatch.setattr(pepite_service, "ids_used_elsewhere", lambda cursor, day: set())
    monkeypatch.setattr(pepite_service, "program_elsewhere", lambda cursor, day: [])
    monkeypatch.setattr(pepite_service, "find_candidates", lambda cursor, day, radius: [saint_mathieu])
    monkeypatch.setattr(pepite_service.MySQLUtils, "end_transaction", lambda cursor: None)
    proposed = set()
    pepite_service._top_up(RecordingCursor(), dict(PLOUGONVELIN_DAY), proposed, "saison")
    assert proposed == {1}


def test_an_idea_with_a_tag_in_its_name_is_not_kept():
    """Une idée de Vany dont le nom porte une balise n'est pas enregistrée : checked_idea rend None (issue #190)."""
    assert pepite_service.checked_idea({"nom": "<script>x</script>", "description": "Concert"}) is None


def test_an_idea_keeps_its_name_and_loses_its_bad_source():
    """« Fest-noz à L'Escale » garde son nom ; une source javascript: est retirée, la vraie reste."""
    idea = {"nom": "Fest-noz à L'Escale", "description": "Danses bretonnes.",
            "sources": ["https://www.ot-leconquet.fr/agenda", "javascript:alert(1)"]}
    checked = pepite_service.checked_idea(idea)
    assert checked["nom"] == "Fest-noz à L'Escale"
    assert checked["sources"] == ["https://www.ot-leconquet.fr/agenda"]


def test_a_zone_searched_with_version_10_of_the_places_stays_covered(monkeypatch) -> None:
    """Une zone dont les lieux ont été cherchés en version 10 n'est pas cherchée de nouveau en version 11, qui rend seulement l'agent plus exigeant (226 zones, environ 230 $ évités)."""
    from agents.discover_places import PLACES_PROMPT_VERSION

    # La base simulée : une recherche des lieux en version 10, une recherche d'agenda à jour.
    def search_done(cursor, day, mode, version):
        return version <= (10 if mode == "lieux" else 99)
    monkeypatch.setattr(pepite_service, "recent_search_exists", search_done)
    assert PLACES_PROMPT_VERSION > 10
    assert pepite_service.missing_searches(None, DAY) == []
