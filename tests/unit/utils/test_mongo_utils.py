"""
Le client MongoDB partagé (utils/mongo_utils.py, issue #254) : un seul client par programme, que les envois de GPX
empruntent sans en ouvrir d'autre, et qui se ferme à l'arrêt de l'API ou à la fin du chargement en ligne de commande.
Aucun vrai MongoDB : un faux client compte ses créations et ses fermetures.
"""
import pytest

import main
from etl import etl_pipeline
from etl.load import load_gpx
from utils import mongo_utils
from utils.mongo_utils import MongoUtils


class FakeMongoClient:
    """Un client MongoDB : répond au ping, donne une collection vide, et note sa fermeture."""
    created = []

    def __init__(self, url):
        self.closed = False
        self.admin = self
        FakeMongoClient.created.append(self)

    def command(self, name):
        return {"ok": 1}

    def get_database(self, name):
        return self

    def get_collection(self, name):
        return self

    def find_one(self, query):
        return None

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fake_mongo(monkeypatch):
    """Chaque test part sans client ouvert, avec le faux client à la place du vrai."""
    FakeMongoClient.created = []
    monkeypatch.setattr(mongo_utils, "MongoClient", FakeMongoClient)
    monkeypatch.setattr(MongoUtils, "client", None)
    return FakeMongoClient.created


def test_connect_twice_keeps_one_client(fake_mongo) -> None:
    """Deux ouvertures de suite réutilisent le même client MongoDB : aucune connexion de plus."""
    MongoUtils.connect()
    MongoUtils.connect()
    assert len(fake_mongo) == 1


def test_close_closes_the_shared_client(fake_mongo) -> None:
    """La fermeture ferme vraiment le client partagé, et une ouverture suivante en crée un neuf."""
    MongoUtils.connect()
    MongoUtils.close()
    assert fake_mongo[0].closed and MongoUtils.client is None
    MongoUtils.connect()
    assert len(fake_mongo) == 2


def test_close_without_client_does_nothing(fake_mongo) -> None:
    """Fermer sans client ouvert ne fait rien et ne lève pas d'erreur."""
    MongoUtils.close()
    assert fake_mongo == []


def test_gpx_uploads_borrow_the_shared_client(fake_mongo, monkeypatch, tmp_path) -> None:
    """Deux envois de GPX, l'un réussi et l'autre en erreur, n'ouvrent qu'un client MongoDB, le même pour les deux (issue #254)."""
    monkeypatch.setattr(load_gpx.MySQLUtils, "connect", lambda: object())
    monkeypatch.setattr(load_gpx.MySQLUtils, "disconnect", lambda conn: None)
    monkeypatch.setattr(load_gpx, "remove_file", lambda path: None)
    # Le premier envoi : le tracé et sa rando sont déjà en base, l'envoi s'arrête là sans erreur.
    monkeypatch.setattr(load_gpx, "trace_already_loaded", lambda *args: True)
    assert load_gpx.load_gpx_data({"city_name": "Le Conquet"}, str(tmp_path / "tour.gpx")) is None

    # Le second envoi : une erreur en plein chargement.
    def broken(*args):
        raise RuntimeError("MySQL ne répond pas")
    monkeypatch.setattr(load_gpx, "trace_already_loaded", broken)
    with pytest.raises(RuntimeError):
        load_gpx.load_gpx_data({"city_name": "Le Conquet"}, str(tmp_path / "tour.gpx"))
    assert len(fake_mongo) == 1 and not fake_mongo[0].closed


def test_api_shutdown_closes_the_mongo_client(fake_mongo) -> None:
    """À l'arrêt de l'API, le client MongoDB partagé est fermé."""
    MongoUtils.connect()
    main.close_mongo_client()
    assert fake_mongo[0].closed and MongoUtils.client is None


def test_command_line_closes_the_mongo_client_even_on_error(fake_mongo, monkeypatch) -> None:
    """Le chargement lancé en ligne de commande ferme le client MongoDB à la fin, même si un chargement échoue."""
    def failing_folder(user_role):
        MongoUtils.connect()
        raise RuntimeError("fichier illisible")
    monkeypatch.setattr(etl_pipeline, "process_waiting_folder", failing_folder)
    with pytest.raises(RuntimeError):
        etl_pipeline.run_from_command_line()
    assert fake_mongo[0].closed and MongoUtils.client is None
