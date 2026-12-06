"""
Tests de l'attente des recherches de pépites à l'arrêt de l'API (services/pepite_service.py, backend/main.py) :
un déploiement ne coupe pas une recherche de Vany en cours.
"""
import threading

import main
from services import pepite_service


def test_wait_returns_at_once_when_nothing_runs():
    """Sans recherche de pépites en cours, l'attente à l'arrêt rend la main tout de suite, sans dormir."""
    assert pepite_service.wait_for_background_tasks(max_seconds=5, pause_seconds=60) == 0


def test_wait_lasts_until_the_search_is_finished(monkeypatch):
    """Une recherche de pépites en cours est attendue jusqu'à sa fin : l'arrêt ne la coupe pas au milieu."""
    monkeypatch.setattr(pepite_service, "_searching", {(1, 1)})
    finish = threading.Timer(0.05, lambda: pepite_service._searching.clear())
    finish.start()
    assert pepite_service.wait_for_background_tasks(max_seconds=5, pause_seconds=0.01) == 0


def test_wait_gives_up_after_its_limit(monkeypatch):
    """Une recherche qui ne finit pas est abandonnée après le temps permis, et l'attente dit combien restent."""
    monkeypatch.setattr(pepite_service, "_preparing", {(1, 1), (1, 2)})
    assert pepite_service.wait_for_background_tasks(max_seconds=0.03, pause_seconds=0.01) == 2


def test_api_shutdown_waits_for_pepite_searches(monkeypatch):
    """À l'arrêt, l'API attend les recherches de pépites en cours, avec le temps prévu pour un déploiement."""
    waits = []
    monkeypatch.setattr(pepite_service, "_completing", {(3, 1)})
    monkeypatch.setattr(pepite_service, "wait_for_background_tasks", lambda seconds: waits.append(seconds) or 0)
    main.finish_pepite_searches()
    assert waits == [main.SHUTDOWN_WAIT_SECONDS]
