"""
Le journal des connexions auth_log ne garde aucun jeton (carte #61) : ni les nouvelles lignes
(services/authentification.py insert_auth_log), ni les anciennes, effacées par db_init/db_users.py.
Les tables du déblocage de Vany (issue #23) tiennent leurs règles : un droit par compte, un code pour un seul compte.
La base SQLite est la vraie structure, créée en mémoire.
"""
import importlib
import sqlite3

import pytest

from services import authentification

SEED_VARIABLES = ("SEED_ADMIN_PASSWORD", "SEED_CONTRIBUTOR1_PASSWORD", "SEED_USER1_PASSWORD", "SEED_CONTRIBUTOR2_PASSWORD")


@pytest.fixture
def db_users(monkeypatch):
    """Le script db_users.py, qui lit les mots de passe des comptes de départ dès son import."""
    for name in SEED_VARIABLES:
        monkeypatch.setenv(name, "mot-de-passe-de-test")
    return importlib.import_module("db_init.db_users")


@pytest.fixture
def conn(db_users):
    """Une base des comptes vide, avec la vraie structure de db_users.py."""
    connection = sqlite3.connect(":memory:")
    connection.executescript(db_users.DDL)
    return connection


def stored_tokens(conn) -> list:
    return [row[0] for row in conn.execute("SELECT token FROM auth_log")]


def test_new_log_lines_hold_no_token(conn, monkeypatch):
    """Une connexion notée dans auth_log n'y laisse pas de jeton : la colonne token reste vide."""
    conn.execute("INSERT INTO users(id, username, password_hash) VALUES (7, 'camille', 'hash')")
    monkeypatch.setattr(authentification, "connect", lambda: conn)
    authentification.insert_auth_log(7, "camille", "login", "/auth/login", 200)
    assert stored_tokens(conn) == [None]


def test_log_line_keeps_the_visitor_address(conn, monkeypatch):
    """Une ligne de auth_log garde l'adresse du visiteur : avant l'issue #281, ip_address restait toujours vide."""
    monkeypatch.setattr(authentification, "connect", lambda: conn)
    authentification.insert_auth_log(None, "inconnu", "failed_login", "/auth/login", 401, ip_address="203.0.113.5")
    assert conn.execute("SELECT ip_address FROM auth_log").fetchall() == [("203.0.113.5",)]


def test_old_tokens_are_erased(db_users, conn):
    """Les jetons gardés en clair avant la carte #61 sont effacés, les autres colonnes restent."""
    conn.executemany("INSERT INTO auth_log(username, token, action, route, status_code) VALUES (?, ?, 'login', '/auth/login', 200)",
                     [("camille", "eyJ.ancien.jeton"), ("louis", "eyJ.autre.jeton"), ("anne", None)])
    assert db_users.forget_stored_tokens(conn) == 2
    assert stored_tokens(conn) == [None, None, None]
    assert [row[0] for row in conn.execute("SELECT username FROM auth_log")] == ["camille", "louis", "anne"]


def test_erasing_tokens_twice_is_harmless(db_users, conn):
    """Relancer db_users.py ne fait rien de plus : la seconde fois, il n'y a plus de jeton à effacer."""
    conn.execute("INSERT INTO auth_log(username, token, action, route, status_code) VALUES ('camille', 'eyJ.jeton', 'login', '/auth/login', 200)")
    db_users.forget_stored_tokens(conn)
    assert db_users.forget_stored_tokens(conn) == 0


def test_deleted_account_loses_its_sessions(conn):
    """Un compte supprimé perd ses sessions ouvertes (issue #62) : son jeton de rafraîchissement ne retrouve plus rien."""
    conn.execute("INSERT INTO users(id, username, password_hash) VALUES (7, 'camille', 'hash')")
    conn.execute("INSERT INTO refresh_sessions(user_id, token_hash) VALUES (7, 'empreinte')")
    conn.execute("DELETE FROM users WHERE id = 7")
    assert conn.execute("SELECT COUNT(*) FROM refresh_sessions").fetchone()[0] == 0


def add_account_with_code(conn) -> None:
    """Un contributeur (1) qui a donné un code, et un compte (7) qui l'a utilisé pour débloquer Vany."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("INSERT INTO users(id, username, password_hash) VALUES (1, 'contributor1', 'hash'), (7, 'camille', 'hash')")
    conn.execute("INSERT INTO vany_codes(id, code, owner_id, expires_at, used_at) "
                 "VALUES (3, 'VANY-AB12-CD34', 1, '2027-01-31', '2026-12-15')")
    conn.execute("INSERT INTO vany_access(user_id, source, code_id) VALUES (7, 'code', 3)")


def test_account_has_only_one_vany_right(conn):
    """Un compte n'a qu'un seul droit Vany : un second déblocage est refusé par la base (issue #23)."""
    add_account_with_code(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO vany_access(user_id, source) VALUES (7, 'payment')")


def test_vany_code_serves_only_once(conn):
    """Un code Vany ne débloque qu'un seul compte : le donner à un second compte est refusé par la base (issue #23)."""
    add_account_with_code(conn)
    conn.execute("INSERT INTO users(id, username, password_hash) VALUES (8, 'louis', 'hash')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO vany_access(user_id, source, code_id) VALUES (8, 'code', 3)")


def test_vany_right_source_is_code_or_payment(conn):
    """Le droit Vany vient d'un code ou d'un paiement, rien d'autre (issue #23)."""
    add_account_with_code(conn)
    conn.execute("INSERT INTO users(id, username, password_hash) VALUES (8, 'louis', 'hash')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO vany_access(user_id, source) VALUES (8, 'console')")


def test_deleted_account_loses_its_vany_right_but_the_code_stays_used(conn):
    """Un compte supprimé perd son droit Vany, mais son code reste marqué utilisé : il ne redevient pas libre (issue #23)."""
    add_account_with_code(conn)
    conn.execute("DELETE FROM users WHERE id = 7")
    assert conn.execute("SELECT COUNT(*) FROM vany_access").fetchone()[0] == 0
    assert conn.execute("SELECT used_at FROM vany_codes WHERE id = 3").fetchone()[0] == "2026-12-15"


@pytest.mark.parametrize("username", ["admin", "Admin", "ADMIN", "  admin  "])
def test_two_accounts_cannot_share_a_name(conn, username):
    """« Admin » ou «  admin  » est refusé par la base quand le compte admin existe déjà (issue #576)."""
    conn.execute("INSERT INTO users(username, password_hash) VALUES ('admin', 'hash')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users(username, password_hash) VALUES (?, 'hash')", (username,))


def test_existing_accounts_stay_the_same_when_the_structure_is_replayed(db_users, conn):
    """Relancer db_users.py sur une base d'avant l'index l'ajoute sans toucher aux comptes en place (issue #576)."""
    conn.execute("DROP INDEX users_username_normalized")
    conn.execute("INSERT INTO users(username, password_hash) VALUES ('admin', 'hash'), ('Camille', 'hash')")
    accounts = conn.execute("SELECT * FROM users").fetchall()
    conn.commit()
    conn.executescript(db_users.DDL)
    assert conn.execute("SELECT * FROM users").fetchall() == accounts
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users(username, password_hash) VALUES ('camille', 'hash')")


def test_existing_duplicate_stops_the_script_and_keeps_both_accounts(db_users, conn):
    """Sur une base qui a déjà « admin » et « Admin », le script s'arrête avec une erreur, sans supprimer de compte (issue #576)."""
    conn.execute("DROP INDEX users_username_normalized")
    conn.execute("INSERT INTO users(username, password_hash) VALUES ('admin', 'hash'), ('Admin', 'hash')")
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        conn.executescript(db_users.DDL)
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2
