// Étape 5 : les pépites de Vany, des idées en plus de la journée (un lieu à ne pas
// rater, une expo, un concert ce soir-là...). L'API renvoie un état et des textes
// prêts à afficher (services/pepite_service.py, get_day_state) :
//   - 'recherche'    : aucune idée n'est encore prête, on redemande toutes les 5 s ;
//   - 'propositions' : des idées, chacune ajoutée ou non à la journée (plusieurs possibles),
//     en deux sections : les intemporels, puis ce qui dépend des dates du séjour. Tant que
//     "agenda_pending" est vrai, l'agenda peut encore en apporter : on continue de
//     redemander, sans bloquer le voyageur (il sera prévenu dans la barre du bas s'il part).
//     L'encadré « Vany cherche… » ne s'affiche que si "sejour_pending" est vrai : la section
//     du séjour a encore une place libre ;
//   - 'rien'        : Vany a cherché sans rien trouver de bon ;
//   - 'pause'        : aucune idée, et Vany n'a pas pu chercher : budget du jour épuisé pour
//     toute l'application, ou agent sans réponse (issue #198). Avec des idées, "vany_pause"
//     dit la même chose : elles restent affichées, avec le même message sous la liste ;
//   - 'vide'         : pas de recherche pour ce jour (ancien plan).
// La page ajoute deux états à elle : 'trop_long' (la recherche a dépassé son délai) et
// 'erreur' (la route n'a pas répondu, par exemple un 403). Sans pépite, chaque cas a son
// titre et sa phrase, pour que le voyageur sache pourquoi (issue #330).
// Avec les idées viennent les lieux à voir en chemin sur la rando ("trail_tips"), recommandés
// par Vany dès l'étape 2 : ici, seulement leurs pastilles sur la carte du jour.
//
// Squelette commun aux étapes : 1. Contexte du séjour → 2. Badge → 3. Carte →
// 4. Chargement API (avec attente) → 5. Affichage → 6. Ajout/retrait et navigation.

const PEPITES_POLL_MS = 5000;
const PEPITES_MAX_POLLS = 132;  // 11 min, plus que le délai maximal de l'agent (find_pepites.py)

// --- 1. Contexte du séjour ---
const { planId, currentDay, selectedDays } = getTripContext();

let pepitesMap = null;
let ideaMarkers = [];   // marqueurs du spot, des idées et des lieux en chemin, redessinés à chaque état
let markersByIdea = {}; // id d'idée -> marqueur, pour relier la liste à la carte (survol, clic)
// Cadrage : d'abord sur la journée (spot et rando) pendant que Vany cherche, puis
// une seconde fois à l'arrivée des idées. Jamais plus, pour ne pas ramener la carte
// toutes les 5 s si l'utilisateur l'a déplacée.
let framedOn = null;   // null, 'journee' ou 'idees'
let lastRendered = null; // dernier état affiché : on ne redessine pas s'il n'a pas changé (bulle ouverte, lecture...)

document.addEventListener('DOMContentLoaded', async function () {
    const cityId = requireCity();
    if (!cityId) return;

    // --- 2. Badge ---
    showDayBadge(currentDay, selectedDays);

    // --- 3. Carte : la rando du jour (tracé) ; le spot et les idées arrivent avec l'API ---
    pepitesMap = await createStepMap(48.4, -4.5, 12);
    await addChosenHikeToMap(pepitesMap, cityId, localStorage.getItem('selectedHiking'), currentDay);

    // Arrivé par le rappel de la barre du bas : la sortie ramène au jour en préparation.
    // Sinon, c'est le jour en préparation : le rappel pourra désormais le concerner.
    if (vanyNewsReturn()) showReturnFromNews();
    else markPepitesVisited(planId, currentDay);

    // --- 4. Chargement API ---
    loadPepites();
});

async function loadPepites(polls = 0) {
    try {
        const state = await apiGet(`/api/pepites/?plan_id=${planId}&day_number=${currentDay}`);
        const waiting = state.state === 'recherche' || state.agenda_pending;
        if (waiting && polls >= PEPITES_MAX_POLLS) {
            // L'agent a dépassé son délai maximal : on arrête d'annoncer une recherche.
            renderPepites(state.state === 'recherche' ? { ...state, state: 'trop_long' }
                : { ...state, agenda_pending: false, sejour_pending: false });
            return;
        }
        renderPepites(state);
        if (waiting) setTimeout(() => loadPepites(polls + 1), PEPITES_POLL_MS);
    } catch (err) {
        console.error('Erreur pépites:', err);
        renderPepites({ state: 'erreur' });
    }
}

function showReturnFromNews() {
    const saved = vanyNewsReturn();
    if (!saved) return;
    const toCarnet = saved.url === window.APP_URLS.results;
    document.getElementById('mainExitLabel').textContent =
        toCarnet ? 'Retour au carnet' : `Retour à ton jour ${saved.context.currentDay}`;
    document.getElementById('skipBtn').remove();
    document.querySelector('.step-nav__back').addEventListener('click', event => {
        event.preventDefault();
        goToNextDayOrResults();
    });
}

// --- 5. Affichage ---

// Le message de Vany en pause quand elle a déjà trouvé des idées (issue #198). Sans idée,
// l'état 'pause' dit la même chose (NO_PEPITE_TEXTS). Le message est le même que le budget
// du jour soit épuisé ou que l'agent ne réponde pas : le voyageur sait qu'il peut continuer
// et quand revenir.
const PAUSE_TEXT = 'Ce qu\'elle a déjà trouvé reste affiché. Tu peux continuer ton voyage'
    + ' (rando, spots, services, carnet) et revenir demain pour de nouvelles pépites.';

// Titre et phrase des états sans pépite que la page décide seule. Pour 'rien', les
// textes viennent de l'API (ils nomment le jour et l'endroit où Vany a cherché).
const NO_PEPITE_TEXTS = {
    vide: { title: 'Pas de pépite pour ce jour', intro: 'Vany n\'a pas cherché d\'idée pour cette journée.' },
    pause: {
        title: 'Vany ne peut plus chercher aujourd\'hui',
        intro: 'Elle n\'a pas pu chercher de pépites pour cette journée. Tu peux continuer ton voyage'
            + ' (rando, spots, services, carnet) et revenir demain pour de nouvelles pépites.',
    },
    trop_long: { title: 'Pas de pépite pour ce jour', intro: 'Vany n\'a pas fini sa recherche à temps.' },
    erreur: { title: 'Les pépites ne s\'affichent pas', intro: 'Recharge la page dans un instant.' },
};

// Fiche d'une idée, sur le modèle des fiches spot et service des étapes 3 et 4 :
// numéro (repris sur la carte), étiquettes et texte à gauche ; « Ajouter » / « Retirer »
// à droite. data-idea-id relie la fiche à son marqueur (survol et clic, linkIdeaCardsToMap).
function ideaCard(idea, number) {
    const top = idea.top ? '<span class="status-badge top">Le coup de cœur de Vany</span>' : '';
    const meteo = idea.meteo_a_verifier
        ? '<p class="pepite-meteo"><i class="fas fa-cloud-sun"></i> Météo à revérifier la veille</p>' : '';
    const why = idea.why
        ? `<p class="pepite-why"><i class="pepite-icon" aria-hidden="true"></i>${escapeHtml(idea.why)}</p>` : '';
    const approx = idea.position_approx
        ? '<p class="spot-address"><i class="fas fa-location-dot"></i> Emplacement approximatif sur la carte</p>' : '';
    // Le lien de la source : null s'il n'est pas en http ou https (safeLink, map-helpers.js), et la fiche n'en montre pas.
    const sourceLink = safeLink(idea.source_url);
    const source = sourceLink
        ? `<p class="spot-address"><a href="${sourceLink}" target="_blank" rel="noopener">Source : ${escapeHtml(idea.source_label)}</a></p>` : '';
    return `
        <div class="spot-card${idea.added ? ' selected' : ''}" data-idea-id="${idea.id}">
            <div class="spot-content-grid">
                <div class="spot-center">
                    <div class="spot-tags">
                        <span class="pepite-num">${number}</span>
                        <span class="spot-type">${escapeHtml(idea.type_label)}</span>
                        ${top}
                    </div>
                    <h4>${escapeHtml(idea.nom)}</h4>
                    ${why}
                    <p class="spot-address">${escapeHtml(idea.meta_label)}</p>
                    <p class="spot-description">${escapeHtml(idea.description)}</p>
                    ${meteo}${approx}${source}
                </div>
                <div class="spot-right">
                    <button class="btn ${idea.added ? 'btn-selected' : 'btn-primary'} btn-sm"
                        onclick="setAdded(${idea.id}, ${!idea.added})">
                        ${idea.added ? 'Retirer' : 'Ajouter'}
                    </button>
                </div>
            </div>
        </div>`;
}

// Les idées de la section, ou l'encadré d'attente tant que l'agenda peut en apporter.
function sectionHtml(title, css, ideas, firstNumber, pendingHtml = '') {
    if (!ideas.length && !pendingHtml) return '';
    return `<h2 class="pepites-section ${css}">${title}</h2>`
        + ideas.map((idea, i) => ideaCard(idea, firstNumber + i)).join('') + pendingHtml;
}

function renderPepites(state) {
    const fingerprint = JSON.stringify(state);
    if (fingerprint === lastRendered) return;
    lastRendered = fingerprint;

    const list = document.getElementById('pepitesList');
    const img = document.getElementById('pepitesImg');
    const ideas = state.ideas || [];

    if (state.title) document.getElementById('pepitesTitle').textContent = state.title;
    if (state.intro) document.getElementById('pepitesIntro').textContent = state.intro;
    img.src = ideas.length ? img.dataset.imgIdeas : img.dataset.imgSearching;

    if (state.state === 'recherche') {
        // « autour du spot … » ou « autour du centre de … » : la page dit où Vany cherche (carte #231).
        const around = state.reference ? ` ${state.reference.label}` : '';
        document.getElementById('pepitesIntro').textContent =
            `Vany cherche${around}. Tu peux aussi continuer sans attendre :`
            + ' il te préviendra dans la barre du bas.';
        list.innerHTML = '<div class="pepite-skeleton"><span></span><span></span><span></span></div>'.repeat(3);
    } else if (NO_PEPITE_TEXTS[state.state]) {
        const texts = NO_PEPITE_TEXTS[state.state];
        document.getElementById('pepitesTitle').textContent = texts.title;
        document.getElementById('pepitesIntro').textContent = texts.intro;
        list.innerHTML = '';
    } else if (state.state === 'rien') {
        list.innerHTML = '';
    } else {
        const removed = state.removed
            ? `<div class="pepite-removed">« ${escapeHtml(state.removed)} » ne tient plus avec les changements de ce jour : elle est retirée de ton planning.</div>`
            : '';
        const always = ideas.filter(i => i.section === 'saison');
        const dated = ideas.filter(i => i.section === 'sejour');
        const pending = state.sejour_pending ? sejourPendingHtml(ideas.length, state.reference) : '';
        list.innerHTML = removed
            + sectionHtml('À voir en toute saison', 'pepites-section--saison', always, 1)
            + sectionHtml('Pendant ton séjour', 'pepites-section--sejour', dated, always.length + 1, pending)
            + (state.vany_pause ? pausedHtml() : '');
        // Le voyageur a ces idées sous les yeux : pas de rappel dans la barre du bas.
        if (ideas.length) apiPut(`/api/pepites/seen/${planId}`, { day_number: currentDay }).catch(() => {});
    }

    const noPepite = state.state === 'rien' || Boolean(NO_PEPITE_TEXTS[state.state]);
    showMapOnly(noPepite);
    renderCount(ideas.filter(i => i.added).length, noPepite);
    // Les marqueurs sont refaits, ce qui ferme la bulle ouverte : on la rouvre sur le nouveau
    // marqueur, avec son bouton à jour (ajout depuis la carte, ou nouvelles idées de Vany).
    const openIdeaId = ideaIdWithOpenPopup();
    drawMap(state, ideas);
    if (markersByIdea[openIdeaId]) markersByIdea[openIdeaId].openPopup();
    linkIdeaCardsToMap();
}

// Encadré sous « Pendant ton séjour », montré seulement quand une recherche tourne encore
// et que la section a une place libre ("sejour_pending", issue #421).
// Dès qu'une idée est affichée, dans l'une ou l'autre section, il dit que Vany cherche
// d'autres idées en plus, et où il cherche : « autour du spot … » ou « autour du centre
// de … » sans spot (reference.label, issue #231). Avant, sous des idées déjà affichées,
// « Vany cherche ce qui se passe pendant ton séjour… » laissait croire que Vany n'avait
// encore rien trouvé (essai du 15 novembre). Sans aucune idée affichée, le texte d'attente
// d'origine reste.
function sejourPendingHtml(shownCount, reference) {
    const around = reference ? ` ${reference.label}` : '';
    const title = shownCount === 0
        ? 'Vany cherche ce qui se passe pendant ton séjour…'
        : `Vany cherche encore d'autres idées${escapeHtml(around)}…`;
    return `
            <div class="pepites-pending">
                <i class="pepite-icon" aria-hidden="true"></i>
                <div>
                    <strong>${title}</strong>
                    <p>Marchés, concerts, expositions, cinéma. Tu peux continuer : il te préviendra dans la barre du bas.</p>
                </div>
            </div>`;
}

// Encadré sous les idées quand Vany n'a pas pu chercher (« vany_pause », issue #198) : il prend
// la place de l'encadré « Vany cherche… », qui annoncerait une recherche qui ne viendra pas.
function pausedHtml() {
    return `
            <div class="pepites-pending">
                <i class="pepite-icon" aria-hidden="true"></i>
                <div>
                    <strong>Vany ne peut plus chercher aujourd'hui</strong>
                    <p>${PAUSE_TEXT}</p>
                </div>
            </div>`;
}

// Sans pépite, la colonne des idées resterait vide : la carte prend toute la largeur
// (issue #330, essai sur Annecy). Leaflet doit ensuite recalculer la taille de la carte,
// sinon elle n'affiche ses tuiles que sur l'ancienne surface.
function showMapOnly(mapOnly) {
    const layout = document.getElementById('pepitesLayout');
    if (layout.classList.contains('map-list-layout--map-only') === mapOnly) return;
    layout.classList.toggle('map-list-layout--map-only', mapOnly);
    if (pepitesMap) pepitesMap.invalidateSize();
}

// Compteur en bas de page. « Continuer sans » n'a plus de sens dès qu'une idée est
// ajoutée, ni quand il n'y a aucune pépite : il ne reste alors que le bouton du carnet.
function renderCount(addedCount, noPepite) {
    document.getElementById('pepitesCount').textContent = addedCount === 0 ? ''
        : addedCount === 1 ? '1 pépite ajoutée' : `${addedCount} pépites ajoutées`;
    const skip = document.getElementById('skipBtn');
    if (skip) skip.style.display = addedCount === 0 && !noPepite ? '' : 'none';
}

// Tooltip d'une idée sur la carte : au-dessus de la pastille de 34 px, comme aux autres étapes.
const IDEA_TIP_OPTS = { direction: 'top', offset: [0, -18], className: 'map-tip', opacity: 1 };

// Bulle d'une idée : en s'ouvrant, elle laisse 50 px à gauche pour ne pas passer sous les boutons
// de zoom, qui cachaient « Détail » sur un téléphone. Sa largeur est limitée pour tenir à côté d'eux.
const IDEA_POPUP_OPTS = { maxWidth: 230, autoPanPaddingTopLeft: [50, 5] };

// L'id de l'idée dont la bulle est ouverte sur la carte, ou undefined si aucune ne l'est.
function ideaIdWithOpenPopup() {
    return Object.keys(markersByIdea).find(ideaId => markersByIdea[ideaId].isPopupOpen());
}

// Contenu de la bulle d'une idée, comme celle d'un service à l'étape 4 : « Détail » mène à l'idée
// dans la liste, « Ajouter » / « Retirer » fait la même chose que le bouton de la liste.
// Les textes viennent du web : ils passent par escapeHtml. Les boutons ne reçoivent que l'id.
function buildIdeaPopupContent(idea) {
    return `<b>${escapeHtml(idea.nom)}</b><br>${escapeHtml(idea.meta_label)}
        ${idea.position_approx ? '<br><i>Emplacement approximatif</i>' : ''}
        <div class="map-popup-actions">
            <button class="btn btn-outline btn-sm" onclick="showIdeaDetail(${idea.id})">Détail</button>
            <button class="btn btn-sm ${idea.added ? 'btn-selected' : 'btn-primary'}" onclick="setAdded(${idea.id}, ${!idea.added})">
                ${idea.added ? 'Retirer' : 'Ajouter'}
            </button>
        </div>`;
}

// Spot, idées numérotées et lieux en chemin ; cadrage sur la journée puis sur les idées.
function drawMap(state, ideas) {
    if (!pepitesMap) return;
    ideaMarkers.forEach(m => pepitesMap.removeLayer(m));
    ideaMarkers = [];
    markersByIdea = {};
    const positions = [];

    const reference = state.reference;   // le spot, ou le centre de la commune sans spot
    if (reference && reference.is_spot && reference.latitude) {
        const pos = [reference.latitude, reference.longitude];
        ideaMarkers.push(L.marker(pos, { icon: buildSpotDivIcon(`J${currentDay}`), zIndexOffset: 500 })
            .bindPopup(`<b>${escapeHtml(reference.name)}</b>`));
        positions.push(pos);
    } else if (reference && reference.latitude) {
        // Sans spot (« autre hébergement »), un point discret montre le centre de la
        // commune, d'où Vany mesure la distance des idées.
        const pos = [reference.latitude, reference.longitude];
        ideaMarkers.push(L.circleMarker(pos, { radius: 7, color: '#555', weight: 2, fillOpacity: 0.4 })
            .bindPopup(`<b>Centre de ${escapeHtml(reference.name)}</b>`));
        positions.push(pos);
    }
    ideas.forEach((idea, i) => {
        const pos = [idea.latitude, idea.longitude];
        // Nom de l'idée au survol de sa carte dans la liste (tooltip), et sa bulle au clic. Tant que
        // la bulle est ouverte, le tooltip est retiré pour ne pas montrer deux fois le même nom.
        const tipHtml = `<span class="map-tip__name">${escapeHtml(idea.nom)}</span>`;
        const marker = L.marker(pos, { icon: buildPepiteIcon(i + 1), zIndexOffset: 800 })
            .bindPopup(buildIdeaPopupContent(idea), IDEA_POPUP_OPTS)
            .bindTooltip(tipHtml, IDEA_TIP_OPTS)
            .on('popupopen', function () { this.closeTooltip(); this.unbindTooltip(); })
            .on('popupclose', function () { if (!this.getTooltip()) this.bindTooltip(tipHtml, IDEA_TIP_OPTS); });
        markersByIdea[idea.id] = marker;
        ideaMarkers.push(marker);
        positions.push(pos);
    });
    (state.trail_tips || []).forEach(tip => {
        ideaMarkers.push(L.marker([tip.latitude, tip.longitude], { icon: buildTrailTipIcon() })
            .bindPopup(`<b>${escapeHtml(tip.nom)}</b><br>En chemin sur ta rando`));
    });
    ideaMarkers.forEach(m => m.addTo(pepitesMap));

    const stage = ideas.length > 0 ? 'idees' : 'journee';
    if (framedOn === stage || framedOn === 'idees') return;
    const bounds = L.latLngBounds(positions);
    // Le tracé de la rando du jour (dessiné par addChosenHikeToMap) entre dans le cadre :
    // sans spot ni idée (erreur de chargement), c'est lui seul qui évite une carte
    // restée sur sa position de départ, loin de la journée.
    pepitesMap.eachLayer(layer => {
        if (layer instanceof L.Polyline) bounds.extend(layer.getBounds());
    });
    if (!bounds.isValid()) return;
    pepitesMap.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
    framedOn = stage;
}

// --- 6. Ajout/retrait et navigation (appelés par les boutons de la page) ---

// Relie chaque idée de la liste à son marqueur, comme les services de l'étape 4 : au survol,
// son nom s'affiche sur la carte, qui se décale si l'idée est hors du cadre ; au clic, la carte
// se centre sur elle. Appelée après chaque affichage : la liste et les marqueurs sont refaits.
function linkIdeaCardsToMap() {
    document.querySelectorAll('#pepitesList .spot-card[data-idea-id]').forEach(card => {
        const ideaId = Number(card.dataset.ideaId);
        const marker = markersByIdea[ideaId];
        if (!marker) return;
        card.addEventListener('mouseenter', () => showMarkerOnHover(pepitesMap, marker));
        card.addEventListener('mouseleave', () => marker.closeTooltip());
        card.addEventListener('click', event => {
            // « Ajouter » ou « Retirer » centre la carte lui-même, et le lien de la source ouvre
            // une autre page : un second centrage couperait l'animation du premier.
            if (event.target.closest('button, a')) return;
            showIdeaOnMap(ideaId);
        });
    });
}

// Clic sur une idée de la liste : centre la carte sur elle et ouvre sa bulle.
function showIdeaOnMap(ideaId) {
    const marker = markersByIdea[ideaId];
    if (!marker) return;
    centerMapOnMarker(pepitesMap, marker);
    marker.openPopup();
}

// Bouton « Détail » de la bulle : amène à l'idée dans la liste et l'encadre, comme à l'étape 4.
function showIdeaDetail(ideaId) {
    const card = document.querySelector(`#pepitesList .spot-card[data-idea-id="${ideaId}"]`);
    if (!card) return;
    document.querySelectorAll('.spot-card.highlight-frame').forEach(c => c.classList.remove('highlight-frame'));
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    card.classList.add('highlight-flash', 'highlight-frame');
    setTimeout(() => card.classList.remove('highlight-flash'), 1400);
}

// Ajoute une idée à la journée ou l'en retire (bouton de la liste ou de la bulle) ; l'API renvoie
// l'état à jour, et tout est redessiné à partir de lui : liste, bulle et compteur disent la même chose.
// Si la bulle de l'idée est ouverte, l'idée est déjà sous les yeux : la carte ne bouge pas. Sinon,
// elle se centre sur l'idée, comme après « Ajouter » à l'étape 4, et la bulle d'une autre idée se ferme.
async function setAdded(ideaId, added) {
    try {
        const response = await apiPut(`/api/pepites/choose/${planId}`,
                                      { day_number: currentDay, pepite_id: ideaId, added });
        renderPepites(await response.json());
        const marker = markersByIdea[ideaId];
        if (marker && !marker.isPopupOpen()) {
            pepitesMap.closePopup();
            centerMapOnMarker(pepitesMap, marker);
        }
    } catch (err) {
        console.error('Erreur ajout pépite:', err);
    }
}

// Fin de la journée : retour au carnet, qui propose de continuer sur la même ville
// ou d'en changer pour le jour suivant (voir stayInSameCity()/changeCityForNextDay()).
function goToNextDayOrResults() {
    // Visite d'un autre jour depuis le rappel de la barre du bas : retour à la page quittée.
    if (leaveVanyNews()) return;
    // Fin d'une édition de jour (lancée depuis le récap) : on restaure le jour de
    // progression réel et on nettoie les repères d'édition, pour revenir au récap
    // complet plutôt que de rester sur le jour édité (voir editDay dans results.js).
    const editingDay = localStorage.getItem('editingDay');
    if (editingDay) {
        const ret = localStorage.getItem('editReturnDay');
        if (ret) localStorage.setItem('currentDay', ret);
        localStorage.removeItem('editingDay');
        localStorage.removeItem('editReturnDay');
        localStorage.removeItem('editOriginalCity');
    }
    window.location.href = window.APP_URLS.results;
}
