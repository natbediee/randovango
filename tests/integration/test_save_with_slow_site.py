"""
L'enregistrement des services et des pépites avec une vraie base et le vrai verrou d'écriture, quand le site des adresses
et geo.api.gouv.fr sont lents ou muets. Vany et ces deux sites sont remplacés : aucun réseau, aucune vraie attente.
"""
import threading

import pytest

from agents import discover_places
from agents.find_restaurants import RESTAURANTS
from services import pepite_service, service_store
from utils import db_utils, geo_utils
from utils.db_utils import MySQLUtils

# Le vrai verrou, gardé avant que tests/conftest.py ne le remplace à chaque test.
REAL_WRITE_LOCK = MySQLUtils.write_lock

CREPERIE = {"nom": "Crêperie du Port", "genre": "crêperie", "categorie": "creperie", "pages": [], "au_registre": True,
            "adresse": "3 rue du Port, 29217 Plougonvelin"}
CINEMA = {"nom": "Cinéma Le Dauphin", "categorie": "lieu", "description": "Un cinéma de bord de mer.", "note": 8,
          "adresse": "2 boulevard de la Mer, 29217 Plougonvelin", "latitude": 48.346, "longitude": -4.695,
          "creneau": "libre", "exterieur": 0, "permanent": 1}


class AddressFound:
    """La réponse du site des adresses : le numéro de rue, à Plougonvelin."""
    def raise_for_status(self):
        """Le site répond sans erreur."""

    def json(self):
        """Une adresse trouvée à coup sûr ; le GeoJSON écrit la longitude d'abord."""
        return {"features": [{"properties": {"type": "housenumber", "score": 0.95},
                              "geometry": {"coordinates": [-4.70, 48.34]}}]}


@pytest.fixture(autouse=True)
def real_lock(monkeypatch):
    """Le vrai verrou d'écriture, qu'on n'attend pas plus d'une seconde."""
    monkeypatch.setattr(MySQLUtils, "write_lock", staticmethod(REAL_WRITE_LOCK))
    monkeypatch.setattr(db_utils, "WRITE_LOCK_WAIT_S", 1)


@pytest.fixture
def city_row(base, city) -> dict:
    """Plougonvelin, telle que les étapes de la file la reçoivent."""
    return base.read("SELECT * FROM cities WHERE id = %s", city)[0]


def another_step_can_save() -> bool:
    """Une autre étape de la file peut-elle enregistrer en ce moment ? Un autre fil demande le verrou d'écriture."""
    saved = []

    def run():
        """Le fil de l'autre étape : si le verrou reste pris, elle renonce, et rien n'est noté."""
        try:
            MySQLUtils.exclusive_write(lambda: saved.append(True), "une autre étape")
        except db_utils.WriteLockTimeout:
            pass

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    return bool(saved)


@pytest.fixture
def slow_site(monkeypatch) -> list:
    """Le site des adresses tarde : à chaque demande, on note si une autre étape peut enregistrer pendant ce temps."""
    others = []

    def slow(*args, **kwargs):
        """Une autre étape tente d'enregistrer, puis le site répond."""
        others.append(another_step_can_save())
        return AddressFound()

    monkeypatch.setattr(geo_utils.requests, "get", slow)
    return others


@pytest.fixture
def silent_site(monkeypatch) -> None:
    """Le site des adresses ne répond pas."""
    def silent(*args, **kwargs):
        """L'attente est finie, sans réponse."""
        raise geo_utils.requests.Timeout("pas de réponse en 5 s")

    monkeypatch.setattr(geo_utils.requests, "get", silent)


def save_creperie(city_row: dict) -> dict:
    """Enregistre la réponse de l'agent des restaurants : une crêperie de Plougonvelin."""
    return service_store.save_commune(RESTAURANTS, city_row, {"restaurants": [dict(CREPERIE)]}, 1, "modele")


def search_cinema(monkeypatch) -> int:
    """Une recherche de Vany autour de Plougonvelin, qui trouve le cinéma : le nombre de pépites trouvées."""
    monkeypatch.setattr(discover_places, "search_places", lambda day, known_names: ([dict(CINEMA)], "modele", 1))
    with MySQLUtils.open_cursor(dictionary=True) as (connection, cursor):
        return pepite_service.search_and_store(cursor, {"city_name": "Plougonvelin", "points": [(48.34, -4.70)]}, "lieux")


def test_another_step_saves_while_a_service_is_being_placed(base, city_row, slow_site):
    """Pendant que le site des adresses tarde, une autre étape enregistre ; la crêperie est ensuite enregistrée à sa place."""
    assert save_creperie(city_row)["fiches"] == 1
    assert slow_site and all(slow_site)
    [creperie] = base.read("SELECT name, latitude, address FROM poi")
    assert (creperie["name"], round(creperie["latitude"], 2)) == ("Crêperie du Port", 48.34)
    assert creperie["address"] == "3 rue du Port, 29217 Plougonvelin"


def test_a_service_is_kept_for_review_when_the_address_site_is_silent(base, city_row, silent_site):
    """Site des adresses muet : la crêperie trouvée n'est pas perdue, elle attend une relecture, sans position."""
    assert save_creperie(city_row)["a_confirmer"] == 1
    assert base.read("SELECT name, latitude, masque FROM poi") == [{"name": "Crêperie du Port", "latitude": None, "masque": 1}]


def test_another_step_saves_while_a_pepite_is_being_placed(base, city, slow_site, monkeypatch):
    """Pendant que le site des adresses tarde, une autre étape enregistre ; la pépite est ensuite enregistrée à son adresse."""
    assert search_cinema(monkeypatch) == 1
    assert slow_site and all(slow_site)
    assert base.read("SELECT nom, position_source FROM pepites") == [{"nom": "Cinéma Le Dauphin", "position_source": "adresse"}]


def test_a_pepite_is_saved_when_the_address_site_is_silent(base, city, silent_site, monkeypatch):
    """Site des adresses muet : la pépite est enregistrée quand même, avec la position donnée par Vany."""
    assert search_cinema(monkeypatch) == 1
    assert base.read("SELECT nom, position_source FROM pepites") == [{"nom": "Cinéma Le Dauphin", "position_source": "agent"}]


def test_paid_pepites_are_saved_when_another_step_keeps_the_lock(base, city, silent_site, monkeypatch):
    """Une autre étape garde le verrou trop longtemps : la pépite payée est enregistrée quand même (six idées perdues au Conquet, 30 décembre 2026)."""
    monkeypatch.setattr(pepite_service, "PEPITES_LOCK_WAIT_S", 0)     # l'attente permise est tout de suite finie
    with MySQLUtils.open_cursor() as (connection, cursor):
        cursor.execute("SELECT GET_LOCK(%s, 0)", (db_utils.WRITE_LOCK_NAME,))
        assert cursor.fetchone()[0] == 1
        assert search_cinema(monkeypatch) == 1
    assert base.read("SELECT nom FROM pepites") == [{"nom": "Cinéma Le Dauphin"}]
    assert len(base.read("SELECT id FROM pepite_recherches")) == 1
