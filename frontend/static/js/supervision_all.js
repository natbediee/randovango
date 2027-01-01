// Supervision, « Tous les spots » et « Tous les services » (admin) : retrouver un spot ou un service vu dans l'appli et le
// corriger, même sans signal à relire (services/supervision/services_edit.py, services/supervision/spots_edit.py).
// Une liste compacte, une ligne par lieu ; un clic ouvre sa fiche complète (supervision_fiche.js pour les services).
// Chaque correction est une décision tracée : un message propose de l'annuler, et « Décisions passées » la retrouve. Pour les
// spots, « Corrigé récemment » le fait encore.
// La sécurité est côté API : tout ce qui est tapé y est contrôlé.

const OPENINGS = [['toute_annee', "Toute l'année"], ['periode', 'Sur une période'], ['saison', 'Saisonnier, dates inconnues'],
                  ['inconnue', 'Inconnue']];

// Ce que montre la page : 'services' ou 'spots', écrit par la route dans la page (supervision_all.html).
const mode = document.getElementById('allPlaces').dataset.section;
let currentPage = 1;       // la page de la liste des services (une catégorie seule en donne beaucoup)
let openId = null;        // le lieu ou le spot dont la fiche est ouverte
// Le numéro du service ou du spot demandé par un lien de « Décisions passées » (?numero=…) : la liste ne montre que lui, déjà ouvert,
// jusqu'à la première recherche faite sur la page.
let askedId = null;
let lastData = null;
let allCities = [];       // les villes de l'étape 1, pour la recherche de ville (supervision_ville.js)
let allTowns = [];        // les communes des adresses qui ne sont pas des villes de l'étape 1 : {nom, codes}

function filters() {
    const values = { ville: document.getElementById('filterCity').value, commune: document.getElementById('filterTown').value,
                     nom: document.getElementById('filterName').value.trim() };
    if (mode === 'services') {
        values.service = document.getElementById('filterService').value;
        values.type = document.getElementById('filterType').value;
    }
    return values;
}

function filterQuery() {
    const params = new URLSearchParams();
    if (askedId) params.set('numero', askedId);
    Object.entries(filters()).forEach(([key, value]) => { if (value) params.set(key, value); });
    if (mode === 'services' && currentPage > 1) params.set('page', currentPage);
    return params.toString();
}

// Va à une autre page de la liste des services (boutons sous la liste) ; la fiche ouverte se ferme.
function goToPage(page) {
    currentPage = page;
    load(false);
    document.getElementById('cardsList').scrollIntoView({ block: 'start' });
}

// Sous la liste : où on en est, et les boutons pour changer de page. Les spots ne viennent pas en pages : la liste
// dit seulement combien sont cachés.
function pagesHtml(data) {
    if (!data.pages) {
        return `${data.cards.length} affichés sur ${data.total} : précise le nom pour voir les autres.`;
    }
    const previous = data.page > 1 ? `<button class="btn btn--outline btn--sm" onclick="goToPage(${data.page - 1})">← Précédente</button>` : '';
    const next = data.page < data.pages ? `<button class="btn btn--outline btn--sm" onclick="goToPage(${data.page + 1})">Suivante →</button>` : '';
    return `${previous} Page ${data.page} sur ${data.pages} (${data.total} services) ${next}`;
}

// --- Services ---

function placeRow(card) {
    const tab = (SERVICE_TABS.find(([key]) => key === card.onglet) || [, card.onglet])[1];
    return `
        <button type="button" class="edit-row ${openId === card.poi_id ? 'is-open' : ''}" aria-expanded="${openId === card.poi_id}"
                onclick="togglePlace(${card.poi_id})">
            <span class="edit-row__name">${escapeHtml(card.nom)}</span>
            ${ficheId('poi', card.poi_id)}
            <span class="spot-type">${escapeHtml(card.service || tab)}</span>
            ${card.masque ? '<span class="status-badge services-tag--red">Masqué</span>' : ''}
            ${card.statut_saison ? '<span class="status-badge services-tag--teal">Saisonnier</span>' : ''}
            <span class="edit-row__place">${escapeHtml(card.commune || card.adresse)}</span>
            <i class="fas fa-chevron-${openId === card.poi_id ? 'up' : 'down'}" aria-hidden="true"></i>
        </button>
        ${openId === card.poi_id ? `<div class="edit-open" id="openSheet"><p class="muted">Chargement de la fiche…</p></div>` : ''}`;
}

function sheetBlock(view) {
    const key = `edit-${view.poi_id}`;
    return `
        ${view.masque_pourquoi ? ficheMaskedBanner(view) : ''}
        ${ficheHtml(view, key)}
        <div class="fiche-actions">
            <button class="btn btn--primary" onclick="saveSheet(${view.poi_id})">Enregistrer</button>
            <button class="btn btn--outline" onclick="togglePlace(${view.poi_id})">Fermer</button>
            <span class="fiche-actions__spacer"></span>
            ${view.masque ? `<button class="btn btn--outline" onclick="decidePlace(${view.poi_id}, 'garder')">Remettre le lieu</button>`
                          : `<button class="btn review-card__btn-remove" onclick="decidePlace(${view.poi_id}, 'retirer')">Retirer le lieu</button>`}
        </div>`;
}

async function showSheet(poiId) {
    const box = document.getElementById('openSheet');
    if (!box) return;
    try {
        box.innerHTML = sheetBlock(await supervisionCall(`/services/${poiId}`));
    } catch (error) {
        box.innerHTML = `<p class="supervision-msg">${escapeHtml(error.message)}</p>`;
    }
    showOpenPlace();
}

// Amène le service ou le spot ouvert en haut de l'écran, à l'ouverture et après chaque geste : dans une longue liste, en ouvrir
// un replie le précédent, et celui qu'on vient d'ouvrir pouvait se retrouver hors de l'écran.
function showOpenPlace() {
    const row = document.querySelector('.edit-row.is-open');
    if (row) row.scrollIntoView({ block: 'start' });
}

function togglePlace(poiId) {
    openId = openId === poiId ? null : poiId;
    renderCards(lastData);
    if (openId) showSheet(openId);
}

async function saveSheet(poiId) {
    const key = `edit-${poiId}`;
    const changes = ficheChanges(key);
    if (!Object.keys(changes).length) {
        showMessage('Rien n\'a changé sur cette fiche.');
        return;
    }
    // La liste et la fiche ouverte se rechargent ensuite : elles montrent ce que voit maintenant le voyageur. Si seul ce
    // rechargement échoue, la page se vide, et decisionGesture dit que la correction est bien enregistrée.
    await decisionGesture(`/services/${poiId}`, { method: 'PUT', body: JSON.stringify({ changes, note: ficheNote(key) }) });
}

// « Retirer le lieu » ou « Remettre le lieu » : une décision sur le service, sans file (elle vient de « Tous les services »).
// La liste et la fiche ouverte se rechargent ensuite (refresh).
function decidePlace(poiId, action) {
    const key = `edit-${poiId}`;
    return postDecision({ objet: 'service', objet_ids: [poiId], decision: action,
                          note: ficheElement(key) ? ficheNote(key) : '' });
}

function renderServiceFilters(data) {
    // Avant toute recherche, les nombres ne sont pas connus : le menu montre les catégories sans nombre.
    const chosen = renderCategoryMenu(data.service_counts, data.searched);
    const typeSelect = document.getElementById('filterType');
    const chosenType = typeSelect.value;
    const byType = data.type_counts || {};
    const types = Object.keys(byType).sort((a, b) => byType[b] - byType[a] || a.localeCompare(b));
    const typeLabel = document.getElementById('filterTypeLabel');
    if (chosen && (types.length > 1 || chosenType)) {
        const inTab = Object.values(byType).reduce((sum, count) => sum + count, 0);
        typeSelect.innerHTML = `<option value="">Tous (${inTab})</option>` + types.map(name =>
            `<option value="${escapeHtml(name)}" ${name === chosenType ? 'selected' : ''}>${escapeHtml(name || 'Sans type')} (${byType[name]})</option>`).join('');
        typeLabel.style.display = '';
    } else {
        typeSelect.innerHTML = '<option value="">Tous</option>';
        typeLabel.style.display = 'none';
    }
}

// --- Spots ---

function spotRow(card) {
    const badge = card.statut === 'retire' || card.statut === 'propose' ? 'red' : card.statut === 'garde' ? 'teal' : 'warn';
    return `
        <button type="button" class="edit-row ${openId === card.spot_id ? 'is-open' : ''}" aria-expanded="${openId === card.spot_id}"
                onclick="toggleSpot(${card.spot_id})">
            <span class="edit-row__name">${escapeHtml(card.nom)}</span>
            ${ficheId('spot', card.spot_id)}
            ${card.type ? `<span class="spot-type">${escapeHtml(card.type)}</span>` : ''}
            <span class="status-badge services-tag--${badge}">${escapeHtml(card.statut_label)}</span>
            <i class="fas fa-chevron-${openId === card.spot_id ? 'up' : 'down'}" aria-hidden="true" style="margin-left:auto;"></i>
        </button>
        ${openId === card.spot_id ? `<div class="edit-open">${spotSheet(card)}</div>` : ''}`;
}

function openingLabel(opening) {
    if (opening.statut === 'toute_annee') return "Ouvert toute l'année";
    if (opening.statut === 'periode') return `Ouvert du ${opening.debut} au ${opening.fin}`;
    if (opening.statut === 'saison') return "Saisonnier, vérifie l'ouverture";
    return '';
}

// À gauche ce que voit le voyageur à l'étape 3, à droite ce qui se corrige : garder ou retirer, l'« À savoir », l'ouverture.
function spotSheet(card) {
    const opening = card.ouverture;
    const options = OPENINGS.map(([key, label]) =>
        `<option value="${key}" ${key === opening.statut ? 'selected' : ''}>${label}</option>`).join('');
    const lines = card.a_savoir ? card.a_savoir.split('\n').filter(Boolean) : [];
    const link = safeLink(card.url);
    const decided = card.decision_id
        ? `<p class="muted">Décision en vigueur : <strong>${card.decision === 'retirer' ? 'retiré' : 'gardé'}</strong>
             ${card.par_regle ? "par la règle (l'agent était sûr)" : ''}
             · <a href="#" onclick="cancelDecision(${card.decision_id}); return false;">annuler</a>
             · <a href="#" onclick="correctText(${card.spot_id}, ${card.decision_id}); return false;">corriger seulement le texte</a></p>`
        : '';
    return `
        <div class="fiche" data-spot="${card.spot_id}">
            <div class="fiche__preview">
                <p class="fiche__caption"><span>Ce que voit le voyageur à l'étape 3 ${ficheId('spot', card.spot_id)}</span></p>
                <div class="fiche-preview">
                    <div class="spot-tags">
                        ${card.type ? `<span class="spot-type">${escapeHtml(card.type)}</span>` : ''}
                        ${card.verifie ? '<span class="status-badge services-tag--teal">Vérifié</span>' : ''}
                        ${card.statut === 'retire' || card.statut === 'propose' ? '<span class="status-badge services-tag--red">Masqué : le voyageur ne le voit pas</span>' : ''}
                        ${card.nuit_interdite ? '<span class="status-badge services-tag--red">Nuit interdite</span>' : ''}
                    </div>
                    <h4>${escapeHtml(card.nom)}</h4>
                    ${lines.length ? `<p class="fiche-preview__line"><strong>À savoir :</strong></p><ul>${lines.map(line => `<li>${escapeHtml(line)}</li>`).join('')}</ul>` : ''}
                    ${openingLabel(opening) ? `<p class="fiche-preview__line"><i class="fas fa-sun"></i> ${escapeHtml(openingLabel(opening))}</p>` : ''}
                    <div class="fiche-preview__links">
                        ${link ? `<a class="btn btn--outline btn--sm" href="${link}" target="_blank" rel="noopener">Fiche du spot ↗</a>` : ''}
                        <a class="btn btn--outline btn--sm" href="https://www.google.com/maps/search/?api=1&query=${card.position[0]},${card.position[1]}" target="_blank" rel="noopener">Voir sur Google Maps ↗</a>
                    </div>
                </div>
                <p class="muted" style="font-size:13px; margin-top:6px;">Ouverture lue sur la fiche : ${escapeHtml(opening.texte || 'rien')}</p>
            </div>
            <div class="fiche__form">
                ${decided}
                <label class="label">À savoir (une phrase par ligne, vide s'il n'y a rien à signaler)
                    <textarea class="spot-text" rows="4">${escapeHtml(card.a_savoir)}</textarea>
                </label>
                <div class="fiche__pair">
                    <label class="label">Ouverture
                        <select class="spot-opening">${options}</select>
                    </label>
                    <span></span>
                    <label class="label">Du (JJ/MM)
                        <input type="text" class="spot-start" maxlength="5" placeholder="01/04" value="${escapeHtml(opening.debut)}">
                    </label>
                    <label class="label">Au (JJ/MM)
                        <input type="text" class="spot-end" maxlength="5" placeholder="31/10" value="${escapeHtml(opening.fin)}">
                    </label>
                </div>
                <label class="label" style="flex-direction:row; align-items:center; gap:6px;"><input type="checkbox" class="spot-convention" style="width:auto; height:auto;"> Dates choisies par moi, la fiche ne les donne pas</label>
                <div>
                    <button class="btn btn--outline btn--sm" onclick="decideOpening(${card.spot_id})">Fixer l'ouverture</button>
                    ${opening.decision_id ? `<a href="#" onclick="cancelDecision(${opening.decision_id}); return false;">annuler l'ouverture fixée</a>` : ''}
                </div>
                <label class="label">Note (facultative)
                    <input type="text" class="spot-note" maxlength="255" placeholder="Vu sur place le 3 novembre">
                </label>
            </div>
        </div>
        <div class="fiche-actions">
            <button class="btn btn--primary" onclick="decideSpot(${card.spot_id}, 'garder')">Garder (vérifié)</button>
            <button class="btn btn--outline" onclick="toggleSpot(${card.spot_id})">Fermer</button>
            <span class="fiche-actions__spacer"></span>
            <button class="btn review-card__btn-remove" onclick="decideSpot(${card.spot_id}, 'retirer')">Retirer le spot</button>
        </div>`;
}

function toggleSpot(spotId) {
    openId = openId === spotId ? null : spotId;
    renderCards(lastData);
    showOpenPlace();
}

function spotElement(spotId) {
    return document.querySelector(`[data-spot="${spotId}"]`);
}

function decideSpot(spotId, decision) {
    const card = spotElement(spotId);
    const text = card.querySelector('.spot-text');
    // Le texte n'est envoyé que s'il a été touché : sinon celui de l'agent reste.
    return postDecision({ objet: 'spot', objet_id: spotId, decision, note: card.querySelector('.spot-note').value,
                          a_savoir: text.value !== text.defaultValue ? text.value : null });
}

// Le texte du spot ouvert, enregistré sur sa décision (saveTextCorrection de supervision_common.js).
function correctText(spotId, decisionId) {
    return saveTextCorrection(decisionId, spotElement(spotId).querySelector('.spot-text').value);
}

function decideOpening(spotId) {
    const card = spotElement(spotId);
    return postDecision({ objet: 'ouverture', objet_id: spotId, statut: card.querySelector('.spot-opening').value,
                          debut: card.querySelector('.spot-start').value, fin: card.querySelector('.spot-end').value,
                          convention: card.querySelector('.spot-convention').checked,
                          note: card.querySelector('.spot-note').value });
}

// --- Commun ---

function renderCards(data) {
    if (!data) return;
    const list = document.getElementById('cardsList');
    list.className = data.cards.length ? 'edit-list' : '';
    list.innerHTML = data.cards.map(card => mode === 'services' ? placeRow(card) : spotRow(card)).join('');
}

function render(data) {
    lastData = data;
    allCities = data.cities;
    allTowns = data.towns || [];
    if (mode === 'services') renderServiceFilters(data);

    renderCards(data);
    const empty = document.getElementById('emptyNote');
    empty.textContent = data.searched ? 'Aucun lieu ne correspond.'
        : mode === 'services' ? 'Choisis une ville, une catégorie, ou tape au moins deux lettres du nom.'
        : 'Choisis une ville, ou tape au moins deux lettres du nom.';
    empty.style.display = data.cards.length ? 'none' : '';
    const more = document.getElementById('moreNote');
    more.innerHTML = pagesHtml(data);
    more.style.display = data.total > data.cards.length ? '' : 'none';
    document.getElementById('reviewsCount').style.display = '';
    document.getElementById('reviewsCount').textContent = data.searched ? `${data.total} trouvé${data.total > 1 ? 's' : ''}` : '';

    if (mode === 'spots') renderRecent(data.recent);
}

// « Corrigé récemment », sous la liste des spots.
function renderRecent(recent) {
    document.getElementById('recentSection').style.display = recent.length ? '' : 'none';
    document.getElementById('recentList').innerHTML = recent.map(decision => {
        return `<p>${escapeHtml(decision.nom)} : <strong>${escapeHtml(decision.action)}</strong>
           ${decision.champs ? `(${escapeHtml(decision.champs)})` : ''}
           ${decision.note ? `· « ${escapeHtml(decision.note)} »` : ''} · ${escapeHtml(decision.par)}, le ${escapeHtml(decision.le)}
           · <a href="#" onclick="cancelDecision(${decision.id}); return false;">annuler</a></p>`;
    }).join('');
}

// Redessine la liste avec la recherche affichée, sans fermer la fiche ouverte : après une annulation
// (cancelDecision de supervision_common.js), elle montre ce que voit maintenant le voyageur.
// Une erreur vide d'abord la page, puis remonte à l'appelant, qui affiche son message.
async function refresh() {
    try {
        const data = await latestCall(`/search/${mode}?${filterQuery()}`);
        if (!data) return;
        render(data);
        if (mode === 'services' && openId) showSheet(openId);
        else showOpenPlace();
    } catch (error) {
        clearResults();
        throw error;
    }
}

// Vide la page de tout ce qui venait de la ville précédente : la liste, la fiche ouverte (elle est dans la liste), les
// pages et les nombres. Sans cela, après une erreur, on corrigerait un service ou un spot en se croyant dans la ville
// qu'on vient de choisir. « Corrigé récemment » reste : il vaut pour toutes les villes.
function clearResults() {
    openId = null;
    lastData = null;
    const list = document.getElementById('cardsList');
    list.innerHTML = '';
    list.className = '';   // sans quoi le cadre de la liste vide resterait visible, comme un trait
    document.getElementById('emptyNote').style.display = 'none';
    document.getElementById('moreNote').style.display = 'none';
    document.getElementById('reviewsCount').style.display = 'none';
    if (mode === 'services') {
        hideMenuNumbers('filterService');
        hideMenuNumbers('filterType');
    }
}

// Une nouvelle recherche : la fiche ouverte se ferme, et la liste repart de sa première page (sauf quand on change
// de page : newSearch vaut alors false).
async function load(newSearch = true) {
    try {
        showMessage('');
        openId = null;
        askedId = null;
        if (newSearch !== false) currentPage = 1;
        await refresh();
    } catch (error) {
        showMessage(error.message);
    }
}

// Ouvre le service ou le spot demandé par un lien de « Décisions passées ».
async function openAsked(placeId) {
    askedId = placeId;
    openId = placeId;
    try {
        await refresh();
    } catch (error) {
        showMessage(error.message);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    // Une ville venue d'un lien (le bouton « À trancher », Villes, Agents) : la recherche part déjà filtrée.
    placeFromUrl();
    // Les communes hors de l'appli ne sont proposées que pour les services : l'API n'en donne pas la liste pour les spots.
    citySearch({
        inputId: 'filterCitySearch', boxId: 'filterCitySuggestions', cityValue: city => city.id,
        sources: () => ({ cities: allCities, towns: allTowns }), onChoose: chooseCity,
    });
    if (mode === 'services') {
        // Une catégorie venue d'un lien (?service=eau, l'onglet Villes) : le menu est rempli sans attendre l'API, pour la choisir.
        renderCategoryMenu(null, false);
        document.getElementById('filterService').value = new URLSearchParams(window.location.search).get('service') || '';
        document.getElementById('filterService').addEventListener('change', () => {
            document.getElementById('filterType').innerHTML = '<option value="">Tous</option>';
            load();
        });
        document.getElementById('filterType').addEventListener('change', load);
    }
    searchOnNameInput();
    const numero = Number(new URLSearchParams(window.location.search).get('numero'));
    if (numero) openAsked(numero);
    else load();
});
