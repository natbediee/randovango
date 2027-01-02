// Supervision (admin) : l'accueil, un tableau de bord. En arrivant, l'admin ouvre une ville, voit ce qu'il y a dans la
// base et ce qui est à faire : combien de passages sont à relancer, ce qui attend une décision, et ce qui a tourné.
// La page ne fait que lire : les reprises et les lancements se font dans l'onglet Agents (vue « Passages »), les
// décisions dans leurs files.
// Routes : GET /search/spots (la liste des villes et leurs codes postaux), GET /reviews/summary, GET /passages,
// GET /passages/never-run.

const RECENT_SHOWN = 5;   // les derniers passages montrés dans « Ce qui a tourné »

// Les passages relevés après coup, d'avant les passages : déjà finis, ils ne sont ni à relancer ni à montrer ici.
const PAST_ORIGIN = 'ancien';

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

// ---- Voir une ville ----

// Ouvre la ville choisie dans l'onglet Villes. Deux villes peuvent porter le même nom : l'adresse donne son identifiant.
function openCity(cities, cityId) {
    const city = cities.find(item => String(item.id) === String(cityId));
    if (city) window.location.href = `${window.APP_URLS.supervisionCities}?${placeParams(city)}`;
}

// Au clavier : Entrée ouvre la première ville proposée, comme un clic dessus ; Échap ferme les propositions.
function searchKeys(event) {
    const box = document.getElementById('homeCitySuggestions');
    const first = box.querySelector('.city-suggestion-item[data-ville]');
    if (event.key === 'Escape') box.style.display = 'none';
    if (event.key === 'Enter' && box.style.display === 'block' && first) first.click();
}

// Le champ s'ouvre une fois les villes lues : avant, il répondrait qu'aucune ville ne correspond.
async function loadCities() {
    const { cities } = await supervisionCall('/search/spots');
    const input = document.getElementById('homeCitySearch');
    citySearch({ inputId: 'homeCitySearch', boxId: 'homeCitySuggestions', cityValue: city => city.id,
                 sources: () => ({ cities }), onChoose: ({ ville }) => openCity(cities, ville) });
    input.addEventListener('keydown', searchKeys);
    input.disabled = false;
}

// ---- Ce qu'il y a dans la base ----

// Une carte : un nombre, son nom et, s'il y en a un, un détail. Avec un lien, toute la carte ouvre l'onglet.
function baseCard(count, label, detail, href) {
    const inner = `<strong>${fmtInt(count)}</strong><span>${escapeHtml(label)}</span>`
        + (detail ? `<small class="muted">${escapeHtml(detail)}</small>` : '');
    return href ? `<a class="bilan-total" href="${escapeHtml(href)}">${inner}</a>` : `<div class="bilan-total">${inner}</div>`;
}

// « sur 22 626 · 4 259 masqués »
function hiddenDetail(counts) {
    return `sur ${fmtInt(counts.total)} · ${fmtInt(counts.masques)} masqué${counts.masques > 1 ? 's' : ''}`;
}

// Les services sont ceux des onglets de l'étape 4 (etape4) : un lavoir ou une église n'y ont pas d'onglet, l'accueil
// n'en parle pas. Le détail par type fait donc bien le nombre de la carte. Les randos n'ont pas encore d'onglet : pas de lien.
function renderBase(summary) {
    const urls = window.APP_URLS;
    const { spots } = summary.ville;
    const services = summary.ville.services.etape4;
    document.getElementById('baseCards').innerHTML = [
        baseCard(spots.proposes, 'Spots proposés', hiddenDetail(spots), urls.supervisionAllSpots),
        baseCard(services.affiches, 'Services affichés', hiddenDetail(services), urls.supervisionAllServices),
        baseCard(summary.pepites, 'Pépites d\'actualité', '', urls.supervisionPepites),
        baseCard(summary.randos, 'Randos'),
        baseCard(summary.nombre_villes, 'Villes', '', urls.supervisionCities),
    ].join('');
    document.getElementById('spotCategoryRows').innerHTML = barRows(spots.par_categorie);
    document.getElementById('spotReasonRows').innerHTML = barRows(spots.masques_par_raison);
    document.getElementById('discardedRows').innerHTML = barRows(summary.sans_preuve.ecartes_agent);
    document.getElementById('serviceTypeRows').innerHTML = barRows(services.par_type);
    document.getElementById('seasonalNote').textContent = `Dont ${fmtInt(services.saisonniers)} services saisonniers.`;
    document.getElementById('baseDetails').hidden = false;
}

// ---- À relancer ----

// Le bilan de ce qui est à relancer : une tuile par état, qui mène à l'onglet Agents, vue « Passages », où se font les
// reprises et les lancements. L'accueil n'est qu'un tableau de bord : il compte, il ne lance rien.
// « En cours » compte ce qui tourne, comme le titre de l'onglet Agents. La file n'a pas de tuile : un passage n'y reste
// en général que quelques secondes, et elle se suit dans l'onglet Agents (issue #504).
// Les passages d'avant les passages (origine « ancien ») sont déjà finis : ils ne comptent pas.
function relaunchTiles(passages, neverRun) {
    const waiting = passages.villes_en_attente.filter(passage => passage.origine !== PAST_ORIGIN);
    const count = state => waiting.filter(passage => passage.etat === state).length;
    return [
        { label: 'En échec', n: count('echec') },
        { label: 'En attente de l\'admin', n: count('en_attente') },
        { label: 'En cours', n: passages.en_cours.length },
        { label: 'Jamais lancées', n: neverRun.reduce((total, item) => total + item.mises_a_jour.length, 0) },
    ];
}

function renderRelaunch(passages, neverRun) {
    const link = `${window.APP_URLS.supervisionAgents}?vue=passages`;
    document.getElementById('relaunchTiles').innerHTML = relaunchTiles(passages, neverRun).map(tile => `
        <a class="home-tile${tile.n === 0 ? ' is-zero' : ''}" href="${link}">
            <span class="home-tile__label">${escapeHtml(tile.label)}</span><strong>${tile.n}</strong></a>`).join('');
}

// Une ligne sous « À relancer » sur des supermarchés et des laveries sans preuve, déjà cachés au voyageur : son
// début (title), puis leur nombre par catégorie. Aucun : la ligne reste cachée.
function renderUnprovenNote(noteId, title, parts) {
    const shown = parts.filter(part => part.n > 0);
    const note = document.getElementById(noteId);
    note.textContent = shown.length
        ? `${title} : ${shown.map(part => `${part.label} ${part.n}`).join(' · ')}.`
        : '';
    note.style.display = shown.length ? '' : 'none';
}

// Les lieux sans preuve d'une commune où l'agent n'est pas encore passé (issue #452) attendent un passage, pas une
// décision : ils se comptent avec ce qui reste à faire tourner. Ceux d'une commune qui n'est pas une ville de l'appli
// (issue #458) n'attendent aucun passage, puisqu'on ne peut pas en lancer chez eux : ils se comptent à part, pour
// que le premier nombre ne dise que ce qu'un passage peut encore régler.
function renderWaitingAgent(unproven) {
    renderUnprovenNote('waitingAgentNote',
        'En attente d\'un passage de l\'agent (cachés au voyageur d\'ici là)', unproven.en_attente);
    renderUnprovenNote('outsideAppNote',
        'Hors des villes de l\'appli, aucun passage possible (laissés cachés au voyageur)', unproven.hors_villes);
}

// ---- À décider ----

// Les tuiles de toute la base (supervision_tuiles.js). Les randos n'y viennent que s'il y en a à décider.
function renderDecide(summary) {
    const hasRandos = summary.a_decider.some(tile => RANDO_TILES.includes(tile.key) && tile.n > 0);
    const tiles = hasRandos ? summary.a_decider : summary.a_decider.filter(tile => !RANDO_TILES.includes(tile.key));
    document.getElementById('decideGroups').innerHTML = decideGroups(tiles);
    document.getElementById('reviewsCount').textContent =
        summary.total === 0 ? 'Rien à trancher' : `${summary.total} décision${summary.total > 1 ? 's' : ''} en attente au total`;
}

// ---- Ce qui a tourné ----

// Dit si un coût est à payer, avec les mots de l'onglet Agents. Un appel par l'abonnement Claude est déjà compris dedans ;
// un passage peut mêler les deux. `nature` est le texte du serveur (llm_calls_service.cost_nature), qui garde ses
// propres mots : « dépense réelle », « en partie réelle… », ou celui de l'abonnement.
function natureLabel(nature) {
    if (nature === 'dépense réelle') return 'à payer';
    if (nature && nature.startsWith('en partie')) return 'en partie à payer, en partie compris dans l\'abonnement';
    return 'compris dans l\'abonnement';
}

// Le coût d'un passage : « gratuit » quand il n'a appelé aucun agent (une chaîne gratuite, ou la seule source des
// spots dans la chaîne des spots, payante pour ses autres parties), sinon le coût estimé en euros, avec ce qu'il vaut
// (issue #364). Ses tokens se lisent dans l'onglet Agents, vue « Coûts ».
function passageCost(passage) {
    if (!passage.payant || passage.appels === 0) return '<span class="home-free">gratuit</span>';
    return `${formatEuros(passage.cout_eur)} <small class="muted">(${natureLabel(passage.nature_du_cout)})</small>`;
}

// Ce qu'a fait un passage : ses parties (« Source des spots »), sinon le nom de sa chaîne.
function passageParts(passage) {
    const parts = passage.categories.map(part => part.libelle);
    return parts.length ? parts.join(', ') : passage.libelle_chaine;
}

function recentRow(passage) {
    return `<tr>
        <td class="home-table__when">${formatWhen(passage.debut || passage.demande_le)}</td>
        <td>${escapeHtml(passageParts(passage))} · ${escapeHtml(passage.ville ? passage.ville.nom : '')}</td>
        <td>${stateTag(passage.etat)}</td>
        <td>${passage.appels}</td>
        <td>${passageCost(passage)}</td>
    </tr>`;
}

function renderRecent(passages) {
    const recent = passages.derniers.filter(passage => passage.origine !== PAST_ORIGIN).slice(0, RECENT_SHOWN);
    document.getElementById('recentRows').innerHTML = recent.length
        ? recent.map(recentRow).join('') : '<tr><td colspan="5" class="muted">Aucun passage pour l\'instant.</td></tr>';
}

// ---- Chargement ----

// Les chiffres de la base demandent plus de deux secondes ; les passages arrivent avant et n'attendent pas.
async function loadSummary() {
    const summary = await supervisionCall('/reviews/summary');
    renderBase(summary);
    renderWaitingAgent(summary.sans_preuve);
    renderDecide(summary);
}

async function loadPassages() {
    const [passages, neverRun] = await Promise.all([
        supervisionCall('/passages?limite=20'), supervisionCall('/passages/never-run')]);
    renderRelaunch(passages, neverRun);
    renderRecent(passages);
}

// Lance une lecture. Si elle échoue, le message dit pourquoi en haut de la page, et ses blocs ne restent pas sur « Lecture… ».
async function loadBlocks(read, blockIds) {
    try {
        await read();
    } catch (error) {
        showMessage(error.message);
        for (const id of blockIds) {
            const failed = 'Lecture impossible.';
            document.getElementById(id).innerHTML = id === 'recentRows'
                ? `<tr><td colspan="5" class="muted">${failed}</td></tr>` : `<p class="muted">${failed}</p>`;
        }
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    loadBlocks(loadCities, []);
    loadBlocks(loadPassages, ['relaunchTiles', 'recentRows']);
    loadBlocks(loadSummary, ['baseCards', 'decideGroups']);
});
