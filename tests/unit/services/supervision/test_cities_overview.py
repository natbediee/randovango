"""
Les pastilles de la liste des villes (onglet Villes) : ce qui est à trancher dans chacune, compté comme quand on l'ouvre.
Les échecs se comptent en SQL : ils sont testés avec une vraie base (tests/integration/test_supervision_cities.py).
"""
from services.supervision import cities_overview


def test_a_city_adds_its_spots_and_its_services_to_settle():
    """Crozon (11) compte ses deux spots et son service à trancher ; un spot sans ville de l'appli ne va nulle part."""
    spots = {101: (11, "Crozon"), 102: (11, "Crozon"), 103: (None, "Guilvinec")}
    counts = cities_overview.count_pending(spots, {("liens", 7): []}, [{"poi_id": 7, "city_id": 11}])
    assert counts == {11: 3}


def test_a_service_in_two_files_counts_twice():
    """Un service présent dans deux files compte une fois dans chacune, comme dans le total de la ville ouverte."""
    groups = {("liens", 7): [], ("doublons", 7): []}
    assert cities_overview.count_pending({}, groups, [{"poi_id": 7, "city_id": 11}]) == {11: 2}


def test_a_service_found_by_two_cities_counts_in_both():
    """Un service trouvé par Quimper et par Plomelin est à trancher dans les deux villes."""
    found = [{"poi_id": 7, "city_id": 21}, {"poi_id": 7, "city_id": 22}]
    assert cities_overview.count_pending({}, {("liens", 7): []}, found) == {21: 1, 22: 1}
