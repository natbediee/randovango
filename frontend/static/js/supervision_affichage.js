// Supervision (admin) : écrire un nombre, une heure, une barre, l'état ou le coût d'un passage. Commun à l'accueil
// (supervision_accueil.js) et aux onglets Agents (supervision_agents*.js) et Villes (supervision_villes.js).
// À charger après map-helpers.js, qui donne escapeHtml.

const MONTHS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];

// Un nombre entier à la française : 1 347 (espace fine entre les milliers).
function fmtInt(n) {
    return Math.round(n || 0).toLocaleString('fr-FR');
}

// Une heure de l'API, déjà à l'heure de Paris (« 2026-11-25T10:42:22+01:00 »), en « 25 nov. 2026, 10 h 42 ».
// On lit le texte tel quel : le navigateur ne la reconvertit pas dans son propre fuseau.
function fmtMoment(iso) {
    const [day, time] = String(iso).split('T');
    const [year, month, date] = day.split('-').map(Number);
    return `${date} ${MONTHS[month - 1]} ${year}, ${time.slice(0, 2)} h ${time.slice(3, 5)}`;
}

// Une ligne de barre : libellé, barre proportionnelle au plus gros chiffre, nombre.
// href(item), facultatif : la liste qu'ouvre la ligne. Toute la ligne est alors un lien, avec un chevron au bout (app.css).
function barRows(items, href) {
    const openTag = item => href ? `<a class="bilan-row bilan-row--link" href="${escapeHtml(href(item))}">`
        : `<div class="bilan-row ${item.n === 0 ? 'is-empty' : ''}">`;
    const max = Math.max(1, ...items.map(item => item.n));
    return items.map(item => `
        ${openTag(item)}
            <span class="bilan-row__label">${escapeHtml(item.label)}</span>
            <span class="bilan-row__bar"><span style="width:${(item.n / max) * 100}%"></span></span>
            <span class="bilan-row__n">${fmtInt(item.n)}</span>
        ${href ? '</a>' : '</div>'}`).join('');
}

// Les états d'un passage, en mots, et la couleur de leur pastille (fini en vert, échec en rouge).
// « À venir » (en_file en base) : le passage attend son tour de partir. À ne pas confondre avec « En attente »
// (en_attente) : un passage retenu, qui ne partira que si l'admin le lance (issue #547).
const PASSAGE_STATES = { fini: 'Fini', echec: 'En échec', en_cours: 'En cours', en_file: 'À venir', en_attente: 'En attente' };
const PASSAGE_STATE_COLORS = { fini: ' tag--ok', echec: ' services-tag--red', en_cours: ' tag--warn' };

// La pastille de l'état d'un passage ou d'une catégorie.
function stateTag(state) {
    return `<span class="tag${PASSAGE_STATE_COLORS[state] || ''}">${escapeHtml(PASSAGE_STATES[state] || state || '—')}</span>`;
}

// La pastille du coût : rien ne se paie sans qu'on le voie avant de cliquer.
function costTag(paid) {
    return paid ? '<span class="tag tag--warn">payant</span>' : '<span class="tag tag--ok">gratuit</span>';
}
