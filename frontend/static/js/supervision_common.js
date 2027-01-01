// Supervision (admin) : ce que les pages (Accueil, Villes, Spots, Services, Pépites, Agents) font de la même façon.
// Chargé avant le script de chaque page. Avant ce fichier, chaque page avait sa copie de ces fonctions,
// avec des messages d'erreur un peu différents d'une page à l'autre (carte #186).
// La sécurité est côté API : ces pages ne font que renvoyer à la connexion quand l'API refuse.

// « 1 décision », « 3 décisions » : un nombre et son mot, au pluriel à partir de deux.
function plural(count, word) {
    return `${count} ${word}${count > 1 ? 's' : ''}`;
}

// Le bandeau de message en haut de la page : une erreur, ou rien (texte vide = bandeau caché).
function showMessage(text) {
    const box = document.getElementById('supervisionMsg');
    box.textContent = text;
    box.style.display = text ? '' : 'none';
}

// Sans connexion, la page n'a rien à montrer : on envoie vers la page de connexion. Rend true dans ce cas.
function redirectIfLoggedOut() {
    if (window.RVG.isLoggedIn()) return false;
    window.location.href = window.APP_URLS.contributorLogin;
    return true;
}

// Le message d'un refus de l'API (404, 422) : le texte du serveur quand il en donne un, sinon un message général.
async function refusalMessage(response) {
    const body = await response.json().catch(() => ({}));
    return typeof body.detail === 'string' ? body.detail : 'Demande refusée.';
}

// Un appel à l'API de la supervision (path commence après /api/supervision). Rend la réponse lue en JSON,
// ou lève une erreur dont le message est prêt à afficher avec showMessage.
// Session expirée : ce qui est à l'écran reste, rien n'est perdu ; on se reconnecte et on recommence.
async function supervisionCall(path, options = {}) {
    const response = await window.RVG.apiFetch(`/api/supervision${path}`, {
        ...options,
        headers: { 'Content-Type': 'application/json' },
    });
    if (response.status === 401) throw new Error('Ta session a expiré : reconnecte-toi, rien n\'a été enregistré.');
    if (response.status === 403) throw new Error('Cette page est réservée aux comptes admin.');
    // 404 : le lieu ou la décision n'existe plus ; 422 : demande refusée (par exemple une décision déjà annulée) ;
    // 409 : un lancement refusé (budget atteint, partie déjà demandée sur la ville), le message dit pourquoi.
    if ([404, 409, 422].includes(response.status)) throw new Error(await refusalMessage(response));
    if (!response.ok) throw new Error(`Erreur du serveur (HTTP ${response.status}) : rien n'a été enregistré.`);
    return response.json();
}

// Le numéro du dernier chargement lancé par la page (latestCall).
let lastLoadNumber = 0;

// Lit ce que la page affiche (GET), en ne gardant que le dernier chargement demandé. On peut choisir une ville avant que la
// précédente ait répondu : la réponse en retard, bonne ou en erreur, rend alors null, et la page l'ignore. Sans cela, la
// ville lente s'afficherait sous le nom, ou sous le message d'erreur, de la ville choisie après elle.
async function latestCall(path) {
    lastLoadNumber += 1;
    const loadNumber = lastLoadNumber;
    try {
        const data = await supervisionCall(path);
        return loadNumber === lastLoadNumber ? data : null;
    } catch (error) {
        if (loadNumber !== lastLoadNumber) return null;
        throw error;
    }
}

// Retire les nombres d'un menu, « Gratuit (3) » devient « Gratuit » : après une erreur, ils sont ceux de la ville
// précédente. Les choix du menu restent, et celui qui est sélectionné aussi.
function hideMenuNumbers(selectId) {
    for (const option of document.getElementById(selectId).options) {
        option.textContent = option.textContent.replace(/ \(\d+\)$/, '');
    }
}

// Les onglets de l'étape 4 (CATEGORY_META de step4_services.js), dans le même ordre, puis les types de services sans onglet
// (lavoir, église) : le voyageur ne les voit jamais. Les services masqués, eux, restent rangés sous leur type. Le menu « Catégorie » de Services les propose tous, « À trancher » comme « Tous les services ».
const SERVICE_TABS = [['eau', 'Eau'], ['vidange', 'Vidange'], ['gasoil', 'Carburant'], ['supermarche', 'Supermarché'],
                      ['commerce', 'Commerce'], ['restauration', 'Restauration'], ['cafe', 'Café, bar'], ['toilettes', 'Toilettes'],
                      ['hygiene', 'Hygiène'], ['laverie', 'Laverie'], ['culture', 'Culture & Loisirs'], ['urgence', 'Urgences'],
                      ['hors_etape4', 'Non montrés au voyageur']];

// Le menu « Catégorie » (filterService) : toujours toutes les catégories, même celles qui n'ont rien, pour qu'on
// puisse en choisir une avant de chercher (carte #186 ; avant, seules celles qui avaient des lieux étaient proposées).
// counts : {catégorie: nombre} ; known : les nombres sont-ils connus ? Sinon, le menu n'en montre aucun.
// Rend la catégorie choisie, qui reste choisie.
function renderCategoryMenu(counts, known) {
    const select = document.getElementById('filterService');
    const chosen = select.value;
    const byTab = counts || {};
    const number = count => known ? ` (${count || 0})` : '';
    const total = Object.values(byTab).reduce((sum, count) => sum + count, 0);
    select.innerHTML = `<option value="">Tous${number(total)}</option>` + SERVICE_TABS.map(([key, label]) =>
        `<option value="${key}" ${key === chosen ? 'selected' : ''}>${escapeHtml(label)}${number(byTab[key])}</option>`).join('');
    return chosen;
}

// La ville choisie dans la recherche de ville (supervision_ville.js) : l'identifiant d'une ville de l'étape 1,
// ou une commune d'adresse. Les pages Spots, Services et Pépites ont les mêmes deux champs cachés ; load() est
// celle de la page.
function chooseCity({ ville, commune }) {
    document.getElementById('filterCity').value = ville;
    document.getElementById('filterTown').value = commune;
    keepPlaceInLinks();
    load();
}

// Le champ « Nom » : la recherche part quand on arrête de taper, pas à chaque lettre. load() est celle de la page.
const NAME_TYPING_DELAY_MS = 350;

function searchOnNameInput() {
    let timer = null;
    document.getElementById('filterName').addEventListener('input', () => {
        clearTimeout(timer);
        timer = setTimeout(() => load(), NAME_TYPING_DELAY_MS);
    });
}

// La ville choisie suit vers « À trancher », « Tous » et les onglets Villes, Spots, Services et Pépites : elle est mise dans l'adresse des
// liens marqués data-keep-place, et la page qu'ils ouvrent la relit (placeFromUrl). Sans ville, l'adresse n'a plus rien.
function keepPlaceInLinks() {
    const params = new URLSearchParams();
    const values = { ville: document.getElementById('filterCity').value, commune: document.getElementById('filterTown').value };
    Object.entries(values).forEach(([key, value]) => { if (value) params.set(key, value); });
    if (values.ville || values.commune) params.set('lieu', document.getElementById('filterCitySearch').value);
    document.querySelectorAll('a[data-keep-place]').forEach(link => { link.search = params.toString(); });
}

// La ville venue du lien d'une autre page (?ville=…&lieu=…, ou ?commune=…&lieu=…) : elle remplit les champs de la recherche
// de ville avant le premier chargement, pour que la page s'ouvre déjà filtrée. lieu est le nom affiché dans le champ.
function placeFromUrl() {
    const params = new URLSearchParams(window.location.search);
    document.getElementById('filterCity').value = params.get('ville') || '';
    document.getElementById('filterTown').value = params.get('commune') || '';
    document.getElementById('filterCitySearch').value = params.get('lieu') || '';
    keepPlaceInLinks();
}

// La partie d'un lien qui garde la ville choisie (placeFromUrl la relit). place : {id, name, departement} pour une ville de
// l'appli, {commune} pour une commune d'adresse. L'identifiant, et non le nom, désigne la ville : deux villes peuvent porter le
// même nom. Rien de choisi : rien à ajouter.
function placeParams(place) {
    if (!place) return '';
    const params = place.commune ? { commune: place.commune, lieu: place.commune } : { ville: place.id, lieu: cityLabel(place) };
    return new URLSearchParams(params).toString();
}

// --- Le message « C'est enregistré », qui propose d'annuler ---
// Après une décision, le lieu quitte souvent la liste : sans ce message, une erreur de clic ne se rattrapait qu'en
// cherchant la décision. Il reste quelques secondes ; ensuite, elle se retrouve dans « Décisions passées ».
const UNDO_VISIBLE_MS = 10000;
let undoTimer = null;

function hideUndo() {
    clearTimeout(undoTimer);
    document.getElementById('undoToast')?.remove();
}

// decisionIds : les numéros des décisions que le clic vient d'enregistrer. Aucun : pas de message.
function proposeUndo(decisionIds) {
    hideUndo();
    if (!decisionIds || !decisionIds.length) return;
    const toast = document.createElement('div');
    toast.id = 'undoToast';
    toast.className = 'undo-toast';
    toast.setAttribute('role', 'status');   // lu par un lecteur d'écran sans déplacer le curseur
    toast.innerHTML = "<span>C'est enregistré.</span><button type=\"button\" class=\"btn btn--outline btn--sm\">Annuler</button>";
    toast.querySelector('button').addEventListener('click', () => undoDecisions(decisionIds));
    document.body.append(toast);
    undoTimer = setTimeout(hideUndo, UNDO_VISIBLE_MS);
}

// « Annuler » du message : défait toutes les décisions du clic, la plus récente d'abord (l'API refuse l'ordre inverse),
// puis redessine la page, même si l'une a été refusée : celles d'avant sont bien annulées.
async function undoDecisions(decisionIds) {
    hideUndo();
    let problem = '';
    try {
        for (const id of [...decisionIds].sort((a, b) => b - a)) await supervisionCall(`/decisions/${id}`, { method: 'DELETE' });
    } catch (error) {
        problem = error.message;
    }
    try {
        await refresh();
    } catch (error) {
        problem = problem || 'C\'est annulé, mais la liste n\'a pas pu être rechargée : recharge la page.';
    }
    showMessage(problem);
    if (problem) document.getElementById('supervisionMsg').scrollIntoView({ block: 'nearest' });
}

// Un geste de décision (décider, annuler, corriger un texte), puis la page se
// redessine par refresh(), que chaque page définit. La route répond par la décision, pas par la page (plan de #186, 2.1).
// Si le geste passe mais pas le rechargement, on le dit : le geste est bien enregistré.
// Rend true quand le geste est enregistré, false quand il est refusé (le message est alors affiché).
async function decisionGesture(path, options) {
    showMessage('');
    hideUndo();
    try {
        const answer = await supervisionCall(path, options);
        proposeUndo(answer.decision_ids);
    } catch (error) {
        showMessage(error.message);
        return false;
    }
    try {
        await refresh();
    } catch (error) {
        showMessage('C\'est enregistré, mais la liste n\'a pas pu être rechargée : recharge la page.');
    }
    return true;
}

// Une nouvelle décision, sur un spot, ses dates d'ouverture ou un service : body.objet dit sur quoi (POST /decisions).
function postDecision(body) {
    return decisionGesture('/decisions', { method: 'POST', body: JSON.stringify(body) });
}

// Annule une décision, quelle qu'elle soit (spot, ouverture, service) : une seule route, DELETE /decisions/{id},
// qui lit elle-même ce que vise la décision.
function cancelDecision(decisionId) {
    return decisionGesture(`/decisions/${decisionId}`, { method: 'DELETE' });
}

// Corrige le texte « À savoir » d'une décision sur un spot, sans refaire la décision (PUT /decisions/{id}).
function saveTextCorrection(decisionId, text) {
    return decisionGesture(`/decisions/${decisionId}`, { method: 'PUT', body: JSON.stringify({ a_savoir: text }) });
}
