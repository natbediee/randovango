// Supervision (admin) : l'accueil, un tableau de bord. En arrivant, l'admin voit ce qui est à faire : combien de
// passages sont à relancer, ce qui attend une décision, et ce qui a tourné. La page ne fait que lire : les reprises et
// les lancements se font dans l'onglet Agents (vue « Passages »), les décisions dans leurs files.
// Routes : GET /passages, GET /passages/never-run, GET /reviews/summary?listes=false.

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

// Une tuile : son libellé, son nombre, le détail du nombre s'il y en a un, et le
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

// Ce que vaut un coût, en mots courts : l'abonnement ne paie pas à l'appel, son coût n'est qu'un équivalent API.
// L'API donne « dépense réelle », l'abonnement « équivalent API, abonnement », un mélange « en partie… » (#275).
function natureLabel(nature) {
    if (nature === 'dépense réelle') return 'facturé';
    if (nature && nature.startsWith('en partie')) return 'en partie facturé, en partie équivalent API';
    return 'équivalent API, non facturé';
}

// Le coût d'un passage : « gratuit » quand il n'a appelé aucun agent (une chaîne gratuite, ou la seule source des
// spots dans la chaîne des spots, payante pour ses autres parties), sinon le coût estimé en euros, avec ce qu'il vaut
// (issue #364). Ses tokens se lisent dans l'onglet Agents, vue « Ce qu'ils ont coûté ».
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

// ---- Chargement ----

// Lit les trois routes en même temps, puis dessine les trois blocs.
async function load() {
    try {
        showMessage('');
        const [passages, neverRun, summary] = await Promise.all([
            supervisionCall('/passages?limite=20'),
            supervisionCall('/passages/never-run'),
            supervisionCall('/reviews/summary?listes=false'),
        ]);
        renderRelaunch(passages, neverRun);
        renderWaitingAgent(summary.sans_preuve);
        renderDecide(summary);
        renderRecent(passages);
    } catch (error) {
        showMessage(error.message);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    load();
});
