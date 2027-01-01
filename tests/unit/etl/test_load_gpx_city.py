"""
La ville d'une rando en base (load_gpx.find_city) : la bonne commune, même quand une autre porte le même nom (issue #443).
Ni base ni réseau : le curseur MySQL est remplacé par un faux qui rend les lignes de cities demandées.
"""
from etl.load import load_gpx

# Comme en base : deux Beaumont, et Viella en Espagne, seule ville de ce nom, sans code INSEE. Loqueffret (29141) y a
# porté jusqu'en janvier 2027 le code de sa voisine Brennilis (29018), où partait la rando qui l'avait créée.
BEAUMONT_HAUTE_SAVOIE = (512, "Beaumont", "74031", 46.10, 6.13)
BEAUMONT_PUY_DE_DOME = (574, "Beaumont", "63032", 45.75, 3.08)
VIELLA_ESPAGNE = (1001, "Viella", None, 42.68, 0.71)
LOQUEFFRET_WITH_THE_CODE_OF_BRENNILIS = (18, "Loqueffret", "29018", 48.3544, -3.87705)
CITIES = [BEAUMONT_HAUTE_SAVOIE, BEAUMONT_PUY_DE_DOME, VIELLA_ESPAGNE, LOQUEFFRET_WITH_THE_CODE_OF_BRENNILIS]


class FakeCursor:
    """Un faux curseur : il lit la requête SQL de find_city et rend les villes qui y répondent."""

    def __init__(self):
        self.rows = []

    def execute(self, query, params):
        """Garde les villes du nom demandé, et du code INSEE demandé quand la requête en donne un."""
        name = params[0]
        found = [city for city in CITIES if city[1] == name]
        if "insee" in query:
            found = [city for city in found if city[2] == params[1]]
            self.rows = [(city[0],) for city in found]
        else:
            self.rows = [(city[0], city[3], city[4]) for city in found]

    def fetchone(self):
        """La première ligne, ou None."""
        return self.rows[0] if self.rows else None

    def fetchall(self):
        """Toutes les lignes."""
        return self.rows


def test_a_hike_in_france_goes_to_the_city_of_its_commune() -> None:
    """Une rando de Beaumont (Puy-de-Dôme, 63032) va sur la 574, pas sur Beaumont (Haute-Savoie), plus ancienne en base."""
    assert load_gpx.find_city(FakeCursor(), "Beaumont", "63032", 45.75, 3.08) == 574


def test_a_new_commune_with_a_known_name_gets_its_own_city() -> None:
    """Une rando de Beaumont (Dordogne, 24028), commune pas encore en base, ne va sur aucun homonyme : la ville est à créer."""
    assert load_gpx.find_city(FakeCursor(), "Beaumont", "24028", 44.77, 0.77) is None


def test_a_commune_is_not_taken_for_a_locality_of_its_neighbour() -> None:
    """Une rando de Loqueffret (29141) ne va pas sur la ligne de ce nom rangée à Brennilis (29018) : la commune est à créer."""
    assert load_gpx.find_city(FakeCursor(), "Loqueffret", "29141", 48.3195, -3.8584) is None


def test_without_insee_code_the_nearest_city_of_that_name_is_taken() -> None:
    """Sans code INSEE (l'État injoignable), une rando partie près de Clermont-Ferrand va sur Beaumont (Puy-de-Dôme), la plus proche."""
    assert load_gpx.find_city(FakeCursor(), "Beaumont", None, 45.76, 3.09) == 574


def test_without_insee_code_a_far_city_of_that_name_is_another_commune() -> None:
    """Sans code INSEE, une rando de Viella (Gers) n'est pas rattachée à Viella (Espagne), à plus de 20 km : la ville est à créer."""
    assert load_gpx.find_city(FakeCursor(), "Viella", None, 43.70, 0.04) is None
