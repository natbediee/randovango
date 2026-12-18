// Supervision (admin) : l'onglet Agents (issue #260), vue « Passages » et bandeau du budget du jour.
// La chaîne des services fait chercher par des agents les restaurants, commerces, supermarchés et laveries d'une ville.
// Ici on lance un passage, on suit ce qui tourne et ce qui est à venir (toutes chaînes), on voit les villes en attente et les
// derniers passages des services.
// « À relancer » vient de l'accueil, qui n'en garde que le compte : c'est ici qu'on reprend un échec.
// La page ne fait que lire et lancer : les règles (budget, file, reprise) sont côté API.
// Routes : GET /agents/passages, GET /agents/cities, GET /passages/chains, GET /passages/settings,
// GET /passages et GET /passages/never-run (pour « À relancer »), POST /passages et POST /passages/{passage_id}/resume.
// Les noms de ce fichier commencent souvent par « service » : les deux autres scripts de la page ont déjà leurs
// fonctions (renderPassages est celle de la vue du coût).

const SERVICE_PASSAGES_SHOWN = 20;      // les derniers passages lus, finis ou en échec
const SERVICE_REFRESH_MS = 15000;       // tant qu'un passage tourne ou attend son tour, la vue se relit toutes les 15 s

// Les états d'un passage, en mots, et la couleur de leur pastille (fini en vert, échec en rouge).
// « À venir » (en_file en base) : le passage attend son tour de partir. À ne pas confondre avec « En attente »
// (en_attente) : un passage retenu, qui ne partira que si l'admin le lance (issue #547).
const PASSAGE_STATES = { fini: 'Fini', echec: 'En échec', en_cours: 'En cours', en_file: 'À venir', en_attente: 'En attente' };
const PASSAGE_STATE_COLORS = { fini: ' tag--ok', echec: ' services-tag--red', en_cours: ' tag--warn' };

// D'où vient un passage : lancé depuis cette page, demandé par l'intégration d'une ville (ETL), ou par une rando
// ajoutée par un admin.
const PASSAGE_ORIGINS = { supervision: 'Lancé ici', etl: 'Intégration de la ville', ajout: 'Rando ajoutée' };

// Ce que la vue garde entre deux lectures : les derniers passages reçus, l'attente de la prochaine relecture, les
// catégories de la chaîne des services (une colonne chacune), et ce que fait chaque bouton de « À relancer ».
const servicePassages = { data: null, timer: null, loaded: false, parts: [], actions: [] };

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

// ---- Lancer un passage ----

// Le formulaire : les villes (la dernière intégrée d'abord) et une case par catégorie de la chaîne des services.
function renderLaunchForm(cities, chains) {
    const cityLabel = city => city.integree_le ? `${city.nom} · intégrée le ${fmtMoment(city.integree_le).split(',')[0]}` : city.nom;
    document.getElementById('launchCity').innerHTML = '<option value="">Choisir une ville</option>'
        + cities.map(city => `<option value="${city.id}">${escapeHtml(cityLabel(city))}</option>`).join('');
    const services = chains.find(chain => chain.chaine === 'services');
    servicePassages.parts = services.categories;
    document.getElementById('launchParts').innerHTML = services.categories.map(part => `
        <label class="agents-check"><input type="checkbox" name="launchPart" value="${escapeHtml(part.cle)}" checked>
            ${escapeHtml(part.libelle)}</label>`).join('');
}

// Envoie un lancement ou une reprise : l'API répond tout de suite, le passage entre dans la file. Un refus (budget
// atteint, chaîne déjà demandée sur la ville) s'affiche avec la raison donnée par l'API.
async function sendServicePassage(path, body) {
    showMessage('');
    try {
        const passage = await supervisionCall(path, { method: 'POST', body: body && JSON.stringify(body) });
        showMessage(`${passage.libelle_chaine} · ${passage.ville.nom} : ajoutée à la file des passages.`);
    } catch (error) {
        showMessage(error.message);
    }
    await loadServicePassages();
}

// Le bouton « Lancer » du formulaire : une ville et au moins une catégorie, sinon rien ne part.
function launchServicePassage(event) {
    event.preventDefault();
    const cityId = Number(document.getElementById('launchCity').value);
    const parts = [...document.querySelectorAll('input[name="launchPart"]:checked')].map(box => box.value);
    if (!cityId || !parts.length) {
        showMessage('Choisissez une ville et au moins une catégorie.');
        return;
    }
    sendServicePassage('/passages', { chaine: 'services', ville_id: cityId, categories: parts });
}

// ---- Les passages ----

// La pastille de l'état d'un passage ou d'une catégorie.
function stateTag(state) {
    return `<span class="tag${PASSAGE_STATE_COLORS[state] || ''}">${escapeHtml(PASSAGE_STATES[state] || state || '—')}</span>`;
}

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
// Déplacé de l'accueil, qui n'en garde que le compte : les passages en échec, à venir ou en attente de l'admin, et
// les mises à jour jamais lancées dans une ville, chacun avec son bouton. Toutes les chaînes, pas seulement les
// services : une reprise ne refait que ce qui n'est pas fini, sans repayer le reste.

// Ce qu'un passage non fait doit encore faire : ses parties pas finies (« Recherche des laveries »), sinon sa chaîne.
function unfinishedParts(passage) {
    const parts = passage.categories.filter(part => part.etat !== 'fini').map(part => part.libelle);
    return parts.length ? parts.join(', ') : passage.libelle_chaine;
}

// La pastille du coût : rien ne se paie sans qu'on le voie avant de cliquer.
function costTag(paid) {
    return paid ? '<span class="tag tag--warn">payant</span>' : '<span class="tag tag--ok">gratuit</span>';
}

// Note ce que fait un bouton (l'adresse et le corps de l'appel) et rend le bouton. Rien n'est écrit dans l'attribut
// lui-même : un nom de ville ou un identifiant n'a pas à y être échappé.
function relaunchButton(label, path, body) {
    servicePassages.actions.push({ path, body });
    return `<button type="button" class="btn btn--outline btn--sm" data-action="${servicePassages.actions.length - 1}">${label}</button>`;
}

// Le bouton d'un passage non fait : « Reprendre » un échec, « Lancer » une ville en attente de l'admin. Un passage
// à venir partira seul, à son tour : il n'a pas de bouton.
function passageButton(passage) {
    const resume = `/passages/${encodeURIComponent(passage.passage_id)}/resume`;
    if (passage.etat === 'echec') return relaunchButton('Reprendre', resume);
    if (passage.etat === 'en_attente') return relaunchButton('Lancer', resume);
    return '<span class="muted">à venir</span>';
}

// Une ligne pour un passage non fait, avec la raison donnée par l'API.
function waitingRow(passage) {
    return `<tr><td>${escapeHtml(passage.ville.nom)}</td><td class="agents-wrap">${escapeHtml(unfinishedParts(passage))}</td>
        <td class="agents-wrap">${escapeHtml(passage.raison || '')}</td><td>${fmtMoment(passage.fin || passage.demande_le)}</td>
        <td>${costTag(passage.payant)}</td><td>${passageButton(passage)}</td></tr>`;
}

// Une ligne pour une mise à jour jamais lancée dans une ville : « Lancer » envoie la chaîne, la ville et la partie.
function neverRunRow(city, update) {
    const launch = relaunchButton('Lancer', '/passages', { chaine: update.chaine, ville_id: city.id, categories: [update.cle] });
    return `<tr><td>${escapeHtml(city.nom)}</td><td class="agents-wrap">${escapeHtml(update.libelle)}</td>
        <td>jamais lancée</td><td>—</td><td>${costTag(update.payant)}</td><td>${launch}</td></tr>`;
}

// Le tableau « À relancer ». Les passages d'avant les passages (origine « ancien ») sont déjà finis : écartés.
function renderRelaunch(passages, neverRun) {
    const waiting = passages.villes_en_attente.filter(passage => passage.origine !== 'ancien').map(waitingRow);
    const never = neverRun.flatMap(item => item.mises_a_jour.map(update => neverRunRow(item.ville, update)));
    const rows = [...waiting, ...never];
    document.getElementById('relaunchRows').innerHTML = rows.length
        ? rows.join('') : '<tr><td colspan="6" class="muted">Rien à relancer.</td></tr>';
}

// Ce qu'une catégorie a trouvé, dans sa case : le nombre de services enregistrés, et ceux à confirmer en dessous.
// Le détail complet (« 2 services enregistrés ; 1 à confirmer… ; 1 écarté ») est dans la bulle au survol.
// Une catégorie que le passage n'a pas faite : un tiret ; une catégorie en échec : sa pastille.
function partFindings(passage, key) {
    const part = passage.categories.find(category => category.cle === key);
    if (!part) return '<span class="muted">—</span>';
    if (part.etat === 'echec') return stateTag('echec');
    const found = part.bilan || {};
    const toConfirm = found.a_confirmer ? `<br><span class="muted">${fmtInt(found.a_confirmer)} à confirmer</span>` : '';
    return `<span title="${escapeHtml(part.bilan_texte || '')}">${fmtInt(found.fiches)}${toConfirm}</span>`;
}

// L'état d'un passage, et sous la pastille la raison d'un échec.
function passageState(passage) {
    const reason = passage.raison_echec ? `<br><span class="muted">${escapeHtml(passage.raison_echec)}</span>` : '';
    return stateTag(passage.etat) + reason;
}

// Le lien de fin de ligne, pour un passage qui a appelé des agents : « Détail du coût » ouvre la vue du coût sur lui.
function lastPassageAction(passage) {
    if (!passage.appels) return '';
    return `<button type="button" class="agents-link" data-calls="${escapeHtml(passage.passage_id)}">Détail du coût</button>`;
}

// Les colonnes du tableau des derniers passages : titre, cellule en HTML, chiffre aligné à droite ou non. Une colonne
// par catégorie de la chaîne des services (Restaurants, Commerces…), lue dans GET /passages/chains.
function lastPassageColumns() {
    const parts = servicePassages.parts.map(part => [part.libelle.replace('Recherche des ', ''), p => partFindings(p, part.cle), true]);
    return [
        ['Début', p => fmtMoment(p.debut || p.demande_le), false],
        ['Ville', p => escapeHtml(p.ville.nom), false],
        ['Origine', p => escapeHtml(PASSAGE_ORIGINS[p.origine] || p.origine), false],
        ['État', passageState, false],
        ...parts,
        ['Durée', passageDuration, true],
        ['Appels', p => fmtInt(p.appels), true],
        ['≈ Coût', passageEuros, true],
    ];
}

// Une ligne par passage, le plus récent d'abord ; la dernière case porte « Détail du coût ».
function renderLastPassages(passages) {
    const columns = lastPassageColumns();
    const head = columns.map(([title, , number]) => `<th scope="col"${number ? ' class="agents-num"' : ''}>${escapeHtml(title[0].toUpperCase() + title.slice(1))}</th>`);
    document.getElementById('lastPassages').innerHTML = `
        <thead><tr>${head.join('')}<th scope="col"></th></tr></thead>
        <tbody>${passages.map(p => `<tr>${columns.map(([, cell, number]) =>
            `<td${number ? ' class="agents-num"' : ''}>${cell(p)}</td>`).join('')}<td>${lastPassageAction(p)}</td></tr>`).join('')}</tbody>`;
}

// Le tableau des derniers passages en texte, une colonne par tabulation : il se colle tel quel dans un tableur.
function lastPassagesText() {
    const plain = html => { const box = document.createElement('div'); box.innerHTML = html; return box.textContent.replace(/\s+/g, ' ').trim(); };
    const columns = lastPassageColumns();
    const rows = servicePassages.data.derniers.map(p => columns.map(([, cell]) => plain(cell(p))).join('\t'));
    return [columns.map(([title]) => title).join('\t'), ...rows].join('\n');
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
            supervisionCall(`/agents/passages?limite=${SERVICE_PASSAGES_SHOWN}`),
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

// La première ouverture de la vue : le formulaire (villes et catégories), puis les passages.
async function openServicePassages() {
    if (servicePassages.loaded) return loadServicePassages();
    servicePassages.loaded = true;
    try {
        const [cities, chains] = await Promise.all([supervisionCall('/agents/cities'), supervisionCall('/passages/chains')]);
        renderLaunchForm(cities, chains);
    } catch (error) {
        showMessage(error.message);
    }
    await loadServicePassages();
}

// Un clic dans les tableaux : « Reprendre » ou « Lancer » envoie le passage, « Détail du coût » ouvre la vue du coût
// sur ce passage.
function onServicePassageClick(event) {
    const button = event.target.closest('button[data-action]');
    if (button) {
        button.disabled = true;     // un seul clic : le passage ne doit pas être demandé deux fois
        const action = servicePassages.actions[Number(button.dataset.action)];
        sendServicePassage(action.path, action.body);
        return;
    }
    const calls = event.target.closest('button[data-calls]');
    if (calls) {
        const passage = servicePassages.data.derniers.find(p => p.passage_id === calls.dataset.calls);
        showView('cost');
        openPassageCost(passage.passage_id, `${fmtMoment(passage.debut)} · services · ${passage.ville.nom}`);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    loadBudgetBanner();
    document.getElementById('launchForm').addEventListener('submit', launchServicePassage);
    ['relaunchRows', 'lastPassages'].forEach(id => document.getElementById(id).addEventListener('click', onServicePassageClick));
    document.getElementById('copyPassages').addEventListener('click', event => copyTable(event.currentTarget, lastPassagesText()));
    document.querySelector('[data-view="passages"]').addEventListener('click', openServicePassages);
    openAskedView();    // en dernier : les boutons des vues sont maintenant écoutés
});
