// Page « carnet » : tableau des journées complétées + carte de tous les choix
// (randonnées, spots nuit, services), puis navigation vers le jour suivant ou la
// fin du séjour. Les textes du tableau arrivent prêts à afficher depuis l'API
// (champ day.display, préparé par backend/utils/display_utils.py), déjà échappés. Les autres textes venus
// de la base (la ville, les bulles de la carte) passent ici par escapeHtml (map-helpers.js).

// ---------------------------------------------------------------------------
// Icônes de la carte : mêmes pastilles que les étapes 2/3 (rando, spot) et 4
// (services par catégorie), avec une étiquette "Jx" sous la pastille.
// POI_MARKER_STYLES vient de map-helpers.js (partagé avec l'étape 4).
// ---------------------------------------------------------------------------
const HIKE_STYLE = { color: 'var(--blue)', icon: 'fa-hiking' };
// Spot en encre (#22424B), distinct du teal de la rando (cf. SPOT_COLOR dans map-helpers.js).
const SPOT_STYLE  = { color: '#22424B',    icon: 'fa-bed' };

function buildDivIcon(type, category, dayNumber) {
    const style = type === 'hike' ? HIKE_STYLE
        : type === 'spot' ? SPOT_STYLE
        : (POI_MARKER_STYLES[category] || POI_MARKER_STYLES.commerce);
    const size = type === 'hike' ? 30 : 28;
    const showLabel = !!dayNumber;
    const labelHtml = showLabel
        ? `<span style="position:absolute;left:50%;transform:translateX(-50%);top:${size + 2}px;
                        background:${style.color};color:#fff;font-size:9px;font-weight:700;
                        padding:1px 5px;border-radius:3px;white-space:nowrap;box-shadow:0 1px 3px #0004;">
               J${dayNumber}
           </span>`
        : '';
    return L.divIcon({
        className: 'custom-map-marker',
        html: `<div style="position:relative;width:${size}px;">
                  <div style="background:${style.color};width:${size}px;height:${size}px;border-radius:50% 50% 50% 0;
                              transform:rotate(-45deg);box-shadow:0 1px 4px #0006;display:flex;align-items:center;justify-content:center;">
                    <i class="fas ${style.icon}" style="color:#fff;transform:rotate(45deg);font-size:13px;"></i>
                  </div>
                  ${labelHtml}
               </div>`,
        iconSize: [size, showLabel ? size + 18 : size],
        iconAnchor: [size / 2, size],
        popupAnchor: [0, -size + 2]
    });
}

// Date d'une journée du séjour = date de départ du plan + (numéro du jour - 1).
// Rendu court en français, ex. « Lun. 14 juil. ». Renvoie null si la date de départ
// est absente/invalide (on retombe alors sur « Jour N »).
function formatDayDate(startDateStr, dayNumber) {
    if (!startDateStr) return null;
    const d = new Date(startDateStr + 'T00:00:00');
    if (isNaN(d.getTime())) return null;
    d.setDate(d.getDate() + (dayNumber - 1));
    const label = d.toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' });
    return label.charAt(0).toUpperCase() + label.slice(1);
}

// Contexte de chaque jour affiché (rempli au chargement), pour que le bouton
// « Modifier » du récap puisse ré-amorcer les étapes avec les choix de ce jour.
let planDaysByNumber = {};

document.addEventListener('DOMContentLoaded', async function () {
    // Nettoyage défensif : si on atterrit sur le récap alors qu'une édition d'un jour
    // avait été lancée mais non terminée (jour rouvert puis abandon), on restaure la
    // progression réelle avant de lire le contexte, pour ne pas rester bloqué sur le
    // jour édité (voir editDay / step5 goToNextDayOrResults).
    if (localStorage.getItem('editingDay')) {
        const ret = localStorage.getItem('editReturnDay');
        if (ret) localStorage.setItem('currentDay', ret);
        localStorage.removeItem('editingDay');
        localStorage.removeItem('editReturnDay');
        localStorage.removeItem('editOriginalCity');
    }

    // --- 1. Contexte du séjour ---
    const { planId, currentDay, selectedDays } = getTripContext();
    const tableBody = document.getElementById('days-table-body');
    if (!planId) {
        tableBody.innerHTML = '<tr><td colspan="6">Aucun plan trouvé. Retour à l\'étape 1.</td></tr>';
        window.location.href = window.APP_URLS.step1;
        return;
    }

    // --- 2. Badge "Jour X/N" ---
    showDayBadge(currentDay, selectedDays);

    // --- 3. Carte ---
    const resultMap = await createStepMap(48.4, -4.5, 11);

    try {
        // --- 4. Chargement API ---
        // create_plan pré-crée tous les jours du séjour (vides) dès le départ :
        // up_to_day fait filtrer côté serveur les jours réellement complétés
        // jusqu'ici (currentDay n'est incrémenté qu'en continuant le séjour).
        const plan = await apiGet(`/api/result/?plan_id=${planId}&up_to_day=${currentDay}`);
        if (!plan || !plan.days) {
            tableBody.innerHTML = '<tr><td colspan="6">Aucune donnée pour ce plan.</td></tr>';
            return;
        }

        // --- 5. Affichage : une ligne de tableau et des marqueurs par journée ---
        tableBody.innerHTML = '';
        const markerPositions = [];

        plan.days.forEach(day => {
            planDaysByNumber[day.day_number] = day;
            const row = document.createElement('tr');
            // Date de la journée (repli sur « Jour N » si la date de départ manque)
            const dateLabel = formatDayDate(plan.start_date, day.day_number) || day.display.day_title;
            // data-label : en mobile le tableau est déplié en blocs (un par jour) et ces
            // libellés sont réaffichés devant chaque cellule, l'en-tête étant masqué.
            // Les champs *_html de day.display sont insérés tels quels : l'API en a déjà échappé les textes
            // (result_day_display). Les échapper une seconde fois montrerait leurs balises au voyageur.
            row.innerHTML = `
                <td data-label="Date"><strong>${dateLabel}</strong></td>
                <td data-label="Ville">${escapeHtml(day.city_name || '?')}</td>
                <td data-label="Rando">${day.display.activity_html}</td>
                <td data-label="Spot">${day.display.accommodation_html}</td>
                <td data-label="Services">${day.display.services_html}</td>
                <td data-label="Modifier" class="results-table__edit">
                    <button type="button" class="btn btn--outline btn-sm" onclick="editDay(${day.day_number})">
                        <i class="fas fa-pen"></i> Modifier
                    </button>
                </td>
            `;
            tableBody.appendChild(row);

            // Marqueur randonnée
            if (resultMap && day.hike_latitude && day.hike_longitude) {
                L.marker([day.hike_latitude, day.hike_longitude], { icon: buildDivIcon('hike', null, day.day_number), zIndexOffset: 1000 })
                    .addTo(resultMap)
                    .bindPopup(`<b>🥾 ${escapeHtml(day.hike_name)}</b><br>Jour ${day.day_number}`);
                markerPositions.push([day.hike_latitude, day.hike_longitude]);
            }

            // Marqueur spot (hébergement)
            if (resultMap && day.spot_latitude && day.spot_longitude) {
                L.marker([day.spot_latitude, day.spot_longitude], { icon: buildDivIcon('spot', null, day.day_number) })
                    .addTo(resultMap)
                    .bindPopup(`<b>🏕️ ${escapeHtml(day.spot_name)}</b><br>Jour ${day.day_number}${day.spot_address ? `<br><small>📍 ${escapeHtml(day.spot_address)}</small>` : ''}`);
                markerPositions.push([day.spot_latitude, day.spot_longitude]);
            }

            // Marqueurs des idées de Vany ajoutées à ce jour
            (day.pepites || []).forEach(pepite => {
                if (resultMap) {
                    L.marker([pepite.latitude, pepite.longitude], { icon: buildPepiteIcon() })
                        .addTo(resultMap)
                        .bindPopup(`<b>${escapeHtml(pepite.nom)}</b><br>Jour ${day.day_number}`);
                    markerPositions.push([pepite.latitude, pepite.longitude]);
                }
            });

            // Marqueurs POI/services
            (day.pois || []).forEach(poi => {
                if (resultMap && poi.latitude && poi.longitude) {
                    L.marker([poi.latitude, poi.longitude], { icon: buildDivIcon('poi', poi.category, day.day_number) })
                        .addTo(resultMap)
                        .bindPopup(`<b>🛠️ ${escapeHtml(poi.name)}</b><br>${escapeHtml(poi.service_type)}${poi.address ? `<br><small>📍 ${escapeHtml(poi.address)}</small>` : ''}`);
                    markerPositions.push([poi.latitude, poi.longitude]);
                }
            });
        });

        if (resultMap && markerPositions.length > 0) {
            if (markerPositions.length === 1) {
                resultMap.setView(markerPositions[0], 13);
            } else {
                resultMap.fitBounds(markerPositions, { padding: [40, 40] });
            }
        }

        showVanyBanner(plan.days);

        // --- 7. Navigation : jour suivant ou fin du séjour ---
        // Le jour qui vient d'être complété est le dernier jour affiché dans le récap.
        const lastDay = plan.days.find(d => d.day_number === currentDay) || plan.days[plan.days.length - 1];

        if (currentDay < selectedDays) {
            document.getElementById('nextDayTitle').textContent = `Planifier jour ${currentDay + 1}`;
            document.getElementById('stayButtonLabel').textContent =
                `Rester à ${lastDay && lastDay.city_name ? lastDay.city_name : 'cette ville'}`;
            document.getElementById('nextDaySection').style.display = '';
        } else {
            // Le bouton du carnet appelle downloadPdfBooklet(), qui relit planId
            // depuis getTripContext() : rien à câbler ici.
            document.getElementById('tripEndSection').style.display = '';
        }

        // Pas de scroll automatique ici : cet écran est une relecture avant PDF, on doit
        // arriver en haut sur le carnet. La carte reste accessible plus bas.
    } catch (err) {
        console.error('Erreur chargement plan:', err);
        tableBody.innerHTML = '<tr><td colspan="6">Erreur lors du chargement du plan.</td></tr>';
    }
});

// Titre de l'encart Vany : les pépites choisies pour ce séjour, avant de
// proposer le voyage 100% IA. Sans pépite choisie, le titre du modèle reste
// (« Vany peut aller plus loin »).
function showVanyBanner(days) {
    const count = days.reduce((total, day) => total + (day.pepites || []).length, 0);
    const title = document.querySelector('#vanyResults .vany-banner__title');
    if (!title || count === 0) return;
    title.textContent = count === 1 ? "Tu as choisi 1 pépite de Vany" : `Tu as choisi ${count} pépites de Vany`;
}

// --- 8. Fonctions appelées par les boutons de la page (attributs onclick) ---

// Rouvre un jour DÉJÀ planifié pour le modifier (ville comprise). On repart de
// l'étape 1 avec le contexte de ce jour, et on mémorise :
//   - editingDay      : le jour en cours d'édition (les étapes écrivent sur ce jour) ;
//   - editReturnDay   : le jour de progression réel, restauré à la fin de l'édition
//                       pour revenir au récap complet (voir step5 goToNextDayOrResults) ;
//   - editOriginalCity: la ville d'origine du jour, pour réinitialiser rando/spot si
//                       l'utilisateur change de ville (choix devenus incohérents).
function editDay(dayNumber) {
    const day = planDaysByNumber[dayNumber];
    if (!day) return;
    const realCurrentDay = parseInt(localStorage.getItem('currentDay') || '1');
    localStorage.setItem('editingDay', dayNumber);
    localStorage.setItem('editReturnDay', realCurrentDay);
    localStorage.setItem('editOriginalCity', day.city_id != null ? day.city_id : '');
    // currentDay = jour édité : toutes les étapes (day_number, badges, jours
    // précédents) travaillent alors naturellement sur ce jour.
    localStorage.setItem('currentDay', dayNumber);

    // Ré-amorcer le contexte du jour pour que les étapes affichent les choix actuels.
    if (day.city_id != null) {
        localStorage.setItem('selectedCityId', day.city_id); // l'étape 1 la sélectionne de nouveau
    }
    localStorage.setItem('selectedHiking', day.hike_id != null ? day.hike_id : 'no-hiking');
    if (day.spot_id != null) localStorage.setItem('selectedSpot', day.spot_id);
    else localStorage.removeItem('selectedSpot');

    // On n'est pas en mode "changement de ville pour le jour suivant".
    localStorage.removeItem('changingCityForNextDay');
    window.location.href = window.APP_URLS.step1;
}

// Continue le séjour dans la même ville : le jour suivant hérite explicitement de la
// ville du jour qui vient d'être complété (au cas où celle-ci aurait changé en cours de route).
async function stayInSameCity() {
    const { planId, cityId, currentDay } = getTripContext();
    const nextDay = currentDay + 1;
    try {
        await apiPut(`/api/step1/update_day_city/${planId}`, {
            day_number: nextDay,
            city_id: parseInt(cityId)
        });
    } catch (err) {
        console.error('Erreur lors de la propagation de la ville:', err);
    }
    localStorage.setItem('currentDay', nextDay);
    localStorage.removeItem('selectedHiking');
    localStorage.removeItem('selectedSpot');
    window.location.href = window.APP_URLS.step2;
}

// Télécharge le carnet de voyage. La génération côté serveur prend une quinzaine de
// secondes pour un court séjour (tuiles des cartes + rendu PDF), et davantage pour un
// séjour long : on récupère donc le fichier en arrière-plan plutôt que de naviguer vers
// l'API. L'utilisateur reste sur le carnet et peut relire son parcours pendant la
// préparation, et un échec s'affiche ici au lieu d'une page d'erreur en plein écran.
async function downloadPdfBooklet() {
    const { planId } = getTripContext();
    if (!planId) return;

    const btn = document.getElementById('downloadPdfBtn');
    const msg = document.getElementById('pdfMsg');
    const initialLabel = btn.innerHTML;

    btn.disabled = true;
    btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Préparation de ton carnet…';
    msg.textContent = 'Ça prend quelques secondes, le temps de dessiner les cartes. Tu peux relire ton parcours en attendant.';
    msg.style.display = '';

    try {
        const response = await window.RVG.apiFetch(`/api/result/pdf?plan_id=${planId}`);
        // 403 : les 3 carnets du voyage sont faits (offre gratuite, issue #263). Le message de l'API
        // l'explique ; « la préparation a échoué » ferait croire à une panne.
        if (response.status === 403) {
            const body = await response.json().catch(() => ({}));
            msg.textContent = body.detail || 'Tu as déjà préparé les carnets de ce voyage compris dans l\'offre gratuite.';
            return;
        }
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const blob = await response.blob();

        // Nom de fichier proposé par le backend (carnet-voyage-<ville>-<id>.pdf).
        const disposition = response.headers.get('Content-Disposition') || '';
        const match = disposition.match(/filename="?([^"]+)"?/);

        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = match ? match[1] : `carnet-voyage-${planId}.pdf`;
        document.body.appendChild(link); // Firefox n'ouvre que les liens présents dans le document
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 0); // après le démarrage du téléchargement

        msg.style.display = 'none';
    } catch (err) {
        console.error('Erreur génération PDF:', err);
        msg.textContent = 'La préparation du carnet a échoué. Réessaie dans un instant.';
    } finally {
        btn.disabled = false;
        btn.innerHTML = initialLabel;
    }
}

// Change de ville pour le jour suivant : redirige vers l'étape 1 en mode "changement
// de ville mi-séjour" (durée déjà fixée, plan existant conservé).
// L'étape 1 s'ouvre autour de la ville du dernier jour composé (selectedCityId). On la réécrit ici, car
// « Modifier » un jour plus ancien y a laissé la ville de ce jour-là.
function changeCityForNextDay() {
    const { currentDay } = getTripContext();
    const lastDay = planDaysByNumber[currentDay];
    if (lastDay && lastDay.city_id != null) localStorage.setItem('selectedCityId', lastDay.city_id);
    localStorage.setItem('changingCityForNextDay', '1');
    window.location.href = window.APP_URLS.step1;
}
