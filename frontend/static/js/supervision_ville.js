// La recherche de ville de la supervision, commune à l'accueil (supervision_accueil.js), aux onglets « Spots »
// (supervision.js) et « Services » (supervision_services.js), à leurs listes complètes (supervision_all.js) et à
// l'onglet « Pépites » (supervision_pepites.js), comme à l'étape 1 (step1_city.js) : un nom ou le début d'un code
// postal, deux lettres ou deux chiffres, puis au plus 8 propositions, celles qui commencent par ce qui est tapé
// d'abord. Un code postal complet montre toutes ses communes (15 pour 26400).
// À charger après city_names.js, qui donne cityKey.
// Les propositions : les villes de l'appli, et les communes des adresses des services qui n'en sont pas (Guilvinec).
// Un service se range par la commune de son adresse (utils/geo_utils.town_choices). Les codes postaux d'une ville sont
// ceux de la liste officielle (utils/postcode_utils) ; ceux d'une commune hors de l'appli viennent des adresses.

const CITY_SEARCH_MAX = 8;
const POSTCODES_SHOWN_MAX = 3;

// Le nom d'une ville dans la supervision : son département le suit quand une autre ville porte le même nom
// (« Saint-Aignan (Morbihan) »). L'API ne donne le département (city.departement) que dans ce cas.
function cityLabel(city) {
    return city.departement ? `${city.name} (${city.departement})` : city.name;
}

// Ce qui suit le nom dans une proposition : tous les codes postaux jusqu'à trois (« 35000, 35200, 35700 »), au-delà le
// premier, le dernier et leur nombre (« 13001 … 13016 (16 codes) »). Une ville étrangère sans code montre son pays.
function postcodesLabel(codes, country) {
    if (!codes.length) return country || '';
    if (codes.length <= POSTCODES_SHOWN_MAX) return codes.join(', ');
    return `${codes[0]} … ${codes[codes.length - 1]} (${codes.length} codes)`;
}

// Une ville répond-elle à ce qui est tapé (en minuscules) ? Des chiffres : le début d'un de ses codes postaux ; sinon un
// bout de son nom, sans regarder les accents ni les tirets (« evian » trouve Évian-les-Bains). Sert aussi à la liste de l'onglet Villes (supervision_villes.js).
function fitsCitySearch(name, codes, typed) {
    if (/^\d+$/.test(typed)) return (codes || []).some(code => code.startsWith(typed));
    return cityKey(name).includes(cityKey(typed));
}

// options : inputId (le champ texte), boxId (la liste des propositions), cityValue(ville) : ce que la page envoie à l'API
// pour une ville (son identifiant), sources() : {cities: [{name, departement, codes, pays}], towns: [{nom, codes}]},
// onChoose({ville, commune}) : appelée au choix, et quand le champ est vidé.
function citySearch(options) {
    const input = document.getElementById(options.inputId);
    const box = document.getElementById(options.boxId);
    // Une ville déjà écrite dans le champ (venue d'un lien, placeFromUrl) compte comme choisie : vider le
    // champ doit alors retirer le filtre.
    let chosen = Boolean(input.value.trim());

    const codesText = (codes, country) => ` <small class="muted">${escapeHtml(postcodesLabel(codes || [], country))}</small>`;

    function choose(ville, commune, label) {
        input.value = label;
        box.style.display = 'none';
        chosen = Boolean(ville || commune);
        options.onChoose({ ville, commune });
    }

    function suggest() {
        const typed = input.value.trim().toLowerCase();
        if (!typed) {
            // Le champ vidé : plus de ville choisie.
            box.style.display = 'none';
            if (chosen) choose('', '', '');
            return;
        }
        if (typed.length < 2) { box.style.display = 'none'; return; }
        const byCode = /^\d+$/.test(typed);
        // Un code complet ne peut pas se préciser davantage : couper la liste à 8 cacherait des villes pour de bon.
        const shownMax = byCode && typed.length === 5 ? Infinity : CITY_SEARCH_MAX;
        const { cities, towns } = options.sources();
        // « Oust » passe devant « Moustiers-Sainte-Marie », qui le contient aussi.
        const startsWithTyped = label => cityKey(label).startsWith(cityKey(typed));
        const matches = [
            ...(cities || []).filter(city => fitsCitySearch(city.name, city.codes, typed)).map(city => [cityLabel(city),
                `<div class="city-suggestion-item" data-ville="${escapeHtml(String(options.cityValue(city)))}"
                      data-label="${escapeHtml(cityLabel(city))}">${escapeHtml(cityLabel(city))}${codesText(city.codes, city.pays)}</div>`]),
            ...(towns || []).filter(town => fitsCitySearch(town.nom, town.codes, typed)).map(town => [town.nom,
                `<div class="city-suggestion-item" data-commune="${escapeHtml(town.nom)}"
                      data-label="${escapeHtml(town.nom)}">${escapeHtml(town.nom)}${codesText(town.codes)}</div>`]),
        ].sort((a, b) => startsWithTyped(b[0]) - startsWithTyped(a[0]) || a[0].localeCompare(b[0])).slice(0, shownMax).map(([, html]) => html);
        box.innerHTML = matches.length ? matches.join('')
            : '<div class="city-suggestion-item muted">Aucune ville ni commune ne correspond.</div>';
        box.style.display = 'block';
    }

    input.addEventListener('input', suggest);
    box.addEventListener('click', event => {
        const item = event.target.closest('.city-suggestion-item[data-label]');
        if (item) choose(item.dataset.ville || '', item.dataset.commune || '', item.dataset.label);
    });
    document.addEventListener('click', event => {
        if (!event.target.closest(`#${options.inputId}`) && !event.target.closest(`#${options.boxId}`)) {
            box.style.display = 'none';
        }
    });
}
