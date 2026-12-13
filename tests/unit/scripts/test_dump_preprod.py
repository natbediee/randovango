"""
Dump de la préproduction (scripts/dump_preprod.py) : aucune donnée de voyageur ne part vers la préproduction.
Sans Docker : on vérifie les commandes et la liste des tables, pas un vrai dump.
"""
import re
from pathlib import Path

import dump_preprod

DB_INIT = Path(__file__).resolve().parents[3] / "backend" / "db_init" / "db_randovango.py"


def create_statements() -> dict:
    """Le texte de chaque CREATE TABLE de db_init, rangé par nom de table."""
    source = DB_INIT.read_text(encoding="utf-8")
    blocks = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\) ENGINE", source, flags=re.DOTALL)
    return {table: body for table, body in blocks}


def tables_tied_to_a_traveller() -> set:
    """
    Les tables qui disent quelque chose d'un voyageur : celles qui portent user_id ou user_token, puis, de proche en
    proche, celles qui dépendent d'une de ces tables (les jours d'un voyage, ce qui y est choisi).
    """
    statements = create_statements()
    tied = {table for table, body in statements.items() if re.search(r"\buser_(id|token)\b", body)}
    added = True
    while added:
        added = False
        for table, body in statements.items():
            if table not in tied and any(f"REFERENCES {other}(" in body for other in tied):
                tied.add(table)
                added = True
    return tied


def test_every_traveller_table_leaves_empty_or_filtered():
    """Chaque table de db_init rattachée à un voyageur part vide en préproduction, ou filtrée si elle y est en partie
    rattachée (les recherches de pépites, depuis leur clé vers les jours, issue #400)."""
    expected = set(dump_preprod.TRAVELLER_TABLES) | set(dump_preprod.PARTLY_TRAVELLER_TABLES)
    assert tables_tied_to_a_traveller() == expected


def test_a_partly_tied_table_keeps_only_its_rows_without_a_trip():
    """Une table en partie rattachée l'est par une seule clé facultative, et seules ses lignes où cette clé est vide
    partent : une table de voyageur ne peut pas passer pleine par cette liste."""
    statements = create_statements()
    for table, condition in dump_preprod.PARTLY_TRAVELLER_TABLES.items():
        body = statements[table]
        links = re.findall(r"FOREIGN KEY \((\w+)\) REFERENCES (\w+)\(", body)
        tied_columns = [column for column, other in links if other in dump_preprod.TRAVELLER_TABLES]
        assert len(tied_columns) == 1
        column = tied_columns[0]
        assert condition == f"{column} IS NULL"
        definition = re.search(rf"^\s*{column} (.*)$", body, re.M).group(1)
        assert "NOT NULL" not in definition
        assert not re.search(r"\buser_(id|token)\b", body)


def test_partial_dump_keeps_rows_without_a_trip():
    """Les recherches de pépites partent avec leurs lignes sans jour seulement, et ne sont pas dans le dump complet."""
    command = dump_preprod.partial_command("pepite_recherches", "trip_day_id IS NULL")
    assert '--where="trip_day_id IS NULL"' in command
    assert command.endswith(" pepite_recherches")
    assert '--ignore-table="$MYSQL_DATABASE".pepite_recherches' in dump_preprod.data_command()


def test_data_dump_skips_the_traveller_tables():
    """Le dump des données laisse de côté chaque table des voyages, et garde le reste de la base."""
    command = dump_preprod.data_command()
    for table in dump_preprod.TRAVELLER_TABLES:
        assert f'--ignore-table="$MYSQL_DATABASE".{table}' in command
    assert "--single-transaction" in command


def test_structure_dump_has_no_rows():
    """Les tables des voyages partent avec leur structure seulement, sans aucune ligne."""
    command = dump_preprod.structure_command()
    assert "--no-data" in command
    assert command.endswith(" ".join(dump_preprod.TRAVELLER_TABLES))


def test_all_parts_end_in_one_file(tmp_path):
    """Les parties du dump sont réunies dans un seul fichier, dans l'ordre : données, voyages vides, recherches filtrées."""
    first, second, third = tmp_path / "a.sql", tmp_path / "b.sql", tmp_path / "c.sql"
    target = tmp_path / "mysql.sql"
    first.write_text("-- données\n")
    second.write_text("-- voyages vides\n")
    third.write_text("-- recherches sans voyage\n")
    dump_preprod.join_files([first, second, third], target)
    assert target.read_text() == "-- données\n-- voyages vides\n-- recherches sans voyage\n"
