"""
Le script qui invite une personne sur la préproduction (issue #451). Il écrit la liste avec la vraie commande
htpasswd, dans un dossier temporaire.
"""
import invite
import pytest


@pytest.fixture(autouse=True)
def preprod_folder(tmp_path, monkeypatch):
    """Un faux dossier de préproduction, où chaque test se place : le vrai dossier du projet n'est jamais touché."""
    (tmp_path / "docker-compose.preprod.yml").touch()
    (tmp_path / ".env").write_text("DB_NAME=essai\nALLOWED_ORIGINS=https://preprod.exemple.fr\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_added_guest_gets_ready_messages(monkeypatch, capsys):
    """Ajouter une personne affiche l'adresse du site et son nom, puis le mot de passe dans un message à part."""
    monkeypatch.setattr(invite.secrets, "token_hex", lambda size: "mot-de-passe-d-essai")
    invite.main(["testeur1"])
    first, second = capsys.readouterr().out.split("--- Message 2")
    assert "https://preprod.exemple.fr" in first and "testeur1" in first
    assert "mot-de-passe-d-essai" not in first
    assert "mot-de-passe-d-essai" in second


def test_guest_list_keeps_only_the_hash(monkeypatch):
    """La liste garde le mot de passe haché, jamais en clair, et nginx a le droit de la lire."""
    monkeypatch.setattr(invite.secrets, "token_hex", lambda size: "mot-de-passe-d-essai")
    invite.main(["testeur1"])
    content = invite.GUEST_LIST.read_text(encoding="utf-8")
    assert content.startswith("testeur1:$2y$")
    assert "mot-de-passe-d-essai" not in content
    assert invite.GUEST_LIST.stat().st_mode & 0o777 == 0o644


def test_inviting_again_changes_the_password():
    """Inviter une personne déjà dans la liste lui donne un nouveau mot de passe, sans la mettre deux fois."""
    invite.main(["testeur1"])
    before = invite.GUEST_LIST.read_text(encoding="utf-8")
    invite.main(["testeur1"])
    assert invite.guest_names() == ["testeur1"]
    assert invite.GUEST_LIST.read_text(encoding="utf-8") != before


def test_removed_guest_leaves_the_others():
    """Retirer une personne laisse les autres invitées."""
    invite.main(["testeur1"])
    invite.main(["jury1"])
    invite.main(["--retirer", "testeur1"])
    assert invite.guest_names() == ["jury1"]


def test_removing_an_unknown_guest_is_an_error(capsys):
    """Retirer un nom absent (une faute de frappe) le dit, au lieu de laisser croire que la personne est partie."""
    invite.main(["testeur1"])
    with pytest.raises(SystemExit):
        invite.main(["--retirer", "testeur2"])
    assert "testeur2 n'est pas dans la liste" in capsys.readouterr().err


def test_list_shows_names_only(capsys):
    """La liste montre les noms, sans les mots de passe hachés ; vide, elle dit que le site refuse tout le monde."""
    invite.main(["--liste"])
    assert "refuse tout le monde" in capsys.readouterr().out
    invite.main(["testeur1"])
    capsys.readouterr()
    invite.main(["--liste"])
    assert capsys.readouterr().out == "testeur1\n"


@pytest.mark.parametrize("name", ["Jean Dupont", "test:eur", "../autre"])
def test_unusual_name_is_refused(name):
    """Un nom avec une majuscule, un espace ou un signe particulier est refusé : il casserait la liste."""
    with pytest.raises(SystemExit):
        invite.main([name])
    assert not invite.GUEST_LIST.exists()


def test_wrong_folder_is_refused(preprod_folder):
    """Lancé hors du dossier de la préproduction, le script s'arrête : nginx ne lirait pas la liste écrite."""
    (preprod_folder / "docker-compose.preprod.yml").unlink()
    with pytest.raises(SystemExit):
        invite.main(["testeur1"])
    assert not invite.GUEST_LIST.exists()
