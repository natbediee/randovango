"""
Tests du travailleur de la file des passages (backend/passage_worker.py, issue #397) : le programme à part de l'API qui
fait partir les passages, et que le rechargement de l'API après un git pull ne coupe plus.
"""
import passage_worker
from services import passage_queue, passage_steps


def test_the_worker_starts_the_queue_then_waits(monkeypatch):
    """Le travailleur lance les fils de la file, puis reste en vie pour eux : c'est lui, pas l'API, qui fait les passages (28 novembre 2026)."""
    calls = []
    monkeypatch.setattr(passage_queue, "start_worker", lambda: calls.append("file lancée"))
    monkeypatch.setattr(passage_worker, "wait_forever", lambda: calls.append("attente"))
    passage_worker.main()
    assert calls == ["file lancée", "attente"]


def test_a_long_wait_is_written_once_in_the_log(monkeypatch):
    """Le budget atteint toute une nuit ne fait qu'une ligne au journal, même si la file regarde toutes les 15 secondes."""
    lines = []
    monkeypatch.setattr(passage_queue.logger, "info", lines.append)
    monkeypatch.setattr(passage_queue, "_last_waits", {})
    step = passage_steps.STEPS_BY_KEY["services"]
    for reason in ["budget du jour atteint", "budget du jour atteint", None, "budget du jour atteint"]:
        passage_queue.log_wait(step, reason)
    assert lines == ["[file services] attend : budget du jour atteint"] * 2
