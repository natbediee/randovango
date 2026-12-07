"""
L'onglet Agents, vue « Ce qu'ils ont trouvé » (issue #260) : ce qu'un fichier exécuté a produit, compté à partir de
lignes lues en base, sans les conteneurs.
"""
from datetime import datetime

from services import llm_calls_service
from services.supervision import agents_found


def spot(spot_id, **fields):
    """Un spot lu dans le fichier, proposé par défaut (parking gratuit où l'on dort, vérifié)."""
    row = {"id": spot_id, "type": "PARKING JOUR ET NUIT", "nuit_interdite": 0, "verifie": 1, "p4n_removed": 0,
           "details_scraped_at": datetime(2026, 11, 25), "description_ia": "Parking face à la mer."}
    return {**row, **fields}


def counts(steps):
    """Les étapes du traitement des spots en {clé: nombre}, pour les comparer d'un coup."""
    return {step["cle"]: step["n"] for step in steps}


def test_the_funnel_counts_each_step_of_the_file_spots():
    """Les spots du fichier sont comptés étape par étape : trouvés, puis chaque agent, puis proposés au voyageur."""
    spots = [spot(1), spot(2, p4n_removed=1), spot(3, details_scraped_at=None, description_ia=""),
             spot(4, type="SERVICES D'APPOINT")]
    done = {"harmonisation": {1, 2, 3}, "ouvertures": {1}, "verification": set()}

    assert counts(agents_found.funnel(spots, done, hidden_ids={2})) == {
        "trouves": 4, "harmonises": 3, "decrits": 3, "ouvertures": 1, "verifies": 0,
        "proposes": 2}


def test_every_funnel_step_says_what_it_counts():
    """Chaque étape du traitement porte un libellé et une phrase qui dit d'où vient son chiffre."""
    steps = agents_found.funnel([], {}, set())

    assert [step["label"] for step in steps][0] == "Spots trouvés"
    assert all(step["detail"] for step in steps)


def test_found_spots_say_when_some_left_the_source_or_lack_details():
    """« Spots trouvés » dit, dans sa phrase, combien la source a retirés depuis et combien n'ont pas leurs détails."""
    spots = [spot(1), spot(2, p4n_removed=1), spot(3, details_scraped_at=None)]

    detail = agents_found.funnel(spots, {}, set())[0]["detail"]

    assert detail == ("lus par la source autour de la ville ; dont 1 retirés depuis par la source "
                      "et 1 sans leurs détails (prix, services, période)")


def test_found_spots_right_after_the_file_need_no_extra_line():
    """Juste après la lecture (cas de Poitiers, 141 spots), tous sont à la source avec leurs détails : la phrase le dit."""
    detail = agents_found.funnel([spot(1), spot(2)], {}, set())[0]["detail"]

    assert detail == "lus par la source autour de la ville, tous encore présents, avec leurs détails"


def test_offered_spots_split_free_paid_verified_and_hidden_with_their_reason():
    """Les spots proposés se comptent gratuits, payants, vérifiés ou non ; les masqués avec leur raison (étape 3)."""
    spots = [spot(1), spot(2, type="AIRE CC STAT. PAYANT", verifie=0), spot(3, nuit_interdite=1),
             spot(4, type="PARKING JOUR UNIQUEMENT"), spot(5)]

    offered = agents_found.offered_spots(spots, hidden_ids={5})

    assert (offered["proposes"], offered["gratuits"], offered["payants"]) == (2, 1, 1)
    assert (offered["verifies"], offered["non_verifies"], offered["masques"]) == (1, 1, 3)
    assert [reason["n"] for reason in offered["masques_par_raison"]] == [1, 1, 1]


def test_an_agent_that_did_not_run_on_the_city_is_shown_as_such():
    """Un agent de services qui n'est pas passé sur la ville est marqué « pas passé », ce qui n'est pas « rien trouvé »."""
    passages = [{"passage_id": "a", "chain": "osm"}, {"passage_id": "b", "chain": "services"}]
    parts = [{"part": "osm", "summary": {"lieux": 80}}, {"part": "restaurants", "summary": {"fiches": 3}}]
    items = [{"part": "restaurants", "action": "ajout", "au_registre": False},
             {"part": "restaurants", "action": "modification", "au_registre": False}]

    rows = {row["origine"]: row for row in agents_found.services_by_origin(passages, parts, items)}

    assert (rows["osm"]["passe"], rows["osm"]["n"]) == (True, 80)
    assert (rows["finess"]["passe"], rows["laveries"]["passe"]) == (False, False)
    assert rows["restaurants"]["detail"] == "1 ajoutés, 1 mis à jour"


def test_sirene_is_counted_once_for_all_agents():
    """SIRENE n'a pas de passage à lui : on compte, tous agents confondus, les services ajoutés qui y sont inscrits."""
    parts = [{"part": "commerces", "summary": {"liquidation": 1}}, {"part": "restaurants", "summary": {}}]
    items = [{"part": "commerces", "action": "ajout", "au_registre": True},
             {"part": "restaurants", "action": "ajout", "au_registre": False},
             {"part": "restaurants", "action": "modification", "au_registre": True}]

    assert agents_found.registry_found(parts, items) == {"ajoutes": 2, "inscrits": 1, "liquidations": 1}


def test_agents_come_first_and_free_sources_are_named_after_them():
    """Les agents viennent d'abord ; les sources gratuites suivent, nommées (OpenStreetMap, Wikidata, FINESS, prix-carburants.gouv.fr)."""
    rows = agents_found.services_by_origin([], [], [])

    assert [row["agent"] for row in rows] == [True] * 4 + [False] * 4
    assert [row["label"] for row in rows[4:]] == ["OpenStreetMap", "Wikidata", "FINESS (pharmacies)",
                                                  "prix-carburants.gouv.fr (stations)"]


def test_wikidata_is_read_in_the_osm_passage():
    """Wikidata n'a pas de chaîne à lui : ses lieux se lisent dans le bilan du passage OSM, à part des lieux d'OSM."""
    parts = [{"part": "osm", "summary": {"lieux": 2377, "lieux_wikidata": 13}}]

    rows = {row["origine"]: row for row in agents_found.services_by_origin([{"passage_id": "a", "chain": "osm"}], parts, [])}

    assert (rows["osm"]["n"], rows["wikidata"]["n"], rows["wikidata"]["passe"]) == (2377, 13, True)


def test_a_free_chain_run_twice_is_not_counted_twice():
    """Une chaîne gratuite relancée dans la même heure (cas de Poitiers, trois passages OSM) compte ses lieux une fois."""
    parts = [{"part": "osm", "summary": {"lieux": 449}}, {"part": "osm", "summary": {"lieux": 449}}]

    rows = {row["origine"]: row for row in agents_found.services_by_origin([{"passage_id": "a", "chain": "osm"}], parts, [])}

    assert rows["osm"]["n"] == 449


def test_services_added_by_agents_are_grouped_by_step4_tab():
    """Les services ajoutés par les agents se rangent par onglet de l'étape 4, le plus fourni d'abord."""
    rows = agents_found.services_by_type(["restaurant", "restaurant", "laundry"])

    assert rows == [{"label": "Restauration", "n": 2}, {"label": "Laverie", "n": 1}]


def test_pepites_are_named_and_grouped_by_category():
    """Les pépites trouvées par le passage sont nommées et rangées par catégorie, dans l'ordre de l'étape 5."""
    rows = [{"nom": "Rochers du Porteau", "categorie": "point_de_vue"}, {"nom": "Parc de Blossac", "categorie": "lieu"},
            {"nom": "Baptistère Saint-Jean", "categorie": "lieu"}]

    assert agents_found.pepites_by_category(rows) == [
        {"label": "Lieu à ne pas rater", "noms": ["Baptistère Saint-Jean", "Parc de Blossac"]},
        {"label": "Point de vue", "noms": ["Rochers du Porteau"]}]


def test_the_file_cost_adds_tokens_cache_and_failures(monkeypatch):
    """Le coût du fichier additionne ses appels : tokens d'entrée, de sortie, de cache lu et écrit, et les échecs."""
    monkeypatch.setattr(llm_calls_service, "calls_cost", lambda calls: {"cout_usd": 0.5})
    call = {"status": "reussi", "input_tokens": 4, "output_tokens": 100, "cache_read_tokens": 900,
            "cache_write_tokens": 100, "web_searches": None, "duration_ms": 2000}

    totals = agents_found.call_totals([call, {**call, "status": "echec"}])

    assert (totals["appels"], totals["echecs"], totals["tokens_cache"]) == (2, 1, 2000)
    assert (totals["tokens_entree"], totals["recherches_web"], totals["cout_usd"]) == (8, 0, 0.5)
