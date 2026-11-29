"""
Tests de l'outil qui construit le jeu d'évaluation de la chaîne des services (agents/evaluation_set.py) : la réponse
attendue tirée des décisions, le passage retrouvé pour chaque lieu, la trace allégée. Ni base, ni agent : de petites
traces inventées suffisent.
"""
from agents import evaluation_set


def _trace(commune, final=(), ecartes=(), **more):
    """Une trace de passage réduite à ce que l'outil lit."""
    return {"commune": commune, "version": 2, "registre": {"actifs": []},
            "final": list(final), "ecartes": list(ecartes), **more}


def _row(name, address=None):
    return {"nom": name, "adresse": address}


# --- La réponse attendue ---

def test_a_removed_service_is_expected_hidden():
    """Un service retiré en supervision ne devait pas être montré au voyageur (La Marina, fermée, retirée le 3 novembre 2026)."""
    assert evaluation_set.expected_from_decisions(["retirer"]) == {"visible": False}


def test_the_latest_decision_wins():
    """La dernière décision l'emporte : la Boucherie Chez Sylvain, retirée puis remise le 14 novembre 2026, devait être montrée."""
    decisions = ["modifier_fiche", "garder", "retirer", "garder", "modifier_fiche"]
    assert evaluation_set.expected_from_decisions(decisions) == {"visible": True}


def test_a_validated_season_says_the_service_is_seasonal():
    """Une saison validée dit que le service existe et qu'il est saisonnier (L'Armen, d'avril à septembre)."""
    assert evaluation_set.expected_from_decisions(["valider_saison"]) == {"visible": True, "saisonnier": True}


def test_not_seasonal_is_kept_in_the_answer():
    """« Pas saisonnier » est une réponse attendue à part entière (Auberge de Keringar)."""
    assert evaluation_set.expected_from_decisions(["pas_saisonnier"]) == {"visible": True, "saisonnier": False}


def test_a_merge_alone_gives_no_case():
    """Une fusion juge le rapprochement avec un lieu d'une autre source, pas la chaîne : elle ne fait pas de cas (Fumaison d'Iroise)."""
    assert evaluation_set.expected_from_decisions(["fusionner"]) is None


# --- Retrouver le lieu dans les traces ---

def test_a_place_is_found_without_the_word_that_says_what_it_is():
    """« Crêperie Riboul » dans la trace et « Riboul » dans le cas sont le même restaurant."""
    trace = _trace("Plougonvelin", final=[_row("Crêperie Riboul")])
    assert evaluation_set.place_in_trace(trace, "Riboul") == "final"


def test_a_place_set_aside_is_found_among_the_set_aside():
    """Un service écarté par la chaîne est retrouvé parmi les écartés (La Marina au Trez Hir)."""
    trace = _trace("Plougonvelin", ecartes=[_row("La Marina", "Le Trez Hir, 29217 Plougonvelin")])
    assert evaluation_set.place_in_trace(trace, "La Marina", "Boulevard de la Mer, 29217 Plougonvelin") == "ecartes"


def test_a_namesake_in_another_postcode_is_not_the_place():
    """La Marina de Cherbourg-en-Cotentin n'est pas celle du Trez Hir, retirée en supervision : le code postal les sépare."""
    trace = _trace("Cherbourg-en-Cotentin", final=[_row("La Marina", "Quai de Caligny, 50100 Cherbourg-en-Cotentin")])
    assert evaluation_set.place_in_trace(trace, "La Marina", "Le Trez Hir, 29217 Plougonvelin") is None


def test_a_namesake_without_postcode_is_checked_by_the_commune():
    """La Marina d'Arzon, sans code postal dans la trace, n'est pas non plus celle du Trez Hir : le nom du passage tranche."""
    trace = _trace("Arzon", final=[_row("La Marina", "Port du Crouesty")])
    assert evaluation_set.place_in_trace(trace, "La Marina", "Le Trez Hir, 29217 Plougonvelin") is None


def test_the_passage_just_before_the_decision_is_chosen():
    """Le passage retenu est le dernier d'avant la décision : c'est lui que l'humain a jugé."""
    traces = [("Plougonvelin_20261101_100000.json", _trace("Plougonvelin", final=[_row("Riboul")])),
              ("Plougonvelin_20261105_100000.json", _trace("Plougonvelin", final=[_row("Riboul")])),
              ("Plougonvelin_20261110_100000.json", _trace("Plougonvelin", final=[_row("Riboul")]))]
    found = evaluation_set.choose_trace(traces, "Riboul", before="20261106_000000")
    assert found[0] == "Plougonvelin_20261105_100000.json"


def test_without_an_earlier_passage_the_latest_is_chosen():
    """Sans passage d'avant la décision, le plus récent qui a vu le lieu est retenu."""
    traces = [("Plougonvelin_20261110_100000.json", _trace("Plougonvelin", final=[_row("Riboul")]))]
    assert evaluation_set.choose_trace(traces, "Riboul", before="20261101_000000")[0] == "Plougonvelin_20261110_100000.json"


def test_a_terrain_case_takes_the_latest_passage_even_without_the_place():
    """Un cas terrain prend le dernier passage de sa commune même si le lieu n'y est pas : La Vinotière, laissée en route, est la bonne réponse."""
    terrain = [{"categorie": "restaurants", "commune": "Le Conquet", "passage": "Lochrist", "nom": "La Vinotière",
                "attendu": {"visible": False}, "raison": "Pas un restaurant."}]
    traces = {"restaurants": [("Lochrist_20261106_105325.json", _trace("Lochrist", final=[_row("Ar Dagenta")]))]}
    cases, missing = evaluation_set.terrain_cases(terrain, traces)
    assert missing == []
    assert cases[0]["vu_dans"] is None
    assert cases[0]["id"] == "restaurants/le_conquet/la_vinotiere"


def test_a_terrain_case_beats_a_decision_on_the_same_place():
    """Un cas terrain l'emporte sur une décision du même lieu : Lagadec n'a pas encore ouvert, quoi qu'en dise une validation."""
    traces = {"commerces": [("Plougonvelin_20261113_091711.json",
                             _trace("Plougonvelin", final=[_row("Lagadec, Vins et Boissons", "1 rue de Bertheaume, 29217 Plougonvelin")]))]}
    places = [{"categorie": "commerces", "nom": "Lagadec, Vins et Boissons", "adresse": "1 rue de Bertheaume, 29217 Plougonvelin",
               "decisions": ["valider_pepite"], "derniere_date": "20261111_120000", "ids": [2805], "pertinence": None}]
    terrain = evaluation_set.place_of({"categorie": "commerces", "nom": "Lagadec, Vins et Boissons"})
    cases, _ = evaluation_set.decision_cases(places, traces, {terrain})
    assert cases == []


def test_a_decision_on_a_place_no_passage_saw_is_reported_missing():
    """Un lieu qu'aucun passage n'a rendu ni écarté est signalé introuvable (Crêperie Laer-Mor, ancien nom des Boucaniers)."""
    places = [{"categorie": "restaurants", "nom": "Crêperie Laer-Mor", "adresse": "3 rue Poncelin, 29217 Le Conquet",
               "decisions": ["retirer"], "derniere_date": "20261103_120000", "ids": [637], "pertinence": None}]
    cases, missing = evaluation_set.decision_cases(places, {"restaurants": []}, set())
    assert (cases, missing) == ([], ["Crêperie Laer-Mor"])


# --- La trace gardée dans le jeu ---

def test_the_raw_answers_are_left_out_of_the_set():
    """La trace gardée n'a plus les réponses brutes des recherches, du contrôle et de l'analyste, que le rejeu ne lit pas."""
    trace = _trace("Brest", recherches=[{}], controle=[{}], analyse={},
                   zones=[{"repere": "le port", "recherches": [{}], "preuves": []}])
    trimmed = evaluation_set.trim_trace(trace)
    assert not {"recherches", "controle", "analyse"} & set(trimmed)
    assert trimmed["zones"] == [{"repere": "le port", "preuves": []}]


def test_a_trace_path_has_no_accent():
    """Le fichier d'une trace dans le jeu s'écrit sans accent, pour que macOS et la CI voient le même nom (Ploudalmézeau)."""
    path = evaluation_set.trace_path("commerces", "Ploudalmézeau_20261107_185822.json")
    assert path == "commerces/ploudalmezeau_20261107_185822.json"


# --- La lecture de la base et l'écriture du jeu ---

class _Cursor:
    """Un faux curseur MySQL : rend les lignes de décisions qu'on lui donne."""
    def __init__(self, rows):
        self.rows, self.params = rows, None

    def execute(self, sql, params):
        self.params = params

    def fetchall(self):
        return self.rows


def _decision_row(decision_id, decision, day):
    from datetime import datetime
    return {"id": 7, "name": "Boucherie Chez Sylvain", "address": "8 rue Pasteur, 29660 Carantec",
            "source": "agent_commerces", "decision_id": decision_id, "decision": decision, "pertinence": None,
            "decided_at": datetime(2026, 11, day, 10, 0, 0)}


def test_the_decisions_of_one_service_are_gathered_in_order():
    """Les décisions d'un même service sont réunies dans l'ordre, et la date de la dernière est gardée au format des passages."""
    cursor = _Cursor([_decision_row(2916, "garder", 14), _decision_row(2917, "retirer", 14)])
    places = evaluation_set.read_places(cursor)
    assert places == [{"categorie": "commerces", "nom": "Boucherie Chez Sylvain", "adresse": "8 rue Pasteur, 29660 Carantec",
                       "decisions": ["garder", "retirer"], "ids": [2916, 2917], "pertinence": None,
                       "derniere_date": "20261114_100000"}]


def test_decisions_taken_by_a_rule_are_not_read():
    """Les décisions prises par une règle ne sont pas lues : seul un humain fait la réponse attendue."""
    cursor = _Cursor([])
    evaluation_set.read_places(cursor)
    assert cursor.params[0] == evaluation_set.RULE_AUTHOR


def test_the_set_is_written_with_its_trimmed_traces(tmp_path):
    """Le jeu s'écrit sur le disque : cases.json, et la trace allégée de chaque passage utilisé, rien d'autre."""
    used = ("Plougonvelin_20261113_090953.json", _trace("Plougonvelin", final=[_row("Riboul")], recherches=[{}]))
    unused = ("Brest_20261113_090953.json", _trace("Brest"))
    case = evaluation_set.make_case("restaurants", "Plougonvelin", used, "Riboul", {"visible": True}, {"type": "terrain"})
    evaluation_set.write_set([case], {"restaurants": [used, unused]}, tmp_path)
    written = [path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*.json")]
    assert sorted(written) == ["cases.json", "traces/restaurants/plougonvelin_20261113_090953.json"]
    assert "recherches" not in (tmp_path / "traces/restaurants/plougonvelin_20261113_090953.json").read_text()
