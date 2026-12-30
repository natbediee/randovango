// Supervision (admin) : l'onglet Agents, vue « Coûts » (issue #260). Les chiffres viennent de
// services/supervision/agents_cost.py. Route : GET /api/supervision/agents/cost.
// Les mises en forme (fmtInt, fmtTokens, fmtEur, fmtDuration, fmtMoment, figure) sont dans supervision_agents.js.

// Une couleur par famille d'agents, pour le graphique et sa légende (les mêmes que la maquette, plus commerces).
const FAMILY_COLORS = {
    restaurants: '#B9831F', commerces: '#8A5A9E', supermarches: '#2E7D86', laveries: '#4F8FC2',
    spots: '#6F8A2C', pepites: '#B5506B', autres: '#9AA6A0',
};
// Les quatre sortes de tokens, pour la seconde vue du graphique.
const TOKEN_KINDS = [
    ['entree', 'Entrée', '#6F8A2C'], ['sortie', 'Sortie', '#B9831F'],
    ['cache_lu', 'Cache lu', '#4F8FC2'], ['cache_ecrit', 'Cache écrit', '#2E7D86'],
];
// Les colonnes du bilan par agent : clé, titre, nombre (aligné à droite), mise en forme.
const AGENT_COLUMNS = [
    ['libelle', 'Agent', false, (value, row) => `${escapeHtml(value)}<br><code class="muted">${escapeHtml(row.agent)}</code>`],
    ['appels', 'Appels', true, fmtInt], ['echecs', 'Échecs', true, fmtInt],
    ['tokens_entree', 'Entrée', true, fmtTokens], ['tokens_sortie', 'Sortie', true, fmtTokens],
    ['cache_lu', 'Cache lu', true, fmtTokens], ['cache_ecrit', 'Cache écrit', true, fmtTokens],
    ['recherches_web', 'Recherches web', true, fmtInt], ['pages_lues', 'Pages lues', true, fmtInt],
    ['cout_eur', '≈ Coût', true, fmtEur], ['cout_moyen_eur', '≈ Coût moyen', true, fmtEur],
    ['duree_moyenne_ms', 'Durée moyenne', true, fmtDuration], ['modele', 'Modèle', false, value => escapeHtml(value)],
];
const SHOWN_PASSAGES = 6;
// Le détail des appels : 10 d'abord, 10 de plus à chaque clic, jusqu'aux 50 que l'API envoie.
const CALLS_STEP = 10;
// Les périodes relatives, comme dans un tableau de bord : le nombre de jours en arrière (0 : aujourd'hui seulement).
// La première est celle de l'ouverture.
const RELATIVE_PERIODS = [[30, 'Les 30 derniers jours'], [0, 'Aujourd\'hui'], [7, 'Les 7 derniers jours'],
                          [365, 'Les 12 derniers mois']];

// Ce que la vue garde entre deux dessins : les données reçues, le tri, la vue du graphique, ce qui est déplié.
const cost = { data: null, sortKey: 'cout_eur', sortDir: -1, chart: 'familles', allPassages: false,
               shownCalls: CALLS_STEP, allColumns: false, loaded: false };

// Une date au format de l'API (« 2026-11-07 »), il y a `days` jours.
function daysAgo(days) {
    const day = new Date(Date.now() - days * 86400000);
    return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
}

// Un jour « 2026-12-07 » en « 7 déc. ».
function fmtDay(iso) {
    const [, month, day] = String(iso).split('-').map(Number);
    return `${day} ${MONTHS[month - 1]}`;
}

// Le menu Période : les périodes relatives, depuis le début, puis « Une date… » et « Un passage… », qui font
// apparaître le champ de la date ou le menu des passages. Rempli une fois, au chargement de la page.
function fillPeriods() {
    const relative = RELATIVE_PERIODS.map(([days, label]) => `<option value="depuis:${days}">${label}</option>`).join('');
    document.getElementById('costPeriod').innerHTML = `${relative}<option value="debut">Depuis le début</option>
        <option value="jour">Une date…</option><option value="passage">Un passage…</option>`;
}

// La période choisie, en paramètres de la route : depuis une date, un jour, un passage, ou rien (depuis le début).
function periodParams(params) {
    const [kind, days] = document.getElementById('costPeriod').value.split(':');
    document.getElementById('costDateField').hidden = kind !== 'jour';
    document.getElementById('costPassageField').hidden = kind !== 'passage';
    if (kind === 'depuis') params.set('depuis', daysAgo(Number(days)));
    const date = document.getElementById('costDate').value;
    if (kind === 'jour' && date) params.set('jour', date);
    const passage = document.getElementById('costPassage').value;
    if (kind === 'passage' && passage) params.set('passage_id', passage);
}

// Les filtres choisis, en paramètres de la route : la période, l'agent (« famille:… » ou « agent:… ») et la ville.
function costQuery() {
    const params = new URLSearchParams();
    periodParams(params);
    const [agentKind, agentValue] = document.getElementById('costAgent').value.split(':');
    if (agentKind === 'famille') params.set('famille', agentValue);
    if (agentKind === 'agent') params.set('agent', agentValue);
    const city = document.getElementById('costCity').value;
    if (city) params.set('ville', city);
    return params.toString();
}

// Remplit un menu de filtre en gardant le choix en cours (le premier proposé, à l'ouverture).
// groups : [[titre du groupe ou null, [[valeur, libellé]]]].
function fillSelect(id, groups) {
    const select = document.getElementById(id);
    const chosen = select.options.length ? select.value : groups[0][1][0][0];
    const chosenLabel = select.selectedOptions[0]?.textContent;
    select.innerHTML = groups.map(([title, options]) => {
        const html = options.map(([value, label]) => `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`).join('');
        return title ? `<optgroup label="${escapeHtml(title)}">${html}</optgroup>` : html;
    }).join('');
    // Un choix qui n'est plus dans la liste (un passage plus ancien que les 100 proposés) reste affiché.
    if (chosen && ![...select.options].some(option => option.value === chosen)) select.add(new Option(chosenLabel, chosen));
    select.value = chosen;
}

// Les menus de filtre, d'après les choix que l'API a lus dans tous les appels : les bornes de la date, les passages,
// les familles et les agents, les villes.
function renderFilters(choices) {
    const date = document.getElementById('costDate');
    date.min = choices.premier_jour || '';
    date.max = choices.dernier_jour || '';
    const passageLabel = p => `${fmtMoment(p.debut)} · ${p.chaine || 'passage'}${p.villes.length ? ` · ${p.villes.join(', ')}` : ''}`;
    fillSelect('costPassage', [[null, [['', 'Choisir un passage'], ...choices.passages.map(p => [p.passage_id, passageLabel(p)])]]]);
    fillSelect('costAgent', [
        [null, [['', 'Toutes les familles']]],
        ['Familles', choices.familles.map(f => [`famille:${f.cle}`, f.label])],
        ['Agents', choices.agents.map(a => [`agent:${a.agent}`, a.libelle])],
    ]);
    // Les villes, la dernière intégrée d'abord, avec la date de son premier fichier de spots.
    const cityLabel = v => v.integree_le ? `${v.nom} · intégrée le ${fmtMoment(v.integree_le).split(',')[0]}` : v.nom;
    fillSelect('costCity', [[null, [['', 'Toutes les villes'], ...choices.villes.map(v => [String(v.id), cityLabel(v)])]]]);
}

// Ce qui est vraiment à payer, en gros, et en petit ce qui est compris dans l'abonnement, s'il y en a (issue #673) :
// les deux ne s'additionnent jamais, l'un est une dépense, l'autre non.
function costFigure(totals) {
    const included = totals.compris_eur > 0 ? `+ ${fmtEur(totals.compris_eur)} compris dans l'abonnement` : 'en euros TTC';
    return figure(`${fmtEur(totals.a_payer_eur)} à payer`, included);
}

// Le coût d'un appel dans le détail : « 0,03 € à payer », ou « 0,03 € compris » quand il passe par l'abonnement.
function callCost(call) {
    return `${fmtEur(call.cout_eur)} ${call.a_payer ? 'à payer' : 'compris'}`;
}

// Les chiffres du haut : ce qui est à payer d'abord, puis les tokens, les appels, les échecs, la durée et les moyennes.
// Les deux moyennes comptent tous les appels, à payer ou compris : elles disent ce que consomme un agent.
function renderFacts(totals) {
    document.getElementById('costNote').textContent = totals.appels
        ? `En euros TTC estimés ; ${totals.taux}.`
        : 'Aucun appel d\'agent pour ces filtres.';
    document.getElementById('costFacts').innerHTML = [
        costFigure(totals),
        figure(fmtTokens(totals.tokens_entree), 'tokens en entrée'),
        figure(fmtTokens(totals.tokens_sortie), 'tokens en sortie'),
        figure(fmtTokens(totals.tokens_cache), 'tokens de cache, lus et écrits'),
        figure(fmtTokens(totals.recherches_web), 'recherches web'),
        figure(fmtTokens(totals.appels), 'appels d\'agents'),
        figure(fmtInt(totals.echecs), 'échecs (refus, coupures, délais)'),
        figure(fmtDuration(totals.duree_ms), 'durée cumulée des appels'),
        figure(`≈ ${fmtEur(totals.cout_moyen_eur)}`, 'coût moyen d\'un appel, à payer ou compris'),
        figure(`≈ ${fmtEur(totals.cout_par_objet_eur)}`, 'coût moyen par spot, commune ou voyage traité, à payer ou compris'),
    ].join('');
}

// Les parts d'un jour pour la vue choisie : [[couleur, tokens, libellé]].
function dayParts(day) {
    if (cost.chart === 'sortes') return TOKEN_KINDS.map(([key, label, color]) => [color, day.sortes[key], label]);
    return cost.data.choix.familles.map(f => [FAMILY_COLORS[f.cle], day.familles[f.cle] || 0, f.label]);
}

// Le graphique des tokens par jour de la période choisie, en barres empilées (SVG).
function renderChart(days) {
    const totals = days.map(day => dayParts(day).reduce((sum, [, n]) => sum + n, 0));
    const max = Math.max(1, ...totals);
    const width = 680, height = 220, left = 44, bar = Math.max(4, Math.min(40, (width - left) / Math.max(days.length, 1) - 6));
    const step = (width - left) / Math.max(days.length, 1);
    const y = value => height - 26 - (value / max) * (height - 50);
    let svg = `<text x="0" y="${y(max) + 4}" class="agents-axis">${fmtTokens(max)}</text><text x="0" y="${y(0) + 4}" class="agents-axis">0</text>`;
    days.forEach((day, index) => {
        const x = left + index * step + (step - bar) / 2;
        let base = 0;
        dayParts(day).forEach(([color, n]) => {
            if (!n) return;
            svg += `<rect x="${x}" y="${y(base + n)}" width="${bar}" height="${Math.max(1, y(base) - y(base + n))}" fill="${color}"/>`;
            base += n;
        });
        if (index % Math.ceil(days.length / 12) === 0) {
            svg += `<text x="${x + bar / 2}" y="${height - 8}" text-anchor="middle" class="agents-axis">${fmtDay(day.jour)}</text>`;
        }
    });
    const text = days.map((day, index) => `${fmtDay(day.jour)} : ${fmtTokens(totals[index])} tokens`).join(' ; ');
    document.getElementById('costChart').innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Tokens par jour : ${escapeHtml(text)}">${svg}</svg>`;
    const legend = cost.chart === 'sortes' ? TOKEN_KINDS.map(([, label, color]) => [color, label])
        : cost.data.choix.familles.map(f => [FAMILY_COLORS[f.cle], f.label]);
    document.getElementById('costLegend').innerHTML = legend.map(([color, label]) =>
        `<span><i style="background:${color}"></i>${escapeHtml(label)}</span>`).join('');
    document.getElementById('costChartNote').textContent = (cost.chart === 'sortes'
        ? 'Le cache pèse lourd en nombre mais coûte peu : relire un million de tokens coûte bien moins que d\'en écrire un million en sortie.'
        : 'Total des tokens de chaque jour : entrée, sortie et cache.');
}

// Le coût moyen d'une commune, une ligne par semaine (la plus récente en haut) : pour les restaurants puis les
// commerces, le nombre de communes cherchées jusqu'au bout et leur coût moyen. Une semaine sans commune : « — ».
function renderCommuneCost(weeks) {
    const families = [['restaurants', 'Restaurants'], ['commerces', 'Commerces']];
    const head = families.map(([, label]) =>
        `<th scope="col" class="agents-num">${label} : communes</th><th scope="col" class="agents-num">${label} : coût moyen</th>`).join('');
    const rows = weeks.slice().reverse().map(week => `<tr><td>Semaine du ${fmtDay(week.semaine)}</td>${families.map(([key]) => {
        const family = week[key];
        const average = family.cout_moyen_eur === null ? '—' : `≈ ${fmtEur(family.cout_moyen_eur)}`;
        return `<td class="agents-num">${fmtInt(family.communes)}</td><td class="agents-num">${average}</td>`;
    }).join('')}</tr>`).join('');
    document.getElementById('communeCostTable').innerHTML =
        `<thead><tr><th scope="col">Semaine</th>${head}</tr></thead><tbody>${rows}</tbody>`;
}

// Les lignes du bilan par agent, triées sur la colonne choisie (un clic trie, un second inverse).
function sortedAgents() {
    const { sortKey: key, sortDir: dir } = cost;
    return cost.data.par_agent.slice().sort((a, b) =>
        (typeof a[key] === 'string' ? a[key].localeCompare(b[key]) : (a[key] || 0) - (b[key] || 0)) * dir);
}

function renderAgents() {
    const head = AGENT_COLUMNS.map(([key, label]) => {
        const sort = cost.sortKey === key ? (cost.sortDir > 0 ? 'ascending' : 'descending') : 'none';
        const arrow = sort === 'none' ? '' : sort === 'ascending' ? ' ▲' : ' ▼';
        return `<th scope="col" aria-sort="${sort}"><button type="button" class="agents-sort" data-sort="${key}">${label}${arrow}</button></th>`;
    }).join('');
    const rows = sortedAgents().map(row => `<tr>${AGENT_COLUMNS.map(([key, , number, format]) =>
        `<td class="${number ? 'agents-num' : ''}">${format(row[key], row)}</td>`).join('')}</tr>`).join('');
    document.getElementById('agentsCostTable').innerHTML = `<thead><tr>${head}</tr></thead><tbody>${rows}</tbody>`;
}

// Le même bilan en texte, une ligne par agent et les colonnes séparées par des tabulations : collé dans un tableur,
// chaque chiffre tombe dans sa case. C'est l'export en texte que demande l'accessibilité (issue #260).
function agentsText() {
    const lines = sortedAgents().map(row => AGENT_COLUMNS.map(([key]) => row[key] ?? '').join('\t'));
    return [AGENT_COLUMNS.map(column => column[1]).join('\t'), ...lines].join('\n');
}

// Les derniers passages, et tous à la demande ; le même bouton les replie. Pour voir les appels d'un passage :
// la période « Un passage… ».
function renderPassages(passages) {
    const shown = cost.allPassages ? passages : passages.slice(0, SHOWN_PASSAGES);
    document.getElementById('passagesCostTable').innerHTML = `
        <thead><tr><th scope="col">Début</th><th scope="col">Fin</th><th scope="col">Passage</th><th scope="col">Villes</th>
            <th scope="col">Appels</th><th scope="col">Tokens</th><th scope="col">≈ Coût</th><th scope="col">Agents principaux</th></tr></thead>
        <tbody>${shown.map(p => `<tr><td>${fmtMoment(p.debut)}</td><td>${fmtMoment(p.fin).split(', ')[1]}</td>
            <td>${escapeHtml(p.chaine || '—')}</td><td>${escapeHtml(p.villes.join(', ') || '—')}</td>
            <td class="agents-num">${fmtInt(p.appels)}</td><td class="agents-num">${fmtTokens(p.tokens)}</td>
            <td class="agents-num">${fmtEur(p.cout_eur)}</td><td class="agents-wrap">${escapeHtml(p.agents_principaux.join(', '))}</td></tr>`).join('')}</tbody>`;
    const toggle = document.getElementById('allPassages');
    toggle.hidden = passages.length <= SHOWN_PASSAGES;
    toggle.textContent = cost.allPassages ? `Revenir aux ${SHOWN_PASSAGES} derniers` : `Voir les ${fmtInt(passages.length)} passages`;
}

// L'objet d'un appel : un spot mène à « Tous les spots », une ville à « Tous les services », ouverts sur sa ville.
function callObject(call) {
    const label = call.objet_type === 'spot' ? `spot ${call.objet_id}` : call.objet_type === 'plan' ? `voyage ${call.objet_id}` : (call.ville || '—');
    if (!call.city_id || call.objet_type === 'plan') return escapeHtml(label);
    const query = new URLSearchParams({ ville: call.city_id, lieu: call.ville || '' }).toString();
    const page = call.objet_type === 'spot' ? window.APP_URLS.supervisionAllSpots : window.APP_URLS.supervisionAllServices;
    return `<a href="${page}?${query}">${escapeHtml(label)}</a>${call.objet_type === 'spot' && call.ville ? ` <span class="muted">(${escapeHtml(call.ville)})</span>` : ''}`;
}

// Les recherches web d'un appel, et qui les a faites : « 6, par Perplexity ». Un appel ancien peut ne pas le savoir.
function webSearches(call) {
    if (call.recherches_web === null) return '—';
    return call.recherches_web ? `${fmtInt(call.recherches_web)}, par ${escapeHtml(call.recherches_par)}` : 'aucune';
}

// Le détail des appels, le plus récent d'abord : 10 au départ, 10 de plus à chaque clic (jusqu'à 50). Huit colonnes
// par défaut (heure, agent, étape, objet, durée, fournisseur, recherches web, coût) ; le second bouton montre les autres.
function renderCalls(calls) {
    const columns = [['Heure', c => fmtMoment(c.heure)], ['Agent', c => escapeHtml(c.libelle)],
        ['Étape', c => escapeHtml(c.etape || '—')], ['Objet', callObject], ['Durée', c => fmtDuration(c.duree_ms)],
        ['Fournisseur', c => escapeHtml(c.fournisseur || '—')], ['Recherches web', webSearches],
        ['≈ Coût', callCost]];
    if (cost.allColumns) {
        columns.push(['Statut', c => escapeHtml(c.statut + (c.erreur ? ` : ${c.erreur}` : ''))], ['Tours', c => fmtInt(c.tours)],
            ['Tokens', c => fmtTokens(c.tokens)],
            ['Pages lues', c => fmtInt(c.pages_lues)], ['Modèle', c => escapeHtml(c.modele || '—')],
            ['Nom de code', c => `<code>${escapeHtml(c.agent)}</code>`]);
    }
    const shown = calls.slice(0, cost.shownCalls);
    document.getElementById('callsTable').innerHTML = `
        <thead><tr>${columns.map(([title]) => `<th scope="col">${title}</th>`).join('')}</tr></thead>
        <tbody>${shown.map(call => `<tr>${columns.map(([, cell]) => `<td>${cell(call)}</td>`).join('')}</tr>`).join('')}</tbody>`;
    document.getElementById('callsCount').textContent = `Les ${fmtInt(shown.length)} derniers appels de la période.`;
    const more = document.getElementById('moreCalls');
    more.hidden = shown.length >= calls.length;
    more.textContent = `Voir ${Math.min(CALLS_STEP, calls.length - shown.length)} appels de plus`;
    document.getElementById('allColumns').textContent = cost.allColumns ? 'Moins de colonnes' : 'Toutes les colonnes';
}

function renderCost(data) {
    cost.data = data;
    renderFilters(data.choix);
    renderFacts(data.totaux);
    renderChart(data.par_jour);
    renderCommuneCost(data.cout_commune);
    renderAgents();
    renderPassages(data.passages);
    renderCalls(data.appels);
}

// Lit et dessine la vue pour les filtres choisis. Une date ou un passage pas encore choisi : rien à lire.
async function loadCost() {
    const query = costQuery();
    const period = document.getElementById('costPeriod').value;
    if ((period === 'jour' && !query.includes('jour=')) || (period === 'passage' && !query.includes('passage_id='))) return;
    try {
        showMessage('');
        renderCost(await supervisionCall(`/agents/cost${query ? `?${query}` : ''}`));
        cost.shownCalls = CALLS_STEP;
        renderCalls(cost.data.appels);
        cost.loaded = true;
    } catch (error) {
        showMessage(error.message);
    }
}

// Ouvre la vue sur un seul passage (un clic sur le coût d'un passage, dans la vue « Passages ») : la période passe
// à « Un passage… », réglée sur lui, même s'il n'est pas encore dans le menu.
function openPassageCost(passageId, label) {
    document.getElementById('costPeriod').value = 'passage';
    const select = document.getElementById('costPassage');
    if (![...select.options].some(option => option.value === passageId)) select.add(new Option(label, passageId));
    select.value = passageId;
    loadCost();
}

// Les gestes de la vue : filtres, vue du graphique, tri, copie, passages, détail des appels.
function bindCost() {
    fillPeriods();
    ['costPeriod', 'costDate', 'costPassage', 'costAgent', 'costCity'].forEach(id =>
        document.getElementById(id).addEventListener('change', loadCost));
    document.querySelectorAll('[data-chart]').forEach(button => button.addEventListener('click', () => {
        cost.chart = button.dataset.chart;
        document.querySelectorAll('[data-chart]').forEach(other => {
            other.setAttribute('aria-pressed', String(other === button));
            other.className = `btn btn--sm ${other === button ? 'btn--primary' : 'btn--outline'}`;
        });
        renderChart(cost.data.par_jour);
    }));
    document.getElementById('agentsCostTable').addEventListener('click', event => {
        const key = event.target.closest('[data-sort]')?.dataset.sort;
        if (!key) return;
        cost.sortDir = cost.sortKey === key ? -cost.sortDir : -1;
        cost.sortKey = key;
        renderAgents();
    });
    document.getElementById('copyAgents').addEventListener('click', event => copyTable(event.currentTarget, agentsText()));
    document.getElementById('allPassages').addEventListener('click', () => {
        cost.allPassages = !cost.allPassages;
        renderPassages(cost.data.passages);
    });
    document.getElementById('moreCalls').addEventListener('click', () => {
        cost.shownCalls += CALLS_STEP;
        renderCalls(cost.data.appels);
    });
    document.getElementById('allColumns').addEventListener('click', () => {
        cost.allColumns = !cost.allColumns;
        renderCalls(cost.data.appels);
    });
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    bindCost();
    // La vue se lit la première fois qu'on l'ouvre (le bouton est aussi écouté par showView, qui l'affiche).
    document.querySelector('[data-view="cost"]').addEventListener('click', () => { if (!cost.loaded) loadCost(); });
});
