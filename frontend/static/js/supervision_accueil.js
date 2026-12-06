// Supervision (admin) : l'accueil. En arrivant, l'admin voit où agir : ce qui est à relancer, ce qui attend une
// décision, et ce qui a tourné. La page ne fait que lire et lancer : les règles (budget, file des passages, comptes du
// bilan) sont côté API. Routes : GET /passages, GET /passages/never-run, GET /passages/settings,
// GET /reviews/summary?listes=false, POST /passages et POST /passages/{passage_id}/resume.

const RECENT_SHOWN = 5;   // les derniers passages montrés dans « Ce qui a tourné »

// Où mène chaque tuile « À décider » : la file qui montre ce type de problème, déjà filtrée. Une tuile sans file
// reste une tuile sans lien.
// « Doute sur le nom » et « Fermeture ou absence » sont deux tuiles, mais une seule file de la page Services.
const TILE_LINKS = {
    retrait: urls => `${urls.supervisionSpots}?probleme=retrait`,
    non_verifie: urls => `${urls.supervisionSpots}?probleme=non_verifie`,
    confirmer: urls => `${urls.supervisionServices}?tab=confirmer`,
    doublons: urls => `${urls.supervisionServices}?tab=doublons`,
    nom: urls => `${urls.supervisionServices}?tab=fermetures`,
    fermeture: urls => `${urls.supervisionServices}?tab=fermetures`,
    liens: urls => `${urls.supervisionServices}?tab=liens`,
    saison: urls => `${urls.supervisionServices}?tab=saison`,
};

// Les groupes de tuiles, dans l'ordre de la maquette. Les tuiles des spots sont nommées ; toutes les autres tuiles du
// bilan sont des services. Le groupe Randos attend que le bilan compte les randos : sans tuile, il ne s'affiche pas.
const SPOT_TILES = ['retrait', 'non_verifie'];
const RANDO_TILES = ['randos', 'proches'];

// Les états d'un passage, en mots.
const STATES = { fini: 'Fini', echec: 'En échec', en_cours: 'En cours', en_file: 'En file', en_attente: 'En attente' };

// Les passages relevés après coup, d'avant les passages : déjà finis, ils ne sont ni à relancer ni à montrer ici.
const PAST_ORIGIN = 'ancien';

// Ce que fait chaque bouton « Lancer » ou « Reprendre » du tableau : {path, body}, à l'indice noté sur le bouton
// (data-action). Rien n'est mis dans l'attribut lui-même : un nom de ville ou un identifiant n'a pas à y être échappé.
let actions = [];

// Note l'action d'un bouton et rend le bouton.
function actionButton(label, path, body) {
    actions.push({ path, body });
    return `<button type="button" class="btn btn--outline btn--sm" data-action="${actions.length - 1}">${label}</button>`;
}

// « 30/11, 17 h 50 » : une heure déjà à l'heure de Paris (l'API la donne avec son fuseau, « 2026-11-30T17:50:00+01:00 »).
// On la lit dans le texte, sans la convertir : le navigateur pourrait être réglé sur un autre fuseau.
function formatWhen(moment) {
    if (!moment) return '—';
    const [, month, day, hour, minute] = moment.match(/^\d{4}-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
    return `${day}/${month}, ${Number(hour)} h ${minute}`;
}

// Un montant en euros, à la française : « ≈ 1,25 € ». Sans taux du dollar connu, le montant reste inconnu.
function formatEuros(euros) {
    return euros === null || euros === undefined ? '≈ ? €' : `≈ ${euros.toFixed(2).replace('.', ',')} €`;
}

// La pastille du coût : rien ne se paie sans qu'on le voie avant de cliquer.
function costTag(paid) {
    return paid ? '<span class="tag tag--warn">payant</span>' : '<span class="tag tag--ok">gratuit</span>';
}

// ---- À relancer ----

// Ce qu'un passage non fait doit encore faire : ses parties pas finies (« Recherche des laveries »), sinon sa chaîne.
function unfinishedParts(passage) {
    const parts = passage.categories.filter(part => part.etat !== 'fini').map(part => part.libelle);
    return parts.length ? parts.join(', ') : passage.libelle_chaine;
}

// Le bouton d'un passage non fait : « Reprendre » un échec, « Lancer » une ville en attente de l'admin. Un passage
// déjà en file partira seul, à son tour : il n'a pas de bouton.
function passageButton(passage) {
    const resume = `/passages/${encodeURIComponent(passage.passage_id)}/resume`;
    if (passage.etat === 'echec') return actionButton('Reprendre', resume);
    if (passage.etat === 'en_attente') return actionButton('Lancer', resume);
    return '<span class="muted">en file</span>';
}

// Une ligne pour un passage non fait (en échec, en file ou en attente), avec la raison donnée par l'API.
function waitingRow(passage) {
    return `<tr>
        <td>${escapeHtml(passage.ville.nom)}</td>
        <td>${escapeHtml(unfinishedParts(passage))}</td>
        <td>${escapeHtml(passage.raison || '')}</td>
        <td class="home-table__when">${formatWhen(passage.fin || passage.demande_le)}</td>
        <td>${costTag(passage.payant)}</td>
        <td class="home-table__action">${passageButton(passage)}</td>
    </tr>`;
}

// Une ligne pour une mise à jour jamais lancée dans une ville : son bouton « Lancer » envoie la chaîne, la ville et
// la partie à POST /passages.
function neverRunRow(city, update) {
    const launch = actionButton('Lancer', '/passages', { chaine: update.chaine, ville_id: city.id, categories: [update.cle] });
    return `<tr>
        <td>${escapeHtml(city.nom)}</td>
        <td>${escapeHtml(update.libelle)}</td>
        <td>jamais lancée</td>
        <td>—</td>
        <td>${costTag(update.payant)}</td>
        <td class="home-table__action">${launch}</td>
    </tr>`;
}

function renderRelaunch(passages, neverRun) {
    actions = [];
    const waiting = passages.villes_en_attente.filter(passage => passage.origine !== PAST_ORIGIN).map(waitingRow);
    const never = neverRun.flatMap(item => item.mises_a_jour.map(update => neverRunRow(item.ville, update)));
    const rows = [...waiting, ...never];
    document.getElementById('relaunchRows').innerHTML = rows.length
        ? rows.join('') : '<tr><td colspan="6" class="muted">Rien à relancer.</td></tr>';
}

// Les supermarchés et les laveries sans preuve d'une commune où l'agent n'est pas encore passé (issue #452) : déjà
// cachés au voyageur, ils attendent un passage, pas une décision. Ils se comptent ici, par catégorie, avec ce qui
// reste à faire tourner. Aucun : la ligne reste cachée.
function renderWaitingAgent(unproven) {
    const parts = unproven.en_attente.filter(part => part.n > 0);
    const note = document.getElementById('waitingAgentNote');
    note.textContent = parts.length
        ? `En attente d'un passage de l'agent (cachés au voyageur d'ici là) : ${parts.map(part => `${part.label} ${part.n}`).join(' · ')}.`
        : '';
    note.style.display = parts.length ? '' : 'none';
}

// Le budget atteint, dit avant de cliquer : une mise à jour payante sera refusée, une gratuite part quand même.
function renderBudget(settings) {
    const note = document.getElementById('budgetNote');
    note.textContent = settings.budget_atteint
        ? `Budget atteint : ${settings.budget_atteint}. Les mises à jour payantes seront refusées ; les gratuites partent.` : '';
    note.style.display = settings.budget_atteint ? '' : 'none';
}

// ---- À décider ----

// Une tuile : son libellé, son nombre, le détail du nombre s'il y en a un (« Services 269 · Pépites 31 »), et le
// lien vers la file du type de problème. Une tuile à zéro reste grise.
function tileHtml(tile) {
    const link = TILE_LINKS[tile.key] && TILE_LINKS[tile.key](window.APP_URLS);
    const parts = tile.parts.map(part => `${escapeHtml(part.label)} ${part.n}`).join(' · ');
    const inner = `<span class="home-tile__label">${escapeHtml(tile.label)}</span>
        <strong>${tile.n}</strong>${parts ? `<small>${parts}</small>` : ''}`;
    const empty = tile.n === 0 ? ' is-zero' : '';
    if (link) return `<a class="home-tile${empty}" href="${link}">${inner}</a>`;
    return `<div class="home-tile${empty}" title="Pas encore de file pour les trancher">${inner}</div>`;
}

// Un groupe : son titre, puis ses tuiles. kind donne la couleur du groupe, celle de sa pastille dans les files :
// spots en ocre, services en vert d'eau, randos en vert.
function tileGroup(label, kind, tiles) {
    return `<div class="stack-sm" style="gap:6px;">
        <h3 class="home-group">${label}</h3>
        <div class="home-tiles home-tiles--${kind}">${tiles.map(tileHtml).join('')}</div>
    </div>`;
}

// Spots, puis Services, puis Randos dessous, seulement s'il y a des randos à décider.
function renderDecide(summary) {
    const tiles = summary.a_decider;
    const spots = tiles.filter(tile => SPOT_TILES.includes(tile.key));
    const randos = tiles.filter(tile => RANDO_TILES.includes(tile.key));
    const services = tiles.filter(tile => !SPOT_TILES.includes(tile.key) && !RANDO_TILES.includes(tile.key));
    const hasRandos = randos.some(tile => tile.n > 0);
    document.getElementById('decideGroups').innerHTML = tileGroup('Spots', 'spot', spots) + tileGroup('Services', 'service', services)
        + (hasRandos ? tileGroup('Randos', 'rando', randos) : '');
    document.getElementById('reviewsCount').textContent =
        summary.total === 0 ? 'Rien à trancher' : `${summary.total} décision${summary.total > 1 ? 's' : ''} en attente au total`;
}

// ---- Ce qui a tourné ----

// Le coût d'un passage : « gratuit » quand il n'a appelé aucun agent (une chaîne gratuite, ou la seule source des
// spots dans la chaîne des spots, payante pour ses autres parties), sinon le coût estimé en euros. Les tokens
// viendront avec leur route (issue #364) : en attendant, la colonne ne les montre pas.
function passageCost(passage) {
    if (!passage.payant || passage.appels === 0) return '<span class="home-free">gratuit</span>';
    return formatEuros(passage.cout_eur);
}

// Ce qu'a fait un passage : ses parties (« Source des spots »), sinon le nom de sa chaîne.
function passageParts(passage) {
    const parts = passage.categories.map(part => part.libelle);
    return parts.length ? parts.join(', ') : passage.libelle_chaine;
}

function recentRow(passage) {
    const state = STATES[passage.etat] || passage.etat;
    // Fini en vert, en échec en rouge, les autres états sans couleur.
    const color = { fini: ' tag--ok', echec: ' services-tag--red' }[passage.etat] || '';
    return `<tr>
        <td class="home-table__when">${formatWhen(passage.debut || passage.demande_le)}</td>
        <td>${escapeHtml(passageParts(passage))} · ${escapeHtml(passage.ville ? passage.ville.nom : '')}</td>
        <td><span class="tag${color}">${escapeHtml(state)}</span></td>
        <td>${passage.appels}</td>
        <td>${passageCost(passage)}</td>
    </tr>`;
}

function renderRecent(passages) {
    const recent = passages.derniers.filter(passage => passage.origine !== PAST_ORIGIN).slice(0, RECENT_SHOWN);
    document.getElementById('recentRows').innerHTML = recent.length
        ? recent.map(recentRow).join('') : '<tr><td colspan="5" class="muted">Aucun passage pour l\'instant.</td></tr>';
}

// ---- Chargement et boutons ----

// Lit les quatre routes en même temps, puis dessine les trois blocs.
async function load() {
    try {
        showMessage('');
        const [passages, neverRun, settings, summary] = await Promise.all([
            supervisionCall('/passages?limite=20'),
            supervisionCall('/passages/never-run'),
            supervisionCall('/passages/settings'),
            supervisionCall('/reviews/summary?listes=false'),
        ]);
        renderBudget(settings);
        renderRelaunch(passages, neverRun);
        renderWaitingAgent(summary.sans_preuve);
        renderDecide(summary);
        renderRecent(passages);
    } catch (error) {
        showMessage(error.message);
    }
}

// Un lancement ou une reprise : l'API répond tout de suite, le passage entre dans la file. Un refus (budget atteint,
// chaîne déjà demandée sur la ville) s'affiche avec la raison donnée par l'API.
async function sendLaunch(path, body) {
    showMessage('');
    try {
        const passage = await supervisionCall(path, { method: 'POST', body: body && JSON.stringify(body) });
        await load();
        showMessage(`${passage.libelle_chaine} · ${passage.ville.nom} : ajoutée à la file des passages.`);
    } catch (error) {
        await load();     // redessine le tableau : le bouton refusé redevient cliquable
        showMessage(error.message);
    }
}

// Un seul écouteur pour tous les boutons du tableau, même redessiné.
function onRelaunchClick(event) {
    const button = event.target.closest('button[data-action]');
    if (!button) return;
    button.disabled = true;     // un seul clic : le passage ne doit pas être demandé deux fois
    const action = actions[Number(button.dataset.action)];
    sendLaunch(action.path, action.body);
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    document.getElementById('relaunchRows').addEventListener('click', onRelaunchClick);
    load();
});
