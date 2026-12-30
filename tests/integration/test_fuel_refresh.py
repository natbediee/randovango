"""
Le rafraîchissement des prix des carburants avec une vraie base et le vrai verrou d'écriture, quand geo.api.gouv.fr est
lent ou muet. Le fichier de l'État et ce site sont remplacés : aucun réseau.
"""
from datetime import datetime

import pytest

from etl import etl_carburants
from etl.load import load_carburants
from utils import geo_utils
from utils.db_utils import MySQLUtils

XML = """<?xml version="1.0" encoding="ISO-8859-1" standalone="yes"?>
<pdv_liste>
  <pdv id="29760001" latitude="4781000" longitude="-434000" cp="29760" pop="R">
    <adresse>Rue du Port</adresse>
    <ville>PENMARC'H</ville>
    <prix nom="Gazole" id="1" maj="2026-12-30 08:00:00" valeur="1.689"/>
  </pdv>
</pdv_liste>""".encode("iso-8859-1")


@pytest.fixture
def station(base, monkeypatch) -> int:
    """Une station de Penmarch déjà en base, adresse juste et prix de la veille ; le fichier du jour donne 1,689 €."""
    monkeypatch.setattr(etl_carburants, "download_state_file", lambda: XML)
    monkeypatch.setattr(geo_utils, "COMMUNES_READ_ON", None)
    source = base.insert("sources", name="prix-carburants")
    poi = base.insert("poi", name="Station U", original_id="29760001", source_id=source, latitude=47.81, longitude=-4.34,
                      address="Rue du Port, 29760 Penmarch", verifie=1)
    base.insert("stations_carburant", poi_id=poi, pdv_id="29760001", lien_osm="aucun", adresse_etat="Rue du Port",
                code_postal="29760", ville_etat="PENMARC'H", latitude_etat=47.81, longitude_etat=-4.34,
                lu_le=datetime(2026, 12, 29))
    base.insert("prix_carburants", poi_id=poi, carburant="Gazole", prix=1.5, releve_le=datetime(2026, 12, 29))
    return poi


def test_the_prices_of_the_day_are_saved_when_the_state_site_is_silent(base, station, monkeypatch):
    """geo.api.gouv.fr muet : le prix du jour est enregistré, et l'adresse déjà juste ne change pas."""
    def silent(*args, **kwargs):
        """Le site ne répond pas."""
        raise geo_utils.requests.Timeout("pas de réponse en 10 s")

    monkeypatch.setattr(geo_utils.requests, "get", silent)
    assert etl_carburants.refresh_prices() == 1
    assert float(base.read("SELECT prix FROM prix_carburants WHERE poi_id = %s", station)[0]["prix"]) == 1.689
    assert base.read("SELECT address FROM poi WHERE id = %s", station)[0]["address"] == "Rue du Port, 29760 Penmarch"


def test_the_write_lock_is_free_while_the_state_site_is_asked(station, monkeypatch):
    """Pendant que geo.api.gouv.fr tarde à répondre, personne ne tient le verrou : les autres écritures passent."""
    holders = []

    def slow_answer():
        """Au moment où le site est demandé, lit dans MySQL qui tient le verrou (None : personne)."""
        with MySQLUtils.open_cursor() as (connection, cursor):
            cursor.execute("SELECT IS_USED_LOCK(%s)", ("randovango_ecriture_file",))
            holders.append(cursor.fetchone()[0])
        return True

    monkeypatch.setattr(load_carburants, "load_communes", slow_answer)
    assert etl_carburants.refresh_prices() == 1
    assert holders == [None]
