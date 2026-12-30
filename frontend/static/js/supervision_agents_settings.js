// Supervision (admin), onglet Agents, vue « Réglages » (issue #364, maquette #391) : trois blocs.
// - Le budget des agents : ce qui reste aux chaînes d'agents ce mois-ci et aujourd'hui, et à Vany sur sa part, avec
//   les tokens consommés, ce qui a vraiment été facturé, le coût moyen d'une ville et d'un voyage, puis les trois
//   montants à régler et qui les a changés.
// - La case « Retenir les services payants d'une nouvelle ville » : cochée, leur recherche attend que l'admin la
//   lance ; par défaut elle part seule, et les services gratuits partent toujours. Elle vaut dès le clic.
// - Les tarifs des modèles, en lecture seule : par usage (la base, les pépites d'un voyage), le fournisseur, le modèle,
//   son tarif, le prix des recherches web et la date du relevé. Ils se changent dans le .env et dans le code, après un essai.
// Se sert de fmtEur, fmtSetAmount, fmtTokens, fmtMoment (supervision_agents.js), d'escapeHtml (map-helpers.js) et de
// renderBudgetBanner (supervision_agents_passages.js), pour remettre à jour le bandeau du haut après un changement.
// Routes : GET et PUT /passages/settings, GET /passages/models, GET /passages/costs/averages, GET /agents/cost.

// Les trois montants du formulaire : le nom du champ dans l'API, l'id de la case, et son libellé.
const BUDGET_FIELDS = [
    ['enveloppe_du_mois_eur', 'budgetMonth', 'Enveloppe du mois, €'],
    ['plafond_du_jour_eur', 'budgetDay', 'Plafond du jour, €'],
    ['reserve_vany_eur', 'budgetVany', 'Part gardée pour Vany, €'],
];

// Le réglage lu en dernier (GET /passages/settings) : le formulaire n'envoie que ce qui a changé.
const settingsView = { budget: null };

// ---- Mises en forme ----

// Un prix en dollars, à la française : « 0,10 $ ». Les fournisseurs donnent leurs tarifs en dollars.
function fmtDollars(usd) {
    return `${usd.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} $`;
}

// La date du jour à Paris, « 2026-12-13 » : les journées du budget sont celles de Paris, pas celles du serveur.
function parisToday() {
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Paris' }).format(new Date());
}

// Tous les tokens d'une période : entrée, sortie et cache (lu et écrit).
function tokensOf(totals) {
    return totals.tokens_entree + totals.tokens_sortie + totals.tokens_cache;
}

// Ce que vaut une dépense, entre parenthèses après la somme : avec l'abonnement, rien n'est facturé, ce n'est qu'un
// équivalent API.
function billedText(billed) {
    return billed > 0 ? `(dont ${fmtEur(billed)} facturés)` : '(équivalent API, non facturé)';
}

// ---- Budget : jauges ----

// Une jauge : ce qui reste en grand, la barre de ce qui est dépensé sur le maximum, ce qui est facturé, et une ligne de
// tokens si on en donne une (tokensLine, sinon rien). La barre passe en ocre à 80 % et en rouge quand il ne reste rien.
function gauge(title, spent, max, billed, tokensLine) {
    const rest = Math.max(0, max - spent);
    const percent = max > 0 ? Math.min(100, Math.round((spent / max) * 100)) : 100;
    const tone = rest <= 0 ? ' is-bad' : percent >= 80 ? ' is-warn' : '';
    return `<div class="settings-gauge">
        <span class="muted">${escapeHtml(title)}</span>
        <strong>${fmtEur(rest)} restants</strong>
        <div class="settings-track" role="img" aria-label="${percent} % dépensés">
            <div class="settings-fill${tone}" style="width:${percent}%"></div></div>
        <small>${fmtEur(spent)} dépensés ${billedText(billed)} sur ${fmtSetAmount(max)}</small>
        ${tokensLine ? `<small>${escapeHtml(tokensLine)}</small>` : ''}
    </div>`;
}

// Les trois jauges, comme la maquette (issue #438) : les chaînes d'agents ce mois-ci, sur ce qui leur est permis (
// l'enveloppe moins la part de Vany, ou moins ce qu'elle a dépensé si elle l'a dépassée), la part de Vany ce mois-ci,
// et la journée, chaînes et Vany ensemble, sur le plafond du jour (issue #198) : Vany va jusqu'au plafond, les chaînes
// ne partent que sous leur seuil, que la jauge rappelle. Elle passe en ocre quand le plafond approche.
// Les tokens viennent de la vue « Coûts », qui ne sépare pas les voyages de Vany : la ligne le dit.
function renderGauges(budget, month, today) {
    document.getElementById('budgetGauges').innerHTML =
        gauge('Chaînes d\'agents, ce mois-ci', budget.depense_chaines_du_mois_eur, budget.permis_aux_chaines_du_mois_eur,
              budget.depense_chaines_du_mois_facturee_eur, `${fmtTokens(tokensOf(month))} tokens consommés, Vany compris`)
        + gauge('Part de Vany, ce mois-ci', budget.depense_vany_du_mois_eur, budget.reserve_vany_eur,
                budget.depense_vany_du_mois_facturee_eur, '')
        + gauge('Aujourd\'hui, chaînes et Vany', budget.depense_du_jour_eur, budget.plafond_du_jour_eur,
                budget.depense_du_jour_facturee_eur,
                `Une chaîne ne part que sous ${fmtSetAmount(budget.seuil_chaines_du_jour_eur)}, Vany va jusqu'au`
                + ` plafond. ${fmtTokens(tokensOf(today))} tokens consommés.`);
}

// ---- Budget : facturé et coûts moyens ----

// Une tuile : un titre court, un chiffre, une phrase qui dit d'où il vient.
function unitTile(caption, value, meta) {
    return `<div class="bilan-total"><span>${escapeHtml(caption)}</span><strong>${value}</strong>
        <small class="muted">${escapeHtml(meta)}</small></div>`;
}

// Le coût moyen d'une ville ou d'un voyage : le facturé s'il y en a, sinon l'équivalent API ; les deux ne
// s'additionnent jamais. none : « aucune ville encore », « aucun voyage encore ».
function averageTile(caption, none, average) {
    if (average.nombre === 0) return unitTile(caption, '—', none);
    const billed = average.cout_facture_eur > 0;
    const value = billed ? average.cout_facture_eur : average.cout_equivalent_eur;
    const what = billed ? `(facturé, plus ${fmtEur(average.cout_equivalent_eur)} en équivalent API)`
        : '(équivalent API, non facturé)';
    return unitTile(caption, `≈ ${fmtEur(value)} <small class="muted settings-nature">${what}</small>`,
                    `moyenne sur ${average.nombre}`);
}

// Sous les jauges : ce qui a vraiment été facturé ce mois-ci, puis le coût moyen d'une ville et d'un voyage. Ce sont
// ces deux coûts qui disent combien de villes et de voyages l'enveloppe permet.
function renderUnitCosts(budget, averages) {
    const billedMeta = budget.depense_du_mois_facturee_eur > 0 ? 'appels passés par l\'API, payée à l\'appel'
        : 'les appels passent par l\'abonnement : les jauges disent ce qu\'ils auraient coûté par l\'API';
    document.getElementById('unitCosts').innerHTML =
        unitTile('Facturé ce mois-ci', fmtEur(budget.depense_du_mois_facturee_eur), billedMeta)
        + averageTile('Une ville ajoutée', 'aucune ville encore', averages.ville)
        + averageTile('Un voyage', 'aucun voyage encore', averages.voyage);
}

// ---- Budget : état, formulaire, trace ----

// Le bandeau du budget : rouge quand Vany ne cherche plus ou que les chaînes attendent (la phrase de l'API dit pourquoi
// et quand ça repart), ocre quand le plafond du jour approche (issue #198) ou que le budget est coupé sur ce poste
// (AGENT_BUDGET_ENABLED=0), rien sinon. Vany passe d'abord : c'est la fonction que voient les voyageurs.
function renderBudgetState(budget) {
    const note = document.getElementById('budgetState');
    const lines = [];
    if (budget.vany_atteint) lines.push(`Vany ne cherche plus : ${budget.vany_atteint}.`);
    if (budget.budget_atteint) lines.push(`Chaînes d'agents en attente : ${budget.budget_atteint}.`);
    if (!lines.length && budget.alerte_plafond_du_jour) lines.push(`Attention, ${budget.alerte_plafond_du_jour}.`);
    if (!budget.budget_actif) {
        lines.push('Budget coupé sur ce poste : les dépenses sont comptées, mais rien n\'est retenu, ni les passages ni Vany.');
    }
    const blocked = Boolean(budget.vany_atteint || budget.budget_atteint);
    note.className = `supervision-msg${blocked ? ' is-error' : ''}`;
    note.textContent = lines.join(' ');
    note.hidden = !lines.length;
}

// Qui a changé le réglage en dernier, quand, et pourquoi ; rien tant que personne n'a rien réglé.
function renderBudgetTrace(budget) {
    const reason = budget.raison_du_changement ? ` : ${budget.raison_du_changement}` : '';
    document.getElementById('budgetTrace').textContent = budget.modifie_le
        ? `Modifié le ${fmtMoment(budget.modifie_le)} par ${budget.modifie_par}${reason}.` : '';
}

// Remplit les trois montants avec le réglage en vigueur, et la case des nouvelles villes. La case dit « retenir » :
// elle est cochée quand la recherche ne part PAS seule (services_apres_etl à false).
function fillBudgetForm(budget) {
    BUDGET_FIELDS.forEach(([name, id]) => { document.getElementById(id).value = budget[name] ?? ''; });
    document.getElementById('budgetReason').value = '';
    document.getElementById('holdPaidServices').checked = !budget.services_apres_etl;
}

// Tout le bloc du budget, à partir de ce que rendent les routes.
function renderBudget(budget, month, today, averages) {
    settingsView.budget = budget;
    renderBudgetState(budget);
    renderGauges(budget, month, today);
    renderUnitCosts(budget, averages);
    renderBudgetTrace(budget);
    fillBudgetForm(budget);
}

// ---- Budget : enregistrer ----

// Montre un refus sous sa case (id de la case), ou l'efface quand text est vide.
function showFieldError(id, text) {
    const input = document.getElementById(id);
    const error = document.getElementById(`${id}Error`);
    error.textContent = text;
    error.hidden = !text;
    input.setAttribute('aria-invalid', String(Boolean(text)));
}

// Efface tous les refus du formulaire.
function clearFieldErrors() {
    [...BUDGET_FIELDS.map(([, id]) => id), 'budgetReason'].forEach(id => showFieldError(id, ''));
}

// La case concernée par un refus de l'API (422), d'après sa phrase ; la raison pour une enveloppe mise à 0.
function fieldOfRefusal(message) {
    if (message.includes('plafond du jour')) return 'budgetDay';
    if (message.includes('Vany')) return 'budgetVany';
    if (message.includes('raison')) return 'budgetReason';
    return 'budgetMonth';
}

// Les montants qui ont changé, prêts à envoyer ; un montant vide ou négatif est refusé sous sa case, sans appel.
// Rend null s'il y a un refus.
function changedAmounts() {
    const changes = {};
    let refused = false;
    BUDGET_FIELDS.forEach(([name, id]) => {
        const value = document.getElementById(id).valueAsNumber;
        if (Number.isNaN(value) || value < 0) {
            showFieldError(id, 'Un montant ne peut être ni vide ni négatif.');
            refused = true;
        } else if (value !== settingsView.budget[name]) {
            changes[name] = value;
        }
    });
    return refused ? null : changes;
}

// Envoie un changement de réglage (PUT), puis redessine le budget et le bandeau du haut avec le nouvel état.
async function sendSettings(changes) {
    const budget = await supervisionCall('/passages/settings', { method: 'PUT', body: JSON.stringify(changes) });
    renderBudgetBanner(budget);
    await loadSettings();
    return budget;
}

// « Enregistrer le budget » : n'envoie que les montants changés, avec la raison si elle est écrite. Un refus de l'API
// (montants qui ne vont pas ensemble, enveloppe à 0 sans raison) s'affiche sous la case concernée.
async function saveBudget(event) {
    event.preventDefault();
    clearFieldErrors();
    const changes = changedAmounts();
    if (!changes) return;
    if (Object.keys(changes).length === 0) {
        document.getElementById('budgetSaved').textContent = 'Rien n\'a changé.';
        return;
    }
    const reason = document.getElementById('budgetReason').value.trim();
    if (reason) changes.raison = reason;
    try {
        const budget = await sendSettings(changes);
        document.getElementById('budgetSaved').textContent = budget.budget_atteint
            ? 'Budget enregistré. Il est atteint : les passages payants attendent.'
            : 'Budget enregistré : les passages en attente repartent si le budget le permet.';
    } catch (error) {
        showFieldError(fieldOfRefusal(error.message), error.message);
    }
}

// La case « retenir » des nouvelles villes : elle vaut dès le clic, sans bouton ; l'API garde qui l'a changée et
// quand. Cochée, la recherche des services payants attend l'admin : l'API reçoit services_apres_etl à false.
async function saveHoldPaidServices(event) {
    const hold = event.target.checked;
    try {
        await sendSettings({ services_apres_etl: !hold });
        document.getElementById('holdSaved').textContent = hold
            ? 'Enregistré : la recherche des services payants d\'une nouvelle ville attendra que vous la lanciez dans Passages.'
            : 'Enregistré : la recherche des services payants d\'une nouvelle ville partira seule, dans la limite du budget.';
    } catch (error) {
        event.target.checked = !hold;
        showMessage(error.message);
    }
}

// ---- Tarifs des modèles ----

// Une case du tableau. label est le titre de sa colonne : sur un téléphone, où la ligne des titres est cachée, il
// s'écrit devant la valeur (data-label, app.css).
function modelCell(label, content) {
    return `<td data-label="${label}">${content}</td>`;
}

// Un prix en dollars, et sa conversion en euros TTC en petit dessous (rien dessous sans taux de change). unit : ce que
// le prix achète quand ce n'est pas un million de tokens (« les 1 000 » pour les recherches web).
function priceText(price, unit = '') {
    if (!price) return '—';
    const euros = price.eur === null ? '' : `<br><small class="muted">${fmtEur(price.eur)}</small>`;
    return `${fmtDollars(price.usd)}${unit}${euros}`;
}

// Les quatre cases du tarif, ou une seule quand il n'y en a pas : « pas de tarif » pour un modèle inconnu du code, un
// simple tiret quand c'est le modèle lui-même qui manque (sa case le dit déjà en rouge).
function tariffCells(usage) {
    const tarif = usage.tarif_par_million;
    if (!tarif) return `<td colspan="4" data-label="Tarif">${usage.modele ? missingTag('pas de tarif') : '—'}</td>`;
    return modelCell('Entrée', priceText(tarif.input)) + modelCell('Sortie', priceText(tarif.output))
        + modelCell('Cache lu', priceText(tarif.cache_read)) + modelCell('Cache écrit', priceText(tarif.cache_write));
}

// Ce qui manque, en rouge dans sa case ; le message au-dessus du tableau dit quoi faire.
function missingTag(text) {
    return `<span class="tag services-tag--red">${text}</span>`;
}

// Une date de l'API (« 2026-12-29 ») à la française : « 29/12/2026 » ; un tiret sans date.
function fmtPriceDate(isoDate) {
    return isoDate ? isoDate.split('-').reverse().join('/') : '—';
}

// Une ligne par usage : ses agents (la liste s'ouvre au clic), son fournisseur, son modèle, tous ses prix, et le jour
// où ils ont été lus chez le fournisseur.
function modelRow(usage) {
    return `<tr>
        <td class="agents-wrap"><strong>${escapeHtml(usage.usage)}</strong><br><span class="muted">${escapeHtml(usage.role)}</span>
            <details><summary>${usage.agents.length} agents</summary>${usage.agents.map(escapeHtml).join('<br>')}</details></td>
        ${modelCell('Fournisseur', usage.fournisseur ? escapeHtml(usage.fournisseur) : missingTag('à corriger'))}
        ${modelCell('Modèle', usage.modele ? escapeHtml(usage.modele) : missingTag('à corriger'))}
        ${tariffCells(usage)}
        ${modelCell('Recherches web', priceText(usage.recherches_web_par_mille, ' les 1 000'))}
        ${modelCell('Relevé le', fmtPriceDate(usage.releve_le))}
    </tr>`;
}

// Le tableau des tarifs, le message au-dessus (caché s'il n'y a rien à corriger), et la ligne du dessous (monnaie, unité, taux de change).
// Sans aucun taux connu, le tableau reste en dollars ; l'API relit la BCE le lendemain (exchange_rate_service.py).
function renderModels(models) {
    const note = document.getElementById('modelWarnings');
    note.innerHTML = models.alertes.map(escapeHtml).join('<br>');
    note.hidden = !models.alertes.length;
    document.getElementById('modelRows').innerHTML = models.usages.map(modelRow).join('');
    document.getElementById('modelsRate').textContent = models.taux
        ? `Prix en dollars par million de tokens, convertis en euros TTC au ${models.taux}.`
        : 'Prix en dollars par million de tokens. Taux de change indisponible : pas de conversion en euros, nouvel essai demain.';
}

// ---- Chargement ----

// Lit les routes de la vue en même temps : le réglage, les modèles, les coûts moyens, et les tokens du mois et du
// jour (la vue « Coûts », filtrée sur la période), puis dessine les blocs.
async function loadSettings() {
    const today = parisToday();
    try {
        showMessage('');
        const [budget, models, averages, month, day] = await Promise.all([
            supervisionCall('/passages/settings'),
            supervisionCall('/passages/models'),
            supervisionCall('/passages/costs/averages'),
            supervisionCall(`/agents/cost?depuis=${today.slice(0, 8)}01`),
            supervisionCall(`/agents/cost?jour=${today}`),
        ]);
        renderBudget(budget, month.totaux, day.totaux, averages);
        renderModels(models);
    } catch (error) {
        showMessage(error.message);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    document.querySelector('[data-view="settings"]').addEventListener('click', loadSettings);
    document.getElementById('budgetForm').addEventListener('submit', saveBudget);
    document.getElementById('holdPaidServices').addEventListener('change', saveHoldPaidServices);
});
