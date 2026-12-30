// Supervision (admin) : l'onglet Agents (issue #260), vue « Passages » et bandeau du budget du jour.
// La chaîne des services fait chercher par des agents les restaurants, commerces, supermarchés et laveries d'une ville.
// Ici on suit ce qui tourne et ce qui est à venir (toutes chaînes), on voit les villes en attente et les
// derniers passages de toutes les chaînes, avec ce que chaque étape a apporté (issue #546).
// « À relancer » vient de l'accueil, qui n'en garde que le compte : c'est ici qu'on reprend un échec, toutes villes confondues.
// Une ville précise se relance depuis l'onglet Villes (supervision_villes.js).
// La page ne fait que lire et lancer : les règles (budget, file, reprise) sont côté API.
// Routes : GET /agents/passages, GET /passages/chains, GET /passages/settings,
// GET /passages et GET /passages/never-run (pour « À relancer »), POST /passages et POST /passages/{passage_id}/resume.
// Les noms de ce fichier commencent souvent par « service » : les deux autres scripts de la page ont déjà leurs
// fonctions (renderPassages est celle de la vue du coût).

const SERVICE_PASSAGES_SHOWN = 20;      // les derniers passages lus, finis ou en échec
const SERVICE_REFRESH_MS = 15000;       // tant qu'un passage tourne ou attend son tour, la vue se relit toutes les 15 s

// D'où vient un passage : lancé depuis la supervision, demandé par l'intégration d'une ville (ETL), ou par une rando
// ajoutée par un admin.
const PASSAGE_ORIGINS = { supervision: 'Supervision', etl: 'Intégration de la ville', ajout: 'Rando ajoutée' };

// Ce que la vue garde entre deux lectures : les derniers passages reçus, l'attente de la prochaine relecture, et ce que
// fait chaque bouton de « À relancer ».
// chainParts : le nombre de parties de chaque chaîne (GET /passages/chains), pour regrouper « À relancer » (#548).
// refusals : le dernier refus de chaque bouton de « À relancer », gardé d'une relecture à l'autre pour rester sur sa ligne.
// lastChain : la chaîne choisie pour « Derniers passages » ('' : toutes).
const servicePassages = { data: null, timer: null, loaded: false, actions: [], chainParts: {}, refusals: {}, lastChain: '' };

// ---- Bandeau du budget du jour ----

// Le budget du jour, en haut de l'onglet : ce que la journée a coûté, chaînes et Vany ensemble, sur le plafond, et le
// seuil sous lequel une chaîne part (issue #198 : Vany va jusqu'au plafond, les chaînes se contentent de ce qui reste).
// Puis le mois en deux parts, comme les jauges de l'onglet Réglages (#438) : les chaînes sur ce qui leur est permis,
// et Vany sur sa part ; quand Vany dépasse sa part, le dépassement est pris sur les chaînes, et le bandeau le dit.
// Un budget atteint se dit en rouge : un passage payant sera refusé, ou Vany ne cherche plus. Le plafond du jour qui
// approche se dit aussi, comme un budget coupé (AGENT_BUDGET_ENABLED=0). Cet état va sur une ligne à lui, sous les chiffres : le saut de ligne (\n) s'affiche grâce à
// « white-space: pre-line » sur .agents-budget (app.css).
function renderBudgetBanner(settings) {
    const banner = document.getElementById('budgetBanner');
    const day = `Aujourd'hui, chaînes et Vany : ${fmtEur(settings.depense_du_jour_eur)} dépensés`
        + ` sur ${fmtSetAmount(settings.plafond_du_jour_eur)} ; une chaîne ne part que sous`
        + ` ${fmtSetAmount(settings.seuil_chaines_du_jour_eur)}.`;
    const chains = `Ce mois : chaînes d'agents ${fmtEur(settings.depense_chaines_du_mois_eur)}`
        + ` sur ${fmtSetAmount(settings.permis_aux_chaines_du_mois_eur)},`;
    let vany = ` part de Vany ${fmtEur(settings.depense_vany_du_mois_eur)} sur ${fmtSetAmount(settings.reserve_vany_eur)}.`;
    if (settings.depense_vany_du_mois_eur > settings.reserve_vany_eur) {
        vany = vany.slice(0, -1) + ' : dépassement pris sur les chaînes.';
    }
    let state = '';
    if (!settings.budget_actif) state = '\nBudget coupé : rien ne retient les passages ni Vany.';
    else {
        if (settings.vany_atteint) state += `\nVany ne cherche plus : ${settings.vany_atteint}.`;
        if (settings.budget_atteint) state += `\nBudget atteint : ${settings.budget_atteint}. Un passage payant sera refusé.`;
        if (!state && settings.alerte_plafond_du_jour) state = `\nAttention, ${settings.alerte_plafond_du_jour}.`;
    }
    banner.textContent = `${day} ${chains}${vany}${state}`;
    banner.className = `agents-budget${settings.budget_atteint || settings.vany_atteint ? ' is-reached' : ''}`;
    banner.hidden = false;
}

async function loadBudgetBanner() {
    try {
        renderBudgetBanner(await supervisionCall('/passages/settings'));
    } catch (error) {
        showMessage(error.message);
    }
}

// ---- Demander un passage ----

// Envoie un lancement ou une reprise : l'API répond tout de suite, le passage entre dans la file. Un refus (budget
// atteint, partie déjà demandée sur la ville) est rendu à l'appelant, qui l'affiche à côté du bouton cliqué : en haut
// de la page, hors de vue, l'admin ne le voyait pas (Beaumont, 17 décembre 2026, issue #548).
// Rend le message du refus, ou null si le passage est parti.
async function sendServicePassage(path, body) {
    showMessage('');
    let refusal = null;
    try {
        const passage = await supervisionCall(path, { method: 'POST', body: body && JSON.stringify(body) });
        showMessage(`${passage.libelle_chaine} · ${passage.ville.nom} : ajoutée à la file des passages.`);
    } catch (error) {
        refusal = error.message;
    }
    return refusal;
}

// ---- Les passages ----

// La durée d'un passage, du début à la fin (ou à maintenant, s'il tourne encore).
function passageDuration(passage) {
    if (!passage.debut) return '—';
    const end = passage.fin ? new Date(passage.fin) : new Date();
    return fmtDuration(end - new Date(passage.debut));
}

// Le coût d'un passage : « gratuit » sans appel d'agent, sinon l'estimation en euros.
function passageEuros(passage) {
    return passage.appels ? `≈ ${fmtEur(passage.cout_eur)}` : 'gratuit';
}

// Un passage qui tourne, de n'importe quelle chaîne (son nom vient en tête) : chaque catégorie avec son état, l'étape où en est son agent, ses appels et son coût.
function runningCard(passage) {
    const parts = passage.categories.map(part => `<tr>
        <td>${escapeHtml(part.libelle)}</td><td>${stateTag(part.etat)}</td>
        <td class="agents-wrap">${escapeHtml([part.etape, part.detail_etape].filter(Boolean).join(' : ') || part.bilan_texte || '—')}</td>
        <td class="agents-num">${fmtInt(part.appels)}</td><td class="agents-num">${passageEuros(part)}</td></tr>`).join('');
    return `<div class="agents-running">
        <p><strong>${escapeHtml(passage.libelle_chaine)} · ${escapeHtml(passage.ville.nom)}</strong>
            · ${escapeHtml(PASSAGE_ORIGINS[passage.origine] || passage.origine)}
            · commencé le ${fmtMoment(passage.debut)} · depuis ${passageDuration(passage)}</p>
        <div class="bilan-table-wrap"><table class="bilan-table agents-table">
            <thead><tr><th scope="col">Catégorie</th><th scope="col">État</th><th scope="col">Où en est l'agent</th>
                <th scope="col">Appels</th><th scope="col">≈ Coût</th></tr></thead>
            <tbody>${parts}</tbody></table></div></div>`;
}

// Un passage à venir, sur une ligne : sa chaîne, sa ville, ses catégories et pourquoi il attend. Une chaîne à une seule
// partie lui donne souvent son propre nom (« Lieux d'OpenStreetMap ») : on ne le répète pas.
function queuedLine(passage) {
    const parts = passage.categories.map(part => part.libelle).filter(label => label !== passage.libelle_chaine).join(', ');
    return `<li>${escapeHtml([passage.libelle_chaine, passage.ville.nom, parts].filter(Boolean).join(' · '))}
        · ${escapeHtml(passage.raison_attente || 'attend son tour')}</li>`;
}

// « En cours » et « À venir », toutes chaînes confondues : ce qui tourne maintenant, puis ce qui partira, dans
// l'ordre donné par l'API. Chaque titre porte son nombre ; celui d'« En cours » est aussi sur l'accueil.
function renderRunning(data) {
    document.getElementById('runningTitle').textContent = `En cours (${data.en_cours.length})`;
    document.getElementById('runningPassages').innerHTML = data.en_cours.length
        ? data.en_cours.map(runningCard).join('') : '<p class="muted">Aucun passage ne tourne.</p>';
    document.getElementById('queuedTitle').textContent = `À venir, dans l'ordre (${data.en_file.length})`;
    document.getElementById('queuedPassages').innerHTML = data.en_file.length
        ? `<ol class="agents-list">${data.en_file.map(queuedLine).join('')}</ol>`
        : '<p class="muted">Aucun passage à venir.</p>';
}

// ---- À relancer (toutes les chaînes) ----
// Déplacé de l'accueil, qui n'en garde que le compte : les passages en échec ou en attente de l'admin, et
// les mises à jour jamais lancées dans une ville, chacun avec son bouton. Toutes les chaînes, pas seulement les
// services : une reprise ne refait que ce qui n'est pas fini, sans repayer le reste.

// Toutes les parties de la chaîne sont-elles dans cette liste ? Alors la ligne dit seulement le nom de la chaîne
// (« Recherche des services »), au lieu d'en énumérer les quatre recherches (issue #548). Une chaîne d'une seule
// partie (OSM, carburants) garde son propre nom, qui est aussi celui de sa partie.
function isWholeChain(chainKey, count) {
    return count > 1 && count === servicePassages.chainParts[chainKey];
}

// Ce qu'un passage non fait doit encore faire : le nom de la chaîne s'il reste tout à faire, sinon ses parties pas
// finies (« Recherche des supermarchés, Recherche des laveries »).
function unfinishedParts(passage) {
    const parts = passage.categories.filter(part => part.etat !== 'fini').map(part => part.libelle);
    if (!parts.length || isWholeChain(passage.chaine, parts.length)) return passage.libelle_chaine;
    return parts.join(', ');
}

// Ce qui désigne un bouton d'une relecture à l'autre : l'adresse et le corps de son appel. Le numéro du bouton change
// à chaque relecture, pas cette clé.
function actionKey(path, body) {
    return `${path} ${JSON.stringify(body || null)}`;
}

// Note ce que fait un bouton (l'adresse et le corps de l'appel) et rend le bouton. Rien n'est écrit dans l'attribut
// lui-même : un nom de ville ou un identifiant n'a pas à y être échappé. Si ce bouton vient d'être refusé, son motif
// s'affiche juste en dessous, sur la ligne cliquée.
function relaunchButton(label, path, body) {
    servicePassages.actions.push({ path, body });
    const button = `<button type="button" class="btn btn--outline btn--sm" data-action="${servicePassages.actions.length - 1}">${label}</button>`;
    const refusal = servicePassages.refusals[actionKey(path, body)];
    return refusal ? `${button}<span class="settings-error agents-refusal" role="alert">${escapeHtml(refusal)}</span>` : button;
}

// Le bouton d'un passage non fait : « Reprendre » un échec, « Lancer » une ville en attente de l'admin.
function passageButton(passage) {
    const resume = `/passages/${encodeURIComponent(passage.passage_id)}/resume`;
    return relaunchButton(passage.etat === 'echec' ? 'Reprendre' : 'Lancer', resume);
}

// Une ligne pour un passage non fait, avec la raison donnée par l'API.
function waitingRow(passage) {
    return `<tr><td>${escapeHtml(passage.ville.nom)}</td><td class="agents-wrap">${escapeHtml(unfinishedParts(passage))}</td>
        <td class="agents-wrap">${escapeHtml(passage.raison || '')}</td><td>${fmtMoment(passage.fin || passage.demande_le)}</td>
        <td>${costTag(passage.payant)}</td><td>${passageButton(passage)}</td></tr>`;
}

// Les mises à jour jamais lancées d'une ville, rangées par chaîne : { services: [restaurants, commerces…], osm: [osm] }.
function byChain(updates) {
    const groups = {};
    updates.forEach(update => { (groups[update.chaine] = groups[update.chaine] || []).push(update); });
    return Object.values(groups);
}

// Une ligne par chaîne pour les parties jamais lancées d'une ville. Si toute la chaîne manque, la ligne dit son nom ;
// sinon elle nomme les parties qui manquent. Un seul « Lancer » les demande toutes, dans un seul passage : lancées une
// par une, les quatre recherches des services de Beaumont se gênaient (17 décembre 2026).
function neverRunRow(city, updates) {
    const first = updates[0];
    const what = isWholeChain(first.chaine, updates.length)
        ? first.libelle_chaine : updates.map(update => update.libelle).join(', ');
    const launch = relaunchButton('Lancer', '/passages',
        { chaine: first.chaine, ville_id: city.id, categories: updates.map(update => update.cle) });
    return `<tr><td>${escapeHtml(city.nom)}</td><td class="agents-wrap">${escapeHtml(what)}</td>
        <td>jamais lancée</td><td>—</td><td>${costTag(updates.some(update => update.payant))}</td><td>${launch}</td></tr>`;
}

// Le tableau « À relancer » : seulement ce qui attend un clic. Un passage à venir partira seul, et il est déjà dans
// « À venir » : écarté, comme ceux d'avant les passages (origine « ancien »), déjà finis.
function renderRelaunch(passages, neverRun) {
    const waiting = passages.villes_en_attente
        .filter(passage => passage.origine !== 'ancien' && passage.etat !== 'en_file').map(waitingRow);
    const never = neverRun.flatMap(item => byChain(item.mises_a_jour).map(updates => neverRunRow(item.ville, updates)));
    const rows = [...waiting, ...never];
    document.getElementById('relaunchRows').innerHTML = rows.length
        ? rows.join('') : '<tr><td colspan="6" class="muted">Rien à relancer.</td></tr>';
}

// ---- Derniers passages ----

// Ce qu'un passage a donné, écrit en clair dans sa ligne : le résultat de chaque partie (« 42 lieux chargés »), ou la
// raison de son échec. Une chaîne de plusieurs parties (services, spots) a une ligne par partie, qui commence par son nom.
// L'espace après <br> sépare ces lignes dans le texte copié, où <br> disparaît.
function passageResult(passage) {
    const named = servicePassages.chainParts[passage.chaine] > 1;
    const lines = passage.categories.map(part => {
        const text = [part.bilan_texte, part.raison_echec].filter(Boolean).join(' ') || '—';
        return escapeHtml(named ? `${part.libelle} : ${text}` : text);
    });
    // Un échec du passage entier, qu'aucune partie ne porte.
    if (passage.raison_echec && !passage.categories.some(part => part.raison_echec)) lines.push(escapeHtml(passage.raison_echec));
    return (passage.etat === 'echec' ? `${stateTag('echec')} ` : '') + lines.join('<br> ');
}

// Le coût d'un passage. S'il a appelé des agents, un clic ouvre la vue « Coûts » sur ce passage, avec ses appels.
function passageCost(passage) {
    if (!passage.appels) return 'gratuit';
    return `<button type="button" class="agents-link" title="Voir ses appels dans « Coûts »"
        data-calls="${escapeHtml(passage.passage_id)}">${passageEuros(passage)}</button>`;
}

// Les colonnes du tableau des derniers passages, les mêmes pour toutes les chaînes : titre et cellule en HTML.
const LAST_PASSAGE_COLUMNS = [
    ['Date', p => fmtMoment(p.debut || p.demande_le)],
    ['Ville', p => escapeHtml(p.ville.nom)],
    ['Mise à jour', p => escapeHtml(p.libelle_chaine)],
    ['Résultat', passageResult],
    ['≈ Coût', passageCost],
];

// Une ligne par passage, le plus récent d'abord. Le résultat passe à la ligne, pour que le tableau tienne dans la page.
function renderLastPassages(passages) {
    const head = LAST_PASSAGE_COLUMNS.map(([title]) => `<th scope="col">${escapeHtml(title)}</th>`).join('');
    const line = p => `<tr>${LAST_PASSAGE_COLUMNS.map(([title, cell]) =>
        `<td${title === 'Résultat' ? ' class="agents-wrap"' : ''}>${cell(p)}</td>`).join('')}</tr>`;
    document.getElementById('lastPassages').innerHTML = `<thead><tr>${head}</tr></thead>
        <tbody>${passages.length ? passages.map(line).join('')
            : `<tr><td colspan="${LAST_PASSAGE_COLUMNS.length}" class="muted">Aucun passage fini pour l'instant.</td></tr>`}</tbody>`;
}

// Le menu « Chaîne » des derniers passages : toutes, puis chaque chaîne de GET /passages/chains, gratuites comprises.
function renderChainFilter(chains) {
    document.getElementById('lastChain').innerHTML = '<option value="">Toutes les chaînes</option>'
        + chains.map(chain => `<option value="${escapeHtml(chain.chaine)}">${escapeHtml(chain.libelle)}</option>`).join('');
}

// Un autre choix dans le menu « Chaîne » : la vue relit les derniers passages.
function onChainFilter(event) {
    servicePassages.lastChain = event.target.value;
    loadServicePassages();
}

// Le tableau des derniers passages en texte, une colonne par tabulation : il se colle tel quel dans un tableur.
function lastPassagesText() {
    const plain = html => { const box = document.createElement('div'); box.innerHTML = html; return box.textContent.replace(/\s+/g, ' ').trim(); };
    const rows = servicePassages.data.derniers.map(p => LAST_PASSAGE_COLUMNS.map(([, cell]) => plain(cell(p))).join('\t'));
    return [LAST_PASSAGE_COLUMNS.map(([title]) => title).join('\t'), ...rows].join('\n');
}

// Relit la vue toutes les 15 s tant qu'un passage tourne ou attend, et seulement quand la vue est affichée.
function planServiceRefresh(data) {
    clearTimeout(servicePassages.timer);
    const busy = data.en_cours.length || data.en_file.length;
    const note = document.getElementById('refreshNote');
    note.textContent = busy ? `Mise à jour automatique toutes les 15 s. Dernière lecture à ${new Date().toLocaleTimeString('fr-FR')}.` : '';
    if (busy) {
        servicePassages.timer = setTimeout(() => {
            if (!document.getElementById('viewPassages').hidden) loadServicePassages();
        }, SERVICE_REFRESH_MS);
    }
}

// Lit les passages et le budget, puis redessine la vue.
async function loadServicePassages() {
    try {
        const [data, all, neverRun] = await Promise.all([
            supervisionCall(`/agents/passages?limite=${SERVICE_PASSAGES_SHOWN}${servicePassages.lastChain
                ? `&chaine=${encodeURIComponent(servicePassages.lastChain)}` : ''}`),
            supervisionCall('/passages?limite=20'),
            supervisionCall('/passages/never-run'),
            loadBudgetBanner(),
        ]);
        servicePassages.data = data;
        servicePassages.actions = [];
        renderRunning(data);
        renderRelaunch(all, neverRun);
        renderLastPassages(data.derniers);
        planServiceRefresh(data);
    } catch (error) {
        showMessage(error.message);
    }
}

// La première ouverture de la vue : les chaînes et leurs parties, puis les passages.
async function openServicePassages() {
    if (servicePassages.loaded) return loadServicePassages();
    servicePassages.loaded = true;
    try {
        const chains = await supervisionCall('/passages/chains');
        chains.forEach(chain => { servicePassages.chainParts[chain.chaine] = chain.categories.length; });
        renderChainFilter(chains);
    } catch (error) {
        showMessage(error.message);
    }
    await loadServicePassages();
}

// Un bouton « Reprendre » ou « Lancer » de « À relancer » : il est désactivé le temps de la demande (un seul clic, le
// passage ne doit pas être demandé deux fois), avec un pointeur d'attente et non un sens interdit (« is-sending »).
// Un refus reste noté sous sa clé : la relecture du tableau l'affiche sur la ligne cliquée.
async function relaunch(button) {
    button.disabled = true;
    button.classList.add('is-sending');
    const action = servicePassages.actions[Number(button.dataset.action)];
    const key = actionKey(action.path, action.body);
    servicePassages.refusals = {};
    const refusal = await sendServicePassage(action.path, action.body);
    if (refusal) servicePassages.refusals[key] = refusal;
    await loadServicePassages();
}

// Un clic dans les tableaux : « Reprendre » ou « Lancer » envoie le passage, le coût ouvre la vue du coût
// sur ce passage.
function onServicePassageClick(event) {
    const button = event.target.closest('button[data-action]');
    if (button) {
        relaunch(button);
        return;
    }
    const calls = event.target.closest('button[data-calls]');
    if (calls) {
        const passage = servicePassages.data.derniers.find(p => p.passage_id === calls.dataset.calls);
        showView('cost');
        openPassageCost(passage.passage_id, `${fmtMoment(passage.debut)} · ${passage.libelle_chaine} · ${passage.ville.nom}`);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    loadBudgetBanner();
    document.getElementById('lastChain').addEventListener('change', onChainFilter);
    ['relaunchRows', 'lastPassages'].forEach(id => document.getElementById(id).addEventListener('click', onServicePassageClick));
    document.getElementById('copyPassages').addEventListener('click', event => copyTable(event.currentTarget, lastPassagesText()));
    document.querySelector('[data-view="passages"]').addEventListener('click', openServicePassages);
    openAskedView();    // en dernier : les boutons des vues sont maintenant écoutés
});
