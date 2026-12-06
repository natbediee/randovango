"""
Tests de la création des bases au démarrage de l'API (backend/main.py) : elle n'a lieu que si ENV=dev est écrit,
jamais par défaut, pour qu'une préproduction où l'on oublie ENV ne crée pas les comptes de départ.
"""
import main


def test_auto_init_when_env_is_dev(monkeypatch):
    """Sur le poste de développement (ENV=dev écrit dans le .env), l'API crée les bases au démarrage."""
    monkeypatch.setenv("ENV", "dev")
    assert main.auto_init_enabled() is True


def test_no_auto_init_without_env(monkeypatch):
    """Sans ENV, l'API ne crée rien : cas de la préproduction où l'on oublierait la variable (issue de la livraison)."""
    monkeypatch.delenv("ENV", raising=False)
    assert main.auto_init_enabled() is False


def test_no_auto_init_in_preprod(monkeypatch):
    """En préproduction (ENV=preprod), l'API ne crée rien : la base vient d'un dump."""
    monkeypatch.setenv("ENV", "preprod")
    assert main.auto_init_enabled() is False
