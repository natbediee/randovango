"""La structure de la base se rejoue sans risque : seuls les colonnes, les index et les clés étrangères absents
ou différents sont ajoutés."""
from db_init.db_randovango import (add_missing_columns, add_missing_foreign_keys, add_missing_indexes,
                                   parse_create_table, wanted_delete_rule)

STATEMENT = """
            CREATE TABLE IF NOT EXISTS exemple (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                nom VARCHAR(10) NOT NULL DEFAULT 'a, b',
                parent_id INT,
                UNIQUE (nom),
                INDEX idx_nom (nom),
                FOREIGN KEY (parent_id) REFERENCES exemple(id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """


class FakeCursor:
    def __init__(self, existing):
        self.existing = existing
        self.calls = []

    def execute(self, query, params=None):
        self.calls.append(query)

    def fetchall(self):
        return [(column,) for column in self.existing]


def test_parse_separates_columns_from_keys():
    """La définition d'une table est lue en colonnes d'un côté, clés étrangères de l'autre."""
    table, columns, foreign_keys = parse_create_table(STATEMENT)
    assert table == "exemple"
    assert columns == {"id": "INT NOT NULL AUTO_INCREMENT PRIMARY KEY", "nom": "VARCHAR(10) NOT NULL DEFAULT 'a, b'",
                       "parent_id": "INT"}
    assert foreign_keys == {"parent_id": "FOREIGN KEY (parent_id) REFERENCES exemple(id) ON DELETE CASCADE"}


def test_a_missing_column_is_added_with_its_foreign_key():
    """Une colonne absente est ajoutée, avec sa clé étrangère."""
    cursor = FakeCursor(["id", "nom"])
    assert add_missing_columns(cursor, "base", STATEMENT) == ["parent_id"]
    assert cursor.calls[1:] == ["ALTER TABLE exemple ADD COLUMN parent_id INT",
                                "ALTER TABLE exemple ADD FOREIGN KEY (parent_id) REFERENCES exemple(id) ON DELETE CASCADE"]


def test_a_complete_table_is_left_alone():
    """Une table complète n'est pas touchée."""
    cursor = FakeCursor(["id", "nom", "parent_id", "colonne_en_plus"])
    assert add_missing_columns(cursor, "base", STATEMENT) == []
    assert len(cursor.calls) == 1


def test_a_missing_named_index_is_added():
    """Un index nommé absent est ajouté."""
    cursor = FakeCursor(["PRIMARY", "nom"])
    assert add_missing_indexes(cursor, "base", STATEMENT) == ["idx_nom"]
    assert cursor.calls[1:] == ["ALTER TABLE exemple ADD INDEX idx_nom (nom)"]


def test_an_existing_index_is_left_alone():
    """Un index déjà là n'est pas recréé."""
    cursor = FakeCursor(["PRIMARY", "idx_nom"])
    assert add_missing_indexes(cursor, "base", STATEMENT) == []
    assert len(cursor.calls) == 1


def test_weather_unique_key_is_added_to_an_existing_base():
    """L'unicité de la météo absente d'une base existante est ajoutée : une seule météo par ville et par jour."""
    statement = """
            CREATE TABLE IF NOT EXISTS weather (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                date DATE NOT NULL,
                city_id INT NOT NULL,
                FOREIGN KEY (city_id) REFERENCES cities(id),
                UNIQUE KEY uq_weather_city_date (city_id, date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """
    cursor = FakeCursor(["PRIMARY", "city_id"])
    assert add_missing_indexes(cursor, "base", statement) == ["uq_weather_city_date"]
    assert cursor.calls[1:] == ["ALTER TABLE weather ADD UNIQUE KEY uq_weather_city_date (city_id, date)"]
    assert list(parse_create_table(statement)[1]) == ["id", "date", "city_id"]


def test_named_check_constraints_are_not_read_as_columns():
    """Les contrôles nommés des réglages des agents (CONSTRAINT … CHECK) ne sont pas pris pour des colonnes à ajouter."""
    statement = """
            CREATE TABLE IF NOT EXISTS agent_settings (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                daily_budget_usd DECIMAL(10,2) NOT NULL,
                CONSTRAINT chk_agent_settings_positive CHECK (daily_budget_usd >= 0)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """
    table, columns, foreign_keys = parse_create_table(statement)
    assert table == "agent_settings"
    assert list(columns) == ["id", "daily_budget_usd"]


UNIQUE_STATEMENT = """
            CREATE TABLE IF NOT EXISTS trip_days (
                id INT PRIMARY KEY AUTO_INCREMENT,
                trip_plan_id INT NOT NULL,
                day_number INT NOT NULL,
                UNIQUE KEY uq_trip_days_plan_day (trip_plan_id, day_number)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """


def test_a_missing_named_unique_key_is_added():
    """Une unicité nommée absente d'une base existante est ajoutée en unicité : un seul jour 2 par voyage (issue #398)."""
    cursor = FakeCursor(["PRIMARY", "trip_plan_id"])
    assert add_missing_indexes(cursor, "base", UNIQUE_STATEMENT) == ["uq_trip_days_plan_day"]
    assert cursor.calls[1:] == ["ALTER TABLE trip_days ADD UNIQUE KEY uq_trip_days_plan_day (trip_plan_id, day_number)"]


def test_an_existing_unique_key_is_left_alone():
    """Une unicité déjà là n'est pas recréée : db_init se relance sans erreur."""
    cursor = FakeCursor(["PRIMARY", "uq_trip_days_plan_day"])
    assert add_missing_indexes(cursor, "base", UNIQUE_STATEMENT) == []
    assert len(cursor.calls) == 1


def test_a_unique_key_is_not_read_as_a_column():
    """La ligne de l'unicité n'est pas prise pour une colonne à ajouter."""
    table, columns, foreign_keys = parse_create_table(UNIQUE_STATEMENT)
    assert list(columns) == ["id", "trip_plan_id", "day_number"]


RECHERCHES_STATEMENT = """
            CREATE TABLE IF NOT EXISTS pepite_recherches (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                trip_day_id INT,
                FOREIGN KEY (trip_day_id) REFERENCES trip_days(id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """


class FakeForeignKeyCursor:
    """Un faux curseur qui rend les clés étrangères déjà en base : (colonne, nom de la clé, règle de suppression)."""
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, query, params=None):
        self.calls.append(query)

    def fetchall(self):
        return self.rows


def test_delete_rule_is_read_from_the_definition():
    """La règle de suppression voulue se lit dans la ligne de la clé : CASCADE si écrite, sinon NO ACTION."""
    assert wanted_delete_rule("FOREIGN KEY (a) REFERENCES b(id) ON DELETE CASCADE") == "CASCADE"
    assert wanted_delete_rule("FOREIGN KEY (a) REFERENCES b(id)") == "NO ACTION"


def test_a_missing_foreign_key_is_added_to_an_existing_column():
    """Une recherche de pépites gagne sa clé vers les jours alors que la colonne trip_day_id existait déjà (issue #400)."""
    cursor = FakeForeignKeyCursor([])
    assert add_missing_foreign_keys(cursor, "base", RECHERCHES_STATEMENT) == ["trip_day_id"]
    assert cursor.calls[1:] == [
        "ALTER TABLE pepite_recherches ADD FOREIGN KEY (trip_day_id) REFERENCES trip_days(id) ON DELETE CASCADE"]


def test_a_foreign_key_with_another_delete_rule_is_replaced():
    """Une clé vers les jours sans cascade en base est retirée puis remise en cascade, comme pour les services retenus d'un jour (issue #400)."""
    cursor = FakeForeignKeyCursor([("trip_day_id", "pepite_recherches_ibfk_1", "NO ACTION")])
    assert add_missing_foreign_keys(cursor, "base", RECHERCHES_STATEMENT) == ["trip_day_id"]
    assert cursor.calls[1:] == [
        "ALTER TABLE pepite_recherches DROP FOREIGN KEY pepite_recherches_ibfk_1",
        "ALTER TABLE pepite_recherches ADD FOREIGN KEY (trip_day_id) REFERENCES trip_days(id) ON DELETE CASCADE"]


def test_a_matching_foreign_key_is_left_alone():
    """Une clé déjà conforme n'est pas touchée : db_init se relance sans erreur."""
    cursor = FakeForeignKeyCursor([("trip_day_id", "pepite_recherches_ibfk_1", "CASCADE")])
    assert add_missing_foreign_keys(cursor, "base", RECHERCHES_STATEMENT) == []
    assert len(cursor.calls) == 1


def test_a_foreign_key_without_rule_matches_no_action():
    """Une clé sans règle écrite correspond à NO ACTION en base et n'est pas remise à chaque lancement."""
    cursor = FakeForeignKeyCursor([("parent_id", "exemple_ibfk_1", "NO ACTION")])
    statement = STATEMENT.replace(" ON DELETE CASCADE", "")
    assert add_missing_foreign_keys(cursor, "base", statement) == []
