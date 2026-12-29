"""
La chaîne de livraison (.github/workflows/ci.yml) : une image n'est livrée qu'après l'évaluation de l'agent des services
validée, la chaîne ne tient aucun secret, donc ne peut faire aucun appel payant, et les tests d'intégration tournent
aussi la nuit. On lit le fichier comme du texte (pas de bibliothèque YAML dans les dépendances), comme
test_compose_ports.py.
"""
import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"


def job_block(job: str) -> str:
    """Le texte d'une tâche du workflow : de « <tâche>: » (retrait de 2 espaces) jusqu'à la tâche suivante."""
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index(f"\n  {job}:\n")
    following = re.search(r"\n  [a-z][a-z-]*:\n", text[start + 1:])
    return text[start:start + 1 + following.start()] if following else text[start:]


def test_the_images_wait_for_the_agent_evaluation():
    """Les images ne sont construites ni publiées qu'une fois l'évaluation de l'agent des services validée."""
    assert "needs: [lint-and-unit-tests, agent]" in job_block("images")


def test_the_agent_job_has_its_three_steps():
    """La tâche de l'agent a ses étapes : tests des données, tests de l'agent, évaluation et validation au seuil."""
    agent = job_block("agent")
    for step in ("Tests des données", "Tests de l'agent", "Évaluation et validation"):
        assert f"- name: {step}" in agent
    assert "python -m agents.evaluate_services --jeu ../tests/evaluation" in agent


def test_the_paid_evaluation_never_runs_in_the_chain():
    """La chaîne ne lance jamais l'évaluation réelle, payante : elle reste à la main, dans le conteneur."""
    assert "--reel" not in WORKFLOW.read_text(encoding="utf-8")


def test_the_chain_holds_no_secret_but_the_github_token():
    """Le seul secret de la chaîne est le jeton que GitHub donne à chaque lancement : aucune clé d'un modèle payant."""
    secrets = set(re.findall(r"secrets\.(\w+)", WORKFLOW.read_text(encoding="utf-8")))
    assert secrets == {"GITHUB_TOKEN"}


def test_the_backend_image_carries_the_prompt_versions():
    """L'image du backend porte la version des consignes de l'agent, en étiquette et dans ses métadonnées."""
    images = job_block("images")
    assert "value=agent-${{ needs.agent.outputs.prompt_versions }},enable=${{ matrix.image == 'backend' }}" in images
    assert "org.randovango.agent.prompt-versions=" in images


def test_the_integration_tests_also_run_every_night():
    """Chaque nuit, la chaîne lance les tests d'intégration : le déclencheur est là, et rien n'écarte leur tâche."""
    assert "\n  schedule:\n    - cron:" in WORKFLOW.read_text(encoding="utf-8")
    tests = job_block("lint-and-unit-tests")
    assert "run: pytest tests/integration" in tests
    assert "\n    if:" not in tests   # une condition sur la tâche pourrait la sauter la nuit


def test_no_job_only_prints_text():
    """L'onglet Actions ne montre plus la tâche de nuit provisoire, qui affichait du texte sans rien vérifier."""
    assert "placeholder" not in WORKFLOW.read_text(encoding="utf-8").lower()
