"""
Invite une personne sur la préproduction, ou la retire (docs/livraison.md, partie 11).

À lancer sur le serveur, dans le dossier de la préproduction (celui de docker-compose.preprod.yml) :
    python3 invite.py testeur1              ajoute testeur1, ou lui donne un nouveau mot de passe
    python3 invite.py --retirer testeur1    retire testeur1 : sa prochaine demande est refusée
    python3 invite.py --liste               montre les personnes invitées

Le mot de passe est tiré au hasard et affiché une seule fois, dans un message prêt à copier : la liste ne garde que sa
version hachée, illisible. Il n'est écrit dans aucune commande, donc il ne reste pas dans l'historique du terminal.
"""
import argparse
import re
import secrets
import subprocess
from pathlib import Path

# La liste des personnes invitées, que nginx relit à chaque demande.
GUEST_LIST = Path("access/invites")
# Des minuscules, des chiffres et des tirets : rien qui se confonde ou se tape mal sur un téléphone.
NAME_FORMAT = re.compile(r"[a-z0-9-]+")


def guest_names() -> list:
    """Rend les noms des personnes invitées. Une ligne de la liste s'écrit « nom:mot de passe haché »."""
    if not GUEST_LIST.exists():
        return []
    return [line.split(":")[0] for line in GUEST_LIST.read_text(encoding="utf-8").splitlines() if line]


def site_address() -> str:
    """Rend l'adresse du site, lue dans le .env du serveur (ALLOWED_ORIGINS) ; un texte à compléter si elle manque."""
    env_file = Path(".env")
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("ALLOWED_ORIGINS="):
                # Plusieurs adresses se séparent par des virgules : la première est celle du site.
                return line.split("=", 1)[1].split(",")[0].strip()
    return "(adresse du site)"


def add_guest(name: str) -> str:
    """Ajoute la personne avec un mot de passe tiré au hasard, et le rend. Déjà invitée, elle change de mot de passe."""
    password = secrets.token_hex(8)
    GUEST_LIST.parent.mkdir(exist_ok=True)
    GUEST_LIST.touch()
    # -B : mot de passe haché avec bcrypt. -i : htpasswd le lit sur son entrée, il n'apparaît pas dans la commande.
    subprocess.run(["htpasswd", "-iB", str(GUEST_LIST), name], input=password, text=True, check=True,
                   capture_output=True)
    # nginx lit la liste sous un autre compte que celui du serveur : il lui faut le droit de lecture.
    GUEST_LIST.chmod(0o644)
    return password


def remove_guest(name: str) -> None:
    """Retire la personne de la liste."""
    subprocess.run(["htpasswd", "-D", str(GUEST_LIST), name], check=True, capture_output=True)


def invitation(name: str, password: str) -> str:
    """Rend les deux messages à envoyer : le mot de passe part à part, un seul message lu ne suffit pas pour entrer."""
    return (
        "--- Message 1, par mail ---\n"
        f"Voici l'adresse de Randovango : {site_address()}\n"
        f"Ton navigateur te demandera un nom d'utilisateur : {name}\n"
        "Je t'envoie le mot de passe à part. Accepte que ton navigateur l'enregistre : tu n'auras plus à le taper.\n\n"
        "--- Message 2, par un autre moyen (messagerie, téléphone) ---\n"
        f"{password}\n\n"
        "Ce mot de passe ne sera plus affiché. S'il est perdu, relance la même commande : elle en donne un nouveau."
    )


def main(arguments=None) -> None:
    """Lit la commande et fait ce qu'elle demande : ajouter, retirer ou montrer la liste."""
    parser = argparse.ArgumentParser(description="Invite une personne sur la préproduction, ou la retire.")
    parser.add_argument("name", nargs="?", metavar="nom", help="le nom d'invité, par exemple testeur1")
    parser.add_argument("--retirer", action="store_true", help="retire la personne au lieu de l'ajouter")
    parser.add_argument("--liste", action="store_true", help="montre les personnes invitées")
    options = parser.parse_args(arguments)

    # Lancé ailleurs, le script écrirait une liste que nginx ne lit pas, et l'invité serait refusé sans raison visible.
    if not Path("docker-compose.preprod.yml").exists():
        parser.error("lance ce script dans le dossier de la préproduction (celui de docker-compose.preprod.yml).")
    if options.liste:
        print("\n".join(guest_names()) or "Personne n'est invité : le site refuse tout le monde.")
        return
    if not options.name or not NAME_FORMAT.fullmatch(options.name):
        parser.error("donne un nom en minuscules, chiffres et tirets, par exemple testeur1.")
    if not options.retirer:
        print(invitation(options.name, add_guest(options.name)))
        return
    if options.name not in guest_names():
        parser.error(f"{options.name} n'est pas dans la liste.")
    remove_guest(options.name)
    print(f"{options.name} est retiré : sa prochaine demande sera refusée.")


if __name__ == "__main__":
    main()
