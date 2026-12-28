// Étape 3 : choix du spot nuit (bivouac, aire, camping...) pour la journée en cours.
// Les textes des cartes arrivent prêts à afficher depuis l'API (catégorie prix,
// badge de vérification, icônes des services... préparés par display_utils.py).
//
// Squelette commun aux étapes : 1. Contexte du séjour → 2. Badge et titres →
// 3. Carte → 4. Chargement API → 5. Affichage → 6. Filtres → 7. Sélection et
// sauvegarde → 8. Fonctions exposées aux popups de la carte.

// --- 1. Contexte du séjour ---
// Lu au niveau du fichier : les fonctions de sélection (selectSpot...) appelées
// par les popups Leaflet et les boutons de la page en ont aussi besoin.
const { currentDay, selectedDays } = getTripContext();

// État de la carte accessible depuis ces mêmes fonctions globales.
let spotMap = null;
let spotMarkers = []; // { marker, spot }
// Spots déjà utilisés sur un jour précédent du même séjour (Map<spotId, dayNumber>) :
// un spot ne peut être choisi qu'une seule fois par séjour, il devient donc non sélectionnable.
let plannedSpotIds = new Map();

document.addEventListener('DOMContentLoaded', async function() {
    // --- 2. Badge et titres ---
    showDayBadge(currentDay, selectedDays);

    const hikeId = localStorage.getItem('selectedHiking');
    document.getElementById('step3Title').textContent = hikeId === 'no-hiking'
        ? `🌙 Jour ${currentDay} : Où dormir après cette journée détente ?`
        : `🌙 Jour ${currentDay} : Où dormir cette nuit ?`;
    document.getElementById('step3Subtitle').textContent =
        'Choisissez votre spot pour terminer parfaitement cette journée';

    const cityId = requireCity();
    if (!cityId) return;

    // --- 3. Carte ---
    spotMap = await createStepMap(48.4, -4.5, 12);

    // Centrer la page sur la carte à l'arrivée sur l'étape
    document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'center' });

    // Randonnée choisie à l'étape 2 : marqueur "Jx" + tracé GPX, pour situer les
    // spots par rapport à la journée. Sa position sert aussi à centrer la carte.
    const hikeMarkerPosition = await addChosenHikeToMap(spotMap, cityId, hikeId, currentDay);

    // --- 4. Chargement API ---
    let spotsLoadFailed = false;
    try {
        // Avec la rando du jour, les spots arrivent triés selon leur distance à son tracé.
        const hikeParam = hikeId && hikeId !== 'no-hiking' ? `&hike_id=${hikeId}` : '';
        // Le séjour et le jour donnent la date de la nuit : un lieu fermé qui aura rouvert est proposé.
        const { planId: tripPlanId } = getTripContext();
        const nightParam = tripPlanId ? `&plan_id=${tripPlanId}&day_number=${currentDay}` : '';
        const spots = await apiGet(`/api/step3/spots?city_id=${cityId}${hikeParam}${nightParam}`);

        if (spots && spots.length > 0) {
            // --- 5. Affichage ---
            const { planId } = getTripContext();
            ({ plannedSpotIds } = await loadPreviousDaysOnMap(spotMap, currentDay, planId));
            displaySpots(spots, spotMap, hikeMarkerPosition, plannedSpotIds);
        } else {
            document.getElementById('spotsSection').innerHTML = '<p>Aucun spot disponible pour cette zone.</p>';
            if (spotMap && hikeMarkerPosition) {
                spotMap.setView(hikeMarkerPosition, 13);
            }
        }
    } catch (error) {
        console.error('Erreur lors du chargement des spots:', error);
        document.getElementById('spotsSection').innerHTML = '<p>Erreur lors du chargement des spots.</p>';
        document.getElementById('step3Subtitle').textContent = 'Erreur lors du chargement des spots';
        spotsLoadFailed = true;
    }

    // --- 6. Filtres (gratuit / payant / autres) ---
    document.querySelectorAll('.filter-btn').forEach(btn => {
        btn.addEventListener('click', function() {
            const group = this.parentElement;
            group.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
            this.classList.add('active');
            filterSpotsByType(this.getAttribute('data-filter'));
        });
    });

    // Phrase dynamique initiale indiquant le nombre d'hébergements disponibles
    // (sauf en cas d'erreur de chargement : on garde le message d'erreur affiché)
    if (!spotsLoadFailed) filterSpotsByType('all');

    // Auto-afficher les spots
    document.getElementById('spotsSection').style.display = 'block';

    // « Autre hébergement » déjà choisi pour ce jour (retour sur l'étape) : la page le
    // montre, même quand la commune n'a aucun spot à lister.
    if (localStorage.getItem('selectedSpot') === 'autre_hebergement') showOtherLodgingChosen();
});

// --- 5. Affichage : liste des cartes de spots + marqueurs correspondants ---

function displaySpots(spots, map, hikeMarkerPosition, plannedSpotIds = new Map()) {
    const spotsSection = document.getElementById('spotsSection');
    const spotsList = spotsSection.querySelector('.spots-list');

    spotsList.innerHTML = '';
    spotsSection.style.display = 'block';

    // Créer les marqueurs et les cartes pour chaque spot
    const markerPositions = hikeMarkerPosition ? [hikeMarkerPosition] : [];
    // Avec une rando ce jour-là : d'abord les spots sur son trajet (on part à pied du
    // spot), puis les autres du plus proche au plus loin (ordre donné par l'API).
    const hasHikeDistances = spots.some(spot => spot.hike_distance_label);
    spots.forEach((spot, index) => {
        const plannedDay = plannedSpotIds.get(spot.id);
        if (hasHikeDistances && index === 0 && spot.on_hike) {
            spotsList.appendChild(spotSectionTitle('Sur le trajet de ta rando', 'tu pars à pied du spot', true));
        }
        if (hasHikeDistances && !spot.on_hike && (index === 0 || spots[index - 1].on_hike)) {
            spotsList.appendChild(spotSectionTitle(
                index === 0 ? 'Les spots, du plus proche au plus loin de ta rando' : 'Les autres spots, du plus proche au plus loin de ta rando'));
        }
        spotsList.appendChild(createSpotCard(spot, plannedDay));

        // Ajouter un marqueur sur la carte si disponible
        // zIndexOffset > 500 : passe au-dessus du marqueur "déjà planifié" (sans bouton)
        // dessiné par loadPreviousDaysOnMap pour ce même spot, sinon ce dernier
        // intercepte le clic et empêche de re-choisir le spot pour le jour courant.
        if (map && spot.latitude && spot.longitude) {
            // Tooltip d'aperçu au survol : nom + infos de base (type, note si dispo).
            const spotTipHtml =
                `<span class="map-tip__name">${escapeHtml(spot.name_label)}</span>` +
                `<span class="map-tip__stats">${escapeHtml(spot.type_label)}${spot.rating_label ? ' · ' + spot.rating_label : ''}</span>`;
            const TIP_OPTS = { direction: 'top', offset: [0, -30], className: 'map-tip', opacity: 1 };
            const marker = L.marker([spot.latitude, spot.longitude], { icon: buildSpotDivIcon(null, spot.on_hike), zIndexOffset: spot.on_hike ? 650 : 600 })
                .addTo(map)
                .bindPopup(buildSpotPopupContent(spot, false))
                .bindTooltip(spotTipHtml, TIP_OPTS)
                // Popup ouvert ⇒ on masque le tooltip (pas de double affichage), rétabli à la fermeture.
                .on('popupopen', function () { this.closeTooltip(); this.unbindTooltip(); })
                .on('popupclose', function () { if (!this.getTooltip()) this.bindTooltip(spotTipHtml, TIP_OPTS); })
                .on('mouseover', function () {
                    const isSelected = localStorage.getItem('selectedSpot') == spot.id;
                    if (!isSelected) setMarkerHovered(this, true);
                    const btn = document.getElementById(`select-spot-btn-${spot.id}`);
                    if (btn) {
                        const card = btn.closest('.spot-card');
                        if (card && !card.classList.contains('selected')) {
                            card.classList.add('map-hover');
                        }
                    }
                })
                .on('mouseout', function () {
                    const isSelected = localStorage.getItem('selectedSpot') == spot.id;
                    if (!isSelected) setMarkerHovered(this, false);
                    const btn = document.getElementById(`select-spot-btn-${spot.id}`);
                    if (btn) btn.closest('.spot-card')?.classList.remove('map-hover');
                });
            marker._tipHtml = spotTipHtml; // conservé pour re-brancher le tooltip après dé-sélection
            spotMarkers.push({ marker, spot });

            markerPositions.push([spot.latitude, spot.longitude]);
        }
    });

    // Centrer la carte : priorité à la rando, sinon fitBounds sur tous les spots
    if (map) {
        if (hikeMarkerPosition) {
            map.setView(hikeMarkerPosition, 13);
        } else if (markerPositions.length === 1) {
            map.setView(markerPositions[0], 12);
        } else if (markerPositions.length > 1) {
            map.fitBounds(markerPositions, { padding: [40, 40] });
        }
    }

    // Refléter une sélection déjà faite (cas du retour arrière depuis l'étape
    // services) : marqueurs, boutons, fiche sélectionnée, météo de la nuit ET
    // bouton « étape suivante ». Ce dernier restait caché jusqu'ici, car seul un
    // clic sur « Choisir » l'affichait, d'où l'impossibilité de repartir vers
    // l'étape 4 sans re-cliquer sur le spot déjà retenu.
    const previouslySelected = localStorage.getItem('selectedSpot');
    if (previouslySelected && previouslySelected !== 'autre_hebergement') {
        const selectedCard = document.getElementById(`select-spot-btn-${previouslySelected}`)?.closest('.spot-card');
        if (selectedCard) selectedCard.classList.add('selected');
        updateSpotSelectionUI(previouslySelected);
        revealNextStep();
    }
}

function spotSectionTitle(title, note, onHike = false) {
    const heading = document.createElement('div');
    heading.className = 'spots-section-title' + (onHike ? ' spots-section-title--hike' : '');
    heading.innerHTML = (onHike ? '<i class="fas fa-hiking" aria-hidden="true"></i> ' : '') + title
        + (note ? ` <span class="spots-section-title__note">${note}</span>` : '');
    return heading;
}

function createSpotCard(spot, plannedDay) {
    const card = document.createElement('div');
    card.className = 'spot-card' + (spot.on_hike ? ' spot-card--on-hike' : '');
    // Catégorie prix calculée côté Python (display_utils.spot_category), utilisée
    // par le filtre gratuit/payant/autres.
    card.setAttribute('data-type', spot.category);
    card.setAttribute('data-timing', 'same-day');

    const plannedBadge = plannedDay
        ? `<span class="status-badge planned">📌 Planifié J${plannedDay}</span>` : '';

    // Liste des services du spot (icône + nom, préparés côté Python)
    const servicesHTML = spot.services_display.length > 0
        ? spot.services_display.map(s => `<span class="feature">${s.icon} ${escapeHtml(s.name)}</span>`).join('')
        : '<span class="feature feature--none">Pas de service signalé</span>';

    // Le lien vers la source du spot : null s'il n'est pas en http ou https, et la fiche n'en montre alors pas.
    const sourceLink = safeLink(spot.url);

    // Les textes venus de la base passent par escapeHtml (map-helpers.js) : ils s'affichent en texte.
    // Seule exception, description_html : l'API l'a déjà échappée (spot_description_html), une seconde fois
    // montrerait ses balises au voyageur.
    card.innerHTML = `
        <div class="spot-content-grid">
            <!-- Infos du spot : type, vérifié et note au-dessus du nom -->
            <div class="spot-center">
                <div class="spot-tags">
                    ${spot.hike_distance_label ? `<span class="hike-distance${spot.on_hike ? ' hike-distance--on' : ''}">${spot.hike_distance_label}</span>` : ''}
                    <span class="spot-type">${escapeHtml(spot.type_label)}</span>
                    <span class="status-badge ${spot.badge.css}">${spot.badge.text}</span>
                </div>
                <!-- La note suit le nom : en bout d'étiquettes, elle passait seule à la ligne, collée à droite -->
                <h4>${escapeHtml(spot.name_label)}${spot.rating_label ? ` <span class="rating">${spot.rating_label}</span>` : ''}</h4>
                ${spot.address ? `<p class="spot-address"><i class="fas fa-map-marker-alt"></i> ${escapeHtml(spot.address)}</p>` : ''}
                ${spot.description_html ? `<p class="spot-description">${spot.description_html}</p>` : ''}
                <div class="spot-features">
                    ${servicesHTML}
                </div>
            </div>

            <!-- Boutons (et rappel si le spot est déjà planifié un autre jour) -->
            <div class="spot-right">
                ${plannedBadge}
                <!-- Le lien vers la source du spot reste : ce n'est pas une action sur la carte. Tous les spots en ont un
                     (aucun sans lien le 14 novembre 2026) : l'ancien bouton « Carte » prévu pour un spot sans lien est retiré. -->
                ${sourceLink
                    ? `<a href="${sourceLink}" target="_blank" rel="noopener" class="btn btn-outline btn-sm btn-external">Voir plus de détails ↗</a>`
                    : ''
                }
                <button class="btn btn-primary btn-sm" id="select-spot-btn-${spot.id}" onclick="selectSpot(${spot.id})">
                    ${plannedDay ? `Choisir aussi` : 'Choisir'}
                </button>
            </div>
        </div>
    `;

    // Survol de la carte de liste → met en évidence le marqueur correspondant sur la carte
    card.addEventListener('mouseenter', () => {
        const isSelected = localStorage.getItem('selectedSpot') == spot.id;
        if (isSelected) return;
        const markerData = spotMarkers.find(m => m.spot.id === spot.id);
        if (!markerData) return;
        setMarkerHovered(markerData.marker, true);
        // Aperçu nom + infos de base, et la carte se décale si le spot est hors du cadre.
        showMarkerOnHover(spotMap, markerData.marker);
    });
    card.addEventListener('mouseleave', () => {
        const markerData = spotMarkers.find(m => m.spot.id === spot.id);
        if (markerData) markerData.marker.closeTooltip(); // toujours fermer, même si sélectionné
        const isSelected = localStorage.getItem('selectedSpot') == spot.id;
        if (isSelected) return;
        if (markerData) setMarkerHovered(markerData.marker, false);
    });
    // Clic sur le spot : la carte se centre sur lui et ouvre sa bulle. Un clic sur un bouton ou un lien
    // (« Choisir », « Voir plus de détails ↗ ») fait déjà son travail : « Choisir » centre la carte lui-même.
    card.addEventListener('click', event => {
        if (event.target.closest('button, a')) return;
        showSpotOnMap(spot.id);
    });

    return card;
}

// --- 6. Filtres : liste et marqueurs suivent le même filtre prix ---

function filterSpotsByType(filter) {
    let matchCount = 0;
    document.querySelectorAll('.spot-card').forEach(card => {
        const cardType = card.getAttribute('data-type');
        const matches = filter === 'all' || cardType === filter;
        card.style.display = matches ? '' : 'none';
        if (matches) matchCount++;
    });

    // Appliquer le même filtre aux marqueurs de la carte
    spotMarkers.forEach(({ marker, spot }) => {
        const matches = filter === 'all' || spot.category === filter;
        if (!spotMap) return;
        if (matches && !spotMap.hasLayer(marker)) {
            marker.addTo(spotMap);
        } else if (!matches && spotMap.hasLayer(marker)) {
            spotMap.removeLayer(marker);
        }
    });

    // Phrase dynamique indiquant le nombre de spots correspondant au filtre actif
    const subtitleEl = document.getElementById('step3Subtitle');
    if (subtitleEl) subtitleEl.textContent = matchCountSubtitle(matchCount, 'spot', 'm');
}

// --- 7. Sélection et sauvegarde ---

// Un spot est retenu : bouton « étape suivante » et météo de la nuit. Appelé au clic
// de sélection comme à la restauration d'un choix existant.
// Contrairement aux étapes 2 et 4, on n'appelle pas showNextOrSkip, qui cacherait le
// bouton « Autre hébergement » : une voyageuse qui apprend qu'elle dormira chez des
// amis doit pouvoir le choisir après coup, même avec un spot déjà retenu.
function revealNextStep() {
    const nightWeather = document.getElementById('nightWeather');
    if (nightWeather) nightWeather.style.display = 'block';
    document.getElementById('nextStepBtn').style.display = '';
    markOtherLodgingButton(false);
}

// Rouverte après « autre hébergement », l'étape montre ce choix : le bouton apparaît
// choisi, comme un spot « ✓ Sélectionné », et la voyageuse peut continuer sans le refaire.
function showOtherLodgingChosen() {
    document.getElementById('nextStepBtn').style.display = '';
    markOtherLodgingButton(true);
}

// Le bouton « Autre hébergement » de la barre du bas, marqué choisi ou non.
// Il reste cliquable dans les deux cas : un clic enregistre le choix et passe aux services.
function markOtherLodgingButton(isChosen) {
    const button = document.getElementById('skipBtn');
    if (!button) return;
    button.textContent = isChosen ? '✓ Autre hébergement' : 'Autre hébergement (ami, hôtel, chez soi…)';
    button.classList.toggle('btn-selected', isChosen);
}

// Met à jour l'icône des marqueurs, le contenu des popups et les boutons des cartes
function updateSpotSelectionUI(spotId) {
    const TIP_OPTS = { direction: 'top', offset: [0, -30], className: 'map-tip', opacity: 1 };
    spotMarkers.forEach(({ marker, spot }) => {
        const isSelected = spot.id == spotId;
        marker.setIcon(isSelected ? buildSpotSelectedDivIcon() : buildSpotDivIcon(null, spot.on_hike));
        marker.setPopupContent(buildSpotPopupContent(spot, isSelected));
        // Spot choisi : pas de tooltip de survol (le marqueur vert suffit) ; rétabli sinon.
        if (isSelected) { marker.closeTooltip(); marker.unbindTooltip(); }
        else if (!marker.getTooltip() && marker._tipHtml) marker.bindTooltip(marker._tipHtml, TIP_OPTS);

        const cardBtn = document.getElementById(`select-spot-btn-${spot.id}`);
        if (cardBtn) {
            cardBtn.textContent = isSelected ? '✓ Sélectionné' : 'Choisir';
            cardBtn.classList.toggle('btn-selected', isSelected);
            cardBtn.classList.toggle('btn-primary', !isSelected);
        }
    });
}

// --- 8. Fonctions exposées aux popups Leaflet et aux boutons de la page ---
// Déclarées au niveau du fichier (et donc accessibles via window.*) : les popups
// les appellent par leur nom dans des attributs onclick.

function selectSpot(spotId) {
    document.querySelectorAll('.spot-card').forEach(card => card.classList.remove('selected'));
    const cardBtn = document.getElementById(`select-spot-btn-${spotId}`);
    if (cardBtn) {
        const card = cardBtn.closest('.spot-card');
        card.classList.add('selected');
        card.classList.remove('highlight-frame');
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    localStorage.setItem('selectedSpot', spotId);
    updateSpotSelectionUI(spotId);
    revealNextStep();

    // Concept unifié : après le choix, la carte se centre sur le spot et le popup se ferme
    // (marqueur vert + fiche verte = sélection), comme pour la rando de l'étape 2.
    const markerData = spotMarkers.find(m => m.spot.id == spotId);
    if (markerData) centerMapOnMarker(spotMap, markerData.marker);
    if (spotMap) spotMap.closePopup();

    saveDayChoice('step3', { spot_id: spotId, day_number: currentDay }, 'spot');
}

// Bouton « Autre hébergement » de la barre du bas : pas de spot RandoVanGo cette nuit.
// On attend la sauvegarde avant de passer aux services (sinon la requête est coupée).
async function skipSpot() {
    document.querySelectorAll('.spot-card').forEach(card => card.classList.remove('selected'));
    localStorage.setItem('selectedSpot', 'autre_hebergement');
    updateSpotSelectionUI(null);
    // Réinitialise spot_id en base
    await saveDayChoice('step3', { spot_id: null, day_number: currentDay }, 'spot');
    window.location.href = window.APP_URLS.step4;
}

// Bouton "Détail" du popup carte : amène à la carte du spot dans la liste et l'encadre
function showSpotDetail(spotId) {
    const btn = document.getElementById(`select-spot-btn-${spotId}`);
    if (!btn) return;
    const card = btn.closest('.spot-card');
    document.querySelectorAll('.spot-card.highlight-frame').forEach(c => c.classList.remove('highlight-frame'));
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    card.classList.add('highlight-flash', 'highlight-frame');
    setTimeout(() => card.classList.remove('highlight-flash'), 1400);
}

// Contenu du popup d'un spot, avec le bouton "Choisir" qui reflète l'état sélectionné
function buildSpotPopupContent(spot, isSelected) {
    return `<b>${escapeHtml(spot.name_label)}</b><br>${escapeHtml(spot.type)}
        ${spot.address ? `<br><small>📍 ${escapeHtml(spot.address)}</small>` : ''}
        <div style="margin-top:6px;display:flex;gap:6px;">
            <button class="btn btn-outline btn-sm" onclick="showSpotDetail(${spot.id})">Détail</button>
            <button class="btn btn-sm ${isSelected ? 'btn-selected' : 'btn-primary'}" onclick="selectSpot(${spot.id})">
                ${isSelected ? '✓ Sélectionné' : 'Choisir'}
            </button>
        </div>`;
}

// Clic sur un spot de la liste : centre la carte sur lui et ouvre sa bulle (avec « Détail » et « Choisir »).
function showSpotOnMap(spotId) {
    const markerData = spotMarkers.find(m => m.spot.id === spotId);
    if (!markerData) return;
    centerMapOnMarker(spotMap, markerData.marker);
    markerData.marker.openPopup();
}
