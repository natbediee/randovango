"""
L'onglet Agents de la supervision (issue #260), rendu par le vrai front Flask comme test_free_limit_page.py : sa place
dans le menu et ses vues « Passages », « Coûts » et « Réglages ».
"""
import re
from pathlib import Path

from test_free_limit_page import load_front

SCRIPTS = Path(__file__).resolve().parents[3] / "frontend" / "static" / "js"


def agents_page() -> str:
    """Le HTML de l'onglet Agents."""
    return load_front().test_client().get("/supervision/agents").get_data(as_text=True)


def test_every_supervision_page_links_to_the_agents_tab():
    """Le menu de la supervision a un onglet « Agents », placé en dernier, après Services."""
    page = load_front().test_client().get("/supervision/services").get_data(as_text=True)
    assert '<a href="/supervision/agents" >Agents</a>' in page
    assert page.index(">Services</a>") < page.index(">Agents</a>")


def test_the_agents_tab_is_marked_as_the_current_page():
    """Sur l'onglet Agents, le menu le marque comme la page en cours."""
    assert 'href="/supervision/agents" class="is-on" aria-current="page">Agents</a>' in agents_page()


def test_the_tab_opens_on_the_passages():
    """L'onglet s'ouvre sur « Passages », seule vue montrée au départ, et « Ce qu'ils ont trouvé » n'existe plus."""
    page = agents_page()
    assert re.findall(r'data-view="(\w+)" aria-pressed="true"', page) == ["passages"]
    assert re.findall(r'<div id="(view\w+)" class="stack" style="gap:18px;">', page) == ["viewPassages"]
    assert "Ce qu'ils ont trouvé" not in page and "viewFound" not in page


def test_an_unknown_or_missing_view_opens_the_passages():
    """Sans vue demandée, ou avec une vue disparue (un ancien favori), l'onglet ouvre « Passages » et lit ses données."""
    script = (SCRIPTS / "supervision_agents.js").read_text()
    assert """(button || document.querySelector('[data-view="passages"]')).click();""" in script


def test_the_views_are_named_in_the_menu():
    """Les trois vues, dans l'ordre du menu : la vue des coûts s'appelle « Coûts », dans son bouton comme dans son titre."""
    page = agents_page()
    assert re.findall(r'data-view="\w+" aria-pressed="\w+">([^<]+)<', page) == ["Passages", "Coûts", "Réglages"]
    assert 'id="costTitle">Coûts</h2>' in page and "Ce qu'ils ont coûté" not in page


def test_the_cost_view_counts_the_rated_proposals():
    """Les notes des propositions sont dans « Coûts » : leur tableau se lit quand on déplie son bloc, et une phrase dit quand rien n'est encore noté."""
    page = agents_page()
    script = (SCRIPTS / "supervision_agents_notes.js").read_text()
    assert 'id="ratingsTable"' in page and "Aucune proposition notée pour l'instant." in page
    assert "Notes des propositions" in page and "par toi" not in page
    assert page.index('id="viewCost"') < page.index('id="ratingsDetails"') < page.index('id="viewPassages"')
    assert page.index("js/supervision_agents_notes.js") < page.index("js/supervision_agents_passages.js")
    assert "addEventListener('toggle', () => { if (block.open) loadRatings(); })" in script


def test_the_cost_view_has_its_filters_and_loads_after_the_shared_formats():
    """La vue « Coûts » a ses trois filtres (période, agent ou famille, ville) et son script, chargé après les mises en forme."""
    page = agents_page()
    assert all(f'id="{name}"' in page for name in ("costPeriod", "costAgent", "costCity"))
    assert page.index("js/supervision_agents.js") < page.index("js/supervision_agents_cost.js")


def test_the_passages_view_follows_the_passages():
    """La vue « Passages » a ses passages en cours, « À relancer » (venu de l'accueil) et ses derniers passages."""
    page = agents_page()
    assert 'data-view="passages"' in page
    assert all(f'id="{name}"' in page for name in ("runningPassages", "relaunchRows", "lastPassages"))


def test_the_budget_of_the_day_is_shown_above_every_view():
    """Le bandeau du budget du jour est au-dessus des vues, et le script des passages vient après celui du coût, qu'il ouvre."""
    page = agents_page()
    assert page.index('id="budgetBanner"') < page.index('id="viewCost"')
    assert page.index("js/supervision_agents_cost.js") < page.index("js/supervision_agents_passages.js")


def test_the_budget_message_only_speaks_of_what_is_to_pay():
    """Le message du budget dit ce qui est à payer aujourd'hui et ce mois-ci, une seule fois sur la page, et une ligne dit qui reprend et quand."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    banner = script.split("function renderBudgetBanner(")[1].split("\n}")[0]
    assert "depense_du_jour_facturee_eur" in banner and "depense_du_mois_facturee_eur" in banner
    assert "depense_du_jour_eur" not in banner and "depense_du_mois_eur" not in banner
    assert "'Budget coupé : rien ne retient les passages ni Vany.'" in banner and "settings.reprise" in banner
    assert 'id="budgetState"' not in agents_page()


def test_the_cards_show_what_is_to_pay_and_what_the_subscription_covers():
    """Les cartes de Réglages disent « à payer sur » et, seulement s'il y en a, « compris dans l'abonnement » ; plus aucune ne parle d'équivalent API."""
    script = (SCRIPTS / "supervision_agents_settings.js").read_text()
    assert "`${fmtEur(toPay)} à payer sur ${fmtSetAmount(max)}`" in script
    assert "return included > 0 ? `+ ${fmtEur(included)} compris dans l'abonnement` : '';" in script
    assert "équivalent API" not in script and "facturés" not in script


def test_the_cost_view_says_what_is_to_pay():
    """La vue « Coûts » commence par ce qui est à payer, avec en petit ce qui est compris dans l'abonnement, et chaque appel dit l'un ou l'autre."""
    script = (SCRIPTS / "supervision_agents_cost.js").read_text()
    facts = script.split("getElementById('costFacts').innerHTML = [")[1]
    assert facts.strip().startswith("costFigure(totals)")
    assert "${call.a_payer ? 'à payer' : 'compris'}" in script and "['≈ Coût', callCost]" in script


def test_the_view_asked_by_the_home_opens_once_every_button_is_listened_to():
    """La vue demandée par une tuile de l'accueil s'ouvre en dernier, une fois son bouton écouté : avant, elle restait sans données."""
    first_script = (SCRIPTS / "supervision_agents.js").read_text()
    last_script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    assert "openAskedView();" not in first_script
    assert last_script.index("'click', openServicePassages") < last_script.index("openAskedView();")


def test_the_cost_view_shows_the_cost_of_a_commune_week_by_week():
    """La vue « Coûts » montre le coût moyen d'une commune, semaine par semaine, pour comparer avant et après un réglage."""
    page = agents_page()
    assert 'id="communeCostTable"' in page and "Coût moyen d'une commune, semaine par semaine" in page


def test_the_settings_view_shows_the_budget_the_new_cities_switch_and_the_models():
    """La vue « Réglages » montre le budget (jauges, coûts moyens, trois montants et une raison), la case qui retient les services payants d'une nouvelle ville, et les modèles des agents avec leur fournisseur et leur tarif."""
    page = agents_page()
    assert 'data-view="settings"' in page and 'id="viewSettings"' in page
    assert all(f'id="{name}"' in page for name in ("budgetGauges", "unitCosts", "budgetForm", "budgetMonth", "budgetDay",
                                                    "budgetVany", "budgetReason", "holdPaidServices", "modelRows", "modelWarnings"))
    assert "Enregistrer le budget" in page and "Retenir les services payants d'une nouvelle ville" in page


def models_block() -> str:
    """Le HTML du bloc « Tarifs des modèles », de son titre à la fin de sa section."""
    return agents_page().split('id="modelsTitle"')[1].split("</section>")[0]


def test_the_prices_table_has_its_title_its_unit_and_its_nine_columns():
    """Le tableau dit que ce sont des tarifs, leur monnaie et leur unité, et ses neuf colonnes vont de l'usage à la date du relevé."""
    block = models_block()
    assert "Tarifs des modèles</h2>" in block
    script = (SCRIPTS / "supervision_agents_settings.js").read_text()
    assert "`Prix en dollars par million de tokens, convertis en euros TTC au ${models.taux}.`" in script
    assert "'Prix en dollars par million de tokens. Taux de change indisponible" in script
    assert re.findall(r'<th scope="col">([^<]+)</th>', block) == [
        "Usage", "Fournisseur", "Modèle", "Entrée", "Sortie", "Cache lu", "Cache écrit", "Recherches web", "Relevé le"]


def test_the_prices_table_has_no_sentence_around_it():
    """Autour du tableau, il ne reste qu'une ligne en dessous (monnaie, unité, taux de change) : le message est caché au départ, et les anciennes phrases ont disparu."""
    block = models_block()
    script = (SCRIPTS / "supervision_agents_settings.js").read_text()
    assert re.findall(r"<p [^>]*>", block) == [
        '<p class="supervision-msg is-error" id="modelWarnings" role="alert" hidden>',
        '<p class="muted agents-note" id="modelsRate">']
    assert block.index("</table>") < block.index('id="modelsRate"')
    assert "En lecture seule" not in block and "pas des dépenses" not in block
    assert "fait lui-même ses recherches web" not in script and "note.hidden = !models.alertes.length" in script


def test_each_row_fills_every_column_of_the_prices_table():
    """Chaque ligne remplit les colonnes dans l'ordre des titres, recherches web et relevé compris ; sur un téléphone, ce titre s'écrit devant la valeur."""
    script = (SCRIPTS / "supervision_agents_settings.js").read_text()
    tariff = script.split("function tariffCells(")[1].split("\n}")[0]
    row = script.split("function modelRow(")[1].split("\n}")[0]
    assert re.findall(r"modelCell\('([^']+)'", tariff) == ["Entrée", "Sortie", "Cache lu", "Cache écrit"]
    assert re.findall(r"modelCell\('([^']+)'", row) == ["Fournisseur", "Modèle", "Recherches web", "Relevé le"]
    assert "priceText(usage.recherches_web_par_mille, ' les 1 000')" in row and "fmtPriceDate(usage.releve_le)" in row


def test_the_settings_script_loads_between_the_shared_formats_and_the_passages():
    """Le script de Réglages vient après les mises en forme qu'il reprend, et avant les passages qui ouvrent la vue demandée."""
    page = agents_page()
    assert page.index("js/supervision_agents.js") < page.index("js/supervision_agents_settings.js")
    assert page.index("js/supervision_agents_settings.js") < page.index("js/supervision_agents_passages.js")


def test_the_home_no_longer_shows_the_models_of_the_agents():
    """Les modèles des agents sont dans Réglages, pas sur l'accueil de la supervision."""
    home = load_front().test_client().get("/supervision/accueil").get_data(as_text=True)
    assert 'id="modelRows"' not in home


def test_waiting_passages_are_said_to_come_not_to_be_queued():
    """Les passages qui attendent leur départ sont dits « à venir », plus « en file » : l'administratrice trouvait le terme peu parlant (17 décembre 2026)."""
    page = agents_page()
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    home = (SCRIPTS / "supervision_accueil.js").read_text()
    display = (SCRIPTS / "supervision_affichage.js").read_text()      # les états en mots, communs aux onglets Agents et Villes
    assert "À venir, dans l'ordre" in page and "À venir, dans l'ordre (" in script
    assert "en_file: 'À venir'" in display and "stateTag(passage.etat)" in home
    assert "En file" not in page + script + home + display and ">en file<" not in script


def test_coming_passages_are_not_confused_with_held_ones():
    """« À venir » (le passage partira à son tour) reste distinct de « En attente » (retenu jusqu'au lancement par l'admin)."""
    script = (SCRIPTS / "supervision_affichage.js").read_text()      # l'accueil et les onglets Agents et Villes y prennent leurs mots
    assert "en_attente: 'En attente'" in script and "en_attente: 'À venir'" not in script


def test_a_chain_never_run_in_a_city_is_one_line_with_one_launch():
    """Les parties jamais lancées d'une ville tiennent sur une ligne par chaîne, et un seul « Lancer » les demande toutes (Beaumont, 17 décembre 2026)."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    assert "byChain(item.mises_a_jour).map(updates => neverRunRow(item.ville, updates))" in script
    assert "categories: updates.map(update => update.cle)" in script


def test_a_whole_chain_left_to_do_is_said_by_its_name():
    """Quand toutes les parties d'une chaîne restent à faire, « À relancer » dit le nom de la chaîne au lieu d'énumérer ses parties."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    assert "servicePassages.chainParts[chain.chaine] = chain.categories.length" in script
    assert "isWholeChain(passage.chaine, parts.length)" in script        # les passages non faits
    assert "isWholeChain(first.chaine, updates.length)" in script        # les parties jamais lancées


def test_a_refused_launch_is_shown_next_to_its_button():
    """Un refus s'affiche à côté du bouton qui a lancé, sur la ligne de « À relancer », plus en haut de la page (Beaumont, 17 décembre 2026)."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    assert "servicePassages.refusals[key] = refusal" in script and 'class="settings-error agents-refusal"' in script


def test_a_city_is_relaunched_from_the_cities_tab():
    """L'onglet Agents n'a plus de formulaire de lancement : une ville précise se relance depuis l'onglet Villes, où il renvoie."""
    page = agents_page()
    assert "Lancer un passage" not in page and "<a href=\"/supervision/villes\">onglet Villes</a>" in page


def test_a_button_waiting_for_its_answer_does_not_show_the_forbidden_pointer():
    """Un bouton désactivé le temps de la demande montre un pointeur d'attente : le sens interdit reste aux boutons vraiment indisponibles."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    css = (SCRIPTS.parent / "css" / "app.css").read_text()
    assert "button.classList.add('is-sending')" in script
    assert ".btn.is-sending:disabled { cursor: progress; }" in css


def test_last_passages_show_every_chain_with_a_chain_filter():
    """« Derniers passages » montre toutes les chaînes, avec un menu pour n'en garder qu'une : pépites et spots n'apparaissaient nulle part (17 décembre 2026)."""
    page = agents_page()
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    assert "Derniers passages des services" not in page and 'id="lastChain"' in page and "Toutes les chaînes" in page
    assert "&chaine=${encodeURIComponent(servicePassages.lastChain)}" in script


def test_last_passages_say_what_they_brought_in_five_columns():
    """« Derniers passages » se lit d'un coup d'œil : cinq colonnes, le résultat ou la raison d'un échec écrits dans la ligne, sans bouton pour déplier."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    columns = script.split("const LAST_PASSAGE_COLUMNS = [")[1].split("];")[0]
    assert re.findall(r"\['([^']+)'", columns) == ["Date", "Ville", "Mise à jour", "Résultat", "≈ Coût"]
    assert "[part.bilan_texte, part.raison_echec].filter(Boolean)" in script and "data-expand" not in script


def test_the_cost_of_a_passage_opens_its_calls():
    """Le coût d'un passage payant ouvre la vue « Coûts » sur ce passage, seul endroit où ses appels à l'IA sont listés."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    assert "/agents/cost" not in script and "openPassageCost(passage.passage_id" in script
    assert 'data-calls="${escapeHtml(passage.passage_id)}">${passageEuros(passage)}</button>' in script


def test_a_coming_passage_is_not_listed_to_relaunch():
    """Un passage à venir partira seul : il est dans « À venir », pas dans « À relancer », qui ne garde que ce qui attend un clic."""
    script = (SCRIPTS / "supervision_agents_passages.js").read_text()
    assert "passage.etat !== 'en_file').map(waitingRow)" in script
