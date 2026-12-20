// Page « Sources et crédits » (issue #214) : écrit la date de la dernière mise à jour des prix des carburants
// et de FINESS, que l'API lit dans sources.lu_le. La Licence Ouverte demande cette date à côté de la source.
// Si l'API ne répond pas, ou si une source n'a jamais été lue, la page le dit au lieu de laisser un vide.

// « 2026-12-15 » devient « 15 décembre 2026 ». Le jour est construit à la main : new Date("2026-12-15") le lirait
// en heure UTC, et la date affichée reculerait d'un jour sur un fuseau à l'ouest de Greenwich.
function frenchDay(isoDay) {
  const [year, month, day] = isoDay.split('-').map(Number);
  return new Date(year, month - 1, day).toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' });
}

// Écrit la phrase de date dans chaque emplacement data-source-date="<clé de l'API>".
function showSourceDates(dates) {
  document.querySelectorAll('[data-source-date]').forEach((slot) => {
    const isoDay = dates ? dates[slot.dataset.sourceDate] : null;
    slot.textContent = isoDay ? `mis à jour le ${frenchDay(isoDay)}` : 'date de mise à jour indisponible';
  });
}

async function loadSourceDates() {
  try {
    const response = await fetch(window.API_BASE + '/api/sources/dates');
    showSourceDates(response.ok ? await response.json() : null);
  } catch (error) {
    // API injoignable : la page reste lisible, seules les dates manquent.
    showSourceDates(null);
  }
}

document.addEventListener('DOMContentLoaded', loadSourceDates);
