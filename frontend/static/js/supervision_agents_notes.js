// Supervision (admin) : l'onglet Agents, dans la vue « Coûts ». Les notes données aux propositions des agents (juste, à corriger,
// fausse), comptées par catégorie. Elles se donnent en tranchant une proposition, dans Spots ou Services.
// Route : GET /api/supervision/agents/ratings.

// Une ligne du tableau : la catégorie, ses propositions notées, chaque note, puis les raisons des erreurs.
function ratingRow(category) {
    const reasons = category.raisons.map(reason => `${escapeHtml(reason.label)} (${fmtInt(reason.n)})`).join(' · ');
    return `<tr><th scope="row">${escapeHtml(category.label)}</th><td>${fmtInt(category.n)}</td>
        ${category.pertinences.map(rating => `<td>${fmtInt(rating.n)}</td>`).join('')}
        <td>${reasons || '—'}</td></tr>`;
}

// Le tableau des notes ; sans aucune note, une phrase le dit à sa place.
function renderRatings(categories) {
    document.getElementById('ratingsEmpty').hidden = categories.length > 0;
    const table = document.getElementById('ratingsTable');
    if (!categories.length) {
        table.innerHTML = '';
        return;
    }
    const titles = categories[0].pertinences.map(rating => `<th scope="col">${escapeHtml(rating.label)}</th>`).join('');
    table.innerHTML = `
        <thead><tr><th scope="col">Catégorie</th><th scope="col">Notées</th>${titles}
            <th scope="col">Raisons des erreurs</th></tr></thead>
        <tbody>${categories.map(ratingRow).join('')}</tbody>`;
}

// Lit les notes à chaque fois qu'on déplie leur bloc : une proposition a pu être notée entre-temps.
async function loadRatings() {
    try {
        showMessage('');
        renderRatings(await supervisionCall('/agents/ratings'));
    } catch (error) {
        showMessage(error.message);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    const block = document.getElementById('ratingsDetails');
    block.addEventListener('toggle', () => { if (block.open) loadRatings(); });
});
