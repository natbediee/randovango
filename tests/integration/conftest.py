"""
Ce que partagent les tests d'intégration : l'application entière, branchée sur une vraie base MySQL jetable.

Les tests de tests/unit/api remplacent la base par de fausses lignes : une requête SQL fausse n'y est pas vue. Ici, la
demande passe par tout le chemin, comme quand le site appelle l'API : route, contrôle d'accès, service, SQL, réponse.

La base du projet n'est jamais touchée : ces tests vident les tables entre deux tests. Ils parlent donc à un autre
serveur MySQL, sur le port 3307 (la base du projet est sur le port 3306), avec un mot de passe qui n'ouvre que lui.
Le README de tests/ dit comment le démarrer.
"""
import os

# À poser avant tout import du backend, qui lit ces valeurs au chargement. Un .env présent sur la machine ne les
# remplace pas : load_dotenv garde une variable déjà posée.
DB_PORT = 3307
DB_NAME = "randovango_test"
os.environ.update({"DB_HOST": "127.0.0.1", "DB_NAME": DB_NAME, "DB_ROOT": "root", "DB_ROOT_PSWD": "tests-integration",
                   "DB_USER": "randovango_test", "DB_PSWD": "tests-integration"})

import mysql.connector  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

real_connect = mysql.connector.connect


def connect_to_test_server(**options):
    """Toute connexion demandée par le backend part vers le port des tests : le backend, lui, ne choisit pas de port."""
    return real_connect(**options, port=DB_PORT)


@pytest.fixture(scope="session")
def test_database():
    """Crée toutes les tables avec le vrai script (db_init), une fois pour tous les tests, puis rend une connexion."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(mysql.connector, "connect", connect_to_test_server)
        from db_init.db_randovango import init_database
        from utils.db_utils import MySQLUtils

        init_database()
        connection = MySQLUtils.connect()
        connection.autocommit = True
        yield connection
        connection.close()


class TestBase:
    """Le petit outil des tests pour préparer la base et la relire."""
    __test__ = False   # ce n'est pas une classe de tests, malgré son nom

    def __init__(self, connection):
        self.cursor = connection.cursor(dictionary=True)

    def insert(self, table: str, **values) -> int:
        """Ajoute une ligne et rend son identifiant : insert("cities", name="Plougonvelin", latitude=48.34, ...)."""
        marks = ", ".join(["%s"] * len(values))
        self.cursor.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values()))
        return self.cursor.lastrowid

    def read(self, sql: str, *params) -> list:
        """Les lignes lues, en dictionnaires."""
        self.cursor.execute(sql, params)
        return self.cursor.fetchall()

    def empty(self) -> None:
        """Vide toutes les tables. Sans contrôle des clés étrangères, l'ordre des tables ne compte pas."""
        tables = self.read("SELECT table_name AS name FROM information_schema.tables WHERE table_schema = %s", DB_NAME)
        self.cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
        for table in tables:
            self.cursor.execute(f"DELETE FROM {table['name']}")
        self.cursor.execute("SET FOREIGN_KEY_CHECKS = 1")


@pytest.fixture
def base(test_database):
    """Une base vide au début de chaque test : aucun test ne dépend de ce qu'un autre a écrit."""
    base = TestBase(test_database)
    base.empty()
    return base


@pytest.fixture
def city(base) -> int:
    """Plougonvelin, la ville des tests."""
    return base.insert("cities", name="Plougonvelin", commune="Plougonvelin", latitude=48.34, longitude=-4.70)


@pytest.fixture
def api(base):
    """Le site vu de l'extérieur : l'application entière (main.py), sans cookie."""
    from main import app

    return TestClient(app)


@pytest.fixture
def admin_api(api, monkeypatch):
    """
    L'application appelée par l'administratrice : un vrai jeton de compte dans le cookie. Son rôle est donné ici, car
    les comptes sont dans une autre base (SQLite) ; les refus sont testés dans tests/functional.
    """
    from api import dependencies
    from services.authentification import AUTH_COOKIE_NAME, create_access_token

    monkeypatch.setattr(dependencies, "get_roles_for_user", lambda user_id: {"admin"})
    api.cookies.set(AUTH_COOKIE_NAME, create_access_token({"user_id": 7, "username": "camille"}))
    return api
