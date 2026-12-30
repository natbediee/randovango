// Supervision (admin) : l'onglet Villes. À gauche, la liste des villes, avec ce qui demande un œil dans chacune ; à droite,
// la ville ouverte : ce qu'il y a, ce qui est à trancher, ses services par type, et ce qui a tourné.
// On tranche dans Spots et Services ; ici, on relance les mises à jour de la ville. Les règles (budget, partie déjà
// demandée, reprise sans repayer) sont côté API.
// Une ville se désigne par son identifiant, jamais par son nom : il y a deux Saillans, dans la Drôme et en Gironde.
// Routes : GET /search/spots (la liste des villes et leurs codes postaux), GET /reviews/cities (à trancher, en échec),
// GET /passages/never-run, GET /passages/chains, GET /reviews/summary?ville=…, GET /agents/passages?ville=…,
// POST /passages et POST /passages/{passage_id}/resume.

const PASSAGES_READ = 100;                              // les derniers passages lus pour une ville (Cherbourg en a 46)
const REFRESH_MS = 15000;                               // tant qu'un passage tourne ou attend, on relit toutes les 15 s
const NARROW_SCREEN = '(max-width: 860px)';             // en dessous, la liste passe au-dessus de la ville (app.css)

// Les étapes d'une ville, dans l'ordre où elles se font (services/passage_steps.py) ; leur numéro est leur rang.
// updates : les mises à jour de l'étape, [chaîne, partie].
const UPDATE_STEPS = [
    { title: 'Dès l\'ajout de la ville', updates: [['osm', 'osm'], ['spots', 'source']] },
    { title: 'Après OpenStreetMap', updates: [['finess', 'finess'], ['carburants', 'carburants'], ['pepites', 'lieux']] },
    { title: 'Après la source des spots, l\'un après l\'autre',
      updates: [['spots', 'harmonisation'], ['spots', 'ouvertures'], ['spots', 'verification']] },
    { title: 'Les services, après OpenStreetMap et la source des spots',
      updates: [['services', 'restaurants'], ['services', 'commerces'], ['services', 'supermarches'], ['services', 'laveries']] },
];

// Ce que la page garde : les villes, leurs pastilles {identifiant: {a_trancher, echecs}}, l'identifiant de la ville ouverte,
// deux lectures gardées (des promesses) : les chaînes, et les mises à jour jamais lancées de chaque ville ; et l'attente de
// la prochaine relecture des passages.
const desk = { cities: [], flags: {}, openId: null, chains: null, neverRun: null, timer: null };

// ---- La liste des villes ----

// Les pastilles d'une ville. Rien à signaler : aucune pastille.
function cityPills(city) {
    const flags = desk.flags[city.id];
    if (!flags) return '';
    const pending = flags.a_trancher ? `<span class="tag tag--warn">${flags.a_trancher} à trancher</span>` : '';
    const failed = flags.echecs ? `<span class="tag services-tag--red">${flags.echecs} en échec</span>` : '';
    return pending + failed;
}

// Une ligne est un vrai lien vers l'adresse de la ville : elle s'ouvre aussi dans un nouvel onglet du navigateur.
function cityRow(city) {
    const current = city.id === desk.openId ? ' aria-current="true"' : '';
    return `<a class="cities-row" href="?${escapeHtml(placeParams(city))}" data-city="${city.id}"${current}>
        <span>${escapeHtml(cityLabel(city))} <small class="muted">${escapeHtml(postcodesLabel(city.codes || [], city.pays))}</small></span>
        <span class="cities-row__pills">${cityPills(city)}</span></a>`;
}

// Les villes qui répondent au champ de recherche et au menu « État ».
function shownCities() {
    const typed = document.getElementById('citiesSearch').value.trim().toLowerCase();
    const state = document.getElementById('citiesState').value;
    return desk.cities.filter(city => fitsCitySearch(cityLabel(city), city.codes, typed)
        && (!state || (desk.flags[city.id] || {})[state] > 0));
}

function renderCities() {
    const shown = shownCities();
    document.getElementById('citiesTitle').textContent = `Les villes · ${fmtInt(shown.length)}`;
    document.getElementById('citiesRows').innerHTML = shown.length ? shown.map(cityRow).join('')
        : '<p class="muted">Aucune ville ne correspond.</p>';
}

// ---- La ville ouverte : ce qu'il y a, ce qui est à trancher, ses services ----

// Une carte du haut de la ville : un nombre, son nom, un détail. Avec un lien, toute la carte ouvre la liste filtrée sur la
// ville, et « Voir la liste » le dit.
function hereCard(count, label, detail, href) {
    const inner = `<strong>${fmtInt(count)}</strong><span>${escapeHtml(label)}</span><small class="muted">${escapeHtml(detail)}</small>`;
    return href ? `<a class="bilan-total" href="${escapeHtml(href)}">${inner}<small class="bilan-total__link">Voir la liste →</small></a>` : `<div class="bilan-total">${inner}</div>`;
}

function renderHere(summary, place) {
    const { spots, services } = summary.ville;
    const urls = window.APP_URLS;
    document.getElementById('hereCards').innerHTML = [
        hereCard(spots.proposes, 'Spots proposés',
            `sur ${fmtInt(spots.total)} · ${plural(spots.verifies, 'vérifié')} · ${plural(spots.masques, 'masqué')}`,
            `${urls.supervisionAllSpots}?${place}`),
        hereCard(services.affiches, 'Services affichés', plural(services.masques, 'masqué'),
            `${urls.supervisionAllServices}?${place}`),
        hereCard(summary.pepites, 'Pépites', 'les trouvailles de Vany', `${urls.supervisionPepites}?${place}`),
    ].join('');
}

// Les tuiles de l'accueil, réduites à celles qui ont quelque chose à trancher dans la ville.
function renderDecide(summary, place) {
    document.getElementById('decideTitle').textContent = summary.total ? `À trancher · ${fmtInt(summary.total)}` : 'À trancher';
    document.getElementById('cityDecide').innerHTML = decideGroups(summary.a_decider.filter(tile => tile.n > 0), place)
        || '<p class="muted">Rien à trancher dans cette ville.</p>';
}

// Chaque type ouvre « Tous les services » sur la ville et sur ce type, avec le détail de chaque service.
function renderTypes(summary, place) {
    const types = summary.ville.services.par_type;
    document.getElementById('typeRows').innerHTML = types.length
        ? barRows(types, type => `${window.APP_URLS.supervisionAllServices}?${place}&service=${encodeURIComponent(type.onglet)}`)
        : '<p class="muted">Aucun service dans cette ville.</p>';
}

// ---- La ville ouverte : ce qui a tourné ----

// Une mise à jour dans une liste de passages : la première trouvée dont l'état convient, avec son passage.
function findUpdate(passages, chain, part, accepts) {
    for (const passage of passages.filter(item => item.chaine === chain)) {
        const update = passage.categories.find(category => category.cle === part);
        if (update && accepts(update, passage)) return { update, passage };
    }
    return null;
}

// Où en est une mise à jour : en cours ou à venir d'abord, sinon son dernier essai, réussi ou en échec.
// Un échec repris ne compte pas : c'est sa reprise qui dit où en est la ville (même règle que la pastille « en échec » de la
// liste, cities_overview.FAILED_UPDATES). Une partie finie d'un passage qui tourne encore est déjà un essai réussi.
function lastTry(data, chain, part) {
    const isLeft = update => !['fini', 'echec', 'reprise'].includes(update.etat);
    const running = findUpdate(data.en_cours, chain, part, isLeft);
    if (running) return { ...running, state: running.update.etat === 'en_cours' ? 'en_cours' : 'en_file' };
    const queued = findUpdate(data.en_file, chain, part, isLeft);
    if (queued) return { ...queued, state: 'en_file' };
    const done = findUpdate([...data.en_cours, ...data.derniers], chain, part,
        (update, passage) => update.etat === 'fini' || (update.etat === 'echec' && !passage.repris_par));
    return done && { ...done, state: done.update.etat };
}

// Le résultat seul : « 12 services enregistrés ». Le bilan de l'API (passage_service.summary_text) le dit en premier, puis
// donne le détail après des « ; » (à confirmer, écartés…). Ce détail se lit dans Agents, vue « Passages ».
function shortResult(text) {
    return text ? text.split(' ; ')[0].replace(/\.$/, '') : '—';
}

// Ce qu'une mise à jour a apporté : son résultat, ou la raison de son échec.
function broughtText({ update, passage, state }) {
    if (state === 'echec') return update.raison_echec || passage.raison_echec || 'Raison inconnue';
    return state === 'fini' ? shortResult(update.bilan_texte) : '—';
}

// Le bouton d'une mise à jour. Ce qu'il demande est écrit dans ses attributs, lus par onLaunchClick.
// resume : l'identifiant du passage en échec à reprendre ; vide, c'est un nouveau passage.
function launchButton(label, chain, update, resume = '') {
    const paid = update.payant ? ' data-paid' : '';
    return `<button type="button" class="btn btn--outline btn--sm" data-chain="${escapeHtml(chain)}"
        data-part="${escapeHtml(update.cle)}" data-resume="${escapeHtml(resume)}"${paid}
        aria-label="${escapeHtml(`${label} : ${update.libelle}`)}">${escapeHtml(label)}</button>`;
}

// « Reprendre » un échec (l'API ne refait et ne repaie que ce qui manque), « Relancer » ce qui est fini, « Lancer » ce qui
// n'a jamais tourné. Une mise à jour en cours ou à venir n'a pas de bouton : elle est déjà demandée.
function updateButton(update, chain, found) {
    if (!found) return launchButton('Lancer', chain, update);
    if (found.state === 'echec') return launchButton('Reprendre', chain, update, found.passage.passage_id);
    return found.state === 'fini' ? launchButton('Relancer', chain, update) : '';
}

function updateRow(update, chain, data, neverRun) {
    const found = lastTry(data, chain, update.cle);
    // Sans essai : « Jamais faite » si elle est à lancer ; sinon rien ne l'attend (un agent des spots dans une ville sans spot).
    const missing = neverRun.has(`${chain}/${update.cle}`) ? '<span class="tag">Jamais faite</span>'
        : '<span class="muted">Aucun passage</span>';
    const isDone = found && ['fini', 'echec'].includes(found.state);
    const when = isDone ? found.update.fin || found.passage.fin || found.passage.demande_le : null;
    return `<tr>
        <td class="agents-wrap">${escapeHtml(update.libelle)}</td>
        <td>${found ? stateTag(found.state) : missing}</td>
        <td>${when ? fmtMoment(when) : '—'}</td>
        <td class="agents-wrap">${escapeHtml(found ? broughtText(found) : '—')}</td>
        <td>${costTag(update.payant)}</td>
        <td>${updateButton(update, chain, found)}</td>
    </tr>`;
}

// data : GET /agents/passages?ville=… ; chains : GET /passages/chains, qui donne le nom et le coût de chaque mise à jour.
function renderRan(data, chains, neverRun) {
    const partOf = (chain, part) => chains.find(item => item.chaine === chain).categories.find(category => category.cle === part);
    document.getElementById('ranRows').innerHTML = UPDATE_STEPS.map((step, index) =>
        `<tr class="cities-step"><th colspan="6" scope="rowgroup"><span class="cities-step__number">Étape ${index + 1}</span>
            ${escapeHtml(step.title)}</th></tr>`
        + step.updates.map(([chain, part]) => updateRow(partOf(chain, part), chain, data, neverRun)).join('')).join('');
}

// ---- Relancer une mise à jour de la ville ----

// Demande le passage. L'API répond tout de suite : il entre dans la file, et sa ligne devient « À venir ».
// Un refus (budget atteint, partie déjà demandée) s'affiche sous le bouton cliqué.
async function launchUpdate(button, city) {
    const { chain, part, resume } = button.dataset;
    button.disabled = true;                              // un seul clic : le passage ne doit pas être demandé deux fois
    button.classList.add('is-sending');
    if (button.nextElementSibling) button.nextElementSibling.remove();      // le refus du clic d'avant
    try {
        if (resume) await supervisionCall(`/passages/${encodeURIComponent(resume)}/resume`, { method: 'POST' });
        else await supervisionCall('/passages', { method: 'POST',
            body: JSON.stringify({ chaine: chain, ville_id: city.id, categories: [part] }) });
    } catch (error) {
        button.disabled = false;
        button.classList.remove('is-sending');
        button.insertAdjacentHTML('afterend', `<span class="settings-error agents-refusal" role="alert">${escapeHtml(error.message)}</span>`);
        return;
    }
    readShared();
    loadFlags();
    if (desk.openId === city.id) loadPassages(city);
}

// Un clic sur un bouton. Une mise à jour payante demande une confirmation : elle fait travailler des agents.
function onLaunchClick(event) {
    const button = event.target.closest('button[data-chain]');
    if (!button) return;
    const city = desk.cities.find(item => item.id === desk.openId);
    const question = `${button.getAttribute('aria-label')}, à ${cityLabel(city)}. C'est payant : des agents vont travailler. Continuer ?`;
    if ('paid' in button.dataset && !window.confirm(question)) return;
    launchUpdate(button, city);
}

// Tant qu'un passage de la ville tourne ou attend son tour, ses lignes se relisent seules.
function planRefresh(data, city) {
    clearTimeout(desk.timer);
    if (data.en_cours.length || data.en_file.length) desk.timer = setTimeout(() => loadPassages(city), REFRESH_MS);
}

// ---- Ouvrir une ville ----

// Ce qu'on lit en attendant les réponses, ou à leur place quand l'une d'elles manque : jamais les chiffres d'une autre ville.
function fillSummaryBlocks(text) {
    const html = `<p class="muted">${escapeHtml(text)}</p>`;
    document.getElementById('decideTitle').textContent = 'À trancher';
    for (const id of ['hereCards', 'cityDecide', 'typeRows']) document.getElementById(id).innerHTML = html;
}

function fillRanBlock(text) {
    document.getElementById('ranRows').innerHTML = `<tr><td colspan="6" class="muted agents-wrap">${escapeHtml(text)}</td></tr>`;
}

// Le bilan de la ville. Si une autre ville a été ouverte entre-temps, sa réponse en retard est ignorée.
async function loadSummary(city) {
    try {
        const summary = await supervisionCall(`/reviews/summary?ville=${city.id}&listes=false`);
        if (desk.openId !== city.id) return;
        const place = placeParams(city);
        renderHere(summary, place);
        renderDecide(summary, place);
        renderTypes(summary, place);
    } catch (error) {
        if (desk.openId === city.id) fillSummaryBlocks(error.message);
    }
}

// Les passages de la ville, lus à part du bilan : l'un s'affiche sans attendre l'autre.
async function loadPassages(city) {
    try {
        const [data, chains, neverRun] = await Promise.all([
            supervisionCall(`/agents/passages?ville=${city.id}&limite=${PASSAGES_READ}`), desk.chains, desk.neverRun]);
        if (desk.openId !== city.id) return;
        renderRan(data, chains, neverRun[city.id] || new Set());
        planRefresh(data, city);
    } catch (error) {
        if (desk.openId === city.id) fillRanBlock(error.message);
    }
}

// La ville ouverte suit vers Spots et Services, par les liens du menu. Aucune : ils ouvrent toutes les villes.
function keepOpenCity(city) {
    document.getElementById('filterCity').value = city ? city.id : '';
    document.getElementById('filterTown').value = '';
    document.getElementById('filterCitySearch').value = city ? cityLabel(city) : '';
    keepPlaceInLinks();
}

function showCity(city) {
    clearTimeout(desk.timer);
    desk.openId = city ? city.id : null;
    keepOpenCity(city);
    document.getElementById('cityInvite').hidden = Boolean(city);
    document.getElementById('cityDetail').hidden = !city;
    document.querySelectorAll('.cities-row').forEach(row => {
        if (city && row.dataset.city === String(city.id)) row.setAttribute('aria-current', 'true');
        else row.removeAttribute('aria-current');
    });
    if (window.matchMedia(NARROW_SCREEN).matches) document.getElementById('citiesPanel').open = !city;
    if (!city) return;
    document.getElementById('cityTitle').innerHTML =
        `${escapeHtml(cityLabel(city))} <small class="muted">${escapeHtml(postcodesLabel(city.codes || [], city.pays))}</small>`;
    fillSummaryBlocks('Lecture en cours…');
    fillRanBlock('Lecture en cours…');
    loadSummary(city);
    loadPassages(city);
}

// Ouvre la ville écrite dans l'adresse (?ville=…) : à l'arrivée sur la page, et avec les boutons Précédent et Suivant.
function openFromUrl() {
    showMessage('');
    const params = new URLSearchParams(window.location.search);
    const city = desk.cities.find(item => String(item.id) === params.get('ville'));
    // Une ville effacée, un lieu-dit ou une commune d'adresse (Guilvinec) n'est pas dans la liste : on le dit.
    if (!city && (params.get('ville') || params.get('commune'))) {
        showMessage(`${params.get('lieu') || 'Cette ville'} n'est pas dans la liste des villes de l'appli.`);
    }
    showCity(city || null);
}

// Un clic sur une ville : son adresse s'écrit dans la barre du navigateur, sans recharger la page.
// Avec Cmd, Ctrl ou Maj, on laisse le navigateur ouvrir le lien dans un nouvel onglet.
function onCityClick(event) {
    const row = event.target.closest('.cities-row');
    if (!row || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    if (row.search !== window.location.search) window.history.pushState(null, '', row.href);
    openFromUrl();
    document.getElementById('cityTitle').focus();
}

// ---- Chargement ----

// {identifiant de ville : les mises à jour jamais lancées, « chaîne/partie »}.
async function readNeverRun() {
    const cities = await supervisionCall('/passages/never-run');
    return Object.fromEntries(cities.map(item =>
        [item.ville.id, new Set(item.mises_a_jour.map(update => `${update.chaine}/${update.cle}`))]));
}

// Les pastilles et le menu « État » arrivent après la liste : elle se lit et se cherche sans les attendre.
async function loadFlags() {
    const note = document.getElementById('citiesNote');
    note.textContent = 'Les pastilles arrivent…';
    try {
        const [flags, neverRun] = await Promise.all([supervisionCall('/reviews/cities'), desk.neverRun]);
        desk.flags = {};
        for (const { id, a_trancher, echecs } of flags) desk.flags[id] = { a_trancher, echecs };
        for (const [id, updates] of Object.entries(neverRun)) desk.flags[id] = { ...desk.flags[id], jamais: updates.size };
        document.getElementById('citiesState').disabled = false;
        note.textContent = '';
        renderCities();
    } catch (error) {
        note.textContent = `Les pastilles n'ont pas pu être lues. ${error.message}`;
    }
}

// Lues à l'arrivée, puis après un lancement, et non à chaque ville ouverte. Leur erreur éventuelle est dite par le bloc qui
// les attend (loadFlags, loadPassages).
function readShared() {
    desk.chains = supervisionCall('/passages/chains');
    desk.neverRun = readNeverRun();
    for (const reading of [desk.chains, desk.neverRun]) reading.catch(() => {});
}

async function loadDesk() {
    readShared();
    loadFlags();
    try {
        desk.cities = (await supervisionCall('/search/spots')).cities;
        renderCities();
        openFromUrl();
    } catch (error) {
        showMessage(error.message);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    // La pastille de l'en-tête compte les décisions de toute la base : cet onglet ne les compte pas, elle resterait vide.
    document.getElementById('reviewsCount').style.display = 'none';
    document.getElementById('citiesSearch').addEventListener('input', renderCities);
    document.getElementById('citiesState').addEventListener('change', renderCities);
    document.getElementById('citiesRows').addEventListener('click', onCityClick);
    document.getElementById('ranRows').addEventListener('click', onLaunchClick);
    window.addEventListener('popstate', openFromUrl);
    loadDesk();
});
