"""
Le dump qui remplit la base de la préproduction, fait sur le poste de développement.

Pourquoi un dump à part de la sauvegarde : la sauvegarde (scripts/backup.py) garde tout, y compris les voyages des
voyageurs et la base des comptes. La préproduction, elle, ne reçoit aucune donnée de voyageur réel :
- les tables des voyages (TRAVELLER_TABLES) partent vides, avec leur structure seulement ;
- la base des comptes (rando_users.sqlite) ne part pas : la préproduction a ses comptes de démonstration.
Tout le reste part : villes, randos, spots, services, pépites, passages des agents.

Ce que le script écrit dans le dossier choisi :
- mysql.sql        : la base MySQL, sans les lignes des voyages ;
- mongo.archive.gz : la base Mongo (les traces GPX des randos, aucune donnée de voyageur).
Ces fichiers ne sont pas chiffrés : on les copie sur la machine de préproduction, puis on les efface des deux côtés
(docs/livraison.md).

Lancement (depuis le dossier du projet, conteneurs démarrés) :
    python3 scripts/dump_preprod.py --dossier ~/randovango-preprod-dump
Le script tourne sur la machine, pas dans un conteneur, comme scripts/backup.py dont il reprend les fonctions.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from backup import MYSQL_CONTAINER, dump_mongo, is_complete_mysql_dump, run_in_container

# Les tables rattachées à un voyageur : ses voyages, leurs jours, ce qu'il y a choisi, ses choix de carburant.
# Une nouvelle table qui porte user_id ou user_token, ou qui dépend d'un voyage, s'ajoute ici : un test le vérifie
# (tests/unit/scripts/test_dump_preprod.py).
TRAVELLER_TABLES = ("trip_plans", "trip_days", "trip_day_pois", "trip_day_pepites", "fuel_choices")

# Les mêmes options que la sauvegarde (expliquées dans docs/exploitation.md). Le mot de passe est lu dans le
# conteneur ($MYSQL_ROOT_PASSWORD) : il ne passe pas par ce script.
MYSQLDUMP = ('MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -u root --single-transaction --no-tablespaces '
             '--set-gtid-purged=OFF --skip-masking-policies')


def data_command() -> str:
    """La commande qui exporte toute la base, structure et lignes, sauf les tables des voyages."""
    ignored = " ".join(f'--ignore-table="$MYSQL_DATABASE".{table}' for table in TRAVELLER_TABLES)
    return f'{MYSQLDUMP} --routines --triggers {ignored} "$MYSQL_DATABASE"'


def structure_command() -> str:
    """La commande qui exporte la structure des tables des voyages, sans aucune ligne (--no-data)."""
    return f'{MYSQLDUMP} --no-data "$MYSQL_DATABASE" {" ".join(TRAVELLER_TABLES)}'


def join_files(first: Path, second: Path, target: Path) -> None:
    """Écrit first puis second dans target : un seul fichier à recharger en préproduction."""
    with open(target, "wb") as output:
        for part in (first, second):
            output.write(part.read_bytes())


def dump_mysql_without_travellers(folder: Path) -> Path:
    """Fait le dump MySQL de la préproduction dans folder/mysql.sql, et vérifie que ses deux parties sont complètes."""
    data, structure = folder / "mysql_donnees.sql", folder / "mysql_voyages_vides.sql"
    run_in_container(MYSQL_CONTAINER, data_command(), output=data)
    run_in_container(MYSQL_CONTAINER, structure_command(), output=structure)
    for part in (data, structure):
        if not is_complete_mysql_dump(part):
            sys.exit(f"Dump MySQL incomplet ({part}) : rien n'est à copier.")
    target = folder / "mysql.sql"
    join_files(data, structure, target)
    data.unlink()
    structure.unlink()
    return target


def parse_arguments() -> argparse.Namespace:
    """Lit les options de la ligne de commande."""
    parser = argparse.ArgumentParser(description="Dump des bases pour la préproduction, sans données de voyageurs.")
    parser.add_argument("--dossier", type=Path, required=True, help="dossier où écrire mysql.sql et mongo.archive.gz")
    return parser.parse_args()


def main() -> None:
    """Fait les deux dumps de la préproduction, puis dit quoi en faire."""
    folder = parse_arguments().dossier.expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    print("Dump de MySQL, sans les voyages…")
    dump_mysql_without_travellers(folder)
    print("Dump de Mongo…")
    dump_mongo(folder / "mongo.archive.gz")
    print(f"\nÉcrits dans {folder} : mysql.sql et mongo.archive.gz.")
    print("À copier sur la machine de préproduction, puis à effacer ici (docs/livraison.md).")


if __name__ == "__main__":
    main()
