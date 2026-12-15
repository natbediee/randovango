"""
Les modèles Pydantic des routes qui écrivent un jour du voyage (api/models/trip_days.py, issue #190).
Ni base ni serveur : seuls les modèles sont essayés.
"""
import pytest
from pydantic import ValidationError

from api.models.trip_days import DayChoice, DayCity, PepiteChoice


def test_a_day_choice_keeps_only_the_fields_sent():
    """Le choix de l'étape 2 ne transmet que hike_id et day_number : le spot et les services du jour ne bougent pas."""
    assert DayChoice(hike_id=12, day_number=2).model_dump(exclude_unset=True) == {"hike_id": 12, "day_number": 2}


def test_a_null_spot_is_kept_as_other_lodging():
    """spot_id à null (« autre hébergement ») est transmis tel quel : la colonne est vidée, pas laissée."""
    assert DayChoice(spot_id=None, day_number=1).model_dump(exclude_unset=True) == {"spot_id": None, "day_number": 1}


@pytest.mark.parametrize("body", [{"services": ["<script>"]}, {"hike_id": "12"}, {"day_number": True}])
def test_a_day_choice_of_the_wrong_type_is_refused(body):
    """Un service qui n'est pas un numéro, une rando en texte ou un jour à true sont refusés (422 dans la route)."""
    with pytest.raises(ValidationError):
        DayChoice(**body)


def test_a_day_city_needs_both_the_day_and_the_city():
    """La ville d'un jour demande le numéro du jour et celui de la ville ; l'un sans l'autre est refusé."""
    with pytest.raises(ValidationError):
        DayCity(city_id=5)


def test_an_idea_choice_needs_a_real_idea_number():
    """Ajouter une idée sans son numéro, ou avec un numéro nul, est refusé."""
    with pytest.raises(ValidationError):
        PepiteChoice(day_number=1)
    with pytest.raises(ValidationError):
        PepiteChoice(day_number=1, pepite_id=0)
