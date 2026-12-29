// Étape 1 : choix de la ville de départ (carte interactive + recherche), affichage
// de la météo, puis création du plan de séjour. Les textes des cartes météo et de
// la fiche ville arrivent prêts à afficher depuis l'API (day_label, css, advice,
// stats_labels... préparés par display_utils.py).
//
// Squelette commun aux étapes : 1. Contexte du séjour → 2. Badge et titres →
// 3. Carte → 4. Chargement API → 5. Affichage → 6. Recherche (tient lieu de
// filtres) → 7. Sélection et création du plan.

document.addEventListener('DOMContentLoaded', async function() {
    // La météo du voyage déjà demandée, par ville ({cityId: [jours]}) : revenir sur une ville ne la redemande pas.
    const tripMeteoByCity = {};

    // --- 1. Contexte du séjour ---
    // Mode "changement de ville mi-séjour" : l'utilisateur a déjà un plan en cours
    // (déclenché depuis /results, bouton "Changer de ville") et vient simplement
    // choisir la ville du jour suivant, sans redéfinir la durée du séjour.
    const changingCityForNextDay = localStorage.getItem('changingCityForNextDay') === '1';
    // Mode "édition d'un jour déjà planifié" : lancé depuis /results (bouton "Modifier"),
    // on rouvre l'étape 1 pour un jour EXISTANT (ville comprise), plan et durée conservés.
    const editingDayRaw = localStorage.getItem('editingDay');
    const editingDay = editingDayRaw ? parseInt(editingDayRaw) : null;
    // Mode "reprise d'un séjour en cours" : on arrive ici avec un plan déjà créé mais
    // sans marqueur d'édition ni de changement de ville — typiquement par le « ← » de
    // l'étape 2, y compris au jour 2. Recréer un plan écraserait planId et repartirait
    // à Jour 1, perdant les jours déjà composés : on se contente de (re)poser la ville
    // du jour courant. /duration efface planId quand le voyageur choisit « nouveau
    // voyage » (issue #262), donc sa présence signifie bien qu'un séjour est entamé.
    const resumingPlan = !changingCityForNextDay && !editingDay && !!localStorage.getItem('planId');

    const select = document.getElementById('citySelect');
    if (!select) return;

    // La durée est fixée sur /duration ; si elle est absente (accès direct à
    // cette page), on renvoie l'utilisateur la choisir avant de continuer.
    const selectedDaysRaw = localStorage.getItem('selectedDays');
    if (!changingCityForNextDay && !editingDay && !selectedDaysRaw) {
        window.location.href = window.APP_URLS.duration;
        return;
    }
    const selectedDays = parseInt(selectedDaysRaw || '1');

    // --- 2. Badge "Jour X/N" ---
    // En mode "changer de ville", currentDay est encore le dernier jour complété
    // (pas encore incrémenté par continueWithNewCity()) : le jour en cours de
    // planification est donc +1.
    const currentDay = parseInt(localStorage.getItem('currentDay') || '1');
    const displayDay = editingDay ? editingDay
        : changingCityForNextDay ? currentDay + 1
        : currentDay;
    if (selectedDaysRaw) showDayBadge(displayDay, selectedDays);
    // La phrase sous le titre parle du jour composé ; la page l'écrit déjà pour la première journée.
    if (displayDay > 1) {
        document.getElementById('cityIntro').textContent = `Choisis la ville de départ de ta ${displayDay}e journée.`;
    }

    // Les deux villes que la page peut connaître en s'ouvrant (jamais les deux à la fois) :
    //   - la ville de la veille, après « Changer de ville » : montrée sur la carte, mais pas choisie ;
    //   - la ville déjà choisie, qu'on sélectionne de nouveau : celle du jour en cours (retour de l'étape 2,
    //     « Modifier »), ou, avant la création du voyage, celle choisie avant de recharger la page.
    // selectedCityId est dans localStorage : contrairement à sessionStorage, un nouvel onglet le lit aussi.
    const tripCityId = localStorage.getItem('selectedCityId');
    const previousCityId = changingCityForNextDay ? tripCityId : null;
    const savedCityId = changingCityForNextDay ? null
        : (editingDay || resumingPlan) ? tripCityId
        : sessionStorage.getItem('step1_cityId');

    // --- 3. Carte des villes disponibles ---
    let allCities = [];
    const cityMarkers = {};
    // Ville actuellement choisie + rafraîchissement du panneau (défini plus bas).
    // Sert à ne PAS afficher le tooltip de survol sur la ville sélectionnée (son popup
    // suffit, sinon les deux se chevauchent) et à la marquer dans le panneau.
    let selectedCityId = null;
    let refreshNearby = null;
    // Ville montrée sur la carte par un 1er clic (villes de la zone ou villes proposées), pas encore choisie.
    let shownCityId = null;
    const TIP_OPTS = { direction: 'top', offset: [0, -30], className: 'city-tip', opacity: 1 };
    // Zoom d'une ville cliquée dans la liste : le même que pour la ville choisie, qui montre
    // la ville avec ses environs (le zoom 14 des autres étapes serait trop près).
    const CITY_CLICK_ZOOM = 12;
    // Zoom autour de la ville de la veille : plus large, pour voir les villes voisines. Au zoom 12, beaucoup de
    // villes apparaissent seules ; au zoom 10, on en voit une dizaine autour sur un téléphone, le double sur un ordinateur.
    const PREVIOUS_CITY_ZOOM = 10;

    // Marqueur d'une ville : un point, une grande épingle avec une coche pour la ville choisie,
    // ou une épingle blanche « J1 » (le numéro du jour) pour la ville de la veille.
    function buildCityDivIcon(cityId, selected) {
        if (selected) {
            // Ville choisie : teal, plus grand, avec un ✓ (comme rando/spot).
            return L.divIcon({
                className: 'custom-map-marker',
                html: `<div style="background:#2E7D86;width:42px;height:42px;border-radius:50% 50% 50% 0;
                            transform:rotate(-45deg);box-shadow:0 3px 10px #0009;
                            display:flex;align-items:center;justify-content:center;border:3px solid #fff;">
                          <i class="fas fa-check" style="color:#fff;transform:rotate(45deg);font-size:18px;"></i>
                       </div>`,
                iconSize: [42, 42],
                iconAnchor: [21, 42],
                popupAnchor: [0, -40]
            });
        }
        if (cityId == previousCityId) {
            // Ville de la veille : épingle blanche cerclée de teal, pour ne pas la confondre avec la ville choisie.
            return L.divIcon({
                className: 'custom-map-marker',
                html: `<div style="background:#fff;width:34px;height:34px;border-radius:50% 50% 50% 0;
                            transform:rotate(-45deg);box-shadow:0 2px 8px #0007;
                            display:flex;align-items:center;justify-content:center;border:3px solid #2E7D86;">
                          <span style="color:#2E7D86;transform:rotate(45deg);font-size:12px;font-weight:800;">J${currentDay}</span>
                       </div>`,
                iconSize: [34, 34],
                iconAnchor: [17, 34],
                popupAnchor: [0, -32]
            });
        }
        // Marqueur ville simple : un point teal net avec liseré blanc.
        return L.divIcon({
            className: 'custom-map-marker',
            html: `<div style="background:#2E7D86;width:18px;height:18px;border-radius:50%;
                        border:3px solid #fff;box-shadow:0 2px 5px #0005;"></div>`,
            iconSize: [18, 18],
            iconAnchor: [9, 9],
            popupAnchor: [0, -11]
        });
    }

    // Initialiser la carte tout de suite (tuiles visibles immédiatement), sans
    // attendre le chargement des villes : les marqueurs sont ajoutés dès que
    // l'API a répondu, mais la carte elle-même ne doit pas rester vide/blanche
    // pendant ce temps. Vue par défaut : la France entière.
    const cityMap = await createStepMap(46.5, 2.5, 6);
    let clusterGroup = null;
    if (cityMap) {
        // Les villes proches se regroupent en une pastille tant qu'on voit la carte de loin.
        // Un clic sur un groupe zoome dessus jusqu'à séparer ses villes, chacune à sa vraie place.
        // Pas d'ouverture « en étoile » (spiderfy) : elle range les villes en cercle autour du
        // groupe, sans respecter la géographie (Locmaria-Plouzané montrée à l'ouest de Plougonvelin
        // alors qu'elle est au nord-est, 14 novembre 2026). Sans elle, le clic zoome toujours.
        // Rayon de 30 px (40 avant) : deux villes se regroupent moins vite en zoomant.
        clusterGroup = L.markerClusterGroup({
            maxClusterRadius: 30,
            disableClusteringAtZoom: 11,
            spiderfyOnMaxZoom: false,
            zoomToBoundsOnClick: true
        });
        cityMap.addLayer(clusterGroup);
    }

    // Centrer la page sur la carte à l'arrivée sur l'étape
    document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'center' });

    // --- 4. Chargement API ---
    // Charger les villes et remplir le <select> caché (une <option> par ville, avec
    // les attributs data-* que lisent la carte, la recherche et la fiche ville).
    try {
        const citiesData = await apiGet('/api/step1/cities');
        // Noms des villes gardés pour le bandeau des étapes suivantes (common.js, initDayTimeline).
        localStorage.setItem('cityNames', JSON.stringify(Object.fromEntries(citiesData.map(city => [city.id, city.name]))));
        citiesData.forEach(city => {
            const opt = document.createElement('option');
            opt.value = city.id;
            opt.textContent = city.name;
            opt.dataset.lat = city.latitude;
            opt.dataset.lon = city.longitude;
            opt.dataset.name = city.name;
            opt.dataset.dept = city.department || '';
            opt.dataset.country = city.country || '';
            opt.dataset.hikes = city.stats.hikes;
            opt.dataset.spots = city.stats.spots;
            opt.dataset.poi = city.stats.poi;
            // Libellés prêts à afficher de la fiche ville ("12 randonnées", ...)
            opt.dataset.hikesLabel = city.stats_labels.hikes;
            opt.dataset.spotsLabel = city.stats_labels.spots;
            opt.dataset.poiLabel = city.stats_labels.poi;
            opt.dataset.meteo = JSON.stringify(city.meteo || []);
            select.appendChild(opt);
        });
    } catch (err) {
        console.error('Erreur lors du chargement des villes:', err);
    }

    // Extraire toutes les villes depuis le select caché
    allCities = Array.from(select.options).map(opt => ({
        id: opt.value,
        name: opt.getAttribute('data-name'),
        lat: parseFloat(opt.getAttribute('data-lat')),
        lon: parseFloat(opt.getAttribute('data-lon')),
        dept: opt.getAttribute('data-dept') || '',
        country: opt.getAttribute('data-country') || '',
        hikes: opt.getAttribute('data-hikes'),
        spots: opt.getAttribute('data-spots'),
        poi: opt.getAttribute('data-poi'),
        option: opt
    }));

    // Exposé pour l'onclick du bouton « Choisir cette ville » dans le popup Leaflet
    // (selectCity vit dans cette closure ; le popup a besoin d'un accès global).
    window.selectCityById = function (id) { selectCity(id); };

    // Contenu du popup ville : nom + département + 2 compteurs + bouton d'action
    // (« Choisir cette ville » / « ✓ Sélectionnée »), aligné sur rando/spot/poi.
    // Le nom et le département passent par escapeHtml (map-helpers.js), comme partout
    // sur cette page : un nom piégé en base (balise, script) s'affiche alors en texte,
    // sans jamais s'exécuter dans le navigateur du voyageur.
    function buildCityPopupContent(city, isSelected) {
        return `<div class="city-tip">` +
            `<span class="city-tip__name">${escapeHtml(city.name)}</span>` +
            (city.dept ? `<span class="city-tip__dept">${escapeHtml(city.dept)}</span>` : '') +
            `<span class="city-tip__stats">${city.option.dataset.hikesLabel} · ${city.option.dataset.spotsLabel}</span>` +
            `<div class="map-popup-actions">` +
              `<button class="btn btn-sm ${isSelected ? 'btn-selected' : 'btn-primary'}" onclick="selectCityById('${city.id}')">` +
                `${isSelected ? '✓ Sélectionnée' : 'Choisir cette ville'}</button>` +
            `</div></div>`;
    }

    // --- 5. Affichage : marqueurs des villes, regroupés en grappes ---
    if (clusterGroup) {
        allCities.forEach(city => {
            if (isNaN(city.lat) || isNaN(city.lon)) return;
            // Aperçu au survol/à la sélection : nom + département + les deux compteurs
            // clés (randonnées, spots nuit). Les POI sont volontairement omis ici pour
            // alléger la lecture sur la carte (ils restent dans la fiche ville détaillée).
            const tipHtml =
                `<span class="city-tip__name">${escapeHtml(city.name)}</span>` +
                (city.dept ? `<span class="city-tip__dept">${escapeHtml(city.dept)}</span>` : '') +
                `<span class="city-tip__stats">${city.option.dataset.hikesLabel} · ` +
                `${city.option.dataset.spotsLabel}</span>`;
            // Modèle unifié (comme rando/spot/poi) : survol = tooltip d'aperçu ;
            // clic sur le marqueur = popup d'info + bouton « Choisir cette ville »
            // (sélection délibérée, pas au premier clic). selectCityById est exposé
            // globalement pour l'onclick du bouton dans le popup.
            const marker = L.marker([city.lat, city.lon], { icon: buildCityDivIcon(city.id, false) })
                .bindPopup(buildCityPopupContent(city, false))
                .bindTooltip(tipHtml, TIP_OPTS)
                // Popup ouvert ⇒ tooltip masqué (pas de doublon), rétabli à la fermeture.
                .on('popupopen', function () { this.closeTooltip(); this.unbindTooltip(); })
                .on('popupclose', function () { if (!this.getTooltip()) this.bindTooltip(tipHtml, TIP_OPTS); });
            marker._tipHtml = tipHtml; // conservé pour re-brancher le tooltip si dé-sélection
            cityMarkers[city.id] = marker;
            // La ville de la veille se pose sur la carte elle-même : dans un groupe de villes, elle serait cachée.
            (city.id == previousCityId ? cityMap : clusterGroup).addLayer(marker);
        });
        frameOpeningView();
    }

    // Cadre la carte à l'ouverture, une seule fois : sur la ville connue (veille ou déjà choisie), sinon sur
    // toute la France. Avant, la carte était cadrée sur la France puis centrée sur la ville 100 ms plus tard :
    // l'animation du premier cadrage finissait après et ramenait la carte sur la France (28 décembre 2026).
    function frameOpeningView() {
        const openingMarker = cityMarkers[previousCityId || savedCityId];
        if (openingMarker) {
            const zoom = previousCityId ? PREVIOUS_CITY_ZOOM : CITY_CLICK_ZOOM;
            cityMap.setView(openingMarker.getLatLng(), zoom, { animate: false });
        } else if (Object.keys(cityMarkers).length > 0) {
            // maxZoom évite de zoomer de trop près si les villes sont peu nombreuses et voisines.
            cityMap.fitBounds(clusterGroup.getBounds(), { padding: [40, 40], maxZoom: 10 });
        }
    }

    // Le contenu d'une ville à côté de la carte, le même pour les villes de la zone et les villes proposées : nom,
    // département, les trois nombres, puis les mentions données dans `notes` (« ✓ Sélectionnée », « à 4 km de… »).
    function cityCardContent(city, notes) {
        const { hikesLabel, spotsLabel, poiLabel } = city.option.dataset;
        return `<span class="nearby-item__name">${escapeHtml(city.name)}` +
            (city.dept ? ` <span class="nearby-item__dept">${escapeHtml(city.dept)}</span>` : '') + '</span>' +
            `<span class="nearby-item__stats">${hikesLabel} · ${spotsLabel} · ${poiLabel}</span>` +
            notes.map(note => `<span class="nearby-item__check">${note}</span>`).join('');
    }

    // --- 5b. Panneau « villes de la zone » (front unique) ---
    // Liste synchronisée avec la carte : on ne garde que les villes dans le cadre
    // visible (getBounds), triées par proximité au centre, plafonnées pour rester
    // lisibles. Recalcul à chaque déplacement (debounce léger). Un 1er clic montre la
    // ville sur la carte ; le choix passe ensuite par la même sélection que la carte ou
    // la recherche (selectCity), donc rien ne change pour l'API ni l'état.
    const NEARBY_MAX = 24;
    const nearbyPanel = document.getElementById('nearbyCities');
    if (cityMap && nearbyPanel) {
        const listEl = nearbyPanel.querySelector('[data-nearby-list]');
        const countEl = nearbyPanel.querySelector('[data-nearby-count]');
        const hintEl = nearbyPanel.querySelector('[data-nearby-hint]');

        // Marqueur dont le tooltip est ouvert par le survol d'un item de la liste.
        let hoveredMarker = null;

        // Clic sur une ville de la liste. Le 1er clic la montre seulement (carte centrée sur elle,
        // bulle ouverte) : le voyageur veut d'abord voir où elle se trouve. Il la choisit ensuite
        // par le bouton « Choisir cette ville » de la bulle, ou par un 2e clic sur la même ville.
        function onNearbyItemClick(city) {
            if (city.id == shownCityId && city.id != selectedCityId) {
                selectCity(city.id);
            } else {
                showCityOnMap(city);
            }
        }

        // Centre la carte sur une ville et ouvre sa bulle, sans la choisir.
        function showCityOnMap(city) {
            const marker = cityMarkers[city.id];
            if (!marker) return;
            shownCityId = city.id;
            // La bulle s'ouvre une fois la carte arrivée : avant, le marqueur peut encore être caché
            // dans un groupe de villes. zoomToShowLayer le sort du groupe s'il y est encore.
            // L'écoute se pose AVANT le centrage : pour un grand saut de zoom, Leaflet ne fait pas
            // d'animation et la carte arrive tout de suite, pendant l'appel à setView.
            cityMap.once('moveend', () => clusterGroup.zoomToShowLayer(marker, () => marker.openPopup()));
            centerMapOnMarker(cityMap, marker, CITY_CLICK_ZOOM);
        }

        function renderNearbyCities() {
            // La liste va être reconstruite (choix d'une ville, carte déplacée) : l'item
            // survolé disparaît sans recevoir de mouseleave, son tooltip resterait donc
            // affiché sur la carte. On le referme ici.
            if (hoveredMarker) {
                hoveredMarker.closeTooltip();
                hoveredMarker.setZIndexOffset(0);
                hoveredMarker = null;
            }
            const bounds = cityMap.getBounds();
            const center = cityMap.getCenter();
            const inView = allCities.filter(c =>
                !isNaN(c.lat) && !isNaN(c.lon) && bounds.contains([c.lat, c.lon]));
            inView.sort((a, b) => {
                const da = (a.lat - center.lat) ** 2 + (a.lon - center.lng) ** 2;
                const db = (b.lat - center.lat) ** 2 + (b.lon - center.lng) ** 2;
                return da - db;
            });

            countEl.textContent = inView.length === 0
                ? 'Aucune ville dans cette zone'
                : `${inView.length} ville${inView.length > 1 ? 's' : ''} dans cette zone`;
            const overflow = inView.length > NEARBY_MAX;
            hintEl.style.display = overflow ? '' : 'none';
            if (overflow) hintEl.textContent = `+ ${inView.length - NEARBY_MAX} autres - zoome pour affiner`;

            listEl.innerHTML = '';
            nearbyPanel.classList.toggle('is-empty', inView.length === 0);
            inView.slice(0, NEARBY_MAX).forEach(c => {
                const isSelected = c.id == selectedCityId;
                const isShown = c.id == shownCityId && !isSelected;
                const isPrevious = c.id == previousCityId && !isSelected;
                const item = document.createElement('button');
                item.type = 'button';
                item.className = 'nearby-item' + (isSelected ? ' is-selected' : '');
                const notes = [];
                if (isSelected) notes.push('✓ Sélectionnée');
                if (isPrevious) notes.push(`Ta ville du jour ${currentDay}`);
                if (isShown) notes.push('Clique encore pour la choisir');
                item.innerHTML = cityCardContent(c, notes);
                item.addEventListener('click', () => onNearbyItemClick(c));
                // Survol d'un item ↔ carte : ouvre le tooltip de la ville (la carte se décale
                // si elle est hors du cadre) et met son marqueur en avant, pour repérer d'un
                // coup d'œil où elle se trouve.
                // Rien pour la ville sélectionnée : son popup est déjà là (pas de doublon).
                const marker = cityMarkers[c.id];
                item.addEventListener('mouseenter', () => {
                    if (marker && !isSelected) {
                        showMarkerOnHover(cityMap, marker);
                        marker.setZIndexOffset(1000);
                        hoveredMarker = marker;
                    }
                });
                item.addEventListener('mouseleave', () => {
                    if (marker && !isSelected) {
                        marker.closeTooltip();
                        marker.setZIndexOffset(0);
                        hoveredMarker = null;
                    }
                });
                listEl.appendChild(item);
            });
        }

        refreshNearby = renderNearbyCities; // permet à selectCity de re-marquer l'item choisi
        let nearbyTimer = null;
        cityMap.on('moveend zoomend', () => {
            clearTimeout(nearbyTimer);
            nearbyTimer = setTimeout(renderNearbyCities, 150);
        });
        // Amorce robuste : la carte a déjà été cadrée, avant que la liste
        // n'écoute ses déplacements, d'où whenReady + un fallback.
        cityMap.whenReady(renderNearbyCities);
        setTimeout(renderNearbyCities, 400);
    }

    // --- 7. Sélection d'une ville (depuis carte ou recherche) ---
    async function selectCity(cityId) {
        const city = allCities.find(c => c.id == cityId);
        if (!city) return;

        // Synchroniser le select caché (utilisé par le bouton Planifier et l'upload GPX)
        for (let i = 0; i < select.options.length; i++) {
            if (select.options[i].value == cityId) { select.selectedIndex = i; break; }
        }

        // Mettre à jour le champ de recherche
        const citySearch = document.getElementById('citySearch');
        if (citySearch) citySearch.value = city.name;
        // La ville est choisie (par la recherche, la carte ou la liste) : les résultats de recherche n'ont plus lieu d'être.
        clearSearchResults();

        // Mettre à jour icône ET popup de chaque marqueur (état sélectionné vs non).
        // Le tooltip de survol est géré par les handlers popupopen/popupclose du marqueur.
        selectedCityId = cityId;
        allCities.forEach(c => {
            const m = cityMarkers[c.id];
            if (!m) return;
            const isSel = c.id == cityId;
            m.setIcon(buildCityDivIcon(c.id, isSel));
            m.setPopupContent(buildCityPopupContent(c, isSel));
        });

        // Zoomer sur la ville et fermer le popup après le choix (concept unifié)
        if (cityMap) {
            cityMap.setView([city.lat, city.lon], 12, { animate: true });
            cityMap.closePopup();
        }

        // Rafraîchir le panneau pour y marquer la ville choisie (✓ Sélectionnée)
        if (refreshNearby) refreshNearby();

        // Mémoriser la ville dans sessionStorage : si la page est rechargée avant la création du voyage, on la retrouve.
        sessionStorage.setItem('step1_cityId', cityId);

        // Révéler la météo et le bouton au premier choix (la durée est déjà fixée).
        // La ville choisie est désormais indiquée par le marqueur/popup sur la carte et
        // le badge « ✓ Sélectionnée » du panneau - plus besoin d'une fiche dédiée.
        document.getElementById('weatherSection').style.display = '';
        const planBtn = document.getElementById('planButton');
        if (planBtn) planBtn.style.display = '';
        document.getElementById('weatherTitle').textContent = '🌤️ Météo à ' + city.name + ' pendant ton voyage';

        // La météo des jours du voyage (issue #371). /cities donne les prévisions jusqu'à J+6 ; s'il manque un jour
        // du voyage (plus lointain, ou ville que le tour quotidien n'a pas encore vue, issue #367), /trip-meteo
        // rend tous les jours : prévision, tendance (J+7 à J+15) ou temps habituel à cette période (au-delà).
        const { first, last } = tripWeatherDates();
        const days = tripDays(first, last);
        let cityMeteo = [];
        try { cityMeteo = JSON.parse(city.option.getAttribute('data-meteo')) || []; } catch(e) {}
        let tripMeteo = tripMeteoByCity[cityId] || cityMeteo.filter(forecast => days.includes(forecast.date));

        if (tripMeteo.length < days.length) {
            const weatherGrid = document.getElementById('weatherGrid');
            weatherGrid.innerHTML = '<p style="grid-column:1/-1;text-align:center;"><i class="fas fa-spinner fa-spin"></i> Chargement météo...</p>';
            try {
                const data = await apiGet(`/api/step1/trip-meteo/${cityId}?start_date=${first}&end_date=${last}`);
                tripMeteo = tripMeteoByCity[cityId] = data.meteo;
            } catch(err) {
                // Échec de la demande : les prévisions déjà connues, s'il y en a, restent affichées.
            }
            // Le voyageur a choisi une autre ville pendant l'attente : c'est la sienne qui s'affiche.
            if (selectedCityId != cityId) return;
        }
        updateWeatherDisplay(tripMeteo);
    }

    // --- Les jours du voyage pour la météo (issue #371) ---
    // Les dates s'écrivent "AAAA-MM-JJ", comme dans les réponses de l'API. Elles se calculent à l'heure du
    // navigateur : toISOString passe en heure UTC et donnerait, la nuit, la date de la veille.
    function isoDate(day) {
        const month = String(day.getMonth() + 1).padStart(2, '0');
        return `${day.getFullYear()}-${month}-${String(day.getDate()).padStart(2, '0')}`;
    }

    function addDays(isoText, count) {
        const [year, month, day] = isoText.split('-').map(Number);
        return isoDate(new Date(year, month - 1, day + count));
    }

    // Le premier et le dernier jour du voyage pour cette ville : du jour en cours de planification (le jour 1 au
    // départ, le jour suivant quand on change de ville en route) au dernier jour du voyage.
    function tripWeatherDates() {
        const start = localStorage.getItem('selectedStartDate') || isoDate(new Date());
        const first = addDays(start, displayDay - 1);
        const last = addDays(start, selectedDays - 1);
        // Les dates "AAAA-MM-JJ" se comparent comme des textes.
        return { first, last: last < first ? first : last };
    }

    // Les jours à montrer, du premier au dernier, sans ceux déjà passés (le serveur fait de même).
    function tripDays(first, last) {
        const today = isoDate(new Date());
        const days = [];
        for (let day = first < today ? today : first; day <= last; day = addDays(day, 1)) days.push(day);
        return days;
    }

    // Compatibilité : upload GPX déclenche un change sur le select caché
    select.addEventListener('change', () => selectCity(select.value));

    // --- 6. Recherche textuelle ---
    const citySearch = document.getElementById('citySearch');
    const citySuggestions = document.getElementById('citySuggestions');
    const cityNotFound = document.getElementById('cityNotFound');

    const citySearchBtn = document.getElementById('citySearchBtn');
    const citySearchStatus = document.getElementById('citySearchStatus');
    const cityProposals = document.getElementById('cityProposals');
    const MAX_SUGGESTIONS = 8;
    // Les villes proposées quand celle demandée manque : 5 au plus par liste, et 30 km au plus à vol d'oiseau.
    const MAX_PROPOSALS = 5;
    const MAX_NEIGHBOUR_KM = 30;
    // Le voyageur a fini de taper après cette pause : on ne demande pas une commune à chaque lettre.
    const TYPING_PAUSE_MS = 600;
    let proposalTimer = null;
    // Le repère gris de la commune absente de l'application, sur la carte, tant que ses voisines sont proposées.
    let missingCommuneMarker = null;
    // Où se range « Ville introuvable » : seul, sous le champ ; avec des villes proposées, à côté de la carte (sous la
    // carte sur un téléphone), pour voir en même temps les noms et les points.
    const messagePlace = cityNotFound.parentElement;
    const besideMap = document.querySelector('.map-list-layout__main');

    // Le nom et le département de chaque ville sous leur forme simplifiée (cityKey), calculée une seule fois.
    allCities.forEach(c => { c.key = cityKey(c.name); c.deptKey = cityKey(c.dept); });

    // Le texte tapé, simplifié comme les noms des villes : « MANSAC » trouve Mansac, « saint aignan » Saint-Aignan.
    function typedText() {
        return cityKey(citySearch.value);
    }

    // Les villes qui portent exactement le nom tapé : plusieurs parfois (il y a deux Beaumont).
    function findExactCities(text) {
        return allCities.filter(c => c.key === text);
    }

    // Les villes dont le nom ou le département contient le texte tapé. Celles au nom exact passent
    // en premier : la liste est coupée à 8 villes, et elles doivent toujours y figurer.
    function findCities(text) {
        const exact = findExactCities(text);
        const others = allCities.filter(c => !exact.includes(c) &&
            (c.key.includes(text) || c.deptKey.includes(text)));
        return [...exact, ...others];
    }

    // Referme la liste et efface les messages de la recherche.
    function clearSearchResults() {
        citySuggestions.style.display = 'none';
        cityNotFound.style.display = 'none';
        cityProposals.innerHTML = '';
        messagePlace.append(cityNotFound);
        nearbyPanel.style.display = '';
        citySearchStatus.textContent = '';
        shownCityId = null;
        if (missingCommuneMarker) missingCommuneMarker.remove();
        missingCommuneMarker = null;
    }

    // Ouvre la liste des villes trouvées.
    // Chaque ville est un vrai bouton : on l'atteint avec Tab et on la choisit avec Entrée.
    function showSearchResults(cities) {
        clearSearchResults();
        citySuggestions.innerHTML = cities.slice(0, MAX_SUGGESTIONS).map(c =>
            `<button type="button" class="city-suggestion-item" data-id="${c.id}">
                <span style="font-size:0.95rem;"><b>${escapeHtml(c.name)}</b> <small style="color:#999;">${escapeHtml(c.dept)}</small></span>
                <small style="color:#bbb;">${c.hikes} randos</small>
            </button>`
        ).join('');
        citySuggestions.style.display = 'block';
    }

    // --- 6b. Propositions quand la ville demandée n'est pas trouvée ---
    // Deux listes, au-dessus de l'invitation à devenir contributeur :
    //   - « Tu voulais dire… ? » : les villes au nom voisin (« quibron » : Quiberon), trouvées dans la page ;
    //   - les villes proches d'une commune absente (Collioure : Argelès-sur-Mer, 4 km), que l'API situe.
    // La carte se cadre sur ces villes. Rien n'est choisi à la place du voyageur : un clic montre la ville sur la
    // carte, et il la choisit par le bouton de sa bulle, ou par un 2e clic.

    // Les villes dont le nom ressemble au nom tapé, la plus ressemblante d'abord.
    function citiesWithCloseName(text) {
        return allCities.filter(c => isCloseName(text, c.key))
            .sort((a, b) => lettersApart(text, a.key) - lettersApart(text, b.key));
    }

    // Les villes les plus proches d'une commune, avec leur distance : [{ city, km }], de la plus proche à la plus loin.
    function neighboursOf(commune) {
        const center = L.latLng(commune.latitude, commune.longitude);
        return allCities.filter(c => !isNaN(c.lat) && !isNaN(c.lon))
            .map(city => ({ city, km: center.distanceTo([city.lat, city.lon]) / 1000 }))
            .filter(neighbour => neighbour.km <= MAX_NEIGHBOUR_KM)
            .sort((a, b) => a.km - b.km);
    }

    // Une ville proposée : la même présentation que les villes de la zone, dans un vrai bouton.
    function proposalButton(city, notes) {
        return `<button type="button" class="nearby-item" data-id="${city.id}">${cityCardContent(city, notes)}</button>`;
    }

    // Une liste de propositions : sa phrase, puis ses villes (des boutons). Vide, elle ne prend pas de place.
    function proposalList(title, buttons) {
        if (buttons.length === 0) return '';
        return `<div class="city-proposals"><p class="city-proposals__title">${title}</p>` +
            `<div class="city-proposals__list">${buttons.slice(0, MAX_PROPOSALS).join('')}</div></div>`;
    }

    // Affiche les propositions au-dessus de « Ville introuvable ». `commune` : la commune absente de l'application,
    // ou null si on ne la connaît pas (encore).
    function showProposals(closeCities, commune) {
        clearSearchResults();
        let html = proposalList('Tu voulais dire… ?', closeCities.map(c => proposalButton(c, [])));
        if (commune) {
            const place = `${escapeHtml(commune.name)} (${escapeHtml(commune.department)})`;
            html += proposalList(`Les villes les plus proches de ${place} :`,
                neighboursOf(commune).map(n => proposalButton(n.city,
                    [`à ${Math.max(1, Math.round(n.km))} km de ${escapeHtml(commune.name)}`])));
        }
        if (html) {
            html += '<p class="city-proposals__retry">Ce n\'est pas ça ? Vérifie le nom, ou ' +
                '<button type="button" class="btn btn--outline btn--sm" id="cityRetryBtn">Chercher une autre ville</button></p>';
            besideMap.prepend(cityNotFound);
            // Les villes de la zone seraient presque les mêmes : une seule liste à la fois.
            nearbyPanel.style.display = 'none';
            citySearchStatus.textContent = 'Ville introuvable : d\'autres villes sont proposées avec la carte.';
        }
        cityProposals.innerHTML = html;
        cityNotFound.style.display = 'block';
        cityProposals.querySelectorAll('.nearby-item').forEach(highlightOnHover);
    }

    // Survoler une ville proposée met son point en avant sur la carte, comme dans les villes de la zone.
    function highlightOnHover(item) {
        const marker = cityMarkers[item.dataset.id];
        if (!marker) return;
        item.addEventListener('mouseenter', () => {
            showMarkerOnHover(cityMap, marker);
            marker.setZIndexOffset(1000);
        });
        item.addEventListener('mouseleave', () => {
            marker.closeTooltip();
            marker.setZIndexOffset(0);
        });
    }

    // Cadre la carte sur les villes proposées et, s'il y en a une, sur la commune absente, marquée d'un repère gris.
    function frameProposals(commune) {
        if (!cityMap) return;
        const points = [...cityProposals.querySelectorAll('.nearby-item')]
            .map(item => cityMarkers[item.dataset.id]).filter(Boolean).map(marker => marker.getLatLng());
        if (points.length === 0) return;
        if (commune) {
            missingCommuneMarker = L.marker([commune.latitude, commune.longitude], { icon: missingCommuneIcon() })
                .bindTooltip(escapeHtml(commune.name), { permanent: true, direction: 'top', offset: [0, -8] })
                .addTo(cityMap);
            points.push(missingCommuneMarker.getLatLng());
        }
        cityMap.fitBounds(points, { padding: [40, 40], maxZoom: 11 });
    }

    // Ouvre la bulle d'une ville proposée, sans zoomer : les autres villes proposées restent visibles pour comparer.
    function showProposalOnMap(city) {
        const marker = cityMarkers[city.id];
        shownCityId = city.id;
        // Le voyageur a pu déplacer la carte : on la ramène sur la ville si elle n'est plus dans le cadre.
        if (!cityMap.getBounds().contains(marker.getLatLng())) {
            cityMap.setView(marker.getLatLng(), PREVIOUS_CITY_ZOOM, { animate: false });
        }
        // Si la ville est cachée dans un groupe, la carte zoome juste assez pour l'en sortir.
        clusterGroup.zoomToShowLayer(marker, () => marker.openPopup());
    }

    // « Chercher une autre ville » : aucune proposition ne convient. Le champ se vide, la carte revient à sa vue de
    // départ et la liste des villes de la zone réapparaît. Une ville déjà choisie le reste.
    function restartSearch() {
        citySearch.value = '';
        clearSearchResults();
        if (cityMap) {
            cityMap.closePopup();
            frameOpeningView();
        }
        citySearch.focus();
        // Sur un téléphone, le bouton est loin sous le champ : la page remonte jusqu'à lui.
        citySearch.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    // Un point gris : la commune n'est pas une ville de l'application, on ne peut pas la choisir.
    function missingCommuneIcon() {
        return L.divIcon({
            className: 'custom-map-marker',
            html: '<div style="background:#777;width:14px;height:14px;border-radius:50%;border:3px solid #fff;box-shadow:0 2px 5px #0005;"></div>',
            iconSize: [14, 14],
            iconAnchor: [7, 7]
        });
    }

    // Demande à l'API où se trouve la commune au nom tapé. null si elle ne la connaît pas, si le nom est trop
    // différent (« rome » donne Romenay) ou si le service ne répond pas : la page garde alors son message.
    async function askCommune(text) {
        if (text.length < 3) return null;   // l'API refuse un nom de moins de 3 lettres
        try {
            const commune = await apiGet('/api/step1/commune?name=' + encodeURIComponent(citySearch.value.trim()));
            return commune && isCloseName(text, cityKey(commune.name)) ? commune : null;
        } catch (err) {
            console.warn('Commune non située :', err);
            return null;
        }
    }

    // Propose des villes pour un nom qu'aucune ville ne porte. `listedCities` : les villes de la liste ouverte, quand
    // le nom tapé fait partie du leur (« barcelonnette » dans Faucon-de-Barcelonnette).
    async function proposeCities(text, listedCities) {
        const commune = await askCommune(text);
        // Pendant l'attente, le voyageur a tapé autre chose, choisi une ville ou en regarde une sur la carte :
        // cette réponse ne sert plus.
        if (typedText() !== text || shownCityId) return;
        // Commune inconnue : il reste les villes au nom voisin, s'il y en a, à montrer sur la carte.
        if (!commune) { frameProposals(null); return; }

        // La commune trouvée est déjà dans l'application : le nom était seulement mal écrit.
        const known = neighboursOf(commune).find(n => n.city.key === cityKey(commune.name));
        // Une liste ouverte n'est remplacée que si le nom tapé est exactement celui de la commune absente.
        if (listedCities.length > 0 && (known || cityKey(commune.name) !== text)) return;

        const closeCities = listedCities.length > 0 ? listedCities : citiesWithCloseName(text);
        if (known && !closeCities.includes(known.city)) closeCities.unshift(known.city);
        const missingCommune = known ? null : commune;
        showProposals(closeCities, missingCommune);
        frameProposals(missingCommune);
    }

    // Choisit une ville trouvée par la recherche et l'écrit sous le champ, avec son département :
    // un lecteur d'écran l'annonce, et le voyageur sait lequel des deux Beaumont il a pris.
    function chooseFoundCity(cityId) {
        selectCity(cityId);
        const city = allCities.find(c => c.id == cityId);
        // textContent affiche du texte brut : pas besoin d'escapeHtml ici.
        citySearchStatus.textContent = 'Ville choisie : ' + city.name + (city.dept ? ' (' + city.dept + ')' : '');
    }

    // Valide le nom tapé (bouton « Rechercher » ou touche Entrée). Une seule ville porte ce nom : elle est
    // choisie. Sinon la liste reste ouverte : deux villes peuvent avoir le même nom, c'est au voyageur de
    // dire laquelle est la sienne.
    function validateSearch() {
        const text = typedText();
        clearTimeout(proposalTimer);
        if (!text) return;

        const exact = findExactCities(text);
        if (exact.length === 1) {
            chooseFoundCity(exact[0].id);
            return;
        }

        const cities = findCities(text);
        showFoundCities(text, cities);
        if (cities.length > 0) {
            citySearchStatus.textContent = 'Choisis ta ville dans la liste, ou précise son nom.';
        }
        // Plusieurs villes portent ce nom (les deux Beaumont) : il n'y a rien d'autre à proposer.
        if (exact.length === 0) proposeCities(text, cities);
    }

    // Montre les villes trouvées ; s'il n'y en a aucune, celles au nom voisin et « Ville introuvable ».
    function showFoundCities(text, cities) {
        if (cities.length > 0) showSearchResults(cities);
        else showProposals(citiesWithCloseName(text), null);
    }

    // La liste suit la saisie, à partir de 2 lettres.
    function suggestCities() {
        const text = typedText();
        clearTimeout(proposalTimer);
        if (text.length < 2) { clearSearchResults(); return; }
        const cities = findCities(text);
        showFoundCities(text, cities);
        if (cities.length === 0) proposalTimer = setTimeout(() => proposeCities(text, cities), TYPING_PAUSE_MS);
    }

    citySearch.addEventListener('input', suggestCities);
    citySearchBtn.addEventListener('click', validateSearch);
    citySearch.addEventListener('keydown', e => {
        if (e.key === 'Enter') validateSearch();
    });

    // Les villes mettent quelques secondes à arriver : le bouton, désactivé dans la page en attendant, s'active
    // maintenant, et un nom tapé pendant l'attente ouvre tout de suite sa liste.
    citySearchBtn.disabled = false;
    suggestCities();

    // Choisit une ville cliquée dans une liste de la recherche. La liste va se fermer avec le bouton cliqué : sans ce
    // retour sur « Rechercher », une personne au clavier repartirait du début de la page.
    function chooseClickedCity(cityId) {
        citySearchBtn.focus();
        chooseFoundCity(cityId);
    }

    citySuggestions.addEventListener('click', e => {
        const item = e.target.closest('.city-suggestion-item');
        if (item) chooseClickedCity(item.dataset.id);
    });

    // Une ville proposée n'est pas celle que le voyageur a demandée : le 1er clic la montre sur la carte, et le 2e la
    // choisit. Sans carte (elle n'a pas pu se charger), le 1er clic choisit.
    cityProposals.addEventListener('click', e => {
        if (e.target.closest('#cityRetryBtn')) { restartSearch(); return; }
        const item = e.target.closest('.nearby-item');
        if (!item) return;
        const city = allCities.find(c => c.id == item.dataset.id);
        if (city.id == shownCityId || !cityMarkers[city.id]) {
            chooseClickedCity(city.id);
            return;
        }
        showProposalOnMap(city);
        markShownProposal(item);
        // Sur un téléphone, la carte est au-dessus de la liste : la page y remonte si elle n'est plus visible.
        document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });

    // Écrit « Clique encore pour la choisir » sur la ville montrée, et l'efface de celle montrée juste avant.
    function markShownProposal(item) {
        cityProposals.querySelectorAll('[data-shown-note]').forEach(note => note.remove());
        item.insertAdjacentHTML('beforeend',
            '<span class="nearby-item__check" data-shown-note>Clique encore pour la choisir</span>');
    }

    // Un clic ailleurs dans la page ferme la liste ; un clic sur « Rechercher », lui, la laisse ouverte.
    document.addEventListener('click', e => {
        if (!e.target.closest('#citySearch, #citySearchBtn, #citySuggestions')) {
            citySuggestions.style.display = 'none';
        }
    });

    // Ville déjà choisie (retour de l'étape 2, « Modifier », page rechargée) : on la sélectionne de nouveau.
    // La carte est déjà cadrée sur elle (frameOpeningView). La ville de la veille, elle, reste à choisir.
    if (savedCityId) selectCity(savedCityId);

    // --- 5. Affichage : grille des cartes météo de la ville sélectionnée ---
    // Tous les textes (entête du jour, températures, pluie, vent, conseil) et la
    // classe CSS de fond arrivent prêts à afficher de l'API : on ne fait qu'insérer.
    // Une tendance (J+7 à J+15) ou un temps habituel (au-delà) porte sa mention sous l'entête et une bordure
    // en pointillés : le voyageur voit que ce n'est pas une prévision (issue #371).
    // Le texte de remplacement du picto (picto_label) est en français : c'est lui qu'un lecteur d'écran
    // lit à la place de l'image (« pluie », « ensoleillé »…).
    // Les pictos sont des SVG d'une même série (même nuage, même palette) : un par nom de picto de
    // l'API (sun, partly_cloudy, cloud, fog, rain, snow, ice, storm, indisponible).
    function updateWeatherDisplay(meteoData) {
        const weatherGrid = document.getElementById('weatherGrid');
        weatherGrid.innerHTML = '';

        if (!meteoData || meteoData.length === 0) {
            weatherGrid.innerHTML = '<p>Aucune donnée météo disponible</p>';
            return;
        }

        // Tous les jours du voyage (7 au plus) : la grille passe à la ligne.
        meteoData.forEach(forecast => {
            const dayDiv = document.createElement('div');
            dayDiv.className = 'weather-day ' + forecast.css + (forecast.kind_label ? ' weather-day--uncertain' : '');
            dayDiv.innerHTML = `
                <div class="day-name">${forecast.day_label}</div>
                ${forecast.kind_label ? `<div class="weather-kind">${forecast.kind_label}</div>` : ''}
                <div class="weather-icon">
                    <img src="/static/images/wheather/${forecast.picto}.svg" alt="${forecast.picto_label}"
                         style="width: 100%; max-width: 80px; height: auto;">
                </div>
                <div class="temperatures">
                    <span class="temp-max">${forecast.temp_max_label}</span>
                    <span class="temp-min">${forecast.temp_min_label}</span>
                </div>
                <div class="weather-details">
                    ${forecast.precipitation_label ?
                        `<div class="weather-info"><i class="fas fa-tint"></i> ${forecast.precipitation_label}</div>` : ''}
                    ${forecast.wind_label ?
                        `<div class="weather-info"><i class="fas fa-wind"></i> ${forecast.wind_label}</div>` : ''}
                </div>
                <div class="weather-advice">
                    <i class="fas ${forecast.advice.icon}"></i> ${forecast.advice.text}
                </div>
            `;
            weatherGrid.appendChild(dayDiv);
        });
    }

    // --- 7. Création du plan et navigation vers l'étape 2 ---

    const planButton = document.getElementById('planButton');

    function updatePlanButton() {
        if (!planButton) return;
        planButton.innerHTML = editingDay
            ? `Enregistrer et continuer <i class="fas fa-arrow-right"></i>`
            : (changingCityForNextDay || resumingPlan)
            ? `Continuer avec cette ville <i class="fas fa-arrow-right"></i>`
            : `Planifier ce séjour <i class="fas fa-arrow-right"></i>`;
    }
    updatePlanButton();

    // Si la page est restaurée depuis le cache navigateur (retour arrière après
    // avoir cliqué "Planifier"/"Continuer"), le bouton peut rester bloqué en
    // désactivé avec son spinner : on le réinitialise dans ce cas.
    window.addEventListener('pageshow', function (event) {
        if (event.persisted && planButton) {
            planButton.disabled = false;
            updatePlanButton();
        }
    });

    if (planButton) {
        planButton.addEventListener('click', function(e) {
            e.preventDefault();

            // Récupérer l'ID de la ville sélectionnée
            const selectedOption = select.options[select.selectedIndex];
            const cityId = selectedOption ? selectedOption.value : null;

            // Garde-fou : ne créer un plan que pour une ville réellement présente dans
            // la liste chargée (allCities). Sans ça, un <select> resté sur une valeur
            // périmée (ex. base re-seedée avec l'onglet ouvert) envoyait un city_id
            // absent en base → violation de contrainte FK → 500 côté API.
            if (!cityId || !allCities.find(c => c.id == cityId)) {
                alert('Choisis d\'abord une ville dans la liste avant de planifier ton séjour.');
                return;
            }

            if (editingDay) {
                // Édition d'un jour existant : on met à jour la ville de CE jour, puis
                // on enchaîne sur l'étape 2 (rando) sans créer de plan ni toucher la durée.
                saveEditedCity(cityId);
                return;
            }

            if (changingCityForNextDay) {
                // Changement de ville mi-séjour : plan existant conservé, pas de nouvelle durée
                continueWithNewCity(cityId);
                return;
            }

            if (resumingPlan) {
                // Retour en arrière dans le jour en cours : on repose sa ville sans
                // créer de plan (ce qui effacerait les jours déjà composés).
                resumeWithCity(cityId);
                return;
            }

            // Stocker la ville dans localStorage pour les étapes suivantes
            // (la durée est déjà en localStorage depuis /duration)
            localStorage.setItem('selectedCityId', cityId);

            // Une durée de plus de 7 jours (restée dans le navigateur, ou écrite à la main) : l'API la
            // refuserait. Le voyageur va sur la page de l'offre, qui lui explique pourquoi (issue #263).
            if (window.RVG.isTripTooLong(selectedDays)) {
                window.RVG.showTripTooLong();
                return;
            }

            // Lancer la création du plan via API
            createPlan(cityId, selectedDays);
        });
    }

    /**
     * Reprise du jour en cours (retour arrière depuis l'étape 2) : le plan et les
     * jours déjà composés sont conservés, seule la ville de CE jour est (re)posée.
     * Si elle a changé, la rando et le spot retenus (ceux de l'ancienne ville) sont
     * oubliés pour être re-choisis aux étapes suivantes.
     * @param {number} cityId - L'ID de la ville sélectionnée
     */
    async function resumeWithCity(cityId) {
        const planId = localStorage.getItem('planId');
        try {
            planButton.disabled = true;
            planButton.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Enregistrement...';
            const resp = await window.RVG.apiFetch(`/api/step1/update_day_city/${planId}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ day_number: currentDay, city_id: parseInt(cityId) })
            });
            if (!resp.ok) throw new Error('Erreur mise à jour de la ville du jour');
            const previousCity = localStorage.getItem('selectedCityId');
            localStorage.setItem('selectedCityId', cityId);
            if (previousCity && String(previousCity) !== String(cityId)) {
                localStorage.removeItem('selectedHiking');
                localStorage.removeItem('selectedSpot');
            }
            window.location.href = window.APP_URLS.step2;
        } catch (e) {
            console.error('Erreur lors de l\'enregistrement de la ville:', e);
            alert('L\'enregistrement de la ville a échoué. Veuillez réessayer.');
            planButton.disabled = false;
            updatePlanButton();
        }
    }

    /**
     * Change la ville du jour suivant pour un plan déjà en cours (mi-séjour).
     * Met à jour trip_days.city_id via l'API, puis redirige vers l'étape 2.
     * @param {number} cityId - L'ID de la nouvelle ville sélectionnée
     */
    async function continueWithNewCity(cityId) {
        const planId = localStorage.getItem('planId');
        const currentDay = parseInt(localStorage.getItem('currentDay') || '1');
        const nextDay = currentDay + 1;
        try {
            planButton.disabled = true;
            planButton.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Changement de ville...';
            const resp = await window.RVG.apiFetch(`/api/step1/update_day_city/${planId}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ day_number: nextDay, city_id: parseInt(cityId) })
            });
            if (!resp.ok) throw new Error('Erreur mise à jour de la ville du jour');
            localStorage.setItem('selectedCityId', cityId);
            localStorage.setItem('currentDay', nextDay);
            localStorage.removeItem('selectedHiking');
            localStorage.removeItem('selectedSpot');
            localStorage.removeItem('changingCityForNextDay');
            window.location.href = window.APP_URLS.step2;
        } catch (e) {
            console.error('Erreur lors du changement de ville:', e);
            alert('Le changement de ville a échoué. Veuillez réessayer.');
            planButton.disabled = false;
            updatePlanButton();
        }
    }

    /**
     * Met à jour la ville d'un jour EXISTANT (mode édition depuis le récap), puis
     * redirige vers l'étape 2. Si la ville a changé, la rando et le spot du jour
     * (choisis dans l'ancienne ville) sont réinitialisés pour être re-choisis.
     * currentDay vaut déjà le jour édité (posé par editDay dans results.js), donc
     * les étapes suivantes écrivent bien sur ce jour.
     * @param {number} cityId - L'ID de la nouvelle ville sélectionnée
     */
    async function saveEditedCity(cityId) {
        const planId = localStorage.getItem('planId');
        try {
            planButton.disabled = true;
            planButton.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Enregistrement...';
            const resp = await window.RVG.apiFetch(`/api/step1/update_day_city/${planId}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ day_number: editingDay, city_id: parseInt(cityId) })
            });
            if (!resp.ok) throw new Error('Erreur mise à jour de la ville du jour');
            localStorage.setItem('selectedCityId', cityId);
            // Ville changée ⇒ rando et spot de l'ancienne ville n'ont plus de sens.
            const originalCity = localStorage.getItem('editOriginalCity');
            if (originalCity && String(originalCity) !== String(cityId)) {
                localStorage.removeItem('selectedHiking');
                localStorage.removeItem('selectedSpot');
            }
            window.location.href = window.APP_URLS.step2;
        } catch (e) {
            console.error('Erreur lors de l\'enregistrement de la ville:', e);
            alert('L\'enregistrement de la ville a échoué. Veuillez réessayer.');
            planButton.disabled = false;
            updatePlanButton();
        }
    }

    /**
     * Appelle l'API create_plan pour créer un nouveau plan de voyage, puis
     * redirige vers l'étape 2. Le plan appartient au voyageur du jeton (compte ou
     * invité), que l'API lit dans le cookie.
     * @param {number} cityId - L'ID de la ville sélectionnée
     * @param {number} days - La durée du séjour en jours
     */
    async function createPlan(cityId, days) {
        try {
            // Désactiver le bouton et afficher un indicateur de chargement
            planButton.disabled = true;
            planButton.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Création du plan...';

            // Le propriétaire du plan n'est pas envoyé : l'API le lit dans le jeton du cookie,
            // compte ou invité (carte #104).
            const response = await window.RVG.apiFetch(`/api/step1/create_plan`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    city_id: parseInt(cityId),
                    duration_days: days,
                    start_date: localStorage.getItem('selectedStartDate') || new Date().toISOString().slice(0, 10)
                })
            });

            // 429 : le voyage gratuit du jour est déjà composé (carte #21). Une page l'explique,
            // plutôt qu'une alerte qui laisserait le voyageur devant le bouton sans comprendre.
            if (response.status === 429) {
                window.location.href = window.APP_URLS.freeLimit;
                return;
            }

            if (!response.ok) {
                const text = await response.text();
                console.error('create_plan response not ok', response.status, text);
                // Remonter le message explicite de l'API (champ `detail`) quand il existe
                // plutôt que le simple code HTTP : ex. « Ville introuvable… ».
                let detail = '';
                try { detail = (JSON.parse(text) || {}).detail || ''; } catch (e) {}
                throw new Error(detail || ('Erreur lors de la création du plan: ' + response.status));
            }

            const data = await response.json();

            // Validation : vérifier que l'API a retourné un plan_id
            if (!data || !data.plan_id) {
                console.error('Aucun plan_id retourné par create_plan:', data);
                alert('La création du plan a échoué : réponse inattendue du serveur.');
                planButton.disabled = false;
                updatePlanButton();
                return;
            }

            // Stocker le plan_id dans localStorage pour les étapes suivantes
            localStorage.setItem('planId', data.plan_id);
            localStorage.setItem('currentDay', 1);
            // Le nouveau voyage existe : l'ancien, gardé en secours au choix « nouveau voyage »
            // pour le cas où le plafond du jour refuserait celui-ci, peut être oublié (issue #262).
            localStorage.removeItem('previousTrip');

            // Réinitialiser les sélections des étapes suivantes (nouveau plan = nouveau départ)
            localStorage.removeItem('selectedHiking');
            localStorage.removeItem('selectedSpot');
            localStorage.removeItem('selectedServices');

            // Rediriger vers l'étape 2 (sélection des randonnées)
            window.location.href = window.APP_URLS.step2;

        } catch (error) {
            // Gestion des erreurs : afficher un message d'alerte et réactiver le bouton
            console.error('Erreur:', error);
            alert('Erreur lors de la création du plan: ' + error.message);
            planButton.disabled = false;
            updatePlanButton();
        }
    }
});
