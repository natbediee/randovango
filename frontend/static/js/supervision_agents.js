// Supervision (admin) : l'onglet Agents (issue #260). Ce que les agents IA ont trouvé pour un fichier exécuté.
// Les chiffres viennent de services/supervision/agents_found.py. Route : GET /api/supervision/agents/found.
// La vue « Ce qu'ils ont coûté » est dans supervision_agents_cost.js, celle des passages dans
// supervision_agents_passages.js ; showView passe de l'une à l'autre.

const MONTHS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];

// Un nombre entier à la française : 1 347 (espace fine entre les milliers).
function fmtInt(n) {
    return Math.round(n || 0).toLocaleString('fr-FR');
}

// Un grand nombre (tokens, appels, recherches), lisible d'un coup d'œil : 1,1 M, 75 K, 360.
function fmtTokens(n) {
    if (n >= 1e6) return `${(n / 1e6).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} M`;
    if (n >= 1e3) return `${fmtInt(n / 1e3)} K`;
    return fmtInt(n);
}

// Un montant en euros : 4,09 €, et en milliers au-delà de 1 000 € : 3,45 k€. Inconnu (aucun taux de la BCE) :
// « euros inconnus ».
function fmtEur(n) {
    if (n === null || n === undefined) return 'euros inconnus';
    if (n >= 1000) return `${(n / 1000).toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} k€`;
    return `${n.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
}

// Un montant réglé par l'admin (enveloppe, plafond, part de Vany) : « 25 € » quand il est rond, sans « ,00 » ; avec
// ses centimes sinon (« 22,50 € »). Les dépenses, elles, gardent toujours leurs centimes (fmtEur).
function fmtSetAmount(n) {
    if (Number.isInteger(n)) return `${n.toLocaleString('fr-FR')} €`;
    return fmtEur(n);
}

// Une durée en millisecondes, en heures et minutes : « 1 h 09 », « 14 min », « 40 s ».
function fmtDuration(ms) {
    const seconds = Math.round((ms || 0) / 1000);
    if (seconds < 60) return `${seconds} s`;
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')}`;
}

// Une heure de l'API, déjà à l'heure de Paris (« 2026-11-25T10:42:22+01:00 »), en « 25 nov. 2026, 10 h 42 ».
// On lit le texte tel quel : le navigateur ne la reconvertit pas dans son propre fuseau.
function fmtMoment(iso) {
    const [day, time] = String(iso).split('T');
    const [year, month, date] = day.split('-').map(Number);
    return `${date} ${MONTHS[month - 1]} ${year}, ${time.slice(0, 2)} h ${time.slice(3, 5)}`;
}

// Copie un tableau en texte (une colonne par tabulation, à coller dans un tableur). Pas de message : le bouton passe
// au vert deux secondes, et le lecteur d'écran entend « Copié » (aria-label). Une copie refusée par le navigateur se dit.
async function copyTable(button, text) {
    try {
        await navigator.clipboard.writeText(text);
        button.classList.add('is-copied');
        button.setAttribute('aria-label', 'Copié');
        setTimeout(() => { button.classList.remove('is-copied'); button.removeAttribute('aria-label'); }, 2000);
    } catch (error) {
        showMessage('Copie impossible dans ce navigateur.');
    }
}

// Une case de chiffre : la valeur en gros, ce qu'elle mesure dessous.
function figure(value, label) {
    return `<div class="bilan-total"><strong>${value}</strong><span>${escapeHtml(label)}</span></div>`;
}

// Une ligne de barre, comme celles du Bilan : libellé, barre proportionnelle au plus gros chiffre, nombre.
function barRows(items) {
    const max = Math.max(1, ...items.map(item => item.n));
    return items.map(item => `
        <div class="bilan-row ${item.n === 0 ? 'is-empty' : ''}">
            <span class="bilan-row__label">${escapeHtml(item.label)}</span>
            <span class="bilan-row__bar"><span style="width:${(item.n / max) * 100}%"></span></span>
            <span class="bilan-row__n">${fmtInt(item.n)}</span>
        </div>`).join('');
}

// Le menu des fichiers exécutés : ville et date, le plus récent en premier, celui montré choisi.
function renderFiles(files, chosen) {
    const select = document.getElementById('fileChoice');
    select.innerHTML = files.map((file, index) => `<option value="${escapeHtml(file.passage_id)}"
        ${file.passage_id === chosen ? 'selected' : ''}>${escapeHtml(file.ville)} · ${fmtMoment(file.lu_le)}${index === 0 ? ' (le dernier)' : ''}</option>`).join('');
}

// Le coût de tous les passages que ce fichier a déclenchés : les tokens d'abord (la mesure qui ne change pas avec
// le tarif), puis les appels, les échecs, la durée et le coût en euros, avec ce que vaut ce coût.
function renderFileCost(file, cost) {
    document.getElementById('fileTitle').textContent = `Fichier de ${file.ville} · ${fmtMoment(file.lu_le)}`;
    document.getElementById('fileCostNote').textContent = cost.appels
        ? `Les appels d'agents de ce fichier et des passages qu'il a lancés sur la ville (pépites, services). `
          + `Coût en ${cost.nature_du_cout || 'équivalent API'}${cost.taux ? ` ; ${cost.taux}` : ''}.`
        : 'Aucun appel d\'agent : ce fichier n\'a rien coûté.';
    document.getElementById('fileCost').innerHTML = [
        figure(fmtTokens(cost.tokens_entree), 'tokens en entrée'),
        figure(fmtTokens(cost.tokens_sortie), 'tokens en sortie'),
        figure(fmtTokens(cost.tokens_cache), 'tokens de cache, lus et écrits'),
        figure(fmtInt(cost.recherches_web), 'recherches web'),
        figure(fmtInt(cost.appels), 'appels d\'agents'),
        figure(fmtInt(cost.echecs), 'échecs (refus, coupures, délais)'),
        figure(fmtDuration(cost.duree_ms), 'durée cumulée des appels'),
        figure(`≈ ${fmtEur(cost.cout_eur)}`, 'coût estimé en euros TTC'),
    ].join('');
}

// Le traitement des spots du fichier : une ligne par étape, avec ce que compte l'étape.
function renderFunnel(steps) {
    document.getElementById('funnelTable').innerHTML = `
        <thead><tr><th scope="col">Étape</th><th scope="col">Spots</th><th scope="col">Ce que compte l'étape</th></tr></thead>
        <tbody>${steps.map(step => `<tr><th scope="row">${escapeHtml(step.label)}</th>
            <td><strong>${fmtInt(step.n)}</strong></td><td class="muted">${escapeHtml(step.detail)}</td></tr>`).join('')}</tbody>`;
}

// Les spots du fichier proposés au voyageur, puis les masqués, par raison (les règles de l'étape 3).
function renderOffered(offered) {
    document.getElementById('offeredRows').innerHTML = barRows([
        { label: 'Spots proposés', n: offered.proposes },
        { label: 'Spots gratuits', n: offered.gratuits },
        { label: 'Spots payants', n: offered.payants },
        { label: 'Spots vérifiés', n: offered.verifies },
        { label: 'Spots non vérifiés', n: offered.non_verifies },
        { label: 'Spots masqués', n: offered.masques },
        ...offered.masques_par_raison,
    ]);
}

// Une table d'origines de services : une origine qui n'est pas passée sur la ville le dit.
function originTable(tableId, origins) {
    document.getElementById(tableId).innerHTML = `
        <thead><tr><th scope="col">Origine</th><th scope="col">Services</th><th scope="col">Détail</th></tr></thead>
        <tbody>${origins.map(origin => `<tr><th scope="row">${escapeHtml(origin.label)}</th>
            ${origin.passe ? `<td><strong>${fmtInt(origin.n)}</strong></td><td class="muted">${escapeHtml(origin.detail)}</td>`
                           : '<td>—</td><td class="muted">pas passé sur la ville</td>'}</tr>`).join('')}</tbody>`;
}

// Les agents dans leur table, les sources gratuites dans la leur, juste en dessous.
function renderOrigins(origins) {
    originTable('agentTable', origins.filter(origin => origin.agent));
    originTable('freeTable', origins.filter(origin => !origin.agent));
}

// Ce que les registres ont apporté, tous agents confondus (chaque agent les lit avant de chercher) : les services
// ajoutés inscrits à SIRENE, puis ceux écartés parce que la société est liquidée ou fermée (BODACC), même zéro.
// Chaque registre sur sa ligne : SIRENE (s'il y a des services ajoutés), puis le BODACC.
function renderSirene(sirene) {
    const lines = [`BODACC : ${fmtInt(sirene.liquidations)} écartés, société liquidée ou fermée.`];
    if (sirene.ajoutes) {
        lines.unshift(`Registre SIRENE : ${fmtInt(sirene.inscrits)} des ${fmtInt(sirene.ajoutes)} services ajoutés y sont inscrits.`);
    }
    document.getElementById('sireneNote').innerHTML = lines.join('<br>');
}

// Les services ajoutés par les agents, par onglet de l'étape 4. Aucun : on le dit.
function renderTypes(types) {
    document.getElementById('typeRows').innerHTML = types.length
        ? barRows(types) : '<p class="muted">Aucun service ajouté par les agents.</p>';
}

// Les pépites trouvées par ce passage, par catégorie, chacune nommée.
function renderPepites(groups) {
    const count = groups.reduce((sum, group) => sum + group.noms.length, 0);
    document.getElementById('pepitesTitle').textContent = `Pépites trouvées : ${fmtInt(count)}`;
    document.getElementById('pepitesRows').innerHTML = count ? groups.map(group => `
        <h3>${escapeHtml(group.label)} <span class="muted">(${group.noms.length})</span></h3>
        <ul class="agents-list">${group.noms.map(name => `<li>${escapeHtml(name)}</li>`).join('')}</ul>`).join('')
        : '<p class="muted">Aucune pépite trouvée par ce passage.</p>';
}

function renderFound(data) {
    renderFiles(data.fichiers, data.fichier.passage_id);
    renderFileCost(data.fichier, data.cout);
    renderFunnel(data.spots);
    renderOffered(data.spots_proposes);
    renderOrigins(data.services.par_origine);
    renderTypes(data.services.par_type);
    renderSirene(data.services.sirene);
    renderPepites(data.pepites);
}

// Lit et dessine « Ce qu'ils ont trouvé » pour un fichier ; sans fichier, le dernier exécuté.
async function loadFound(passageId) {
    try {
        showMessage('');
        const query = passageId ? `?passage_id=${encodeURIComponent(passageId)}` : '';
        renderFound(await supervisionCall(`/agents/found${query}`));
    } catch (error) {
        showMessage(error.message);
    }
}

// Montre une vue (found, cost, passages ou settings) et cache les autres. Chaque vue lit ses données elle-même : la vue du coût écoute
// aussi son bouton (supervision_agents_cost.js), comme celle des passages (supervision_agents_passages.js).
function showView(view) {
    document.querySelectorAll('[data-view]').forEach(button => {
        const on = button.dataset.view === view;
        button.setAttribute('aria-pressed', String(on));
        button.className = `btn btn--sm ${on ? 'btn--primary' : 'btn--outline'}`;   // petits, sous le menu
    });
    document.getElementById('viewFound').hidden = view !== 'found';
    document.getElementById('viewCost').hidden = view !== 'cost';
    document.getElementById('viewPassages').hidden = view !== 'passages';
    document.getElementById('viewSettings').hidden = view !== 'settings';
}

// ?vue=passages (les tuiles « À relancer » de l'accueil) ouvre directement la vue des passages, comme un clic sur son
// bouton. C'est le dernier script de la page (supervision_agents_passages.js) qui l'appelle, une fois tous les boutons
// écoutés : appelée plus tôt, la vue s'affichait sans lire ses données.
function openAskedView() {
    const asked = new URLSearchParams(window.location.search).get('vue');
    if (asked) document.querySelector(`[data-view="${CSS.escape(asked)}"]`)?.click();
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    // L'en-tête commun a une pastille pour le nombre de décisions ; l'onglet Agents ne le compte pas.
    document.getElementById('reviewsCount').style.display = 'none';
    document.getElementById('fileChoice').addEventListener('change', event => loadFound(event.target.value));
    document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));
    loadFound(null);
});
