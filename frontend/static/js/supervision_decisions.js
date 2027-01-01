// Supervision, « Décisions passées » (admin) : relire ce qui a été décidé sur les services ou sur les spots, filtrer,
// et annuler. La liste vient de l'API (services/supervision/past_decisions.py et past_spot_decisions.py), par pages de 50, la plus récente d'abord.
// La sécurité est côté API : elle refuse tout compte qui n'est pas admin.

// Ce que montre la page : 'services' ou 'spots', écrit par la route dans la page (supervision_decisions.html).
const section = document.getElementById('pastDecisions').dataset.section;
let currentPage = 1;
let allCities = [];       // les villes de l'étape 1, pour la recherche de ville (supervision_ville.js)
let allTowns = [];        // les communes des adresses qui ne sont pas des villes de l'étape 1

// Les filtres choisis, en paramètres d'adresse ; un filtre vide n'est pas envoyé.
function filterQuery() {
    const values = {
        ville: document.getElementById('filterCity').value, commune: document.getElementById('filterTown').value,
        periode: document.getElementById('filterPeriod').value, auteur: document.getElementById('filterAuthor').value,
        decision: document.getElementById('filterDecision').value,
        nom: document.getElementById('filterName').value.trim(),
    };
    const params = new URLSearchParams({ objet: section, page: currentPage });
    Object.entries(values).forEach(([key, value]) => { if (value) params.set(key, value); });
    return params.toString();
}

// « Annuler », seulement sur la dernière décision d'un service ou d'un spot : annuler une plus ancienne effacerait la plus récente
// (l'API la refuse aussi).
function cancelCell(decision) {
    if (!decision.annulable) return '<small class="muted">Annule d\'abord la plus récente</small>';
    return `<button type="button" class="btn btn--outline btn--sm" aria-label="Annuler : ${escapeHtml(decision.nom)}, ${escapeHtml(decision.decision)}"
                    onclick="cancelRow(this, ${decision.id})">Annuler</button>`;
}

// Le texte d'ouverture d'un spot a changé depuis que ses dates ont été fixées : elles sont à relire.
function changedTextNote(change) {
    if (!change) return '';
    return `<span class="past-note"><strong>À relire : le texte d'ouverture du spot a changé</strong>,
        « ${escapeHtml(change.avant || 'rien')} » devenu « ${escapeHtml(change.maintenant || 'rien')} »</span>`;
}

function decisionLine(decision) {
    const all = section === 'spots' ? window.APP_URLS.supervisionAllSpots : window.APP_URLS.supervisionAllServices;
    const sheet = `${all}?numero=${decision.objet_id}`;
    const place = [decision.service, decision.commune].filter(Boolean).join(' · ');
    return `
        <tr>
            <td class="past-when">${escapeHtml(fmtMoment(decision.le))}</td>
            <td><a href="${escapeHtml(sheet)}">${escapeHtml(decision.nom || 'Sans nom')}</a> <small class="muted">${escapeHtml(place)}</small></td>
            <td><span class="past-what">${escapeHtml(decision.decision)}</span>${decision.champs ? ` (${escapeHtml(decision.champs)})` : ''}
                ${decision.note ? `<span class="past-note">« ${escapeHtml(decision.note)} »</span>` : ''}
                ${changedTextNote(decision.texte_change)}</td>
            <td>${escapeHtml(decision.par)}</td>
            <td>${cancelCell(decision)}</td>
        </tr>`;
}

// Le bouton se bloque pendant l'annulation : un double clic ne l'envoie qu'une fois.
async function cancelRow(button, decisionId) {
    button.disabled = true;
    const cancelled = await cancelDecision(decisionId);
    if (!cancelled) button.disabled = false;
}

// Le menu « Décision » : les décisions qui existent en base. Celle qui est choisie le reste.
function renderDecisionMenu(choices) {
    const select = document.getElementById('filterDecision');
    const chosen = select.value;
    select.innerHTML = '<option value="">Toutes</option>' + choices.map(choice =>
        `<option value="${escapeHtml(choice.value)}">${escapeHtml(choice.label)}</option>`).join('');
    select.value = chosen;
    // La décision choisie n'existe plus (sa dernière ligne vient d'être annulée) : on revient à « Toutes ».
    if (select.selectedIndex === -1) select.value = '';
}

function pagesHtml(data) {
    const button = (page, label) => `<button type="button" class="btn btn--outline btn--sm" onclick="goToPage(${page})">${label}</button>`;
    const previous = data.page > 1 ? button(data.page - 1, '← Précédente') : '';
    const next = data.page < data.pages ? button(data.page + 1, 'Suivante →') : '';
    return `${previous} Page ${data.page} sur ${data.pages} ${next}`;
}

// Les nombres de décisions déjà prises, en une phrase, sans les filtres.
function countsText(counts) {
    if (section === 'services') {
        return `${fmtInt(counts.total)} décisions en vigueur sur les services : ${fmtInt(counts.administratrice)} de l'administratrice, `
            + `${fmtInt(counts.regle)} de la règle automatique.`;
    }
    const toRead = counts.textes_changes ? ` Ouvertures à relire, leur texte a changé : ${fmtInt(counts.textes_changes)}.` : '';
    return `${fmtInt(counts.total)} décisions en vigueur sur les spots. Spots gardés : ${fmtInt(counts.gardes)}, `
        + `spots retirés : ${fmtInt(counts.retires)}, ouvertures corrigées : ${fmtInt(counts.ouvertures)}.${toRead}`;
}

function render(data) {
    allCities = data.cities;
    allTowns = data.towns;
    currentPage = data.page;
    renderDecisionMenu(data.decision_choices);
    document.getElementById('pastCounts').textContent = countsText(data.counts);
    document.getElementById('reviewsCount').textContent = `${fmtInt(data.total)} trouvée${data.total > 1 ? 's' : ''}`;
    document.getElementById('pastRows').innerHTML = data.decisions.map(decisionLine).join('');
    document.getElementById('pastTable').style.display = data.total ? '' : 'none';
    document.getElementById('emptyNote').style.display = data.total ? 'none' : '';
    const pages = document.getElementById('moreNote');
    pages.innerHTML = pagesHtml(data);
    pages.style.display = data.pages > 1 ? '' : 'none';
}

// Après une erreur, la liste d'avant ne répond plus aux filtres affichés : elle est retirée.
function clearResults() {
    document.getElementById('pastRows').innerHTML = '';
    document.getElementById('reviewsCount').textContent = '';
    for (const id of ['pastTable', 'emptyNote', 'moreNote']) document.getElementById(id).style.display = 'none';
}

// Redessine la page avec les mêmes filtres : aussi après une annulation (decisionGesture, supervision_common.js).
async function refresh() {
    try {
        const data = await latestCall(`/decisions?${filterQuery()}`);
        if (data) render(data);
    } catch (error) {
        clearResults();
        throw error;
    }
}

async function showPage(page) {
    currentPage = page;
    showMessage('');
    try {
        await refresh();
    } catch (error) {
        showMessage(error.message);
    }
}

// Un filtre a changé (les menus, chooseCity et searchOnNameInput de supervision_common.js) : retour à la première page.
function load() {
    return showPage(1);
}

async function goToPage(page) {
    await showPage(page);
    document.getElementById('pastTable').scrollIntoView({ block: 'start' });
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    placeFromUrl();
    citySearch({
        inputId: 'filterCitySearch', boxId: 'filterCitySuggestions', cityValue: city => city.id,
        sources: () => ({ cities: allCities, towns: allTowns }), onChoose: chooseCity,
    });
    for (const id of ['filterPeriod', 'filterAuthor', 'filterDecision']) {
        document.getElementById(id).addEventListener('change', load);
    }
    searchOnNameInput();
    load();
});
