"""
La lecture du fichier FINESS : le fichier du jour est trouvé, seules les pharmacies (catégorie 620) sont gardées, et
le fichier n'est téléchargé qu'une fois par jour.
"""
import gzip
import io
import json
from datetime import date
from decimal import Decimal

import pytest

from etl.extract import api_finess
from etl.extract.api_finess import daily_file_url, read_pharmacies_file

# Deux entités juridiques : une pharmacie (catégorie 620) et une maison de retraite (catégorie 500).
FILE = {
    "schemaVersion": "v1.0.0",
    "gco": [{"pmSmsseId": "403"}],
    "pmej": [
        {"informationsGeneralesPMEJ": {"denominationPm": "PHARMACIE RIVOALEN-COUSIN"},
         "ege": [{"categorieentiteGeographiqueExercice": "620",
                  "informationsGeneralesEGE": {"numFinessEge": "290011048"}}]},
        {"informationsGeneralesPMEJ": {"denominationPm": "MAISON DE RETRAITE"},
         "ege": [{"categorieentiteGeographiqueExercice": "500",
                  "informationsGeneralesEGE": {"numFinessEge": "010000016"}}]},
    ],
}


def _compressed(content: dict) -> io.BytesIO:
    return io.BytesIO(gzip.compress(json.dumps(content).encode()))


def test_only_the_pharmacies_are_read():
    """Seuls les établissements de catégorie 620 sont gardés : la maison de retraite n'est pas une pharmacie."""
    pharmacies = read_pharmacies_file(_compressed(FILE))
    assert [o["informationsGeneralesEGE"]["numFinessEge"] for o in pharmacies] == ["290011048"]


def test_the_daily_file_is_chosen_among_the_monthly_copies():
    """Le jeu de données garde aussi les copies mensuelles : seul le fichier du jour est téléchargé."""
    dataset = {"resources": [
        {"title": "finess-structures-mensuel-202610.json.gz", "url": "https://exemple/mensuel"},
        {"title": "finess-structures-journalier-20261114.json.gz", "url": "https://exemple/journalier"},
    ]}
    assert daily_file_url(dataset) == "https://exemple/journalier"


def test_no_daily_file_gives_nothing():
    """Sans fichier du jour, le passage s'arrête sans rien écrire."""
    assert daily_file_url({"resources": []}) is None


# --- Un seul téléchargement par jour (api_finess.daily_pharmacies) ---

PHARMACY = {"categorieentiteGeographiqueExercice": "620", "informationsGeneralesEGE": {"numFinessEge": "290011048"}}


@pytest.fixture
def daily(monkeypatch, tmp_path):
    """
    Le dossier des pharmacies du jour dans un dossier vide, le jour de Paris choisi par le test (`day`), et un
    téléchargement simulé qui compte ses appels et rend `answer` (None : data.gouv.fr en panne).
    """
    state = {"day": date(2026, 11, 30), "answer": [PHARMACY], "downloads": 0}

    def download():
        state["downloads"] += 1
        return state["answer"]

    monkeypatch.setattr(api_finess, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(api_finess, "paris_today", lambda: state["day"])
    monkeypatch.setattr(api_finess, "download_pharmacies", download)
    return state


def test_the_daily_file_is_downloaded_once_a_day(daily):
    """Le fichier FINESS n'est téléchargé qu'une fois : les passages suivants de la journée relisent les pharmacies déjà lues (environ 260 téléchargements le 30 novembre 2026)."""
    assert api_finess.daily_pharmacies() == [PHARMACY]
    assert api_finess.daily_pharmacies() == [PHARMACY]
    assert daily["downloads"] == 1


def test_a_missing_file_does_not_stop_a_passage_once_the_day_is_read(daily):
    """data.gouv.fr en panne (404) après la lecture du fichier du jour : le passage a quand même ses pharmacies (neuf villes en échec le 30 novembre 2026)."""
    api_finess.daily_pharmacies()
    daily["answer"] = None
    assert api_finess.daily_pharmacies() == [PHARMACY]


def test_a_new_day_downloads_the_new_file_and_forgets_the_old_one(daily, tmp_path):
    """Le lendemain, le nouveau fichier FINESS est téléchargé et les pharmacies de la veille sont effacées du disque."""
    api_finess.daily_pharmacies()
    daily["day"] = date(2026, 12, 1)
    api_finess.daily_pharmacies()
    assert daily["downloads"] == 2
    assert [path.name for path in tmp_path.iterdir()] == ["pharmacies_2026-12-01.json"]


def test_a_failed_download_is_not_kept(daily, tmp_path):
    """Un téléchargement en échec avant toute lecture du jour fait échouer le passage, et le suivant réessaie."""
    daily["answer"] = None
    assert api_finess.daily_pharmacies() is None
    daily["answer"] = [PHARMACY]
    assert api_finess.daily_pharmacies() == [PHARMACY]
    assert daily["downloads"] == 2


def test_the_coordinates_read_by_ijson_are_kept_as_numbers(daily):
    """Les coordonnées lues en Decimal dans le fichier FINESS sont gardées sur le disque et relues comme des nombres."""
    located = {**PHARMACY, "adresse": [{"coordonneesGeographique": {"coordonneeX": Decimal("145000.5")}}]}
    daily["answer"] = [located]
    api_finess.daily_pharmacies()
    [again] = api_finess.daily_pharmacies()
    assert again["adresse"][0]["coordonneesGeographique"]["coordonneeX"] == 145000.5
