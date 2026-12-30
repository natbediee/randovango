// Supervision des services (admin) : les vérifications proposent, l'admin tranche
// (services/supervision/services_review.py). La sécurité est côté API : le lien ou le nom appliqués
// viennent du signal enregistré, cette page n'envoie que le choix. Seule exception : la fiche complète
// (supervision_fiche.js), corrigée par l'admin et contrôlée par l'API (services_edit.decide_sheet).

const TABS = { fermetures: 'Doute sur le nom', liens: 'Liens', saison: 'Saisonnalité', doublons: 'Doublons', confirmer: 'À confirmer' };
// Hors du filtre : la règle tranche tous les liens morts, seule une décision annulée en ramène un, visible dans « Tous ».
const HIDDEN_TABS = { morts: 'Liens morts' };

// La page du bilan ouvre directement une file : /supervision/services?tab=liens.
const requestedTab = new URLSearchParams(window.location.search).get('tab');
let currentTab = requestedTab in TABS ? requestedTab : 'tous';
let currentCards = [];

function filters() {
    return { service: document.getElementById('filterService').value, type: document.getElementById('filterType').value,
             ville: document.getElementById('filterCity').value, commune: document.getElementById('filterTown').value,
             nom: document.getElementById('filterName').value.trim() };
}

// La recherche de ville (supervision_ville.js) : les villes qui ont des lieux à relire, et les communes de leurs adresses.
// Le choix d'une ville passe par chooseCity (supervision_common.js).
let allCities = [];
let allTowns = [];

// Les filtres pour la relecture (GET /reviews/services) : la file s'appelle « file », comme dans la page.
function reviewsQuery() {
    return new URLSearchParams({ file: currentTab, ...filters() }).toString();
}

// Une recherche Google sur le nom et l'adresse : pour l'admin seulement, nos agents n'ouvrent jamais Google.
function searchUrl(name, address) {
    return `https://www.google.com/search?q=${encodeURIComponent(`${name} ${address || ''}`.trim())}`;
}

// L'adresse, sinon la commune : un objet OSM n'a souvent pas d'adresse.
function where(card) {
    if (card.adresse) return card.adresse;
    return card.commune ? `Commune : ${card.commune} (pas d'adresse)` : 'Ni adresse ni commune connues';
}

// Les liens pour vérifier soi-même : la page de la proposition, le lien que le lieu affiche aujourd'hui, et une recherche.
function cardLinks(card) {
    const links = [];
    const proposed = safeLink(card.link);
    const current = safeLink(card.url_actuelle);
    if (proposed) links.push(['Page proposée', proposed]);
    if (current && card.url_actuelle !== card.link) links.push(['Lien actuel du lieu', current]);
    // Le lien Google Maps saisi à la main, sinon la position : c'est celui que le voyageur verra.
    const savedMaps = safeLink(card.maps_actuel);
    if (savedMaps) {
        links.push(['Voir sur la carte', savedMaps]);
    } else if (card.position) {
        const [lat, lon] = card.position;
        links.push(['Voir sur la carte', `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`]);
    }
    links.push(['Rechercher sur le web', searchUrl(card.nom, card.adresse || card.commune)]);
    return `<div class="review-card__links">${links.map(([label, url]) =>
        `<p><span class="muted">${label} :</span> <a href="${url}" target="_blank" rel="noopener">${label === 'Rechercher sur le web' ? escapeHtml(`${card.nom} ${card.adresse || card.commune}`)
            : label === 'Voir sur la carte' ? 'Google Maps' : url}</a></p>`).join('')}</div>`;
}

// --- Onglet « Doublons » : les deux lieux côte à côte, on choisit celui qu'on garde (carte #202, 13 novembre 2026) ---
// Avant, la carte ne donnait de l'autre lieu que son nom : « A l'Aise Breizh Café » proposé comme doublon de « Fraya »
// ne pouvait pas être tranché. L'API joint maintenant l'autre lieu (card.autre_lieu, services_edit.attach_sheets).

// Les lieux cochés « Garder ce lieu », carte par carte (une liste de numéros) : cocher ne décide rien, seul « Valider »
// tranche. Trois cas :
//   pas de liste (undefined) : rien n'est choisi, la carte propose de cocher ou de « Retirer les deux lieux » ;
//   liste vide               : « Retirer les deux lieux » vient d'être cliqué, il reste à valider ;
//   un ou deux numéros       : les lieux à garder.
const keptPlaces = {};
// Toutes les décisions d'un doublon passent par « Valider », sous les deux lieux : aucune n'est en bas de la carte.
//   un seul lieu gardé   : garder_celui_ci (le lieu de la carte, l'autre est masqué, services_review.keep_this_place)
//                          ou fusionner (l'autre lieu, celui de la carte est masqué) ;
//   les deux gardés      : deux_lieux, ce ne sont pas les mêmes ;
//   « Retirer les deux lieux » : retirer_les_deux (services_review.remove_both_places).
const DUPLICATE_ACTIONS = ['garder_celui_ci', 'fusionner', 'deux_lieux', 'retirer_les_deux', 'retirer'];
// Les décisions qui gardent un lieu : les corrections de sa fiche sont enregistrées avec elles.
const KEEP_ACTIONS = ['garder_celui_ci', 'fusionner'];

// Une carte de doublon montrée en deux colonnes : il faut connaître l'autre lieu.
function isDuplicatePair(card) {
    return card.tab === 'doublons' && Boolean(card.autre_lieu);
}

// Le lieu de la carte, décrit comme l'autre : sa fiche, sinon ce que la carte en sait.
function firstPlace(card) {
    return card.fiche || { poi_id: card.poi_id, nom: card.nom, adresse: card.adresse, commune: card.commune,
                           url: card.url_actuelle, maps_url: card.maps_actuel, position: card.position };
}

// La distance entre les deux lieux, en mètres sous 1 km.
function distanceLabel(meters) {
    if (meters === null || meters === undefined) return 'distance inconnue';
    return meters < 1000 ? `à ${meters} m` : `à ${(meters / 1000).toFixed(1).replace('.', ',')} km`;
}

// Une colonne : de quoi juger si c'est le même lieu (nom, catégorie, adresse, commune, liens, prix d'une station),
// puis la case qui le garde, ou « Sera masqué » quand on a demandé de retirer les deux lieux.
function placeColumn(card, place, caption) {
    const kept = (keptPlaces[cardKey(card)] || []).includes(place.poi_id);
    const site = safeLink(place.url);
    const maps = ficheMapsLink(place);
    return `
        <div class="duplicate-place${kept ? ' is-kept' : ''}">
            <p class="fiche__caption"><span>${caption} ${ficheId('poi', place.poi_id)}</span></p>
            <h4>${escapeHtml(place.nom || 'Sans nom')}</h4>
            ${place.type_label ? `<p class="fiche-preview__line">${escapeHtml(place.type_label)}</p>` : ''}
            <p class="fiche-preview__line"><i class="fas fa-map-marker-alt"></i> ${escapeHtml(place.adresse || "Pas d'adresse")}</p>
            <p class="fiche-preview__line">${place.commune ? `Commune : ${escapeHtml(place.commune)}` : 'Commune inconnue'}</p>
            ${site ? `<p class="fiche-preview__line"><a href="${site}" target="_blank" rel="noopener">Site : ${site}</a></p>` : ''}
            ${maps ? `<p class="fiche-preview__line"><a href="${maps}" target="_blank" rel="noopener">Voir sur Google Maps ↗</a></p>` : ''}
            ${place.masque ? '<p><span class="status-badge services-tag--red">Masqué : le voyageur ne le voit pas</span></p>' : ''}
            ${place.station ? ficheStationPrices(place.station) : ''}
            ${removesBoth(card) ? '<p><span class="status-badge services-tag--red">Sera masqué</span></p>' : `
            <button class="btn ${kept ? 'btn--primary' : 'btn--outline'}" aria-pressed="${kept}"
                    onclick="toggleKeptPlace('${cardKey(card)}', ${place.poi_id})">${kept ? 'Lieu gardé ✓' : 'Garder ce lieu'}</button>`}
        </div>`;
}

// « Retirer les deux lieux » a-t-il été cliqué sur cette carte (sans être encore validé) ?
function removesBoth(card) {
    const kept = keptPlaces[cardKey(card)];
    return Boolean(kept) && kept.length === 0;
}

// La décision qui correspond aux lieux cochés, un ou deux (« Retirer les deux lieux » a la sienne : removalDecision).
function duplicateAction(card, kept) {
    if (kept.length === 2) return 'deux_lieux';
    return kept[0] === card.poi_id ? 'garder_celui_ci' : 'fusionner';
}

// La fiche d'un lieu gardé, repliée comme sur les autres cartes (« Modifier la fiche » l'ouvre). Les deux lieux gardés
// ont chacun la leur : on corrige souvent ce qui a fait croire à un doublon (un nom, une adresse).
function keptSheet(card, poiId) {
    const view = poiId === card.poi_id ? card.fiche : card.autre_lieu;
    if (!view) return '';
    return ficheHtml(view, `rev-${cardKey(card)}-${poiId}`, poiId === card.poi_id ? card.a_verifier || [] : [], true);
}

// Sous les deux colonnes, tant que rien n'est choisi : quoi faire, et le bouton qui retire les deux lieux. Il ne décide
// rien : il montre d'abord ce qui va se passer (removalDecision).
function duplicateChoice(card) {
    return `
        <p class="muted">Coche le lieu à garder, les deux si ce sont deux lieux différents.</p>
        <div class="fiche-actions">
            <button class="btn review-card__btn-remove" onclick="askRemoveBoth('${cardKey(card)}')">Retirer les deux lieux</button>
        </div>`;
}

// « Retirer les deux lieux » a été cliqué : ce qui va se passer, puis « Valider » (en rouge) ou le retour en arrière.
function removalDecision(card) {
    return `
        <p role="status"><strong>Les deux lieux seront masqués : le voyageur ne les verra plus.</strong></p>
        ${ratingHtml(cardKey(card))}
        <div class="fiche-actions">
            <button class="btn review-card__btn-remove" onclick="decide('${cardKey(card)}', 'retirer_les_deux')">Valider</button>
            <button class="btn btn--outline" onclick="clearChoice('${cardKey(card)}')">Revenir au choix</button>
            <span class="muted" style="font-size:13px;">Rien n'est effacé : chaque retrait s'annule dans « Décidé récemment », une ligne par lieu.</span>
        </div>`;
}

// Sous les deux colonnes : la fiche de chaque lieu gardé, la note de la proposition (supervision_notation.js), puis
// « Valider », qui tranche selon les cases cochées.
function duplicateDecision(card) {
    const kept = keptPlaces[cardKey(card)];
    if (!kept) return duplicateChoice(card);
    if (removesBoth(card)) return removalDecision(card);
    const action = duplicateAction(card, kept);
    const sheets = kept.map(poiId => keptSheet(card, poiId)).join('');
    return `
        ${sheets}
        ${ratingHtml(cardKey(card))}
        <div class="fiche-actions">
            <button class="btn btn--primary" onclick="decide('${cardKey(card)}', '${action}')">Valider</button>
            ${sheets ? `<button class="btn btn--outline" onclick="saveReviewSheet('${cardKey(card)}')">Enregistrer mes corrections</button>` : ''}
            <span class="muted" style="font-size:13px;">Rien n'est effacé : la décision s'annule dans « Décidé récemment ».</span>
        </div>`;
}

// Les deux lieux en parallèle, puis la décision.
function duplicatePair(card) {
    return `
        <div class="duplicate-pair">
            ${placeColumn(card, firstPlace(card), 'Ce lieu')}
            ${placeColumn(card, card.autre_lieu, `L'autre lieu, ${distanceLabel(card.autre_lieu.distance_m)}`)}
        </div>
        ${duplicateDecision(card)}`;
}

// Redessine une carte de doublon après un choix.
function redrawCard(key) {
    const card = currentCards.find(item => cardKey(item) === key);
    document.querySelector(`[data-key="${key}"]`).outerHTML = reviewCard(card);
}

// « Garder ce lieu » : coche ou décoche le lieu. Décocher le dernier ramène au départ : ce n'est pas demander de retirer
// les deux.
function toggleKeptPlace(key, poiId) {
    const kept = keptPlaces[key] || [];
    const chosen = kept.includes(poiId) ? kept.filter(id => id !== poiId) : [...kept, poiId];
    if (chosen.length) keptPlaces[key] = chosen;
    else delete keptPlaces[key];
    redrawCard(key);
}

// « Retirer les deux lieux » : montre que les deux seront masqués ; seul « Valider » enregistre.
function askRemoveBoth(key) {
    keptPlaces[key] = [];
    redrawCard(key);
}

// « Revenir au choix » : la carte est de nouveau comme à l'ouverture.
function clearChoice(key) {
    delete keptPlaces[key];
    redrawCard(key);
}

// La fiche d'un lieu dans une file : un lieu peut être dans deux files, la clé les sépare.
function cardKey(card) {
    return `${card.tab}-${card.poi_id}`;
}

// Corriger ici le champ que la file met en doute la tranche (services_edit.CLOSING_FIELDS).
// « Enregistrer mes corrections » corrige la fiche ; seuls les autres boutons tranchent la file, sauf quand on corrige
// le champ qu'elle met en doute (services_edit.CLOSING_FIELDS).
const CLOSING_HINTS = { fermetures: 'Corriger le nom dans la fiche tranche aussi ce doute.',
                        liens: 'Corriger le lien dans la fiche tranche aussi ce signal.',
                        saison: 'Corriger la saison dans la fiche la valide aussi.',
                        confirmer: "« Enregistrer mes corrections » garde le lieu à confirmer, caché au voyageur. « Confirmer et afficher le lieu » le montre au voyageur, avec tes corrections.",
                        doublons: 'Enregistrer mes corrections ne tranche pas le doublon.' };

function sheetKey(card) {
    return `rev-${cardKey(card)}`;
}

// En haut, ce qu'il faut vérifier et ce que disent les sources ; dessous, la même fiche que « Tous les services »,
// les champs mis en doute encadrés ; en bas, la note de la proposition de l'agent, puis les décisions de la file
// (dans une paire de doublons, la note est au-dessus de « Valider », dans duplicateDecision).
function reviewCard(card) {
    // Dans une paire de doublons, les décisions passent par les cases et « Valider » (duplicatePair), pas par le bas.
    const hidden = ['autre_lien', 'autre_nom', 'autre_maps', ...(isDuplicatePair(card) ? DUPLICATE_ACTIONS : [])];
    const buttons = card.boutons.filter(button => !hidden.includes(button.action)).map(button => `
        <button class="btn ${button.style === 'main' ? 'btn--primary' : button.style === 'remove' ? 'review-card__btn-remove' : 'btn--outline'}"
                onclick="decide('${cardKey(card)}', '${button.action}')">${escapeHtml(button.label)}</button>`).join('');
    return `
        <article class="review-card review-card--wide" data-key="${cardKey(card)}" data-poi="${card.poi_id}" data-tab="${card.tab}">
            <div class="fiche-banner">
                <div class="spot-tags">
                    ${ficheId('poi', card.poi_id)}
                    <span class="spot-type">${escapeHtml(card.service)}</span>
                    <span class="spot-type">${escapeHtml(TABS[card.tab] || HIDDEN_TABS[card.tab] || card.tab)}</span>
                    <span class="status-badge services-tag--${card.gravite}">${escapeHtml(card.signal)}</span>
                </div>
                <p><strong>À vérifier : ${escapeHtml(card.proposal)}</strong></p>
                <ul>${card.preuves.map(proof => `<li><strong>${escapeHtml(proof.source)} :</strong> ${escapeHtml(proof.texte)}</li>`).join('')}</ul>
                ${cardLinks(card)}
            </div>
            ${isDuplicatePair(card) ? duplicatePair(card)
              : card.fiche ? ficheHtml(card.fiche, sheetKey(card), card.a_verifier || [], true) : `<h2>${escapeHtml(card.nom)}</h2><p class="muted">${escapeHtml(where(card))}</p>`}
            <p class="supervision-msg fiche-msg" role="alert" style="display:none;"></p>
            ${isDuplicatePair(card) ? '' : ratingHtml(cardKey(card))}
            <div class="fiche-actions">
                ${buttons}
                ${card.fiche && !isDuplicatePair(card) ? `<button class="btn btn--outline" onclick="saveReviewSheet('${cardKey(card)}')">Enregistrer mes corrections</button>` : ''}
                ${CLOSING_HINTS[card.tab] ? `<span class="muted" style="font-size:13px;">${CLOSING_HINTS[card.tab]}</span>` : ''}
            </div>
        </article>`;
}

function renderAudit(sample) {
    const section = document.getElementById('auditSection');
    section.style.display = sample.length ? '' : 'none';
    document.getElementById('auditList').innerHTML = sample.map(item => {
        const link = safeLink(item.url);
        return `
        <div class="services-auto__row">
            <div class="services-auto__name">
                <strong>${escapeHtml(item.nom)}</strong> <span class="muted">· ${escapeHtml(item.adresse)}</span>
                ${item.signal ? `<p class="muted">La règle a lu : ${escapeHtml(item.signal)}</p>` : ''}
                ${link ? `<p><span class="muted">Lien actuel du lieu :</span> <a href="${link}" target="_blank" rel="noopener">${link}</a></p>`
                       : `<p><span class="muted">Pas de lien :</span> <a href="${searchUrl(item.nom, item.adresse)}" target="_blank" rel="noopener">rechercher sur Google</a></p>`}
            </div>
            <span class="spot-type">${escapeHtml(item.action)}</span>
            <button class="btn btn--outline btn--sm" onclick="confirmAudit(${item.id})">C'est juste</button>
            <button class="btn btn--outline btn--sm" onclick="cancelDecision(${item.id})">Annuler</button>
        </div>`;
    }).join('');
}

// Le menu « Type de problème », avec le nombre de lieux de chaque file ; counts vaut null quand il n'est pas connu.
function renderProblemMenu(counts) {
    document.getElementById('filterProblem').innerHTML = [['tous', 'Tous'], ...Object.entries(TABS)].map(([tab, label]) =>
        `<option value="${tab}" ${tab === currentTab ? 'selected' : ''}>${label}${counts ? ` (${counts[tab]})` : ''}</option>`).join('');
}

function render(data) {
    currentCards = data.cards;
    setRatingLabels(data.notation);
    // « tous » est déjà la somme des files : l'ajouter aux autres compterait tout deux fois.
    const waiting = data.counts.tous;
    document.getElementById('reviewsCount').style.display = '';
    document.getElementById('reviewsCount').textContent =
        waiting === 0 ? 'Rien à relire' : `${waiting} décision${waiting > 1 ? 's' : ''} en attente`;
    // Le nombre de lieux par type, dans le problème et la ville choisis.
    const chosenService = renderCategoryMenu(data.service_counts, true);
    // Le sous-filtre : les types précis de l'onglet choisi (Boulangerie, Marché...), seulement s'il y en a plusieurs.
    const typeSelect = document.getElementById('filterType');
    const chosenType = typeSelect.value;
    const byType = data.type_counts || {};
    const types = Object.keys(byType).sort((a, b) => byType[b] - byType[a] || a.localeCompare(b));
    const typeLabel = document.getElementById('filterTypeLabel');
    if (chosenService && (types.length > 1 || chosenType)) {
        const inTab = Object.values(byType).reduce((sum, count) => sum + count, 0);
        typeSelect.innerHTML = `<option value="">Tous (${inTab})</option>` + types.map(name =>
            `<option value="${escapeHtml(name)}" ${name === chosenType ? 'selected' : ''}>${escapeHtml(name || 'Sans type')} (${byType[name]})</option>`).join('');
        typeLabel.style.display = '';
    } else {
        typeSelect.innerHTML = '<option value="">Tous</option>';
        typeLabel.style.display = 'none';
    }

    renderProblemMenu(data.counts);

    allCities = data.cities;
    allTowns = data.towns || [];

    // Un lien à la fois : chaque fiche a son bouton Valider (le lot « à valider d'un coup » est retiré, 7 novembre 2026).
    document.getElementById('cardsList').innerHTML = data.cards.map(reviewCard).join('');
    renderEmptyNote(data);

    const more = document.getElementById('moreNote');
    more.textContent = `${data.cards.length} lieux affichés sur ${data.total} : les suivants apparaîtront une fois ceux-ci traités.`;
    more.style.display = data.total > data.cards.length ? '' : 'none';

    renderAudit(data.audit);
    document.getElementById('recentSection').style.display = data.recent.length ? '' : 'none';
    document.getElementById('recentList').innerHTML = data.recent.map(decision => `
        <p>${escapeHtml(decision.nom)} : <strong>${escapeHtml(decision.action)}</strong>
           ${decision.note ? `· « ${escapeHtml(decision.note)} »` : ''} · ${escapeHtml(decision.par)}, le ${escapeHtml(decision.le)}
           · <a href="#" onclick="cancelDecision(${decision.id}); return false;">annuler</a></p>`).join('');
}

// Rien à relire avec ces filtres. Une ville ou une commune choisie a pourtant des services : on le dit, avec un lien
// qui ouvre « Tous les services » sur elle, pour ne pas croire qu'elle n'en a aucun (carte #186).
function renderEmptyNote(data) {
    const note = document.getElementById('emptyNote');
    note.style.display = data.cards.length ? 'none' : '';
    const town = document.getElementById('filterTown').value;
    const name = document.getElementById('filterName').value.trim();
    // data.ville : la ville choisie, {id, name, departement}, ou null.
    const place = town ? { commune: town } : data.ville;
    if (name) {
        note.innerHTML = `Aucun service à relire ne correspond à « ${escapeHtml(name)} ». Pour le retrouver et le corriger :
            <a href="${window.APP_URLS.supervisionAllServices}?${placeParams(place)}">Tous les services</a>.`;
        return;
    }
    if (!place) {
        note.textContent = 'Rien à relire ici pour l\'instant.';
        return;
    }
    const link = `${window.APP_URLS.supervisionAllServices}?${placeParams(place)}`;
    note.innerHTML = `Rien à relire à ${escapeHtml(town || cityLabel(place))}. Ses services sont dans
        <a href="${link}">Tous les services</a>, pour les retrouver et les corriger.`;
}

// Redessine la page avec la file à jour et ses filtres (au chargement, et après une annulation : cancelDecision).
async function refresh() {
    // Le nom se tape lettre après lettre : une réponse en retard est ignorée (latestCall).
    const data = await latestCall(`/reviews/services?${reviewsQuery()}`);
    if (data) render(data);
}

// Vide la page de tout ce qui venait de la ville précédente : ses services, ses décisions à contrôler et ses nombres.
// Sans cela, après une erreur, on trancherait un service en se croyant dans la ville qu'on vient de choisir
// (cas réel : Saint-Aignan, le 28 décembre 2026). « Décidé récemment » reste : il vaut pour toutes les villes.
function clearReviews() {
    currentCards = [];
    document.getElementById('cardsList').innerHTML = '';
    document.getElementById('emptyNote').style.display = 'none';
    document.getElementById('moreNote').style.display = 'none';
    document.getElementById('reviewsCount').style.display = 'none';
    renderCategoryMenu(null, false);
    renderProblemMenu(null);
    renderAudit([]);
}

async function load() {
    try {
        showMessage('');
        await refresh();
    } catch (error) {
        clearReviews();
        showMessage(error.message);
    }
}

function selectTab(tab) {
    currentTab = tab || 'tous';
    load();
}

// Envoie la décision d'une carte (POST /decisions), avec la note de la proposition de l'agent si elle a été donnée,
// puis recharge la file. file : la file de la carte ; la décision tranche ses signaux.
// fiche : les corrections de la carte, enregistrées avec la confirmation (undefined sinon : le champ n'est pas envoyé).
// Un refus s'affiche sous les boutons de la carte, là où on regarde.
async function send(tab, poiId, action, note, months, fiche) {
    const key = `${tab}-${poiId}`;
    const card = document.querySelector(`[data-key="${key}"]`);
    try {
        cardMessage(card, '');
        await supervisionCall('/decisions', {
            method: 'POST',
            body: JSON.stringify({ objet: 'service', objet_ids: [poiId], file: tab, decision: action, note, mois: months, fiche,
                                   ...ratingOf(key) }),
        });
    } catch (error) {
        cardMessage(card, error.message);
        return;
    }
    forgetRating(key);
    // La décision annulée ensuite, la carte revient comme à l'ouverture, sans le choix d'avant.
    delete keptPlaces[key];
    try {
        await refresh();
    } catch (error) {
        showMessage('C\'est enregistré, mais la liste n\'a pas pu être rechargée : recharge la page.');
    }
}

// Les clés des fiches ouvertes dans la carte : celle du lieu, ou, dans « Doublons », celles des lieux gardés.
function cardSheetKeys(card) {
    return [...card.querySelectorAll('[data-fiche]')].map(sheet => sheet.dataset.fiche);
}

// Les changements d'une fiche encore à enregistrer. Valider la saison lit les mois cochés dans la fiche : ils n'en sont pas.
function sheetChanges(key, action) {
    const changes = ficheChanges(key);
    if (['valider_saison', 'pas_saisonnier'].includes(action)) {
        delete changes.statut_saison;
        delete changes.mois;
    }
    return changes;
}

// Les fiches de la carte qui ont des corrections non enregistrées : [{ key, changes }].
function changedSheets(card, action) {
    return cardSheetKeys(card).map(key => ({ key, changes: sheetChanges(key, action) }))
        .filter(sheet => Object.keys(sheet.changes).length);
}

// La note de la décision : celle de la première fiche ouverte.
function cardNote(card) {
    const keys = cardSheetKeys(card);
    return keys.length ? ficheNote(keys[0]) : '';
}

// Le message d'une décision refusée, sous les boutons de la carte : en haut de la page, on ne le voyait pas.
function cardMessage(card, text) {
    showMessage(text);
    const box = card && card.querySelector('.fiche-msg');
    if (!box) return;
    box.textContent = text;
    box.style.display = text ? '' : 'none';
    if (text) box.scrollIntoView({ block: 'nearest' });
}

const NOTHING_CHANGED = "Rien n'a changé";

// Une fiche corrigée va au service qu'elle décrit : dans « Doublons », ce peut être l'autre lieu, celui qu'on garde.
// file : la file de la carte ; corriger le champ qu'elle met en doute la tranche.
function saveSheetRequest(card, sheet) {
    return supervisionCall(`/services/${FICHES[sheet.key].poi_id}`, {
        method: 'PUT',
        body: JSON.stringify({ changes: sheet.changes, note: ficheNote(sheet.key), file: card.dataset.tab }),
    });
}

// Enregistre les fiches corrigées l'une après l'autre ; la page n'est redessinée qu'à la fin, sans quoi la seconde
// fiche perdrait sa saisie.
async function saveSheets(card, sheets) {
    for (const sheet of sheets) await saveSheetRequest(card, sheet);
}

async function saveReviewSheet(key) {
    const card = document.querySelector(`[data-key="${key}"]`);
    const sheets = changedSheets(card, null);
    if (!sheets.length) {
        cardMessage(card, 'Rien n\'a changé sur cette fiche.');
        return;
    }
    try {
        cardMessage(card, '');
        await saveSheets(card, sheets);
        await refresh();
    } catch (error) {
        cardMessage(card, error.message);
    }
}

// « Confirmer et afficher le lieu » : les corrections partent avec la confirmation, en une seule demande. En deux, le lien
// Google Maps enregistré confirmait déjà le service, et la confirmation qui suivait était refusée.
const CONFIRM_ACTION = 'valider_pepite';
// Les décisions d'un doublon qui gardent un lieu : les corrections de sa fiche sont enregistrées juste avant.
const SAVE_FIRST_ACTIONS = [...KEEP_ACTIONS, 'deux_lieux'];

async function decide(key, action) {
    const card = document.querySelector(`[data-key="${key}"]`);
    const months = [...card.querySelectorAll('.services-chip.is-on')].map(chip => Number(chip.dataset.month));
    const sheets = changedSheets(card, action);
    let confirmedSheet;
    if (sheets.length) {
        if (action === CONFIRM_ACTION) {
            // Un service à confirmer n'a qu'une fiche sur sa carte.
            confirmedSheet = sheets[0].changes;
        } else if (SAVE_FIRST_ACTIONS.includes(action)) {
            // Le lieu est gardé avec la fiche corrigée : on l'enregistre d'abord.
            // « Rien n'a changé » : la fiche en base est déjà celle de la saisie, on confirme quand même.
            try {
                await saveSheets(card, sheets);
            } catch (error) {
                if (!error.message.startsWith(NOTHING_CHANGED)) {
                    cardMessage(card, `Confirmation arrêtée : ${error.message}`);
                    return;
                }
            }
        } else if (!['retirer', 'retirer_les_deux'].includes(action)) {
            cardMessage(card, 'Tu as modifié la fiche : clique d\'abord « Enregistrer mes corrections », ou recharge la page pour oublier tes modifications.');
            return;
        }
    }
    send(card.dataset.tab, Number(card.dataset.poi), action, cardNote(card), months, confirmedSheet);
}

// « C'est juste » sur une décision de la règle tirée au sort : elle ne le sera plus (decisionGesture, page commune).
function confirmAudit(decisionId) {
    return decisionGesture(`/decisions/${decisionId}/audit`, { method: 'POST' });
}

document.addEventListener('DOMContentLoaded', () => {
    if (redirectIfLoggedOut()) return;
    document.getElementById('filterService').addEventListener('change', () => {
        // Un autre onglet n'a pas les mêmes types : le sous-filtre repart de « Tous ».
        document.getElementById('filterType').innerHTML = '<option value="">Tous</option>';
        load();
    });
    document.getElementById('filterType').addEventListener('change', load);
    searchOnNameInput();
    placeFromUrl();
    citySearch({ inputId: 'filterCitySearch', boxId: 'filterCitySuggestions', cityValue: city => city.id,
                 sources: () => ({ cities: allCities, towns: allTowns }), onChoose: chooseCity });
    document.getElementById('filterProblem').addEventListener('change', event => selectTab(event.target.value));
    load();
});
