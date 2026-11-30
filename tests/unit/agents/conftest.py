"""
Ce que tous les tests des agents partagent.
La chaîne des services demande d'abord au registre si la commune est grande (api_registre.is_crowded) : sans ce
réglage, chaque test qui cherche une commune poserait la question au vrai registre, sur internet.
"""
import pytest

from etl.extract import api_registre


@pytest.fixture(autouse=True)
def register_size(monkeypatch):
    """
    Sans le dire, un test cherche une petite commune ; une commune à arrondissements (Marseille) reste une grande ville.
    Un test qui veut une grande ville sans arrondissements (Nice) remplace ce réglage par le sien.
    """
    monkeypatch.setattr(api_registre, "is_crowded", lambda city, activities, cap: city.get("insee") in api_registre.BOROUGHS)


@pytest.fixture(autouse=True)
def zone_register(monkeypatch):
    """Le registre autour d'une zone est vide, sans question au vrai registre : un test qui veut des lignes pose les siennes."""
    monkeypatch.setattr(api_registre, "load_zone_register", lambda *args: api_registre.empty_register())
