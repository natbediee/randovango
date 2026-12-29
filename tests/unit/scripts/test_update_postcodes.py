"""
La mise à jour de la liste officielle des codes postaux (scripts/update_postcodes.py), sans appel à Internet.
"""
import io
import json

import pytest

import update_postcodes


def test_each_commune_gives_one_sorted_line():
    """Une ligne par commune, triée par code INSEE ; une commune sans code postal est laissée de côté."""
    communes = [{"code": "35238", "codesPostaux": ["35700", "35000"]}, {"code": "98411", "codesPostaux": []},
                {"code": "01001", "codesPostaux": ["01400"]}]
    assert update_postcodes.postcode_lines(communes) == ["01001;01400", "35238;35000 35700"]


def test_an_incomplete_answer_does_not_replace_the_list(monkeypatch, tmp_path):
    """Si l'État ne rend qu'une commune, le script s'arrête et la liste du dépôt reste telle quelle."""
    kept = tmp_path / "codes_postaux.csv"
    kept.write_text("la liste actuelle")
    answer = json.dumps([{"code": "01001", "codesPostaux": ["01400"]}]).encode()
    monkeypatch.setattr(update_postcodes, "POSTCODES_FILE", kept)
    monkeypatch.setattr(update_postcodes, "urlopen", lambda url, timeout: io.BytesIO(answer))
    with pytest.raises(SystemExit, match="Réponse incomplète"):
        update_postcodes.main()
    assert kept.read_text() == "la liste actuelle"
