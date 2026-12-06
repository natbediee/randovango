import json
from unittest.mock import MagicMock

from services import poi_triage_service as triage
from utils.display_utils import PROVED_LINK_SQL


def signal(kind, source="osm", **detail):
    return {"id": 1, "signal_type": kind, "source": source, "detail": json.dumps(detail)}


def test_a_reported_closure_hides_the_place() -> None:
    """Une fermeture signalée par OSM ou par un agent, ou un lieu absent d'OSM, masque le service."""
    assert triage.must_hide([signal("fermeture_osm", "osm")])
    assert triage.must_hide([signal("absent_osm", "osm")])
    assert triage.must_hide([signal("fermeture_agent", "agent", type="definitive")])
    assert triage.must_hide([signal("fermeture_agent", "agent", type="reprise")])


def test_a_place_that_still_exists_stays_visible() -> None:
    """Un renommage ou une fermeture momentanée laisse le service visible."""
    assert not triage.must_hide([signal("renommage_osm", "osm")])
    assert not triage.must_hide([signal("fermeture_agent", "agent", type="momentanee")])


def test_only_checked_sites_and_tourism_pages_are_applied() -> None:
    """Seul le lien d'agent contrôlé qui mène au site du lieu ou à un office de tourisme est appliqué sans relecture."""
    assert triage.auto_link_allowed([signal("lien_agent", "agent", niveau="auto", type_page="site")])
    assert triage.auto_link_allowed([signal("lien_agent", "agent", niveau="auto", type_page="office_tourisme")])
    assert not triage.auto_link_allowed([signal("lien_agent", "agent", niveau="auto", type_page="facebook")])
    assert not triage.auto_link_allowed([signal("lien_agent", "agent", niveau="a_valider", type_page="site")])


def test_an_osm_link_needs_the_same_control() -> None:
    """Un lien d'OSM n'est appliqué que si le contrôle de la page a retrouvé le lieu."""
    assert triage.auto_link_allowed([signal("lien_osm", "osm", url="https://a.fr", controle="ok")])
    assert not triage.auto_link_allowed([signal("lien_osm", "osm", url="https://a.fr", controle="nom_absent")])
    assert not triage.auto_link_allowed([signal("lien_osm", "osm", url="https://a.fr")])


def test_an_osm_social_page_is_accepted_without_reading_it() -> None:
    """Une page sociale donnée par OSM, ou une page qui porte le téléphone du lieu, est acceptée sans être lue."""
    assert triage.auto_link_allowed([signal("lien_osm", "osm", url="https://www.facebook.com/a", controle="a_valider_social")])
    assert triage.auto_link_allowed([signal("lien_osm", "osm", url="https://a.fr", controle="ok_telephone")])


def test_an_agent_social_page_still_waits_for_a_human() -> None:
    """Une page sociale proposée par un agent attend toujours la décision d'un humain."""
    assert not triage.auto_link_allowed([signal("lien_agent", "agent", niveau="a_valider", type_page="facebook")])


def test_a_closure_without_another_name_removes_the_place() -> None:
    """Une fermeture définitive sans autre nom retire le service."""
    assert triage.must_remove([signal("absent_osm")])
    assert triage.must_remove([signal("fermeture_agent", type="definitive")])


def test_a_new_name_or_a_closure_for_now_waits_for_a_human() -> None:
    """Un nouveau nom, une reprise ou une fermeture momentanée attend la décision d'un humain."""
    assert not triage.must_remove([signal("fermeture_osm"), signal("renommage_osm", nom_osm="La Cale")])
    assert not triage.must_remove([signal("fermeture_agent", type="reprise", autre_nom="Le Neuf")])
    assert not triage.must_remove([signal("fermeture_agent", type="momentanee")])


def test_what_the_restaurant_agent_made_useless_has_no_follow_up() -> None:
    """Là où l'agent des restaurants est passé, les signaux d'un restaurant sans fiche sont classés sans suite ; ailleurs, et pour les autres services, ils restent."""
    hidden = {"poi_id": 1, "address": "3 rue du Port, 29830 Ploudalmézeau"}
    elsewhere = {"poi_id": 2, "address": "1 place, 22000 Saint-Brieuc"}
    checked = {"poi_id": 3, "address": "4 rue du Port, 29830 Ploudalmézeau"}
    shop = {"poi_id": 4, "address": "5 rue du Port, 29830 Ploudalmézeau"}
    chains = [({"restaurant"}, {3}, {"29830"}), ({"bakery"}, set(), set())]
    categories = {1: {"restaurant"}, 2: {"restaurant"}, 3: {"restaurant"}, 4: {"bakery"}}
    args = (chains, categories)
    assert triage.without_follow_up("liens", hidden, *args) and triage.without_follow_up("fermetures", hidden, *args)
    assert not triage.without_follow_up("liens", elsewhere, *args)
    assert triage.without_follow_up("saison", checked, *args) and not triage.without_follow_up("fermetures", checked, *args)
    assert not triage.without_follow_up("liens", shop, *args)


def test_a_shop_without_a_sheet_where_the_shop_agent_went_has_no_follow_up() -> None:
    """Là où l'agent des commerces est passé, le lien d'un commerce sans fiche est classé sans suite (« Au jardin », Marseille)."""
    au_jardin = {"poi_id": 6377, "address": "52 Boulevard Chave, 13005 Marseille"}
    chains = [({"restaurant"}, set(), set()), ({"convenience"}, {10}, {"13005"})]
    assert triage.without_follow_up("liens", au_jardin, chains, {6377: {"convenience"}})


def test_a_link_already_refused_or_removed_is_not_proposed_again() -> None:
    """Un lien déjà refusé ou retiré pour ce lieu n'est pas proposé une seconde fois (« Au jardin », Marseille)."""
    signal = {"signal_type": "lien_osm", "detail": {"url": "https://www.aujardin-marseille.com/"}}
    judged = {(6377, triage.link_key("http://aujardin-marseille.com"))}
    assert triage.already_judged([signal], 6377, judged) and not triage.already_judged([signal], 1, judged)


def test_a_domain_that_no_longer_exists_is_a_dead_link(monkeypatch) -> None:
    """Un domaine qui n'existe plus fait un lien mort."""
    def no_domain(host, port):
        raise triage.socket.gaierror("introuvable")
    monkeypatch.setattr(triage.socket, "getaddrinfo", no_domain)
    assert triage._control_osm_link({"detail": {"url": "http://aujardin-marseille.com"}}) == "lien_mort"


def test_every_family_of_shop_sheets_is_a_chain_of_its_own() -> None:
    """Le tri connaît les supermarchés et les laveries : leurs fiches font chacune une chaîne à part, comme les cafés, et ne comptent pas pour les commerces."""
    by_services = {services: sql for services, sql in triage.CHAINS}
    assert "c.categorie = 'supermarche'" in by_services[triage.OWN_TAB["supermarche"]] and "supermarket" in triage.OWN_TAB["supermarche"]
    assert "c.categorie = 'cafe'" in by_services[triage.OWN_TAB["cafe"]]
    assert "c.categorie = 'laverie'" in by_services[triage.OWN_TAB["laverie"]] and "laundry" in triage.OWN_TAB["laverie"]
    assert "NOT IN ('cafe', 'supermarche', 'laverie')" in by_services[triage.COMMERCE_SERVICES]


def test_a_supermarket_without_a_sheet_has_no_follow_up_anywhere() -> None:
    """Les signaux d'un supermarché d'OSM sans fiche sont classés sans suite partout, même où l'agent n'est jamais passé : l'étape 4 ne le montre plus (Leclerc de Guilers) ; ceux d'un supermarché qui a sa fiche suivent la règle des fiches."""
    guilers = {"poi_id": 8277, "address": "Rue du Tumulus, 29820 Guilers"}
    lidl = {"poi_id": 11, "address": "Rue du Pont de Bois, 29290 Saint-Renan"}
    chains = [({"convenience"}, {10}, {"29217"}), ({"supermarket"}, {11}, {"29290"})]
    categories = {8277: {"supermarket"}, 11: {"supermarket"}}
    assert triage.without_follow_up("fermetures", guilers, chains, categories)
    assert triage.without_follow_up("liens", lidl, chains, categories)
    assert not triage.without_follow_up("fermetures", lidl, chains, categories)


def test_a_laundry_without_a_sheet_has_no_follow_up_anywhere() -> None:
    """Les signaux d'une laverie d'OSM sans fiche sont classés sans suite partout : l'étape 4 ne la montre plus (carte #195)."""
    lannilis = {"poi_id": 7881, "address": "6 Rue de la Mairie, 29870 Lannilis"}
    chains = [({"convenience"}, {10}, {"29217"}), ({"laundry"}, {12}, {"29100"})]
    assert triage.without_follow_up("fermetures", lannilis, chains, {7881: {"laundry"}})


def _sort_stations(monkeypatch, trial=False):
    from unittest.mock import MagicMock
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.rowcount = 1
    monkeypatch.setattr(triage.MySQLUtils, "connect", lambda: connection)
    monkeypatch.setattr(triage.MySQLUtils, "disconnect", lambda c: None)
    return triage.hide_doubtful_stations(trial=trial), connection, [call.args for call in cursor.execute.call_args_list]


def test_a_doubtful_station_is_hidden_until_someone_looks(monkeypatch):
    """Une station avec un signal des carburants à relire est masquée : dans le doute, on ne l'affiche pas."""
    summary, connection, (hide, _) = _sort_stations(monkeypatch)
    assert "SET p.masque = 1" in hide[0] and "statut = 'a_relire'" in hide[0]
    assert hide[1] == ("carburants_osm", "carburants_etat")
    assert summary == {"masquees": 1, "reaffichees": 1}
    connection.commit.assert_called_once()


def test_a_station_back_to_normal_is_shown_again_unless_removed_by_hand(monkeypatch):
    """Une station qui déclare de nouveau revient sans relecture ; une station retirée ou fusionnée à la main reste masquée."""
    _, _, (_, show) = _sort_stations(monkeypatch)
    assert "SET p.masque = 0" in show[0] and "NOT EXISTS (SELECT 1 FROM poi_signals" in show[0]
    assert "d.annulee_at IS NULL" in show[0]
    assert show[1] == ("prix-carburants", "poi", "retirer", "fusionner")


def test_a_trial_sort_of_stations_writes_nothing(monkeypatch):
    """L'essai compte les stations à masquer et à réafficher sans rien écrire."""
    _, connection, _ = _sort_stations(monkeypatch, trial=True)
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


def test_sorting_stations_cancelled_for_deadlock_is_redone(monkeypatch):
    """Le masquage des stations douteuses, annulé par MySQL pendant que des services s'écrivent, est refait et compte juste."""
    import mysql.connector
    from unittest.mock import MagicMock
    from utils import db_utils
    connection = MagicMock()
    connection.cursor.return_value.rowcount = 1
    connection.commit.side_effect = [mysql.connector.errors.InternalError(msg="Deadlock found", errno=1213), None]
    monkeypatch.setattr(triage.MySQLUtils, "connect", lambda: connection)
    monkeypatch.setattr(triage.MySQLUtils, "disconnect", lambda c: None)
    monkeypatch.setattr(db_utils.time, "sleep", lambda seconds: None)

    assert triage.hide_doubtful_stations() == {"masquees": 1, "reaffichees": 1}
    assert connection.commit.call_count == 2


def test_an_osm_rename_to_the_name_the_place_already_has_has_no_follow_up() -> None:
    """Un « renommage OSM » vers le nom que le service porte déjà est classé sans suite (« Boulangerie Patisserie », « TY Conleau »)."""
    same = {**signal("renommage_osm", nom_osm="Boulangerie Patisserie"), "name": "Boulangerie Pâtisserie"}
    capitals = {**signal("renommage_osm", nom_osm="TY Conleau"), "name": "Ty Conleau"}
    assert triage.renamed_to_its_own_name(same) and triage.renamed_to_its_own_name(capitals)


def test_a_real_osm_rename_still_waits_for_a_human() -> None:
    """Un vrai renommage OSM, ou une fermeture, attend toujours la décision d'un humain (Le Suroît devenu Primavera)."""
    assert not triage.renamed_to_its_own_name({**signal("renommage_osm", nom_osm="Primavera"), "name": "Le Suroît"})
    assert not triage.renamed_to_its_own_name({**signal("fermeture_osm", nom_osm="Le Suroît"), "name": "Le Suroît"})


AKIRA = {"poi_id": 16684, "address": "1 Place Louis Armand, 29000 Quimper"}
QUIMPER_TREATED = ([({"restaurant"}, {2824}, {"29000"})], {16684: {"restaurant"}})


def test_an_accepted_agent_page_is_kept_where_the_agent_went() -> None:
    """La page d'un agent acceptée par le code est validée, même là où l'agent des restaurants est passé sans décrire le lieu (Akira à Quimper, lieu 16684)."""
    page = signal("lien_agent", "agent", url="https://www.quimper-tourisme.bzh/en/restaurants/akira/", niveau="auto",
                  verdict="ok", type_page="office_tourisme")
    assert triage.link_action([page], AKIRA, False, *QUIMPER_TREATED, set()) == "valider_lien"


def test_a_reported_closure_still_blocks_an_accepted_agent_page() -> None:
    """Une fermeture signalée bloque la page de l'agent : le lien attend un humain ou suit la règle du « sans suite »."""
    page = signal("lien_agent", "agent", url="https://site.fr", niveau="auto", type_page="site")
    assert triage.link_action([page], AKIRA, True, *QUIMPER_TREATED, set()) == "sans_suite"


def test_an_osm_link_or_an_unchecked_agent_page_still_has_no_follow_up() -> None:
    """Un lien d'OSM, ou une page d'agent que le code n'a pas acceptée, reste « sans suite » là où l'agent est passé."""
    osm = signal("lien_osm", "osm", url="https://site.fr", controle="ok")
    unchecked = signal("lien_agent", "agent", url="https://site.fr", niveau="humain", type_page="site")
    assert triage.link_action([osm], AKIRA, False, *QUIMPER_TREATED, set()) == "sans_suite"
    assert triage.link_action([unchecked], AKIRA, False, *QUIMPER_TREATED, set()) == "sans_suite"


def test_a_badge_proved_by_its_link_is_not_cleared() -> None:
    """Le badge d'un service sans fiche n'est pas retiré quand son lien le prouve (page d'agent validée ou lien validé à la main)."""
    cursor = MagicMock()
    cursor.rowcount = 0
    triage._clear_unproved_badges(cursor, *QUIMPER_TREATED)
    sql = cursor.execute.call_args[0][0]
    assert "AND NOT" in sql and PROVED_LINK_SQL in sql
