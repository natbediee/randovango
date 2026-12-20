"""
Les codes Vany et le droit posé sur le compte (services/vany_codes.py, services/vany_access.py, issue #23).
La base des comptes est une vraie base SQLite, neuve à chaque test (fixture users_db de tests/conftest.py).
"""
import pytest

from services import vany_codes
from services.vany_access import has_vany_access
from services.vany_codes import (EXPIRED_CODE_MESSAGE, UNKNOWN_CODE_MESSAGE, USED_CODE_MESSAGE, create_code,
                                 generate_code, normalize_code, redeem_code)


@pytest.fixture
def accounts(users_db):
    """Un contributeur (1) qui donne les codes, et deux voyageurs avec un compte (7 et 8)."""
    with users_db() as conn:
        conn.execute("INSERT INTO users(id, username, password_hash) VALUES "
                     "(1, 'contributor1', 'hash'), (7, 'camille', 'hash'), (8, 'louis', 'hash')")
    return users_db


def add_code(connect, code: str, expires_at: str = "2999-01-01 00:00:00", used_at: str | None = None) -> None:
    """Range un code du contributeur 1 dans la base, avec sa date d'expiration et sa date d'usage."""
    with connect() as conn:
        conn.execute("INSERT INTO vany_codes(code, owner_id, expires_at, used_at) VALUES (?, 1, ?, ?)",
                     (code, expires_at, used_at))


def test_generated_code_is_readable():
    """Un code tiré au hasard a la forme VANY-XXXX-XXXX, sans O, 0, I ni 1, qui se confondent à la lecture."""
    code = generate_code()
    assert len(code) == 14 and code.startswith("VANY-") and code[9] == "-"
    assert not set(code) & set("O0I1")


def test_code_typed_in_lowercase_is_accepted():
    """Un code saisi en minuscules ou avec des espaces autour est lu comme le code rangé en base."""
    assert normalize_code("  vany-ab2c-de3f ") == "VANY-AB2C-DE3F"


def test_good_code_unlocks_vany_on_the_account(accounts):
    """Un bon code débloque Vany sur le compte, et le code est marqué utilisé."""
    add_code(accounts, "VANY-AAAA-BBBB")
    assert not has_vany_access(7)
    assert redeem_code(7, "vany-aaaa-bbbb") is None
    assert has_vany_access(7)
    with accounts() as conn:
        assert conn.execute("SELECT used_at FROM vany_codes").fetchone()[0] is not None
        assert conn.execute("SELECT source FROM vany_access WHERE user_id = 7").fetchone()[0] == "code"


def test_unknown_code_is_refused(accounts):
    """Un code inconnu est refusé avec un message clair, et le compte n'a pas Vany : avant, n'importe quel texte passait."""
    assert redeem_code(7, "VANY-ZZZZ-ZZZZ") == UNKNOWN_CODE_MESSAGE
    assert not has_vany_access(7)


def test_code_serves_only_once(accounts):
    """Un code déjà utilisé par un compte est refusé pour un second compte."""
    add_code(accounts, "VANY-AAAA-BBBB")
    redeem_code(7, "VANY-AAAA-BBBB")
    assert redeem_code(8, "VANY-AAAA-BBBB") == USED_CODE_MESSAGE
    assert not has_vany_access(8)


def test_expired_code_is_refused(accounts):
    """Un code dont la date d'expiration est passée est refusé, et reste libre."""
    add_code(accounts, "VANY-AAAA-BBBB", expires_at="2020-01-01 00:00:00")
    assert redeem_code(7, "VANY-AAAA-BBBB") == EXPIRED_CODE_MESSAGE
    assert not has_vany_access(7)


def test_code_taken_at_the_same_moment_is_refused(accounts, monkeypatch):
    """Si un autre compte prend le code entre la lecture et l'écriture, le second reçoit « déjà servi » et n'a pas Vany."""
    add_code(accounts, "VANY-AAAA-BBBB")
    real_refusal_for = vany_codes.refusal_for

    def taken_meanwhile(row, now):
        # Juste après la lecture du code, un autre compte le prend, dans sa propre connexion.
        with accounts() as other:
            other.execute("UPDATE vany_codes SET used_at = '2026-12-15 10:00:00'")
        return real_refusal_for(row, now)

    monkeypatch.setattr(vany_codes, "refusal_for", taken_meanwhile)
    assert redeem_code(7, "VANY-AAAA-BBBB") == USED_CODE_MESSAGE
    assert not has_vany_access(7)


def test_created_code_belongs_to_the_contributor(accounts):
    """Un code créé par un admin est rangé au nom du contributeur, libre, et un voyageur peut s'en servir."""
    created = create_code(1)
    with accounts() as conn:
        owner_id, used_at = conn.execute("SELECT owner_id, used_at FROM vany_codes WHERE code = ?",
                                         (created["code"],)).fetchone()
    assert (owner_id, used_at) == (1, None)
    assert redeem_code(7, created["code"]) is None
