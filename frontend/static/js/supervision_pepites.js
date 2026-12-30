// Supervision (admin) : l'onglet Pépites. Une liste compacte de ce que Vany a trouvé, une ligne par pépite, les dernières
// trouvées en premier ; un clic ouvre la pépite. La page sert à consulter : elle ne modifie rien.
// Les règles (la ville d'une pépite, ce qui est terminé, ce qui est à revérifier) sont côté API :
// GET /search/pepites (services/supervision/pepites_search.py).

let currentPage = 1;      // la page de la liste, 50 pépites par page
let openId = null;        // la pépite ouverte
let lastData = null;      // la dernière réponse de l'API, pour redessiner la liste sans la redemander

function filterQuery() {
    const filters = {
        ville: document.getElementById('filterCity').value,
        commune: document.getElementById('filterTown').value,
        categorie: document.getElementById('filterCategory').value,
        etat: document.getElementById('filterState').value,
        nom: document.getElementById('filterName').value.trim(),
        page: currentPage,
    };
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => { if (value) params.set(key, value); });
    return params.toString();
}

// ---- Les menus ----

// Remplit un menu avec ses choix et leurs nombres, « Marché (35) », en gardant celui qui est choisi.
function fillMenu(selectId, choices) {
    const select = document.getElementById(selectId);
    const chosen = select.value;
    select.innerHTML = choices.map(choice =>
        `<option value="${escapeHtml(choice.cle)}">${escapeHtml(choice.label)} (${choice.n})</option>`).join('');
    select.value = chosen;
}

function renderMenus(data) {
    const total = data.categories.reduce((sum, category) => sum + category.n, 0);
    fillMenu('filterCategory', [{ cle: '', label: 'Toutes', n: total }, ...data.categories]);
    fillMenu('filterState', data.etats);
}

// ---- La liste et la pépite ouverte ----

// Les étiquettes d'une pépite que le voyageur ne voit pas : elle est terminée, ou Vany doit d'abord la revérifier.
function stateBadge(card) {
    if (card.terminee_le) return `<span class="status-badge services-tag--red">Terminée le ${escapeHtml(card.terminee_le)}</span>`;
    return card.a_reverifier ? '<span class="status-badge services-tag--warn">À revérifier</span>' : '';
}

// Une ligne de la pépite ouverte : une icône, puis le texte (déjà protégé par escapeHtml).
function sheetLine(icon, html) {
    return `<p class="fiche-preview__line"><i class="fas ${icon}" aria-hidden="true"></i> ${html}</p>`;
}

function sourcesHtml(sources) {
    if (!sources.length) return 'Aucune source enregistrée';
    // Une source vient du web, par l'agent : un lien qui n'est pas en http ou https s'affiche en texte, sans clic possible.
    // title : l'adresse complète, au passage de la souris, pour distinguer deux pages d'un même site.
    const links = sources.map(source => safeLink(source.url)
        ? `<a href="${safeLink(source.url)}" title="${escapeHtml(source.url)}" target="_blank" rel="noopener">${escapeHtml(source.site)} ↗</a>`
        : escapeHtml(source.url));
    return `${links.length > 1 ? 'Sources' : 'Source'} : ${links.join(' · ')}`;
}

function sheetHtml(card) {
    const when = [card.dates || 'Pas de date précise', card.horaires, card.tarif].filter(Boolean).join(' · ');
    const where = [card.lieu, `position ${card.position_precise ? 'précise' : 'approximative'}`].filter(Boolean).join(' · ');
    const verified = `Vérifiée le ${card.verifiee_le}`
        + (card.a_reverifier ? ', il y a plus de 30 jours : Vany ne la propose plus avant de l\'avoir revérifiée' : '');
    const [latitude, longitude] = card.position;
    return `
        <div class="edit-open">
            <div class="fiche-preview" style="max-width:720px;">
                <div class="spot-tags">
                    <span class="spot-type">${escapeHtml(card.categorie)}</span>
                    ${card.position_precise ? '' : '<span class="status-badge services-tag--warn">Position approximative</span>'}
                </div>
                <h4>${escapeHtml(card.nom)}</h4>
                <p class="fiche-preview__text">${escapeHtml(card.description || 'Pas de description')}</p>
                ${sheetLine('fa-calendar', escapeHtml(when))}
                ${sheetLine('fa-location-dot', escapeHtml(where))}
                ${sheetLine('fa-check', escapeHtml(verified))}
                ${sheetLine('fa-link', sourcesHtml(card.sources))}
                <div class="fiche-preview__links">
                    <a class="btn btn--outline btn--sm" href="https://www.google.com/maps/search/?api=1&query=${latitude},${longitude}" target="_blank" rel="noopener">Voir sur Google Maps ↗</a>
                </div>
            </div>
        </div>`;
}

function pepiteRow(card) {
    const isOpen = openId === card.id;
    return `
        <button type="button" class="edit-row edit-row--wrap ${isOpen ? 'is-open' : ''}" aria-expanded="${isOpen}" onclick="togglePepite(${card.id})">
            <span class="edit-row__name">${escapeHtml(card.nom)}</span>
            ${ficheId('pepite', card.id)}
            <span class="spot-type">${escapeHtml(card.categorie)}</span>
            ${stateBadge(card)}
            <span class="edit-row__place">${escapeHtml(card.commune)}</span>
            <i class="fas fa-chevron-${isOpen ? 'up' : 'down'}" aria-hidden="true"></i>
        </button>
        ${isOpen ? sheetHtml(card) : ''}`;
}

function renderCards() {
    const list = document.getElementById('cardsList');
    list.className = lastData.cards.length ? 'edit-list' : '';   // sans pépite, le cadre vide resterait visible
    list.innerHTML = lastData.cards.map(pepiteRow).join('');
}

// Ouvre une pépite, ou la ferme si elle l'était déjà. Une seule est ouverte à la fois.
function togglePepite(id) {
    openId = openId === id ? null : id;
    renderCards();
}

// ---- Les pages de la liste ----

function pagesHtml(data) {
    const button = (page, label) => `<button type="button" class="btn btn--outline btn--sm" onclick="goToPage(${page})">${label}</button>`;
    const previous = data.page > 1 ? button(data.page - 1, '← Précédente') : '';
    const next = data.page < data.pages ? button(data.page + 1, 'Suivante →') : '';
    return `${previous} Page ${data.page} sur ${data.pages} (${plural(data.total, 'pépite')}) ${next}`;
}

async function goToPage(page) {
    currentPage = page;
    await showList();
    window.scrollTo({ top: 0 });
}

// ---- Le chargement ----

function render(data) {
    lastData = data;
    renderMenus(data);
    renderCards();
    document.getElementById('orderNote').style.display = data.cards.length ? '' : 'none';
    document.getElementById('emptyNote').style.display = data.cards.length ? 'none' : '';
    const more = document.getElementById('moreNote');
    more.innerHTML = pagesHtml(data);
    more.style.display = data.pages > 1 ? '' : 'none';
    const count = document.getElementById('reviewsCount');
    count.textContent = plural(data.total, 'pépite');
    count.style.display = '';
}

// Après une erreur, rien de la ville précédente ne reste à l'écran : ni liste, ni pépite ouverte, ni nombre.
function clearResults() {
    openId = null;
    const list = document.getElementById('cardsList');
    list.innerHTML = '';
    list.className = '';
    ['orderNote', 'emptyNote', 'moreNote', 'reviewsCount'].forEach(id => { document.getElementById(id).style.display = 'none'; });
    hideMenuNumbers('filterCategory');
    hideMenuNumbers('filterState');
}

// Lit la page demandée et l'affiche, toutes les pépites fermées. Une réponse en retard est ignorée (latestCall).
async function showList() {
    showMessage('');
    openId = null;
    try {
        const data = await latestCall(`/search/pepites?${filterQuery()}`);
        if (data) render(data);
    } catch (error) {
        clearResults();
        showMessage(error.message);
    }
}

// Une nouvelle recherche repart de la première page. Appelée aussi par supervision_common.js (ville, nom).
function load() {
    currentPage = 1;
    return showList();
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    // Une ville venue d'un lien (la carte « Pépites » de l'onglet Villes, le menu) : la liste s'ouvre déjà filtrée.
    placeFromUrl();
    citySearch({
        inputId: 'filterCitySearch', boxId: 'filterCitySuggestions', cityValue: city => city.id,
        sources: () => ({ cities: lastData ? lastData.cities : [], towns: lastData ? lastData.towns : [] }),
        onChoose: chooseCity,
    });
    ['filterCategory', 'filterState'].forEach(id => document.getElementById(id).addEventListener('change', load));
    searchOnNameInput();
    load();
});
