"""Tests des fonctions pures du carnet de voyage (backend/services/pdf_service.py).

Le rendu complet (render_trip_pdf_html) n'est pas testé ici : il dépend de MongoDB
(tracés GPX) et des tuiles OpenStreetMap. On couvre le formatage français, les
textes composés à partir des données du séjour et le balisage des descriptifs.
"""
import services.pdf_service as pdf_service
from services.pdf_service import (
    AI_NOTICE,
    MAP_CREDIT_HTML,
    _closing_section,
    _cover_section,
    _day_date_label,
    _day_section,
    _hike_map_html,
    _map_section,
    _pepite_section,
    _cover_subtitle,
    _fr_int,
    _fr_measure,
    _fr_number,
    _highlight_brackets,
    _hike_section,
    _long_date,
    _stay_dates_label,
    _step_item,
    _trail_tips_section,
    _trip_totals,
    vany_note,
)
from datetime import date, datetime


# --- Formatage français ---

def test_fr_number_virgule_et_milliers_insecables() -> None:
    assert _fr_number(3.0, 1) == "3,0"
    # Note p4n arrondie à une décimale pour l'affichage
    assert _fr_number(4.38, 1) == "4,4"
    # Milliers séparés par une espace insécable (U+00A0), pour ne pas couper "1 072 m"
    assert _fr_number(1072) == "1 072"


def test_fr_int_arrondit() -> None:
    assert _fr_int(363.0) == "363"
    assert _fr_int(None) == ""


def test_fr_measure_garde_une_decimale_utile() -> None:
    # Une mesure entière ne s'affiche pas "13,0"...
    assert _fr_measure(13.0) == "13"
    # ... mais la décimale est conservée quand elle existe
    assert _fr_measure(13.5) == "13,5"


def test_long_date_en_francais() -> None:
    assert _long_date(date(2026, 7, 15)) == "mercredi 15 juillet 2026"
    # La date d'édition du carnet se passe du jour de la semaine
    assert _long_date(date(2026, 7, 15), weekday=False) == "15 juillet 2026"


def test_first_day_of_the_month_is_written_1er() -> None:
    """Le premier du mois s'écrit « 1er » en haut d'une page de jour et dans « Établi le … » ; le 2, le 11 et le 21 ne changent pas."""
    assert _day_date_label(date(2027, 1, 1), 1) == "vendredi 1er janvier 2027"
    assert _long_date(date(2027, 1, 1), weekday=False) == "1er janvier 2027"
    assert _long_date(date(2027, 1, 2), weekday=False) == "2 janvier 2027"
    assert _long_date(date(2027, 1, 11), weekday=False) == "11 janvier 2027"
    assert _long_date(date(2027, 1, 21), weekday=False) == "21 janvier 2027"


# --- Descriptifs d'étape ---

def test_highlight_brackets_distingue_avertissements_et_notes() -> None:
    html = _highlight_brackets("Suivre la route sur 175 m [prudence !] puis [fontaine].")
    assert '<span class="step__caution">[prudence !]</span>' in html
    assert '<span class="step__note">[fontaine]</span>' in html


def test_highlight_brackets_laisse_le_texte_sans_crochets_intact() -> None:
    assert _highlight_brackets("Prendre à gauche.") == "Prendre à gauche."


def test_step_shows_a_coded_chevron_as_text() -> None:
    """Dans l'itinéraire pas à pas, un « > » écrit en code HTML s'affiche « > » (cas réel : la rando n° 751)."""
    # Dans la page du carnet, « &gt; » (échappé une seule fois) se lit « > » ; « &amp;gt; » se lirait « &gt; ».
    for description in ("Suivre le GR [O&gt; vue sur le lac]", "Suivre le GR [O> vue sur le lac]"):
        html = _step_item(1, {"desc": description})
        assert '<span class="step__note">[O&gt; vue sur le lac]</span>' in html


# --- Totaux et couverture ---

def test_trip_totals_additionne_les_jours() -> None:
    totals = _trip_totals([
        {"hike_id": 1, "distance_km": 13.0, "elevation_gain_m": 363, "spot_id": 5},
        {"hike_id": 2, "distance_km": 26.0, "elevation_gain_m": 709, "spot_id": 6},
        # Journée détente sans rando ni spot : comptée en jours seulement
        {"hike_id": None, "distance_km": None, "elevation_gain_m": None, "spot_id": None},
    ])
    assert totals == {"days": 3, "distance_km": 39.0, "elevation_m": 1072, "nights": 2, "hikes": 2}


def test_cover_subtitle_situe_le_sejour() -> None:
    plan = {"city_name": "Telgruc-sur-Mer", "city_department": "Finistère", "city_region": "Bretagne"}
    totals = {"days": 2, "hikes": 2, "nights": 2}
    subtitle = _cover_subtitle(plan, totals)
    assert subtitle == ("2 jours en van autour de Telgruc-sur-Mer - Finistère, Bretagne. "
                        "2 randonnées, 2 spots pour la nuit et les services utiles à proximité.")


def test_cover_subtitle_sans_departement_ni_region() -> None:
    subtitle = _cover_subtitle({"city_name": "Brest"}, {"days": 1, "hikes": 1, "nights": 0})
    assert subtitle == "1 jour en van autour de Brest. 1 randonnée et les services utiles à proximité."


# --- Dates du séjour sur la couverture ---

def _stay_days(count: int) -> list[dict]:
    """Les jours 1 à `count` d'un séjour, réduits à leur numéro : c'est tout ce que lisent les dates."""
    return [{"day_number": number} for number in range(1, count + 1)]


def test_stay_dates_of_several_days_name_the_month_once() -> None:
    """Un séjour de plusieurs jours dans le même mois s'écrit « Du 23 au 26 décembre 2026 »."""
    assert _stay_dates_label(date(2026, 12, 23), _stay_days(4)) == "Du 23 au 26 décembre 2026"


def test_stay_dates_of_a_single_day_show_one_date() -> None:
    """Un séjour d'un seul jour n'affiche qu'une date."""
    assert _stay_dates_label(date(2026, 12, 23), _stay_days(1)) == "Le 23 décembre 2026"


def test_stay_dates_over_two_months_are_written_in_full() -> None:
    """Un séjour à cheval sur deux mois affiche les deux dates en entier."""
    assert _stay_dates_label(date(2026, 7, 30), _stay_days(4)) == "Du 30 juillet 2026 au 2 août 2026"


def test_stay_dates_over_two_years_are_written_in_full() -> None:
    """Un séjour qui passe le nouvel an affiche les deux dates en entier, chacune avec son année."""
    assert _stay_dates_label(date(2026, 12, 30), _stay_days(4)) == "Du 30 décembre 2026 au 2 janvier 2027"


def test_stay_dates_write_1er_for_the_first_of_the_month() -> None:
    """La couverture écrit « 1er » dans la forme courte, dans la forme longue et pour un séjour d'un seul jour."""
    assert _stay_dates_label(date(2027, 5, 1), _stay_days(4)) == "Du 1er au 4 mai 2027"
    assert _stay_dates_label(date(2026, 12, 30), _stay_days(3)) == "Du 30 décembre 2026 au 1er janvier 2027"
    assert _stay_dates_label(date(2027, 5, 1), _stay_days(1)) == "Le 1er mai 2027"


def test_stay_dates_name_a_weekend() -> None:
    """Un samedi et un dimanche s'annoncent « Week-end du … », même à cheval sur deux mois."""
    assert _stay_dates_label(date(2026, 12, 19), _stay_days(2)) == "Week-end du 19 au 20 décembre 2026"
    assert _stay_dates_label(date(2027, 7, 31), _stay_days(2)) == "Week-end du 31 juillet 2027 au 1er août 2027"


def test_stay_dates_name_a_long_weekend() -> None:
    """Trois jours, du vendredi au dimanche ou du samedi au lundi, s'annoncent « Long week-end du … »."""
    assert _stay_dates_label(date(2026, 12, 18), _stay_days(3)) == "Long week-end du 18 au 20 décembre 2026"
    assert _stay_dates_label(date(2026, 12, 19), _stay_days(3)) == "Long week-end du 19 au 21 décembre 2026"


def test_stay_dates_do_not_call_other_stays_a_weekend() -> None:
    """Deux jours en semaine, un vendredi et un samedi, un samedi seul ou une semaine entière ne sont pas un week-end."""
    assert _stay_dates_label(date(2026, 12, 15), _stay_days(2)) == "Du 15 au 16 décembre 2026"
    assert _stay_dates_label(date(2026, 12, 18), _stay_days(2)) == "Du 18 au 19 décembre 2026"
    assert _stay_dates_label(date(2026, 12, 19), _stay_days(1)) == "Le 19 décembre 2026"
    assert _stay_dates_label(date(2026, 12, 19), _stay_days(7)) == "Du 19 au 25 décembre 2026"


def test_cover_without_start_date_has_no_dates_line(monkeypatch) -> None:
    """Sans date de départ, la couverture n'a pas de ligne de dates, même vide."""
    monkeypatch.setattr(pdf_service, "render_overview_map_png", lambda days, width, height: None)
    days = _stay_days(2)
    html = _cover_section({"city_name": "Brest", "start_date": None}, days, _trip_totals(days))
    assert "Brest" in html
    assert "hero__dates" not in html


def test_cover_dates_match_the_day_pages(monkeypatch) -> None:
    """La couverture affiche, sous la ville, les dates des pages du premier et du dernier jour."""
    monkeypatch.setattr(pdf_service, "render_overview_map_png", lambda days, width, height: None)
    start, days = date(2026, 12, 30), _stay_days(4)
    html = _cover_section({"city_name": "Brest", "start_date": start}, days, _trip_totals(days))
    assert html.index("Brest") < html.index("Du 30 décembre 2026 au 2 janvier 2027")
    assert _day_date_label(start, 1) == "mercredi 30 décembre 2026"
    assert _day_date_label(start, 4) == "samedi 2 janvier 2027"


# --- Le mot de Vany ---

def test_vany_note_conseille_les_marees_au_bord_de_mer() -> None:
    days = [{"hike_name": "Sentier des falaises", "difficulte": "Facile", "city_department": "Finistère"}]
    note = vany_note({"city_name": "Crozon"}, days, {"days": 1, "elevation_m": 120})
    assert note["title"] == "Bonne route autour de Crozon !"
    assert "marée" in note["text"]


def test_vany_note_has_no_tide_advice_far_from_the_sea() -> None:
    """Loin de la mer, Vany ne parle pas des marées, même si un texte cite une falaise, une plage de lac ou « de l'autre côté » (cas réel : la rando n° 1622, à Léotoing)."""
    for department, text in (("Haute-Loire", "De l’autre côté de la vallée"), ("Drôme", "Au pied des falaises"),
                             ("Haute-Savoie", "La Mer de Glace et la plage du lac"), (None, "Une plage")):
        days = [{"hike_name": "Boucle", "hike_description": text, "city_department": department}]
        assert "marée" not in vany_note({"city_name": "Ici"}, days, {"days": 1, "elevation_m": 80})["text"]


def test_vany_note_needs_a_whole_word_of_the_sea() -> None:
    """Dans un département côtier mais dans les terres, « côté », « sportif » ou « portes » ne déclenchent pas le conseil sur les marées."""
    days = [{"hike_name": "Parcours sportif", "hike_description": "De l'autre côté des portes du bourg.",
             "city_department": "Finistère"}]
    assert "marée" not in vany_note({"city_name": "Carhaix"}, days, {"days": 1, "elevation_m": 80})["text"]


def test_vany_note_knows_the_seaside_words_of_the_coast() -> None:
    """Une pointe, une rade ou une ville « sur-Mer » suffit pour le conseil sur les marées (cas réels : la pointe du Diable à Plouzané, Banyuls-sur-Mer)."""
    for day in ({"city_name": "Plouzané", "hike_name": "La pointe du Diable", "city_department": "Finistère"},
                {"city_name": "Banyuls-sur-Mer", "hike_name": "La Salette", "city_department": "Pyrénées-Orientales"}):
        assert "marée" in vany_note({"city_name": day["city_name"]}, [day], {"days": 1, "elevation_m": 80})["text"]


def test_vany_note_starts_with_a_capital_letter() -> None:
    """Le mot de Vany commence par une majuscule, même quand son premier conseil porte sur la montée."""
    note = vany_note({"city_name": "Crest"}, [{"hike_name": "Boucle"}], {"days": 1, "elevation_m": 1072})
    assert note["text"].startswith("Garde de l'eau")


def test_vany_note_reads_the_place_of_each_day() -> None:
    """Un séjour qui commence dans les terres et finit au bord de la mer reçoit le conseil sur les marées."""
    days = [{"hike_name": "Boucle du bourg", "city_department": "Drôme"},
            {"spot_name": "Aire du port", "city_department": "Vendée"}]
    assert "marée" in vany_note({"city_name": "Crest"}, days, {"days": 2, "elevation_m": 80})["text"]


def test_vany_note_enchaine_plusieurs_conseils() -> None:
    days = [
        {"hike_name": "Tour de la plage", "difficulte": "Difficile", "city_department": "Finistère"},
        {"hike_name": "Ménez-Hom", "difficulte": "Moyen"},
    ]
    note = vany_note({"city_name": "Telgruc-sur-Mer"}, days, {"days": 2, "elevation_m": 1072})
    # Trois conseils réunis en une phrase : "A, B et C"
    assert "marée" in note["text"]
    assert "1 072 m de montée" in note["text"]
    assert " et pars de bonne heure" in note["text"]


def test_vany_note_repli_quand_rien_ne_se_distingue() -> None:
    days = [{"hike_name": "Boucle du bourg", "difficulte": "Facile"}]
    note = vany_note({"city_name": "Rennes"}, days, {"days": 1, "elevation_m": 80})
    assert "flâner" in note["text"]
    assert note["text"].endswith("On se retrouve sur RandoVanGo pour le prochain voyage.")


def test_pepite_card_asks_to_confirm_only_what_is_scheduled() -> None:
    market = {"nom": "Marché de Plougonvelin", "horaires": "Dimanche matin", "jours_semaine": [6],
              "date_debut": None, "heure_debut": None, "sources": [], "verified_at": datetime(2026, 10, 30)}
    assert "confirmer la veille" not in _pepite_section({"pepites": [market]})
    concert = market | {"nom": "Concert", "date_debut": date(2026, 10, 31)}
    assert "confirmer la veille" in _pepite_section({"pepites": [concert]})
    boat = market | {"nom": "Sortie en mer", "heure_debut": 13.25}
    assert "confirmer la veille" in _pepite_section({"pepites": [boat]})


def test_every_idea_added_to_the_day_gets_its_card() -> None:
    idea = {"nom": "Marché", "sources": [], "verified_at": datetime(2026, 10, 30)}
    html = _pepite_section({"pepites": [idea, idea | {"nom": "Cinéma Le Dauphin"}]})
    assert html.count('class="pepite-card"') == 2 and "Cinéma Le Dauphin" in html
    assert _pepite_section({"pepites": []}) == ""


def test_trail_tips_section_lists_places_on_the_way() -> None:
    assert _trail_tips_section({"trail_tips": []}) == ""
    html = _trail_tips_section({"trail_tips": [{"nom": "Menhir de Kerhouézel", "description": "10 m de haut."},
                                               {"nom": "Port de Mazou", "description": None}]})
    assert "En chemin, ne manque pas" in html
    assert "<b>Menhir de Kerhouézel</b>&nbsp;– 10 m de haut." in html
    assert "<b>Port de Mazou</b></div>" in html


def test_pepite_card_carries_vany_sentence_escaped() -> None:
    idea = {"nom": "Dunes", "description": "", "sources": [], "pourquoi": "<b>Coucher</b> à 18 h."}
    html = _pepite_section({"pepites": [idea]})
    assert 'class="pepite-why"' in html and "&lt;b&gt;Coucher&lt;/b&gt;" in html
    assert 'class="pepite-why"' not in _pepite_section({"pepites": [idea | {"pourquoi": None}]})


def test_closing_section_says_once_what_an_ai_wrote() -> None:
    """La fin du carnet PDF porte une fois la phrase sur l'IA, la même que le pied de page du site (AI Act, article 50)."""
    html = _closing_section({"city_name": "Le Conquet"}, [], {"days": 2, "elevation_m": 0})
    assert html.count(AI_NOTICE) == 1


def test_every_map_of_the_booklet_credits_openstreetmap(monkeypatch) -> None:
    """La carte de l'itinéraire et celle de chaque rando portent « © les contributeurs d'OpenStreetMap » (issue #214)."""
    # Pas de vraies tuiles ici : une image factice remplace le rendu, la légende est vide.
    monkeypatch.setattr(pdf_service, "render_overview_map_png", lambda days, width, height: b"png")
    monkeypatch.setattr(pdf_service, "render_hike_map_png", lambda hike_id, width, height, trail_tips=None: b"png")
    monkeypatch.setattr(pdf_service, "legend_entries", lambda days: [])
    assert "© les contributeurs d" in MAP_CREDIT_HTML
    assert MAP_CREDIT_HTML in _map_section([])
    assert MAP_CREDIT_HTML in _hike_map_html({"hike_mongo_id": "abc"})


def test_no_map_no_map_credit(monkeypatch) -> None:
    """Sans carte rendue (tuiles injoignables), le carnet n'affiche pas un crédit orphelin."""
    monkeypatch.setattr(pdf_service, "render_hike_map_png", lambda hike_id, width, height, trail_tips=None: None)
    assert _hike_map_html({"hike_mongo_id": "abc"}) == ""


def test_day_without_hike_nor_spot_shows_its_choices_without_map(monkeypatch) -> None:
    """Un jour « sans rando » et « autre hébergement » montre ses pépites et ses services, sans carte de rando ni crédit orphelin (issue #267)."""
    # Aucune carte ne doit être demandée pour ce jour : le rendu factice le signalerait.
    monkeypatch.setattr(pdf_service, "render_hike_map_png", lambda *args, **kwargs: b"png")
    day = {"day_number": 3, "city_name": "Le Conquet", "hike_id": None, "spot_id": None,
           "pepites": [{"nom": "Marché du Conquet", "description": "Le mardi matin."}],
           "pois": [{"name": "Crêperie du port", "category": "restauration", "service_type": "Restaurant"}]}
    html = _day_section(day, date(2026, 7, 14))
    assert "Jour 3" in html
    assert "Pas de randonnée aujourd'hui" in html
    assert "Aucun spot sélectionné" in html
    assert "Marché du Conquet" in html
    assert "Crêperie du port" in html
    assert MAP_CREDIT_HTML not in html


def test_booklet_shows_the_web_link_of_a_spot() -> None:
    """Dans le carnet PDF, le lien d'un spot en http ou https est proposé, avec ses « & » échappés."""
    for url in ("https://exemple.fr/spot?a=1&b=2", "http://exemple.fr/spot"):
        section = pdf_service._spot_section({"spot_id": 7, "spot_name": "Aire du port", "spot_url": url})
        assert f'href="{url.replace("&", "&amp;")}"' in section


def test_booklet_hides_a_spot_link_that_is_not_a_web_link() -> None:
    """Dans le carnet PDF, un lien « javascript: », vide ou absent n'est pas proposé ; le spot reste montré."""
    for url in ("javascript:alert(1)", "file:///etc/passwd", "", None):
        section = pdf_service._spot_section({"spot_id": 7, "spot_name": "Aire du port", "spot_url": url})
        assert "Aire du port" in section
        assert "<a " not in section


def test_booklet_shows_the_accents_of_a_hike_description() -> None:
    """Dans le carnet PDF, une description de rando écrite avec des codes HTML montre ses accents (cas réel : la rando n° 1949)."""
    section = _hike_section({"hike_id": 1949, "hike_description": "Cet itin&eacute;raire ressemble &agrave; une d&eacute;gustation"})
    assert '<p class="hike-description">Cet itinéraire ressemble à une dégustation</p>' in section


def test_booklet_keeps_the_marks_of_a_hike_description_as_text() -> None:
    """Dans le carnet PDF, un chevron ou un guillemet de la description, codé ou non, reste du texte (cas réel : la rando n° 2258)."""
    for description in ('vitesse &lt; 5 km/h, dite &quot;libre&quot; <b>', 'vitesse < 5 km/h, dite "libre" &lt;b&gt;'):
        section = _hike_section({"hike_id": 2258, "hike_description": description})
        assert "vitesse &lt; 5 km/h, dite &quot;libre&quot; &lt;b&gt;</p>" in section


def test_booklet_leaves_other_hike_descriptions_unchanged() -> None:
    """Dans le carnet PDF, une description déjà écrite avec ses accents ne change pas ; sans description, rien ne s'affiche."""
    section = _hike_section({"hike_id": 7, "hike_description": "Vue sur l’océan & la dune, à 2 km."})
    assert '<p class="hike-description">Vue sur l’océan &amp; la dune, à 2 km.</p>' in section
    assert "hike-description" not in _hike_section({"hike_id": 7, "hike_description": None})
