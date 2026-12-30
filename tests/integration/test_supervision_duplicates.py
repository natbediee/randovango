"""
La file « Doublons » de la page Services, sur une vraie base : la commune où se trouvent les deux lieux, leur retrait
ensemble, puis son annulation. Le cas est « Ancien vendangeoir », deux lieux de Vosne-Romanée trouvés depuis les villes
voisines.
"""
import json
from datetime import datetime

import pytest

from services import service_commune


@pytest.fixture(autouse=True)
def state_api(monkeypatch):
    """L'API de l'État place tout point à Vosne-Romanée, sans réseau."""
    monkeypatch.setattr(service_commune, "commune_name_at", lambda latitude, longitude, timeout: "Vosne-Romanée")


@pytest.fixture
def pair(base) -> tuple:
    """Les deux lieux du doublon : le premier a sa commune en base, l'autre non, et la recherche venait d'ailleurs."""
    morey = base.insert("cities", name="Morey-Saint-Denis", commune="Morey-Saint-Denis", latitude=47.197, longitude=4.965)
    place, other = [
        base.insert("poi", name="Ancien vendangeoir", latitude=latitude, longitude=longitude, masque=0, commune=commune)
        for latitude, longitude, commune in ((47.1616, 4.95541, "Vosne-Romanée"), (47.1618, 4.95517, None))]
    for poi in (place, other):
        base.insert("histo_poi", poi_id=poi, city_id=morey, inserted_at=datetime.now())
    base.insert("poi_signals", poi_id=place, source="agent", signal_type="doublon_service", detected_at=datetime.now(),
                detail=json.dumps({"autre_id": other, "autre_nom": "Ancien vendangeoir", "raison": "même nom"}))
    return place, other


def duplicate_cards(admin_api) -> list:
    """Les cartes de la file « Doublons »."""
    response = admin_api.get("/api/supervision/reviews/services", params={"file": "doublons"})
    assert response.status_code == 200
    return response.json()["cards"]


def hidden_places(base) -> set:
    """Les lieux que le voyageur ne voit pas."""
    return {row["id"] for row in base.read("SELECT id FROM poi WHERE masque = 1")}


def test_both_places_show_the_commune_where_they_stand(admin_api, pair):
    """Les deux lieux et la recherche sur le web disent Vosne-Romanée, pas Morey-Saint-Denis d'où partait la recherche."""
    [card] = duplicate_cards(admin_api)
    assert [card["commune"], card["fiche"]["commune"], card["autre_lieu"]["commune"]] == ["Vosne-Romanée"] * 3


def test_showing_a_commune_writes_nothing(admin_api, base, pair):
    """La commune demandée à l'État pour l'affichage n'est pas écrite en base : ouvrir la page ne change rien."""
    duplicate_cards(admin_api)
    assert base.read("SELECT commune FROM poi WHERE id = %s", pair[1]) == [{"commune": None}]


def test_both_places_are_removed_then_put_back(admin_api, base, pair):
    """Retirer les deux lieux les masque et vide la file ; annuler les deux décisions les réaffiche et rend le doublon."""
    body = {"objet": "service", "objet_ids": [pair[0]], "file": "doublons", "decision": "retirer_les_deux"}
    assert admin_api.post("/api/supervision/decisions", json=body).status_code == 200
    assert hidden_places(base) == set(pair) and duplicate_cards(admin_api) == []

    decisions = base.read("SELECT id FROM decisions")
    assert len(decisions) == 2
    for decision in decisions:
        assert admin_api.delete(f"/api/supervision/decisions/{decision['id']}").status_code == 200
    assert hidden_places(base) == set() and len(duplicate_cards(admin_api)) == 1
