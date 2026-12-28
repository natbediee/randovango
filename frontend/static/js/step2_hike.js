// Étape 2 : choix de la randonnée de la journée. Les textes des cartes arrivent
// prêts à afficher depuis l'API (badge, catégorie de durée, couleur du tracé...
// préparés par display_utils.py) ; le JS affiche la liste, la carte et les tracés
// GPX, et applique les filtres difficulté/durée.
//
// Squelette commun aux étapes : 1. Contexte du séjour → 2. Badge et titres →
// 3. Carte → 4. Chargement API → 5. Affichage → 6. Filtres → 7. Sélection et
// sauvegarde → 8. Fonctions exposées aux popups de la carte.

document.addEventListener('DOMContentLoaded', async function () {
    // --- 1. Contexte du séjour ---
    const { currentDay, selectedDays, planId } = getTripContext();

    // --- 2. Badge et titres ---
    showDayBadge(currentDay, selectedDays);
    document.getElementById('step2Title').textContent =
        `🥾 Jour ${currentDay} : Choisissez votre randonnée`;
    document.getElementById('step2Subtitle').textContent =
        'Sélectionnez l\'activité principale qui rythmera votre journée';

    const cityId = requireCity();
    if (!cityId) return;

    // --- 3. Carte ---
    let hikingMarkers = [];  // { marker, hike, polyline }
    // Recommandations « En chemin » de Vany : lieux à moins de 400 m du tracé de
    // chaque rando, { idRando: [lieux dans l'ordre de la marche] }, et leurs
    // pastilles numérotées sur la carte (une seule rando à la fois).
    let tipsByHikeId = {};
    let tipsLayer = null;
    let viewedHikeId = null;  // rando montrée par un clic dans la liste : ses lieux restent sur la carte après le survol
    // L'API refuse plus de 7 randos par demande (MAX_TRAIL_TIPS_HIKES, backend/api/trip_limits.py).
    const TRAIL_TIPS_BATCH_SIZE = 7;
    const TIPS_SHOWN = 2;  // au-delà, « + N autres » : une rando à 6 lieux allongerait trop la liste

    // Filtres actifs (doivent être initialisés avant le premier appel à applyFilters(),
    // déclenché dès le chargement initial des randonnées)
    let activeDifficultyFilter = 'all';
    let activeDurationFilter = 'all';

    const hikeMap = await createStepMap(48.4, -4.5, 12);

    // Centrer la page sur la carte à l'arrivée sur l'étape
    document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'center' });

    // Marqueur bleu de la ville (centre de recherche des randonnées)
    try {
        const cities = await apiGet('/api/step1/cities');
        const selectedCity = cities.find(c => c.id == cityId);
        if (selectedCity && hikeMap) {
            const cityIcon = L.divIcon({
                className: 'custom-div-icon',
                html: `<div style="background-color: #339af0; width: 24px; height: 24px; border-radius: 50%; border: 3px solid white; box-shadow: 0 3px 8px rgba(0,0,0,0.4);"></div>`,
                iconSize: [24, 24],
                iconAnchor: [12, 12]
            });
            L.marker([selectedCity.latitude, selectedCity.longitude], { icon: cityIcon })
                .addTo(hikeMap)
                .bindPopup(`<b>📍 ${escapeHtml(selectedCity.name)}</b><br>Centre de recherche`);
            hikeMap.setView([selectedCity.latitude, selectedCity.longitude], 12);
        }
    } catch (error) {
        console.error('Erreur lors de la récupération de la ville:', error);
    }

    // --- 4. Chargement API ---
    // Charger les randonnées (et leurs tracés GPX) depuis l'API, ou depuis le cache
    // de session si elles ont déjà été chargées pour cette ville lors d'un jour
    // précédent du même séjour. Le numéro de version de la clé invalide les anciens
    // caches : "v2" pour les champs prêts à afficher ajoutés par l'API, "v3" pour
    // le tri par distance à la ville, "v4" pour l'heure de départ (schedule_label),
    // "v5" pour les descriptions dont l'API décode les accents (&eacute; → é).
    try {
        const cacheKey = `hikesCache_v5_${cityId}`;
        let hikes, tracesByHikeId;
        try {
            const cached = JSON.parse(sessionStorage.getItem(cacheKey));
            if (cached && Array.isArray(cached.hikes)) {
                hikes = cached.hikes;
                tracesByHikeId = cached.traces || {};
            }
        } catch { /* cache absent ou corrompu : on ignore et on recharge depuis l'API */ }

        if (!hikes) {
            // Randonnées dans un rayon de 5 km autour de la ville
            hikes = await apiGet(`/api/step2/hikes?city_id=${cityId}&distance_km=5`);

            // Charger le tracé GPX de chaque randonnée
            tracesByHikeId = {};
            await Promise.all(hikes.map(async (hike) => {
                try {
                    const traceData = await apiGet(`/api/step2/hike/${hike.id}/trace`);
                    if (traceData.points && traceData.points.length > 0) {
                        tracesByHikeId[hike.id] = traceData.points.map(p => [p.lat, p.lon]);
                    }
                } catch (err) {
                    console.error(`Erreur chargement tracé GPX pour la randonnée ${hike.id}:`, err);
                }
            }));

            try {
                sessionStorage.setItem(cacheKey, JSON.stringify({ hikes, traces: tracesByHikeId }));
            } catch (e) {
                console.warn('Cache des randonnées non sauvegardé (sessionStorage plein ?)', e);
            }
        }

        // --- 5. Affichage : jours déjà planifiés, liste des cartes, marqueurs, tracés ---
        const { plannedHikeIds } = await loadPreviousDaysOnMap(hikeMap, currentDay, planId);
        tipsByHikeId = await loadTrailTips(hikes);
        displayHikes(hikes, plannedHikeIds);
        applyFilters();

        // Revenir sur cette étape (ex. depuis l'étape spot) avec une rando déjà choisie :
        // réafficher le bouton « Valider la rando et continuer », masqué au chargement.
        const restoredSelection = localStorage.getItem('selectedHiking');
        showNextOrSkip(Boolean(restoredSelection) && restoredSelection !== 'no-hiking');

        if (hikeMap && hikes.length > 0) {
            hikes.forEach(hike => {
                // Tooltip d'aperçu au survol : nom + infos de base (distance, durée, difficulté).
                const hikeTipHtml =
                    `<span class="map-tip__name">🥾 ${escapeHtml(hike.name)}</span>` +
                    `<span class="map-tip__stats">${escapeHtml(hike.summary_label)} · ${escapeHtml(hike.difficulty_label)}</span>`;
                const TIP_OPTS = { direction: 'top', offset: [0, -30], className: 'map-tip', opacity: 1 };
                const marker = L.marker([hike.start_latitude, hike.start_longitude], { icon: buildHikeDivIcon() })
                    .addTo(hikeMap)
                    .bindPopup(buildHikePopupContent(hike, false))
                    .bindTooltip(hikeTipHtml, TIP_OPTS)
                    // Tant que le popup (avec boutons) est ouvert, on retire le tooltip
                    // (sans bouton) pour ne pas afficher deux fois la même rando.
                    .on('popupopen', function () { this.closeTooltip(); this.unbindTooltip(); })
                    .on('popupclose', function () { if (!this.getTooltip()) this.bindTooltip(hikeTipHtml, TIP_OPTS); })
                    .on('mouseover', function () {
                        const isSelected = localStorage.getItem('selectedHiking') == hike.id;
                        if (!isSelected) setMarkerHovered(this, true);
                        highlightHikeTrace(hike.id, true);
                        const btn = document.getElementById(`select-hike-btn-${hike.id}`);
                        if (btn) {
                            const card = btn.closest('.hiking-card');
                            if (card && !card.classList.contains('selected')) {
                                card.classList.add('map-hover');
                            }
                        }
                    })
                    .on('mouseout', function () {
                        const isSelected = localStorage.getItem('selectedHiking') == hike.id;
                        if (!isSelected) setMarkerHovered(this, false);
                        highlightHikeTrace(hike.id, false);
                        const btn = document.getElementById(`select-hike-btn-${hike.id}`);
                        if (btn) btn.closest('.hiking-card')?.classList.remove('map-hover');
                    });
                hikingMarkers.push({ marker, hike, polyline: null });

                // Survol de la carte liste → marqueur orange (handler attaché ici pour capturer marker directement)
                const btn = document.getElementById(`select-hike-btn-${hike.id}`);
                if (btn) {
                    const card = btn.closest('.hiking-card');
                    if (card) {
                        card.addEventListener('mouseenter', () => {
                            const isSelected = localStorage.getItem('selectedHiking') == hike.id;
                            highlightHikeTrace(hike.id, true);
                            showTipsOnMap(hike.id);
                            if (isSelected) return;
                            setMarkerHovered(marker, true);
                            // Aperçu nom + infos de base sur la carte, qui se décale si la rando est hors du cadre.
                            showMarkerOnHover(hikeMap, marker);
                        });
                        // Clic sur la rando : la carte se centre sur son départ (le bouton « Voir » a disparu).
                        // Un clic sur un bouton, un lien ou « + N autres » fait déjà son travail : « Choisir »
                        // centre la carte lui-même, et un second centrage couperait l'animation du premier.
                        card.addEventListener('click', event => {
                            if (event.target.closest('button, a, summary')) return;
                            showHikingMap(hike.id);
                        });
                        card.addEventListener('mouseleave', () => {
                            const isSelected = localStorage.getItem('selectedHiking') == hike.id;
                            highlightHikeTrace(hike.id, false);
                            showTipsOnMap(viewedHikeId ?? localStorage.getItem('selectedHiking'));
                            marker.closeTooltip();
                            if (!isSelected) setMarkerHovered(marker, false);
                        });
                    }
                }
            });

            // Dessiner le tracé GPX de chaque randonnée sur la carte (déjà en mémoire :
            // venant du réseau ou du cache de session). La couleur de chaque tracé est
            // calculée côté Python (hike.color, dégradé de bleus).
            hikes.forEach(hike => {
                const latlngs = tracesByHikeId[hike.id];
                if (!latlngs || latlngs.length === 0) return;
                const entry = hikingMarkers.find(m => m.hike.id === hike.id);
                // Aperçu au survol du tracé lui-même (nom + infos de base), en plus du
                // marqueur de départ. Tooltip « sticky » : il suit le curseur le long du
                // tracé. Masqué quand le popup du tracé est ouvert (pas de doublon).
                const traceTipHtml =
                    `<span class="map-tip__name">🥾 ${escapeHtml(hike.name)}</span>` +
                    `<span class="map-tip__stats">${escapeHtml(hike.summary_label)} · ${escapeHtml(hike.difficulty_label)}</span>`;
                const TRACE_TIP_OPTS = { sticky: true, className: 'map-tip', opacity: 1 };
                const polyline = L.polyline(latlngs, { color: hike.color, weight: 3, opacity: 0.8 })
                    .addTo(hikeMap)
                    .bindPopup(buildHikePopupContent(hike, localStorage.getItem('selectedHiking') == hike.id))
                    .bindTooltip(traceTipHtml, TRACE_TIP_OPTS)
                    .on('popupopen', function () { this.closeTooltip(); this.unbindTooltip(); })
                    .on('popupclose', function () { if (!this.getTooltip()) this.bindTooltip(traceTipHtml, TRACE_TIP_OPTS); })
                    .on('mouseover', function () { highlightHikeTrace(hike.id, true); })
                    .on('mouseout', function () { highlightHikeTrace(hike.id, false); });
                if (entry) entry.polyline = polyline;
            });

            // Refléter sur la carte et les boutons une éventuelle sélection déjà faite
            const previouslySelected = localStorage.getItem('selectedHiking');
            if (previouslySelected && previouslySelected !== 'no-hiking') {
                updateSelectionUI(previouslySelected);
                showTipsOnMap(previouslySelected);
                // Centrer la carte sur la rando déjà sélectionnée
                const selectedMarkerData = hikingMarkers.find(m => m.hike.id == previouslySelected);
                if (selectedMarkerData) {
                    hikeMap.setView(
                        [selectedMarkerData.hike.start_latitude, selectedMarkerData.hike.start_longitude],
                        14
                    );
                    selectedMarkerData.marker.openPopup();
                }
            } else {
                // Aucune sélection : recadrer pour montrer tous les marqueurs et tracés
                const allLayers = hikingMarkers.flatMap(m => m.polyline ? [m.marker, m.polyline] : [m.marker]);
                const group = L.featureGroup(allLayers);
                hikeMap.fitBounds(group.getBounds(), { padding: [40, 40] });
            }
        }
    } catch (error) {
        console.error('Erreur:', error);
        document.getElementById('hikingList').innerHTML = '<p style="text-align: center; color: red;">Erreur lors du chargement des randonnées</p>';
        document.getElementById('step2Subtitle').textContent = 'Erreur lors du chargement des randonnées';
    }

    // Demande les recommandations « En chemin » de toutes les randos de la ville, par paquets de 7.
    // Kaysersberg a 12 randos : demandées d'un coup, l'API les refusait et aucun conseil ne s'affichait.
    // Si un paquet échoue, les conseils des autres paquets s'affichent quand même.
    async function loadTrailTips(hikes) {
        const batches = [];
        for (let start = 0; start < hikes.length; start += TRAIL_TIPS_BATCH_SIZE) {
            batches.push(hikes.slice(start, start + TRAIL_TIPS_BATCH_SIZE));
        }
        const tips = {};
        await Promise.all(batches.map(async batch => {
            try {
                const hikeIds = batch.map(hike => hike.id).join(',');
                Object.assign(tips, await apiGet(`/api/pepites/trail-tips?hike_ids=${hikeIds}`));
            } catch (err) {
                console.error('Recommandations de Vany indisponibles :', err);  // la liste s'affiche sans
            }
        }));
        return tips;
    }

    // Recommandation de Vany sur une carte de rando : les TIPS_SHOWN premiers lieux en
    // chemin, les suivants derrière « + N autres ».
    function vanyTipsHtml(tips) {
        if (!tips.length) return '';
        // Première phrase de la description seulement : la seconde redit souvent que le
        // lieu est sur le parcours, ce que l'encadré dit déjà, et la carte s'allongeait.
        const firstSentence = text => (text || '').split(/(?<=[.!?])\s/)[0];
        // Pas de numéro devant les lieux : la carte montre le chapeau de Vany, pas de
        // numéro, et un « 2 » ici ne renverrait à rien.
        const line = tip => `
            <p class="vany-tips__item"><strong>${escapeHtml(tip.nom)}</strong>${tip.description ? ' - ' + escapeHtml(firstSentence(tip.description)) : ''}</p>`;
        const more = tips.length > TIPS_SHOWN
            ? `<details class="vany-tips__more"><summary>+ ${tips.length - TIPS_SHOWN} autre${tips.length - TIPS_SHOWN > 1 ? 's' : ''}</summary>
                 ${tips.slice(TIPS_SHOWN).map(line).join('')}</details>`
            : '';
        return `
            <div class="vany-tips">
                <div class="vany-tips__head">
                    <i class="pepite-icon" aria-hidden="true"></i>
                    <div><span class="vany-tips__eyebrow">La recommandation de Vany</span>
                         <span class="vany-tips__title">En chemin, ne manque pas</span></div>
                </div>
                ${tips.slice(0, TIPS_SHOWN).map(line).join('')}${more}
            </div>`;
    }

    // Lieux en chemin d'une rando (survolée ou choisie) : le chapeau de Vany sur la carte,
    // et le nom du lieu dans une infobulle au survol, sans avoir à cliquer.
    // Au clavier, Leaflet rend chaque marqueur atteignable avec Tab et ouvre la même
    // infobulle quand il reçoit le focus ; le lecteur d'écran la lit après le nom.
    function showTipsOnMap(hikeId) {
        if (!hikeMap) return;
        if (tipsLayer) tipsLayer.remove();
        // Décalage vers le haut : la moitié de la pastille (26 px) et un peu d'air.
        const tipOptions = { direction: 'top', offset: [0, -14], className: 'map-tip', opacity: 1 };
        tipsLayer = L.layerGroup((tipsByHikeId[hikeId] || []).map(tip =>
            L.marker([tip.latitude, tip.longitude], { icon: buildTrailTipIcon(tip.nom) })
                .bindTooltip(
                    `<span class="map-tip__name">${escapeHtml(tip.nom)}</span>` +
                    '<span class="map-tip__stats">En chemin, la recommandation de Vany</span>',
                    tipOptions)
        )).addTo(hikeMap);
    }

    // --- 5. Affichage : liste des cartes de randonnées ---
    // plannedDays : Map<hikeId → dayNumber> pour les randos déjà planifiées
    function displayHikes(hikes, plannedDays = new Map()) {
        const hikingList = document.getElementById('hikingList');
        hikingList.innerHTML = '';

        if (hikes.length === 0) {
            hikingList.innerHTML = '<p style="text-align: center;">Aucune randonnée disponible pour cette ville</p>';
            return;
        }

        hikes.forEach(hike => {
            const selectedHiking = localStorage.getItem('selectedHiking');
            const isSelected = selectedHiking && selectedHiking == hike.id;
            const plannedDay = plannedDays.get(hike.id);
            const plannedBadge = plannedDay
                ? `<span class="status-badge planned">📌 Planifié J${plannedDay}</span>` : '';

            const card = document.createElement('div');
            card.className = 'hiking-card' + (isSelected ? ' selected' : '');
            // Attributs lus par les filtres difficulté/durée (applyFilters)
            card.setAttribute('data-difficulty', hike.difficulty_css);
            card.setAttribute('data-duration', hike.duration_category);

            // Les textes venus de la base passent par escapeHtml (map-helpers.js) : ils s'affichent en texte.
            card.innerHTML = `
                <div class="hiking-info">
                    <div class="hiking-title">
                        <h3>${escapeHtml(hike.name)}</h3>
                        <span class="status-badge ${hike.badge.css}">${hike.badge.text}</span>
                    </div>
                    <p class="hiking-description">${escapeHtml(hike.description_label)}</p>
                    <div class="hiking-stats">
                        <span class="stat"><i class="fas fa-clock"></i>${hike.duration}h</span>
                        <span class="stat"><i class="fas fa-route"></i>${hike.distance_km} km</span>
                        <span class="stat"><i class="fas fa-mountain"></i>+${hike.elevation_gain_m}m</span>
                        <span class="stat difficulty-${escapeHtml(hike.difficulty_css)}">
                            <i class="fas fa-signal"></i>${escapeHtml(hike.difficulty_label)}
                        </span>
                    </div>
                    ${hike.schedule_label ? `<p class="hiking-schedule"><i class="far fa-clock" aria-hidden="true"></i> ${hike.schedule_label}</p>` : ''}
                    ${vanyTipsHtml(tipsByHikeId[hike.id] || [])}
                </div>
                <div class="hiking-actions">
                    ${plannedBadge}
                    <button class="btn ${isSelected ? 'btn-selected' : 'btn-primary'}" id="select-hike-btn-${hike.id}" onclick="selectHiking(${hike.id})">
                        ${isSelected ? '✓ Sélectionné' : (plannedDay ? `Choisir aussi` : 'Choisir')}
                    </button>
                </div>
            `;

            hikingList.appendChild(card);
        });
    }

    // --- 6. Filtres difficulté/durée : liste et carte suivent les mêmes filtres ---
    document.querySelectorAll('.filter-btn').forEach(btn => {
        btn.addEventListener('click', function () {
            const group = this.parentElement;
            const filterType = group.querySelector('label').textContent.includes('Difficulté') ? 'difficulty' : 'duration';
            const filterValue = this.getAttribute('data-filter');

            // Mettre à jour le bouton actif dans le groupe
            group.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
            this.classList.add('active');

            if (filterType === 'difficulty') {
                activeDifficultyFilter = filterValue;
            } else {
                activeDurationFilter = filterValue;
            }

            applyFilters();
        });
    });

    function applyFilters() {
        const hikingCards = document.querySelectorAll('.hiking-card');
        let matchCount = 0;

        hikingCards.forEach(card => {
            const matchesDifficulty = activeDifficultyFilter === 'all'
                || card.getAttribute('data-difficulty') === activeDifficultyFilter;
            const matchesDuration = activeDurationFilter === 'all'
                || card.getAttribute('data-duration') === activeDurationFilter;

            if (matchesDifficulty && matchesDuration) {
                card.style.display = 'flex';
                matchCount++;
            } else {
                card.style.display = 'none';
            }
        });

        // Phrase dynamique indiquant le nombre de randonnées correspondant aux filtres actifs
        const subtitleEl = document.getElementById('step2Subtitle');
        if (subtitleEl) subtitleEl.textContent = matchCountSubtitle(matchCount, 'randonnée', 'f');

        // Répercuter le même filtre sur la carte : masquer marqueurs et tracés
        // des randonnées qui ne correspondent pas (sinon la carte continue d'afficher
        // toutes les randos même quand la liste est filtrée).
        if (hikeMap) {
            hikingMarkers.forEach(({ marker, hike, polyline }) => {
                const matches = (activeDifficultyFilter === 'all' || hike.difficulty_css === activeDifficultyFilter)
                    && (activeDurationFilter === 'all' || hike.duration_category === activeDurationFilter);

                if (matches) {
                    if (!hikeMap.hasLayer(marker)) marker.addTo(hikeMap);
                    if (polyline && !hikeMap.hasLayer(polyline)) polyline.addTo(hikeMap);
                } else {
                    if (hikeMap.hasLayer(marker)) hikeMap.removeLayer(marker);
                    if (polyline && hikeMap.hasLayer(polyline)) hikeMap.removeLayer(polyline);
                }
            });
        }
    }

    // Contenu du popup d'une randonnée, avec le bouton "Choisir" qui reflète l'état sélectionné
    function buildHikePopupContent(hike, isSelected) {
        return `<b>🥾 ${escapeHtml(hike.name)}</b><br>${escapeHtml(hike.summary_label)}
            <div style="margin-top:6px;display:flex;gap:6px;">
                <button class="btn btn-outline btn-sm" onclick="showHikeDetail(${hike.id})">Détail</button>
                <button class="btn btn-sm ${isSelected ? 'btn-selected' : 'btn-primary'}" onclick="selectHiking(${hike.id})">
                    ${isSelected ? '✓ Sélectionné' : 'Choisir'}
                </button>
            </div>`;
    }

    // Survol d'un tracé (marqueur ou carte de liste) : le met en évidence sur la carte
    function highlightHikeTrace(hikeId, hovered) {
        const entry = hikingMarkers.find(m => m.hike.id == hikeId);
        if (!entry || !entry.polyline) return;
        const isSelected = localStorage.getItem('selectedHiking') == hikeId;
        if (isSelected) return; // le tracé sélectionné garde son style vert
        entry.polyline.setStyle(hovered
            ? { color: '#7FC4CC', weight: 5, opacity: 1 }
            : { color: entry.hike.color, weight: 3, opacity: 0.8 });
        if (hovered) entry.polyline.bringToFront();
    }

    // --- 7. Sélection : met à jour marqueurs, tracés, popups et boutons des cartes ---
    function updateSelectionUI(hikingId) {
        hikingMarkers.forEach(({ marker, hike, polyline }) => {
            const isSelected = hike.id == hikingId;
            marker.setIcon(isSelected ? buildHikeSelectedDivIcon() : buildHikeDivIcon());
            marker.setPopupContent(buildHikePopupContent(hike, isSelected));
            if (polyline) {
                polyline.setPopupContent(buildHikePopupContent(hike, isSelected));
                polyline.setStyle(isSelected
                    ? { color: '#256870', weight: 5, opacity: 1 }
                    : { color: hike.color, weight: 3, opacity: 0.8 });
                if (isSelected) polyline.bringToFront();
            }

            const cardBtn = document.getElementById(`select-hike-btn-${hike.id}`);
            if (cardBtn) {
                cardBtn.textContent = isSelected ? '✓ Sélectionné' : 'Choisir';
                cardBtn.classList.toggle('btn-selected', isSelected);
                cardBtn.classList.toggle('btn-primary', !isSelected);
            }
        });
    }

    // --- 8. Fonctions exposées aux popups Leaflet et aux boutons de la page ---
    // Attachées explicitement à window : les popups les appellent par leur nom
    // dans des attributs onclick.

    // Bouton "Détail" du popup carte : amène à la carte de la randonnée dans la liste
    window.showHikeDetail = function (hikeId) {
        const btn = document.getElementById(`select-hike-btn-${hikeId}`);
        if (!btn) return;
        const card = btn.closest('.hiking-card');
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        card.classList.add('highlight-flash');
        setTimeout(() => card.classList.remove('highlight-flash'), 1400);
    };

    // Clic sur une randonnée de la liste : amène à la carte, centre sur le départ de la
    // rando et ouvre son popup. Même geste que pour les services de l'étape 4.
    function showHikingMap(hikeId) {
        const markerData = hikingMarkers.find(m => m.hike.id === hikeId);
        if (!hikeMap || !markerData) return;
        // Ne faire défiler la page que si la carte n'est pas déjà visible (en mobile, elle
        // est au-dessus de la liste). Sur ordinateur, elle reste à côté de la liste : faire
        // défiler la page amenait le curseur sur une autre rando, dont le survol prenait
        // alors la main sur la carte (son tracé, son aperçu, ses lieux en chemin).
        const mapBox = document.getElementById('map').getBoundingClientRect();
        if (mapBox.top < 0 || mapBox.bottom > window.innerHeight) {
            document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
        viewedHikeId = hikeId;
        showTipsOnMap(hikeId);
        centerMapOnMarker(hikeMap, markerData.marker);
        markerData.marker.openPopup();
    }

    // Sélection d'une randonnée (depuis une carte de la liste ou un popup)
    window.selectHiking = function (hikingId) {
        localStorage.setItem('selectedHiking', hikingId);
        document.querySelectorAll('.hiking-card').forEach(card => card.classList.remove('selected'));
        const selectedBtn = document.getElementById(`select-hike-btn-${hikingId}`);
        if (selectedBtn) {
            const card = selectedBtn.closest('.hiking-card');
            card.classList.add('selected');
            card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
        showNextOrSkip(true);
        updateSelectionUI(hikingId);
        viewedHikeId = null;
        showTipsOnMap(hikingId);

        // Centrer la carte sur la rando choisie et FERMER le popup (concept unifié
        // avec la ville : après le choix, le popup se ferme ; le marqueur vert + la
        // fiche verte indiquent la sélection).
        const selectedMarkerData = hikingMarkers.find(m => m.hike.id == hikingId);
        if (hikeMap && selectedMarkerData) {
            centerMapOnMarker(hikeMap, selectedMarkerData.marker);
            hikeMap.closePopup();
        }

        saveDayChoice('step2', { hike_id: hikingId, day_number: currentDay }, 'randonnée');
    };

    // Bouton « Pas de rando aujourd'hui » de la barre du bas : journée détente.
    // On attend la sauvegarde avant de passer au spot (sinon la requête est coupée).
    window.skipHike = async function () {
        localStorage.setItem('selectedHiking', 'no-hiking');
        document.querySelectorAll('.hiking-card').forEach(card => card.classList.remove('selected'));
        updateSelectionUI(null);
        // Réinitialise hike_id en base
        await saveDayChoice('step2', { hike_id: null, day_number: currentDay }, 'randonnée');
        window.location.href = window.APP_URLS.step3;
    };
});
