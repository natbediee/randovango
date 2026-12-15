"""
L'API ne se joint que par nginx (issue #294) : nginx écrit lui-même l'en-tête X-Real-IP, que les plafonds
comptés par adresse IP lisent. Un appel direct sur le port 8000 depuis un autre appareil pourrait le falsifier.
On lit ici les fichiers compose comme du texte (pas de bibliothèque YAML dans les dépendances) et on regarde le
service backend.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def service_block(compose_file: str, service: str) -> list:
    """Rend les lignes du service demandé : de « <service>: » jusqu'au service suivant (retrait de 2 espaces)."""
    lines = (ROOT / compose_file).read_text(encoding="utf-8").splitlines()
    start = lines.index(f"  {service}:")
    block = []
    for line in lines[start + 1:]:
        # Une ligne retirée de 2 espaces ouvre le service suivant ; une ligne sans retrait, une autre section.
        if line and not line.startswith("   ") and not line.startswith("  #"):
            break
        block.append(line)
    return block


def published_ports(compose_file: str, service: str) -> list:
    """Rend les ports publiés (section « ports: ») du service, sans les guillemets."""
    ports = []
    in_ports = False
    for line in service_block(compose_file, service):
        stripped = line.strip()
        if stripped == "ports:":
            in_ports = True
        elif in_ports and stripped.startswith("- "):
            ports.append(stripped[2:].strip('"'))
        elif in_ports and stripped and not stripped.startswith("#"):
            in_ports = False
    return ports


def test_dev_api_port_only_on_localhost():
    """Sur le poste de développement, l'API n'est publiée que sur 127.0.0.1 : localhost:8000/docs seulement."""
    ports = published_ports("docker-compose.yml", "backend")
    assert ports == ["127.0.0.1:8000:8000"]


def test_preprod_api_has_no_published_port():
    """En préproduction, l'API ne publie aucun port : seul nginx la joint, par le réseau interne de Docker."""
    assert published_ports("docker-compose.preprod.yml", "backend") == []
