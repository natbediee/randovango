"""
Le texte d'accueil de la doc de l'API (/docs) dit ce que fait vraiment le code. Il est écrit à la main dans main.py : fin
décembre 2026, il annonçait encore un jeton de 60 minutes au lieu de 15, cinq niveaux d'accès sur sept, et oubliait trois
plafonds. Ces tests comparent ses chiffres à ceux du code.
"""
import pytest
from limits import parse

from api import rate_limit
from api.access import LEVEL_TEXT
from services import authentification, refresh_sessions
from services.plan_service import MAX_FREE_PDF_BOOKLETS

# Chaque ligne du tableau des plafonds : la route, son plafond dans le code, et par qui il est compté.
RATE_LIMITS = [
    ("POST /api/step1/create_plan", parse(rate_limit.CREATE_PLAN_LIMIT), "voyageur"),
    ("PUT /api/step1/update_day_city/{plan_id}", parse(rate_limit.DAY_CITY_LIMIT), "voyageur"),
    ("PUT /api/step3/update_plan/{plan_id}", parse(rate_limit.DAY_SPOT_LIMIT), "voyageur"),
    ("GET /api/step1/trip-meteo/{city_id}", parse(rate_limit.METEO_REFRESH_LIMIT), "voyageur"),
    ("GET /api/step1/commune", parse(rate_limit.COMMUNE_SEARCH_LIMIT), "voyageur"),
    ("POST /api/vany/redeem", parse(rate_limit.VANY_CODE_LIMIT), "compte"),
    ("POST /api/auth/guest", parse(rate_limit.GUEST_TOKEN_LIMIT), "adresse IP"),
    ("POST /api/auth/login", rate_limit.LOGIN_FAILURES_PER_ACCOUNT, "compte"),
    ("POST /api/auth/login", rate_limit.LOGIN_FAILURES_PER_ADDRESS, "adresse IP"),
]
# La durée d'un plafond en secondes, et les mots qui la disent dans le tableau.
PERIODS = {86400: "par jour", 3600: "par heure", 900: "en 15 minutes"}


@pytest.fixture(scope="module")
def home() -> str:
    """Le texte d'accueil de /docs, tel que le rend l'application entière (main.py)."""
    import main
    return main.app.openapi()["info"]["description"]


def table_rows(text: str) -> list:
    """Les lignes des tableaux du texte, chacune découpée en cases : « | a | b | » donne ["a", "b"]."""
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]


def test_the_home_gives_the_real_connection_times(home):
    """L'accueil de /docs donne les vraies durées : jeton d'accès, jeton invité, inactivité et fin de session."""
    minutes = refresh_sessions.STAFF_IDLE_TIMEOUT.total_seconds() / 60
    idle_hours = refresh_sessions.TRAVELLER_IDLE_TIMEOUT.total_seconds() / 3600
    session_hours = refresh_sessions.SESSION_MAX_DURATION.total_seconds() / 3600
    text = " ".join(home.split())   # sans les retours à la ligne, qui coupent les phrases
    assert f"jeton d'accès valable **{authentification.ACCESS_TOKEN_EXPIRE_MINUTES} minutes**" in text
    assert f"jeton invité valable **{authentification.GUEST_TOKEN_EXPIRE_DAYS} jours**" in text
    assert f"**{minutes:.0f} minutes** sans activité pour un admin ou un contributeur" in text
    assert f"**{idle_hours:.0f} heures** pour un autre compte" in text
    assert f"**{session_hours:.0f} heures** après la connexion" in text
    assert "/api/auth/refresh" in text


def test_the_home_lists_every_access_level(home):
    """L'accueil de /docs présente tous les niveaux d'accès du code, du plus ouvert au plus fermé."""
    first_cells = [row[0] for row in table_rows(home)]
    assert [cell for cell in first_cells if cell in LEVEL_TEXT] == list(LEVEL_TEXT)


@pytest.mark.parametrize("route,limit,counted_by", RATE_LIMITS)
def test_the_home_gives_each_rate_limit(home, route, limit, counted_by):
    """L'accueil de /docs donne chaque plafond de débit avec le nombre, la durée et le compteur du code."""
    said = f"{limit.amount} {PERIODS[limit.get_expiry()]}"
    assert any(row[0].startswith(f"`{route}`") and row[1:] == [said, counted_by] for row in table_rows(home))


def test_the_home_forgets_no_limited_route(home):
    """Une route plafonnée plus tard par limiter.limit doit entrer dans l'accueil de /docs (et dans RATE_LIMITS ci-dessus)."""
    import main
    documented = {route for route, _, _ in RATE_LIMITS}
    limited = {f"{method} {route.path}" for route in main.app.routes for method in getattr(route, "methods", None) or ()
               if is_limited(route.endpoint)}
    # La connexion n'a pas de limiter.limit : elle compte elle-même ses essais manqués.
    assert limited == documented - {"POST /api/auth/login"}


def is_limited(endpoint) -> bool:
    """La route porte-t-elle un plafond ? slowapi range les plafonds sous le nom complet de la fonction."""
    return f"{endpoint.__module__}.{endpoint.__name__}" in rate_limit.limiter._route_limits


def test_the_home_gives_the_pdf_limit(home):
    """L'accueil de /docs donne le nombre de carnets PDF permis par voyage."""
    assert f"{MAX_FREE_PDF_BOOKLETS} par voyage, puis 403" in home
