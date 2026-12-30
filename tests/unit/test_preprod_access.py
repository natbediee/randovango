"""
La préproduction n'est ouverte qu'aux personnes invitées (issue #451) : nginx demande un identifiant sur tout le site.
On lit ici les fichiers de configuration comme du texte ; le refus lui-même s'essaie avec un vrai nginx
(docs/livraison.md, partie 11).
"""
from pathlib import Path

from test_compose_ports import published_ports, service_block

ROOT = Path(__file__).resolve().parents[2]


def config_lines(path: str) -> list:
    """Rend les lignes utiles d'un fichier de configuration : sans retrait, sans commentaire ni ligne vide."""
    lines = [line.strip() for line in (ROOT / path).read_text(encoding="utf-8").splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def test_access_is_checked_on_the_whole_site():
    """La vérification est demandée hors de tout bloc « server » : aucune adresse n'y échappe."""
    lines = config_lines("nginx/preprod/access.conf")
    assert lines.index("auth_request /__access;") < lines.index("server {")


def test_guest_list_is_the_only_way_in():
    """Le vérificateur cherche l'identifiant dans la liste des personnes invitées, et n'est joignable que par nginx."""
    lines = config_lines("nginx/preprod/access.conf")
    assert "auth_basic_user_file /etc/nginx/access/invites;" in lines
    assert "listen 127.0.0.1:8081;" in lines
    assert "internal;" in config_lines("nginx/preprod/access_location.conf")


def test_guest_cookie_is_protected():
    """Le cookie qui garde l'identifiant d'invité ne part qu'en HTTPS et reste invisible des scripts des pages."""
    cookie = [line for line in config_lines("nginx/preprod/access.conf") if "randovango_access=" in line]
    assert len(cookie) == 1
    assert "HttpOnly; Secure; SameSite=Lax" in cookie[0]


def test_site_configuration_never_touches_the_access():
    """La configuration commune ne règle pas l'accès : ni demandé en local, ni levé (« off ») en préproduction."""
    lines = config_lines("nginx/randovango.conf")
    assert not [line for line in lines if line.startswith(("auth_", "satisfy"))]
    assert "include /etc/nginx/server.d/*.conf;" in lines


def test_dev_nginx_does_not_read_the_access_files():
    """Sur le poste de développement, nginx ne lit que les .conf du dossier nginx/ : le site local reste ouvert."""
    assert [path.name for path in (ROOT / "nginx").glob("*.conf")] == ["randovango.conf"]
    assert "- ./nginx:/etc/nginx/conf.d:ro" in [line.strip() for line in service_block("docker-compose.yml", "nginx")]


def test_preprod_image_contains_the_access_files():
    """L'image de préproduction porte la demande d'identifiant : elle ne dépend d'aucun fichier posé sur le serveur."""
    lines = config_lines("Dockerfile.nginx")
    assert "COPY nginx/preprod/access.conf /etc/nginx/conf.d/access.conf" in lines
    assert "COPY nginx/preprod/access_location.conf /etc/nginx/server.d/access_location.conf" in lines


def test_guest_list_comes_from_the_server_read_only():
    """La liste des personnes invitées est un dossier du serveur, branché en lecture seule : rien à reconstruire."""
    nginx = [line.strip() for line in service_block("docker-compose.preprod.yml", "nginx")]
    assert "- ./access:/etc/nginx/access:ro" in nginx


def test_guest_list_stays_out_of_git_and_images():
    """La liste des personnes invitées ne part ni dans git, ni dans une image publiée."""
    assert "/access/" in config_lines(".gitignore")
    assert "access/" in config_lines(".dockerignore")


def test_preprod_site_only_on_localhost_until_https():
    """Par défaut, la préproduction ne répond que sur la machine : aucun identifiant ne circule en clair sur Internet."""
    assert published_ports("docker-compose.preprod.yml", "nginx") == ["${HTTP_PORT:-127.0.0.1:80}:80"]
