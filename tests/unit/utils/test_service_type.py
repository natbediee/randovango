"""Tests du type de service donné à une valeur brute d'OSM ou de Wikidata (utils/service_utils.py, issue #288)."""
from utils.service_utils import (SERVICE_CATEGORY_LABEL_MAP, SERVICE_TYPE_ALIASES, SERVICE_TYPE_PRIORITY,
                                 service_type)


def test_known_value_keeps_its_type() -> None:
    """Une valeur déjà nommée (« bakery ») garde son type, qui s'affiche « Boulangerie »."""
    assert service_type("bakery") == "bakery"


def test_wikidata_french_label_gets_its_type() -> None:
    """Un libellé français de Wikidata (« lac ») rejoint le type nommé « Lac », au lieu d'en créer un brut."""
    assert service_type("lac") == "lake"


def test_two_osm_words_for_one_heritage_type() -> None:
    """Les deux mots d'OSM pour un lavoir donnent le même type : les pépites gardent les 68 lavoirs."""
    assert service_type("lavoir") == service_type("washing_place") == "washing_place"


def test_two_values_in_one_cell_keep_one_type() -> None:
    """« site archéologique, fortification » de Wikidata donne un seul type : la fortification, prioritaire."""
    assert service_type("site archéologique, fortification") == "fortification"
    assert service_type("site touristique, site archéologique") == "archaeological_site"


def test_osm_semicolon_list_keeps_the_first_value() -> None:
    """« bar;restaurant » d'OSM donne le premier type écrit, sans priorité entre les deux."""
    assert service_type("bar;restaurant") == "bar"


def test_case_does_not_matter_for_aliases() -> None:
    """« Mégalithes », écrit avec une majuscule, rejoint les sites archéologiques."""
    assert service_type("Mégalithes") == "archaeological_site"


def test_unknown_value_has_no_type() -> None:
    """« yes », « hotel » ou une case vide n'ont pas de type : l'ETL ne les enregistre pas (« yes » avait 37 services)."""
    assert service_type("yes") is None
    assert service_type("hotel") is None
    assert service_type(None) is None
    assert service_type("") is None


def test_aliases_and_priorities_point_to_named_types() -> None:
    """Chaque type cité par les alias ou la priorité a un nom en français : aucun type sans nom ne peut naître."""
    assert set(SERVICE_TYPE_ALIASES.values()) <= SERVICE_CATEGORY_LABEL_MAP.keys()
    assert set(SERVICE_TYPE_PRIORITY) <= SERVICE_CATEGORY_LABEL_MAP.keys()


def test_each_type_has_its_own_french_name() -> None:
    """Deux types ne portent jamais le même nom : « museum » et « Musée » ne peuvent plus cohabiter."""
    names = list(SERVICE_CATEGORY_LABEL_MAP.values())
    assert len(names) == len(set(names))
