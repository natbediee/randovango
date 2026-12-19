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
    _day_section,
    _hike_map_html,
    _map_section,
    _pepite_section,
    _cover_subtitle,
    _fr_int,
    _fr_measure,
    _fr_number,
    _highlight_brackets,
    _long_date,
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


# --- Descriptifs d'étape ---

def test_highlight_brackets_distingue_avertissements_et_notes() -> None:
    html = _highlight_brackets("Suivre la route sur 175 m [prudence !] puis [fontaine].")
    assert '<span class="step__caution">[prudence !]</span>' in html
    assert '<span class="step__note">[fontaine]</span>' in html


def test_highlight_brackets_laisse_le_texte_sans_crochets_intact() -> None:
    assert _highlight_brackets("Prendre à gauche.") == "Prendre à gauche."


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


# --- Le mot de Vany ---

def test_vany_note_conseille_les_marees_au_bord_de_mer() -> None:
    days = [{"hike_name": "Sentier des falaises", "difficulte": "Facile"}]
    note = vany_note({"city_name": "Crozon"}, days, {"days": 1, "elevation_m": 120})
    assert note["title"] == "Bonne route autour de Crozon !"
    assert "marée" in note["text"]


def test_vany_note_enchaine_plusieurs_conseils() -> None:
    days = [
        {"hike_name": "Tour de la plage", "difficulte": "Difficile"},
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
