"""
Le front d'une branche lit le .env du projet principal, que Docker range à côté du code (docker-compose.branche.yml).
On copie app.py dans un dossier temporaire, avec un faux .env : aucun vrai .env n'est lu.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def value_read_by_front(folder: Path) -> str:
    """Démarre le app.py copié dans ce dossier et rend la valeur de TEST_BRANCHE qu'il a lue."""
    # Un processus à part : les variables lues ici ne se mêlent pas à celles des autres tests.
    code = "import app, os; print(os.getenv('TEST_BRANCHE'))"
    environment = {name: value for name, value in os.environ.items() if name != "TEST_BRANCHE"}
    result = subprocess.run([sys.executable, "-c", code], cwd=folder, env=environment,
                            capture_output=True, text=True, check=True)
    return result.stdout.strip()


def make_branch_folder(tmp_path: Path) -> Path:
    """Prépare les dossiers du conteneur : le code dans app/, le .env du projet principal à côté."""
    folder = tmp_path / "app"
    folder.mkdir()
    shutil.copy(ROOT / "frontend" / "app.py", folder)
    (tmp_path / ".env").write_text("TEST_BRANCHE=principal\n", encoding="utf-8")
    return folder


def test_new_branch_reads_main_env(tmp_path):
    """Dans un dossier de branche neuf, sans frontend/.env, le front lit le .env rangé à côté du code."""
    assert value_read_by_front(make_branch_folder(tmp_path)) == "principal"


def test_empty_env_left_by_docker_does_not_hide_main_env(tmp_path):
    """Une branche déjà lancée garde un frontend/.env vide, créé par Docker : le .env principal est lu quand même."""
    folder = make_branch_folder(tmp_path)
    (folder / ".env").touch()
    assert value_read_by_front(folder) == "principal"


def test_branch_env_is_not_mounted_inside_the_code_folder():
    """Le .env n'est pas monté dans le code de la branche : le premier lancement d'un dossier neuf échouait (#588)."""
    compose = (ROOT / "docker-compose.branche.yml").read_text(encoding="utf-8")
    # Les lignes de montage seulement : un commentaire du fichier cite l'ancien emplacement.
    mounts = [line.strip() for line in compose.splitlines() if line.strip().startswith("- ../randovango/.env:")]
    assert mounts == ["- ../randovango/.env:/usr/src/.env:ro"] * 2
