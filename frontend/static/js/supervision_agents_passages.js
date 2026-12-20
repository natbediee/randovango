// Supervision (admin) : l'onglet Agents (issue #260), vue « Passages » et bandeau du budget du jour.
// La chaîne des services fait chercher par des agents les restaurants, commerces, supermarchés et laveries d'une ville.
// Ici on lance un passage, on suit ce qui tourne et ce qui est à venir (toutes chaînes), on voit les villes en attente et les
// derniers passages de toutes les chaînes, avec leurs appels d'agents (issue #546).
// « À relancer » vient de l'accueil, qui n'en garde que le compte : c'est ici qu'on reprend un échec.
// La page ne fait que lire et lancer : les règles (budget, file, reprise) sont côté API.
// Routes : GET /agents/passages, GET /agents/cities, GET /passages/chains, GET /passages/settings,
// GET /passages et GET /passages/never-run (pour « À relancer »), POST /passages et POST /passages/{passage_id}/resume,
// GET /agents/cost?passage_id=… (les appels d'un passage déplié).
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
// chainParts : le nombre de parties de chaque chaîne (GET /passages/chains), pour regrouper « À relancer » (#548).
// refusals : le dernier refus de chaque bouton de « À relancer », gardé d'une relecture à l'autre pour rester sur sa ligne.
// lastChain : la chaîne choisie pour « Derniers passages » ('' : toutes) ; calls : les appels des passages dépliés,
// par identifiant, gardés d'une relecture à l'autre pour qu'un passage déplié le reste (issue #546).
const servicePassages = { data: null, timer: null, loaded: false, parts: [], actions: [], chainParts: {}, refusals: {},
    lastChain: '', calls: {} };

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

// Le message sous le formulaire de lancement : un refus ou une saisie incomplète ; vide, il se cache.
function showLaunchError(text) {
    const box = document.getElementById('launchError');
    box.textContent = text;
    box.hidden = !text;
}

// Le bouton « Lancer » du formulaire : une ville et au moins une catégorie, sinon rien ne part. Un refus s'affiche
// juste sous le formulaire.
async function launchServicePassage(event) {
    event.preventDefault();
    const cityId = Number(document.getElementById('launchCity').value);
    const parts = [...document.querySelectorAll('input[name="launchPart"]:checked')].map(box => box.value);
    if (!cityId || !parts.length) {
        showLaunchError('Choisissez une ville et au moins une catégorie.');
        return;
    }
    showLaunchError('');
    showLaunchError(await sendServicePassage('/passages', { chaine: 'services', ville_id: cityId, categories: parts }) || '');
    await loadServicePassages();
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

// La pastille du coût : rien ne se paie sans qu'on le voie avant de cliquer.
function costTag(paid) {
    return paid ? '<span class="tag tag--warn">payant</span>' : '<span class="tag tag--ok">gratuit</span>';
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

// Le tableau « À relancer ». Les passages d'avant les passages (origine « ancien ») sont déjà finis : écartés.
function renderRelaunch(passages, neverRun) {
    const waiting = passages.villes_en_attente.filter(passage => passage.origine !== 'ancien').map(waitingRow);
    const never = neverRun.flatMap(item => byChain(item.mises_a_jour).map(updates => neverRunRow(item.ville, updates)));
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

// Les liens de fin de ligne, pour un passage qui a appelé des agents : « Voir les appels » les déplie sous la ligne,
// « Détail du coût » ouvre la vue du coût sur lui. Un passage d'une chaîne gratuite (OSM, carburants) n'en a pas.
function lastPassageAction(passage) {
    if (!passage.appels) return '';
    const id = escapeHtml(passage.passage_id);
    const open = passage.passage_id in servicePassages.calls;
    return `<button type="button" class="agents-link" data-expand="${id}" aria-expanded="${open}">${open ? 'Replier les appels' : 'Voir les appels'}</button>
        <button type="button" class="agents-link" data-calls="${id}">Détail du coût</button>`;
}

// Les parties d'un passage, en mots : celles qu'il a faites ou devait faire (« Lecture des ouvertures »), ou
// « toutes » quand il a fait toute sa chaîne (son nom est déjà dans la colonne « Chaîne »).
function passageParts(passage) {
    if (isWholeChain(passage.chaine, passage.categories.length)) return 'toutes';
    return passage.categories.map(part => part.libelle).join(', ') || passage.libelle_chaine;
}

// Les colonnes du tableau des derniers passages : titre, cellule en HTML, chiffre aligné à droite ou non.
// Toutes chaînes : la chaîne et ses parties. Filtré sur les services : une colonne par catégorie (Restaurants,
// Commerces…, lues dans GET /passages/chains), qui dit ce qu'elle a trouvé.
function lastPassageColumns() {
    const services = servicePassages.lastChain === 'services';
    const parts = services
        ? servicePassages.parts.map(part => [part.libelle.replace('Recherche des ', ''), p => partFindings(p, part.cle), true])
        : [['Chaîne', p => escapeHtml(p.libelle_chaine), false], ['Parties', p => `<span class="agents-parts">${escapeHtml(passageParts(p))}</span>`, false]];
    return [
        ['Début', p => fmtMoment(p.debut || p.demande_le), false],
        ['Fin', p => (p.fin ? fmtMoment(p.fin) : '—'), false],
        ['Ville', p => escapeHtml(p.ville.nom), false],
        ['Origine', p => escapeHtml(PASSAGE_ORIGINS[p.origine] || p.origine), false],
        ['État', passageState, false],
        ...parts,
        ['Durée', passageDuration, true],
        ['Appels', p => fmtInt(p.appels), true],
        ['≈ Coût', passageEuros, true],
    ];
}

// Les appels d'un passage déplié, sur une ligne sous la sienne : heure, agent, étape, durée, coût et, s'il a échoué,
// la raison (jamais l'état brut de la base). L'API en donne au plus 50, les plus récents : au-delà, la phrase le dit.
function callsRow(passage, width) {
    const calls = servicePassages.calls[passage.passage_id];
    if (!calls) return `<tr class="agents-calls"><td colspan="${width}" class="muted">Lecture des appels…</td></tr>`;
    const rows = calls.map(call => `<tr><td>${fmtMoment(call.heure)}</td><td>${escapeHtml(call.libelle)}</td>
        <td>${escapeHtml(call.etape || '—')}</td><td class="agents-num">${fmtDuration(call.duree_ms)}</td>
        <td class="agents-num">${fmtEur(call.cout_eur)}</td>
        <td class="agents-wrap">${escapeHtml(call.statut === 'reussi' ? '' : call.erreur || 'échec')}</td></tr>`);
    const note = calls.length < passage.appels ? `Les ${fmtInt(calls.length)} derniers appels sur ${fmtInt(passage.appels)}.` : '';
    return `<tr class="agents-calls"><td colspan="${width}">
        ${note ? `<p class="muted agents-note">${note}</p>` : ''}
        <table class="bilan-table agents-table"><thead><tr><th scope="col">Heure</th><th scope="col">Agent</th>
            <th scope="col">Étape</th><th scope="col" class="agents-num">Durée</th><th scope="col" class="agents-num">≈ Coût</th>
            <th scope="col">Échec</th></tr></thead><tbody>${rows.join('')}</tbody></table></td></tr>`;
}

// Une ligne par passage, le plus récent d'abord ; la dernière case porte ses liens. Un passage déplié a ses appels
// sur la ligne suivante.
function renderLastPassages(passages) {
    const columns = lastPassageColumns();
    const width = columns.length + 1;
    const head = columns.map(([title, , number]) => `<th scope="col"${number ? ' class="agents-num"' : ''}>${escapeHtml(title[0].toUpperCase() + title.slice(1))}</th>`);
    const line = p => `<tr>${columns.map(([, cell, number]) => `<td${number ? ' class="agents-num"' : ''}>${cell(p)}</td>`).join('')}
        <td>${lastPassageAction(p)}</td></tr>${p.passage_id in servicePassages.calls ? callsRow(p, width) : ''}`;
    document.getElementById('lastPassages').innerHTML = `
        <thead><tr>${head.join('')}<th scope="col"></th></tr></thead>
        <tbody>${passages.length ? passages.map(line).join('')
            : `<tr><td colspan="${width}" class="muted">Aucun passage fini pour l'instant.</td></tr>`}</tbody>`;
}

// « Voir les appels » : déplie le passage, puis lit ses appels (la route du coût, réduite à ce passage) ; un second
// clic le replie. La ligne dit « Lecture des appels… » le temps de la lecture.
async function toggleCalls(passageId) {
    if (passageId in servicePassages.calls) {
        delete servicePassages.calls[passageId];
        renderLastPassages(servicePassages.data.derniers);
        return;
    }
    servicePassages.calls[passageId] = null;
    renderLastPassages(servicePassages.data.derniers);
    try {
        const cost = await supervisionCall(`/agents/cost?passage_id=${encodeURIComponent(passageId)}`);
        servicePassages.calls[passageId] = cost.appels;
    } catch (error) {
        delete servicePassages.calls[passageId];
        showMessage(error.message);
    }
    renderLastPassages(servicePassages.data.derniers);
}

// Le menu « Chaîne » des derniers passages : toutes, puis chaque chaîne de GET /passages/chains, gratuites comprises.
function renderChainFilter(chains) {
    document.getElementById('lastChain').innerHTML = '<option value="">Toutes les chaînes</option>'
        + chains.map(chain => `<option value="${escapeHtml(chain.chaine)}">${escapeHtml(chain.libelle)}</option>`).join('');
}

// Un autre choix dans le menu « Chaîne » : les passages dépliés sont repliés, et la vue relit les derniers passages.
function onChainFilter(event) {
    servicePassages.lastChain = event.target.value;
    servicePassages.calls = {};
    loadServicePassages();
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

// La première ouverture de la vue : le formulaire (villes et catégories), puis les passages.
async function openServicePassages() {
    if (servicePassages.loaded) return loadServicePassages();
    servicePassages.loaded = true;
    try {
        const [cities, chains] = await Promise.all([supervisionCall('/agents/cities'), supervisionCall('/passages/chains')]);
        chains.forEach(chain => { servicePassages.chainParts[chain.chaine] = chain.categories.length; });
        renderLaunchForm(cities, chains);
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

// Un clic dans les tableaux : « Reprendre » ou « Lancer » envoie le passage, « Détail du coût » ouvre la vue du coût
// sur ce passage.
function onServicePassageClick(event) {
    const button = event.target.closest('button[data-action]');
    if (button) {
        relaunch(button);
        return;
    }
    const expand = event.target.closest('button[data-expand]');
    if (expand) {
        toggleCalls(expand.dataset.expand);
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
    document.getElementById('launchForm').addEventListener('submit', launchServicePassage);
    document.getElementById('lastChain').addEventListener('change', onChainFilter);
    ['relaunchRows', 'lastPassages'].forEach(id => document.getElementById(id).addEventListener('click', onServicePassageClick));
    document.getElementById('copyPassages').addEventListener('click', event => copyTable(event.currentTarget, lastPassagesText()));
    document.querySelector('[data-view="passages"]').addEventListener('click', openServicePassages);
    openAskedView();    // en dernier : les boutons des vues sont maintenant écoutés
});
