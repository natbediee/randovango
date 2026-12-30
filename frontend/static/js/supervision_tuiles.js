// Supervision (admin) : les tuiles de ce qui est à trancher, une par type de problème. Communes à l'accueil
// (supervision_accueil.js), pour toute la base, et à l'onglet Villes (supervision_villes.js), pour une ville.
// Les tuiles viennent de GET /reviews/summary (a_decider). À charger après map-helpers.js, qui donne escapeHtml.

// Où mène chaque tuile « À décider » : la file qui montre ce type de problème, déjà filtrée. Une tuile sans file
// reste une tuile sans lien.
// « Doute sur le nom » et « Fermeture ou absence » sont deux tuiles, mais une seule file de la page Services.
const TILE_LINKS = {
    retrait: urls => `${urls.supervisionSpots}?probleme=retrait`,
    non_verifie: urls => `${urls.supervisionSpots}?probleme=non_verifie`,
    confirmer: urls => `${urls.supervisionServices}?tab=confirmer`,
    doublons: urls => `${urls.supervisionServices}?tab=doublons`,
    nom: urls => `${urls.supervisionServices}?tab=fermetures`,
    fermeture: urls => `${urls.supervisionServices}?tab=fermetures`,
    liens: urls => `${urls.supervisionServices}?tab=liens`,
    saison: urls => `${urls.supervisionServices}?tab=saison`,
};

// Les groupes de tuiles, dans l'ordre de la maquette. Les tuiles des spots sont nommées ; toutes les autres tuiles du
// bilan sont des services. Le groupe Randos attend que le bilan compte les randos : sans tuile, il ne s'affiche pas.
const SPOT_TILES = ['retrait', 'non_verifie'];
const RANDO_TILES = ['randos', 'proches'];

// Une tuile : son libellé, son nombre, le détail du nombre s'il y en a un, et le
// lien vers la file du type de problème. Une tuile à zéro reste grise.
// place : la ville à garder dans le lien (placeParams), sur l'onglet Villes ; vide : la file de toutes les villes.
function tileHtml(tile, place = '') {
    const link = TILE_LINKS[tile.key] && TILE_LINKS[tile.key](window.APP_URLS);
    const parts = tile.parts.map(part => `${escapeHtml(part.label)} ${part.n}`).join(' · ');
    const inner = `<span class="home-tile__label">${escapeHtml(tile.label)}</span>
        <strong>${tile.n}</strong>${parts ? `<small>${parts}</small>` : ''}`;
    const empty = tile.n === 0 ? ' is-zero' : '';
    if (link) return `<a class="home-tile${empty}" href="${escapeHtml(place ? `${link}&${place}` : link)}">${inner}</a>`;
    return `<div class="home-tile${empty}" title="Pas encore de file pour les trancher">${inner}</div>`;
}

// Un groupe : son titre, puis ses tuiles. kind donne la couleur du groupe, celle de sa pastille dans les files :
// spots en ocre, services en vert d'eau, randos en vert.
function tileGroup(label, kind, tiles, place) {
    return `<div class="stack-sm" style="gap:6px;">
        <h3 class="home-group">${label}</h3>
        <div class="home-tiles home-tiles--${kind}">${tiles.map(tile => tileHtml(tile, place)).join('')}</div>
    </div>`;
}

// Spots, puis Services, puis Randos dessous. Un groupe sans aucune tuile ne s'affiche pas.
function decideGroups(tiles, place) {
    const spots = tiles.filter(tile => SPOT_TILES.includes(tile.key));
    const randos = tiles.filter(tile => RANDO_TILES.includes(tile.key));
    const services = tiles.filter(tile => !SPOT_TILES.includes(tile.key) && !RANDO_TILES.includes(tile.key));
    return [['Spots', 'spot', spots], ['Services', 'service', services], ['Randos', 'rando', randos]]
        .filter(([, , group]) => group.length)
        .map(([label, kind, group]) => tileGroup(label, kind, group, place)).join('');
}
