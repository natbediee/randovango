/* Front RandoVanGo - reprendre ou oublier le voyage en cours (issues #262 et #525).
   Le voyage en cours vit dans le navigateur (localStorage) : son numéro (planId), le jour en cours,
   la ville, la rando et le spot du jour. Deux pages s'en servent :
     - « Durée » (step_duration.js) propose de le reprendre ou d'en commencer un nouveau ;
     - « voyage gratuit du jour » (free_limit.js) propose de reprendre le voyage du jour.
   Pourquoi un secours : un voyageur qui choisit « nouveau voyage » peut ensuite tomber sur le plafond
   d'un voyage par jour. Si son voyage avait été effacé, il serait perdu. On le range donc dans une clé
   de secours (previousTrip), effacée seulement quand le nouveau voyage est vraiment créé (step1_city.js). */
(function () {
  'use strict';

  // Les clés du voyage en cours. Les effacer, c'est oublier le voyage (choix « nouveau voyage »).
  // selectedDays et selectedStartDate n'y sont pas : la page « Durée » les réécrit de toute façon.
  var TRIP_KEYS = ['changingCityForNextDay', 'planId', 'currentDay', 'selectedCityId',
    'selectedHiking', 'selectedSpot', 'selectedServices',
    'editingDay', 'editReturnDay', 'editOriginalCity', 'vanyNewsReturn', 'lastTripPage'];
  // Clés gardées dans le secours en plus : sans elles, la reprise ne saurait plus la durée du voyage.
  var BACKUP_KEYS = TRIP_KEYS.concat(['selectedDays', 'selectedStartDate']);
  var BACKUP_KEY = 'previousTrip';

  // Le navigateur garde-t-il un voyage en cours ?
  function hasCurrentTrip() {
    return !!localStorage.getItem('planId');
  }

  // Le voyage rangé en secours, sous forme d'objet { clé: valeur }, ou null s'il n'y en a pas.
  function backupTrip() {
    try {
      var saved = JSON.parse(localStorage.getItem(BACKUP_KEY));
      return saved && saved.planId ? saved : null;
    } catch (e) {
      return null; // secours illisible : comme s'il n'y en avait pas
    }
  }

  // « Nouveau voyage » : on range le voyage en cours dans le secours, puis on efface ses clés.
  function forgetTrip() {
    if (hasCurrentTrip()) {
      var saved = {};
      BACKUP_KEYS.forEach(function (k) { saved[k] = localStorage.getItem(k); });
      localStorage.setItem(BACKUP_KEY, JSON.stringify(saved));
    }
    TRIP_KEYS.forEach(function (k) { localStorage.removeItem(k); });
    sessionStorage.removeItem('step1_cityId');
  }

  // Remet le voyage du secours en voyage en cours (reprise depuis la page « voyage gratuit du jour »).
  function restoreBackup() {
    var saved = backupTrip();
    if (!saved) return;
    Object.keys(saved).forEach(function (k) {
      if (saved[k] === null) localStorage.removeItem(k);
      else localStorage.setItem(k, saved[k]);
    });
    localStorage.removeItem(BACKUP_KEY);
  }

  // Le nouveau voyage est créé : le secours ne sert plus à rien.
  function dropBackup() {
    localStorage.removeItem(BACKUP_KEY);
  }

  // Le voyage à proposer : celui en cours, sinon celui du secours. Renvoie { planId, currentDay, fromBackup }.
  function tripToOffer() {
    if (hasCurrentTrip()) {
      return {
        planId: localStorage.getItem('planId'),
        currentDay: parseInt(localStorage.getItem('currentDay') || '1', 10),
        fromBackup: false
      };
    }
    var saved = backupTrip();
    if (!saved) return null;
    return { planId: saved.planId, currentDay: parseInt(saved.currentDay || '1', 10), fromBackup: true };
  }

  // Oublie pour de bon un voyage qui ne pourra plus être repris (issue #525) : refusé par l'API,
  // introuvable ou terminé. Contrairement à forgetTrip, rien n'est rangé dans le secours : le voyage
  // ne servirait plus à rien. Si le secours porte ce même voyage, il est effacé lui aussi.
  function discardTrip(trip) {
    if (trip.fromBackup || (backupTrip() || {}).planId === trip.planId) dropBackup();
    if (!trip.fromBackup) {
      TRIP_KEYS.forEach(function (k) { localStorage.removeItem(k); });
      sessionStorage.removeItem('step1_cityId');
    }
  }

  // Une date au format AAAA-MM-JJ, comme start_date dans la réponse de l'API, à l'heure du voyageur.
  // Pas toISOString : elle donne la date en heure universelle, qui peut être la veille ou le lendemain.
  function dateString(date) {
    return date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0')
      + '-' + String(date.getDate()).padStart(2, '0');
  }

  // Le voyage est-il terminé, c'est-à-dire sa dernière journée passée ?
  // Dernière journée = date de départ + durée - 1 (un voyage d'un jour finit le jour du départ).
  // Sans date de départ ou sans durée, on ne peut pas savoir : le voyage reste proposé.
  function isTripOver(plan) {
    if (!plan.start_date || !plan.duration_days) return false;
    var lastDay = new Date(plan.start_date + 'T00:00:00');
    if (isNaN(lastDay.getTime())) return false;
    lastDay.setDate(lastDay.getDate() + plan.duration_days - 1);
    // Deux dates AAAA-MM-JJ se comparent comme du texte : la plus petite est la plus ancienne.
    return dateString(lastDay) < dateString(new Date());
  }

  // Demande le voyage à l'API. Elle ne le rend qu'à son propriétaire (compte ou invité).
  // Renvoie le voyage (ville, durée, date de départ…) ou null s'il n'y a rien à proposer.
  // Selon la réponse (issue #525) :
  //   - 403 (voyage d'un autre voyageur, par exemple d'un ancien jeton invité) ou 404 (voyage
  //     introuvable) : le voyage ne reviendra jamais. On l'oublie, sinon la page le redemanderait
  //     à chaque visite ;
  //   - voyage terminé : on l'oublie aussi, il n'y a plus rien à reprendre ;
  //   - 401 (connexion d'un compte terminée), autre erreur, API injoignable : on le garde. Le compte
  //     le retrouvera après s'être reconnecté, et une panne passagère ne doit pas faire perdre un voyage.
  async function fetchTrip(trip) {
    var response, plan;
    try {
      response = await window.RVG.apiFetch('/api/result/?plan_id=' + encodeURIComponent(trip.planId)
        + '&up_to_day=' + trip.currentDay);
      if (response.status === 403 || response.status === 404) {
        discardTrip(trip);
        return null;
      }
      if (!response.ok) return null;
      plan = await response.json();
    } catch (e) {
      return null; // API injoignable ou réponse illisible : on ne propose rien, mais on garde le voyage
    }
    if (!plan || isTripOver(plan)) {
      discardTrip(trip);
      return null;
    }
    return plan;
  }

  // La phrase qui décrit le voyage, ex. « Le Conquet · 3 jours à partir du jeu. 19 nov. · jour 2 sur 3 ».
  function describeTrip(plan, currentDay) {
    var days = plan.duration_days;
    // La ville du jour en cours : celle du dernier jour renvoyé, sinon celle du départ.
    var lastDay = (plan.days || [])[(plan.days || []).length - 1];
    var city = (lastDay && lastDay.city_name) || plan.city_name || 'Ville à choisir';
    var parts = [city, days + (days > 1 ? ' jours' : ' jour')];
    var start = new Date(plan.start_date + 'T00:00:00');
    if (!isNaN(start.getTime())) {
      parts[1] += ' à partir du ' + start.toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' });
    }
    parts.push('jour ' + Math.min(currentDay, days) + ' sur ' + days);
    return parts.join(' · ');
  }

  // Reprend le voyage : remet le secours si besoin, puis ouvre la dernière page du parcours visitée.
  // Sans page notée (voyage commencé avant cette version), on repart à la rando du jour en cours.
  function resumeTrip(trip) {
    if (trip.fromBackup) restoreBackup();
    window.location.href = localStorage.getItem('lastTripPage') || window.APP_URLS.step2;
  }

  window.RVG = window.RVG || {};
  window.RVG.trip = {
    forget: forgetTrip,
    dropBackup: dropBackup,
    toOffer: tripToOffer,
    fetch: fetchTrip,
    describe: describeTrip,
    resume: resumeTrip
  };
})();
