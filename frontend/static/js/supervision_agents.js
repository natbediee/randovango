// Supervision (admin) : l'onglet Agents (issue #260). Ce fichier passe d'une vue à l'autre (showView) et donne les mises
// en forme communes (tokens, euros, durées, copie d'un tableau). Chaque vue a son script : « Passages »
// (supervision_agents_passages.js), « Notes » (supervision_agents_notes.js), « Coûts » (supervision_agents_cost.js) et
// « Réglages » (supervision_agents_settings.js).

// Un grand nombre (tokens, appels, recherches), lisible d'un coup d'œil : 1,1 M, 75 K, 360.
function fmtTokens(n) {
    if (n >= 1e6) return `${(n / 1e6).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} M`;
    if (n >= 1e3) return `${fmtInt(n / 1e3)} K`;
    return fmtInt(n);
}

// Un montant en euros : 4,09 €, et en milliers au-delà de 1 000 € : 3,45 k€. Inconnu (aucun taux de la BCE) :
// « euros inconnus ».
function fmtEur(n) {
    if (n === null || n === undefined) return 'euros inconnus';
    if (n >= 1000) return `${(n / 1000).toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} k€`;
    return `${n.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
}

// Un montant réglé par l'admin (enveloppe, plafond, part de Vany) : « 25 € » quand il est rond, sans « ,00 » ; avec
// ses centimes sinon (« 22,50 € »). Les dépenses, elles, gardent toujours leurs centimes (fmtEur).
function fmtSetAmount(n) {
    if (Number.isInteger(n)) return `${n.toLocaleString('fr-FR')} €`;
    return fmtEur(n);
}

// Une durée en millisecondes, en heures et minutes : « 1 h 09 », « 14 min », « 40 s ».
function fmtDuration(ms) {
    const seconds = Math.round((ms || 0) / 1000);
    if (seconds < 60) return `${seconds} s`;
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')}`;
}

// Copie un tableau en texte (une colonne par tabulation, à coller dans un tableur). Pas de message : le bouton passe
// au vert deux secondes, et le lecteur d'écran entend « Copié » (aria-label). Une copie refusée par le navigateur se dit.
async function copyTable(button, text) {
    try {
        await navigator.clipboard.writeText(text);
        button.classList.add('is-copied');
        button.setAttribute('aria-label', 'Copié');
        setTimeout(() => { button.classList.remove('is-copied'); button.removeAttribute('aria-label'); }, 2000);
    } catch (error) {
        showMessage('Copie impossible dans ce navigateur.');
    }
}

// Une case de chiffre : la valeur en gros, ce qu'elle mesure dessous.
function figure(value, label) {
    return `<div class="bilan-total"><strong>${value}</strong><span>${escapeHtml(label)}</span></div>`;
}

// Montre une vue (passages, ratings, cost ou settings) et cache les autres. Chaque vue lit ses données elle-même : son
// script écoute aussi son bouton.
function showView(view) {
    document.querySelectorAll('[data-view]').forEach(button => {
        const on = button.dataset.view === view;
        button.setAttribute('aria-pressed', String(on));
        button.className = `btn btn--sm ${on ? 'btn--primary' : 'btn--outline'}`;   // petits, sous le menu
    });
    document.getElementById('viewPassages').hidden = view !== 'passages';
    document.getElementById('viewRatings').hidden = view !== 'ratings';
    document.getElementById('viewCost').hidden = view !== 'cost';
    document.getElementById('viewSettings').hidden = view !== 'settings';
}

// Ouvre la vue demandée dans l'adresse (?vue=cost), comme un clic sur son bouton. Sans demande, ou pour une vue qui
// n'existe pas ou plus, l'onglet s'ouvre sur « Passages ». C'est le dernier script de la page (supervision_agents_passages.js) qui l'appelle, une fois tous les boutons
// écoutés : appelée plus tôt, la vue s'affichait sans lire ses données.
function openAskedView() {
    const asked = new URLSearchParams(window.location.search).get('vue');
    const button = asked && document.querySelector(`[data-view="${CSS.escape(asked)}"]`);
    (button || document.querySelector('[data-view="passages"]')).click();
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    // L'en-tête commun a une pastille pour le nombre de décisions ; l'onglet Agents ne le compte pas.
    document.getElementById('reviewsCount').style.display = 'none';
    document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));
});
