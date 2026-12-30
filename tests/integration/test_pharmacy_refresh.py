"""
La relecture du jour des pharmacies avec une vraie base et le vrai verrou d'écriture, quand geo.api.gouv.fr est lent ou
muet. Le fichier FINESS et ce site sont remplacés : aucun réseau, aucune vraie attente.
"""
import threading

import pytest

from etl import etl_pharmacies
from utils import db_utils, geo_utils
from utils.db_utils import MySQLUtils

# Le vrai verrou et la vraie recherche par code postal, gardés avant que tests/conftest.py ne les remplace à chaque test.
REAL_WRITE_LOCK = MySQLUtils.write_lock
REAL_COMMUNES_OF_POSTCODE = geo_utils.communes_of_postcode

# Deux pharmacies de FINESS : la première est déjà en base, son adresse corrigée ; la seconde vient d'ouvrir.
KNOWN = {"finess": "290000001", "nom_finess": "PHARMACIE DU BOURG", "address": "Rue du Bourg, 29280 Plouzane",
         "code_postal": "29280", "latitude": 48.3810, "longitude": -4.6200, "etat": "A", "fermeture": None}
OPENED = {**KNOWN, "finess": "290000002", "nom_finess": "PHARMACIE DU PORT", "address": "Rue du Port, 29280 Plouzane"}


@pytest.fixture
def pharmacy(base, monkeypatch) -> int:
    """La Pharmacie du Bourg de Plouzané déjà en base, et le vrai verrou d'écriture, qu'on n'attend pas plus d'une seconde."""
    monkeypatch.setattr(MySQLUtils, "write_lock", staticmethod(REAL_WRITE_LOCK))
    monkeypatch.setattr(db_utils, "WRITE_LOCK_WAIT_S", 1)
    monkeypatch.setattr(etl_pharmacies, "read_pharmacies", lambda: [KNOWN, OPENED])
    monkeypatch.setattr(etl_pharmacies, "run_duplicates", lambda cities: None)
    monkeypatch.setattr(geo_utils, "COMMUNES_READ_ON", None)
    base.insert("cities", name="Plouzané", commune="Plouzané", latitude=48.38, longitude=-4.62)
    source = base.insert("sources", name="finess")
    return base.insert("poi", name="Pharmacie du Bourg", original_id="290000001", source_id=source, latitude=48.3810,
                       longitude=-4.6200, address="Rue du Bourg, 29280 Plouzané", verifie=1)


def saved_from_another_thread() -> bool:
    """Une autre étape de la file enregistre-t-elle en ce moment ? Un autre fil prend le verrou et écrit une ville."""
    saved = []

    def write():
        """L'écriture de l'autre étape, jusqu'au commit."""
        with MySQLUtils.open_cursor() as (connection, cursor):
            cursor.execute("INSERT INTO cities (name, latitude, longitude) VALUES ('Le Conquet', 48.36, -4.77)")
            connection.commit()
            saved.append(True)

    def run():
        """Le fil de l'autre étape : si le verrou reste pris, elle renonce, et rien n'est noté."""
        try:
            MySQLUtils.exclusive_write(write, "une autre étape")
        except db_utils.WriteLockTimeout:
            pass

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    return bool(saved)


def test_a_silent_state_site_changes_no_right_address(base, pharmacy, monkeypatch):
    """geo.api.gouv.fr muet : l'adresse déjà juste ne change pas, et la pharmacie qui vient d'ouvrir est ajoutée quand même."""
    demands = []

    def silent(*args, **kwargs):
        """Le site ne répond pas."""
        demands.append(args)
        raise geo_utils.requests.Timeout("pas de réponse en 10 s")

    monkeypatch.setattr(geo_utils.requests, "get", silent)
    assert etl_pharmacies.refresh_pharmacies() == 2
    addresses = base.read("SELECT original_id, address FROM poi ORDER BY original_id")
    assert addresses == [{"original_id": "290000001", "address": "Rue du Bourg, 29280 Plouzané"},
                         {"original_id": "290000002", "address": "Rue du Port, 29280 Plouzane"}]
    assert len(demands) == 1


def test_another_step_saves_while_the_state_site_is_slow(base, pharmacy, monkeypatch):
    """Pendant que geo.api.gouv.fr tarde à répondre, une autre étape enregistre sans attendre ; les adresses sont ensuite justes."""
    others = []

    class Answer:
        """La réponse du site : Plouzané et son code postal."""
        def raise_for_status(self):
            """Le site répond sans erreur."""

        def json(self):
            """Les communes, comme geo.api.gouv.fr les donne."""
            return [{"nom": "Plouzané", "codesPostaux": ["29280"]}]

    def slow(*args, **kwargs):
        """Le site tarde : une autre étape enregistre avant qu'il ne réponde."""
        others.append(saved_from_another_thread())
        return Answer()

    monkeypatch.setattr(geo_utils.requests, "get", slow)
    monkeypatch.setattr(geo_utils, "POSTCODE_COMMUNES", {})
    monkeypatch.setattr(geo_utils, "TOWN_IS_COMMUNE", {})
    monkeypatch.setattr(geo_utils, "communes_of_postcode", REAL_COMMUNES_OF_POSTCODE)
    assert etl_pharmacies.refresh_pharmacies() == 2
    assert others and all(others)
    towns = base.read("SELECT address FROM poi ORDER BY original_id")
    assert [row["address"] for row in towns] == ["Rue du Bourg, 29280 Plouzané", "Rue du Port, 29280 Plouzané"]
