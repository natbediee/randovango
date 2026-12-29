/* Front RandoVanGo - comportements communs (chargé sur toutes les pages via base.html). */
(function () {
  'use strict';

  // ===== Menu burger mobile =====
  // Ouvre/ferme le panneau de nav sous le header ; l'icône passe en croix (via .is-open).
  function initBurger() {
    var burger = document.querySelector('[data-burger]');
    var panel = document.querySelector('[data-nav-panel]');
    if (!burger || !panel) return;

    function close() {
      panel.classList.remove('is-open');
      burger.classList.remove('is-open');
      burger.setAttribute('aria-expanded', 'false');
    }
    function toggle(e) {
      e.stopPropagation();
      var open = panel.classList.toggle('is-open');
      burger.classList.toggle('is-open', open);
      burger.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    burger.addEventListener('click', toggle);
    // Fermeture au clic sur un lien ou en dehors du panneau.
    panel.addEventListener('click', function (e) {
      if (e.target.closest('a')) close();
    });
    document.addEventListener('click', function (e) {
      if (!panel.contains(e.target) && !burger.contains(e.target)) close();
    });
  }

  // ===== Appels à l'API =====
  // Le jeton de connexion est dans un cookie httpOnly posé par l'API (carte #24) : le JavaScript
  // ne le voit pas et ne l'envoie pas lui-même. credentials: 'include' demande au navigateur de
  // joindre ce cookie, y compris quand le front et l'API ne sont pas sur le même port.
  // Tous les appels à l'API passent par ici, pour qu'aucun n'oublie le cookie.
  // Les routes du voyage exigent un jeton (carte #103) : un visiteur sans compte reçoit d'abord un
  // jeton invité (ensureSession), puis l'appel part. Les routes /api/auth/ n'en ont pas besoin.
  // /api/auth/me fait exception (issue #23) : elle dit qui est connecté et si Vany est débloqué. Elle se comporte
  // comme une route du voyage : un visiteur reçoit d'abord un jeton invité, et le jeton d'un compte, expiré au bout
  // de 15 minutes, est renouvelé ; sinon, un compte connecté passerait pour un visiteur sans compte.
  async function apiFetch(path, options) {
    var isAuthRoute = path.indexOf('/api/auth/') === 0 && path !== '/api/auth/me';
    if (!isAuthRoute) await ensureSession();
    var response = await sendToApi(path, options);
    // 401 : le cookie a disparu ou n'est plus valable, alors que la page croyait la session ouverte
    // (issue #298). Les routes /api/auth/ gardent leur propre 401 : « mot de passe incorrect ».
    if (response.status === 401 && !isAuthRoute) response = await recoverLostSession(path, options, response);
    // 429 : l'API a refusé, trop de demandes en peu de temps (carte #21). Certains appels se font
    // en arrière-plan sans rien afficher (choix du spot) : le message est donc montré ici, pour tous.
    if (response.status === 429) showTooManyRequests(response.clone());
    return response;
  }

  // L'appel lui-même, avec le cookie joint.
  function sendToApi(path, options) {
    return fetch(window.API_BASE + path, Object.assign({}, options, { credentials: 'include' }));
  }

  // ===== Session perdue (issues #298 et #62) =====
  // La page ne voit pas les cookies (httpOnly). L'API répond 401 quand le jeton d'accès manque ou a expiré.
  //   - Un compte : son jeton d'accès ne vit que 15 minutes. La page demande d'abord un renouvellement
  //     (/api/auth/refresh), puis relance l'appel une fois. Si le renouvellement est refusé (inactivité,
  //     12 heures passées, session fermée), on ne peut pas le reconnecter à sa place : la page l'invite à se
  //     reconnecter, et ne lui donne JAMAIS un jeton invité en silence (issue #62). Sinon, les voyages qu'il
  //     créerait ensuite iraient à un invité au lieu de son compte. Ses voyages sont liés à son compte : il
  //     les retrouve après la connexion.
  //   - Un invité : il reçoit un nouveau jeton invité, et l'appel repart une fois. Son voyage en
  //     cours reste lié à l'ancien identifiant invité, que plus personne ne peut présenter : l'API le
  //     refuse (403), et la page lui dit de recommencer un voyage.
  // Dans tous les cas, la réponse rendue à la page porte un message clair dans detail, à la place
  // de « Token manquant » ou « Token invalide » : les pages qui affichent detail montrent celui-là.
  // Les mots du voyageur, pas ceux du code : ni « session », ni « jeton », ni « navigateur ».
  var MESSAGE_ACCOUNT_LOST = 'Ta connexion a pris fin : reconnecte-toi pour retrouver tes voyages.';
  var MESSAGE_GUEST_UNRENEWED = 'Impossible de continuer pour l\'instant. Réessaie dans un moment.';
  var MESSAGE_TRIP_LOST = 'Oups, on a perdu la trace de ton voyage. Recommence-en un nouveau : c\'est prêt en quelques minutes.';

  async function recoverLostSession(path, options, response) {
    if (hasAccount()) return recoverAccountSession(path, options, response);
    // L'heure de fin notée ne vaut plus rien : on l'oublie, pour que ensureSession redemande un jeton.
    localStorage.removeItem('guestExpiresAt');
    await ensureSession();
    if (!hasGuestSession()) return clearResponse(response.status, MESSAGE_GUEST_UNRENEWED);
    var retried = await sendToApi(path, options);
    // 403 juste après le nouveau jeton : le voyage demandé appartenait à l'ancien invité.
    if (retried.status === 403) {
      showSessionNotice(MESSAGE_TRIP_LOST, 'Nouveau voyage', window.APP_URLS.duration);
      return clearResponse(retried.status, MESSAGE_TRIP_LOST);
    }
    if (retried.status === 401) return clearResponse(retried.status, MESSAGE_GUEST_UNRENEWED);
    return retried;
  }

  // Un compte reçoit 401 : on renouvelle sa session, puis l'appel repart une fois. Si le renouvellement est
  // refusé, ou si l'appel relancé reçoit encore 401, la session du compte est finie.
  async function recoverAccountSession(path, options, response) {
    if (isLoggedIn() && await refreshAccountSession()) {
      var retried = await sendToApi(path, options);
      if (retried.status !== 401) return retried;
    }
    endAccountSession();
    return clearResponse(response.status, MESSAGE_ACCOUNT_LOST);
  }

  // Plusieurs appels partis ensemble peuvent recevoir 401 en même temps : ils attendent tous la même demande
  // de renouvellement. Deux demandes présenteraient le même jeton de rafraîchissement ; la seconde passerait
  // pour un vol (jeton déjà servi), et l'API fermerait la session.
  var refreshRequest = null;
  function refreshAccountSession() {
    if (!refreshRequest) {
      refreshRequest = requestRefresh().finally(function () { refreshRequest = null; });
    }
    return refreshRequest;
  }
  // L'API remplace les deux cookies ; la page met à jour ce qu'elle affiche (les rôles ont pu changer).
  // Renvoie true si la session est renouvelée.
  async function requestRefresh() {
    try {
      var response = await fetch(window.API_BASE + '/api/auth/refresh', { method: 'POST', credentials: 'include' });
      if (!response.ok) return false;
      storeSession((await response.json()).user);
      return true;
    } catch (err) {
      return false;   // API injoignable : la session n'est pas renouvelée
    }
  }

  // La session du compte est finie : on le note, pour que toutes les pages le disent et qu'aucune ne demande
  // un jeton invité à sa place. Le bandeau propose de se reconnecter, ou de continuer sans compte.
  function endAccountSession() {
    localStorage.setItem('accountSessionEnded', '1');
    showAccountEndedNotice();
  }
  function showAccountEndedNotice() {
    showSessionNotice(MESSAGE_ACCOUNT_LOST, 'Me reconnecter', window.APP_URLS.contributorLogin);
    var notice = document.querySelector('[data-session-notice]');
    if (!notice || notice.querySelector('[data-continue-guest]')) return;
    // Continuer sans compte : un choix fait par le voyageur, jamais par la page. On oublie le compte ;
    // à la page suivante, il recevra un jeton invité comme tout visiteur.
    var guestLink = document.createElement('a');
    guestLink.href = '#';
    guestLink.setAttribute('data-continue-guest', '');
    guestLink.textContent = 'Continuer sans compte';
    guestLink.addEventListener('click', function (e) {
      e.preventDefault();
      forgetSession();
      window.location.href = window.APP_URLS.duration;
    });
    notice.appendChild(document.createTextNode(' · '));
    notice.appendChild(guestLink);
  }

  // Pour une page qui n'appelle pas l'API à l'ouverture (espace contributeur, issue #602) : demande à l'API si la
  // connexion du compte tient toujours. Si elle a pris fin, le bandeau le dit ; si elle peut être renouvelée, elle
  // l'est sans rien afficher. Une panne de l'API n'est pas une fin de connexion : la page ne dit rien.
  async function checkAccountSession() {
    try {
      // Un 401 est déjà traité par apiFetch : renouvellement, puis bandeau si le renouvellement est refusé.
      var response = await apiFetch('/api/auth/me');
      if (!response.ok || (await response.json()).account) return;
      // Réponse 200, mais pour un invité (account: false) : un jeton invité a pris la place de celui du compte dans
      // le cookie. Le renouvellement remet le compte s'il est encore possible ; sinon, sa connexion est finie.
      if (!await refreshAccountSession()) endAccountSession();
    } catch (err) { /* API injoignable : on ne sait pas, on ne dit rien */ }
  }

  // Une réponse au même code HTTP, dont detail est un message lisible par le voyageur.
  function clearResponse(status, message) {
    return new Response(JSON.stringify({ detail: message }), {
      status: status,
      headers: { 'Content-Type': 'application/json' }
    });
  }

  // Bandeau en haut de page, avec un lien vers la suite (connexion ou nouveau voyage). Il reste
  // affiché : sans lui, le voyageur ne saurait pas pourquoi plus rien ne marche. Plusieurs appels
  // partis en même temps peuvent le demander : un seul bandeau est montré.
  function showSessionNotice(message, linkText, linkHref) {
    if (document.querySelector('[data-session-notice]')) return;
    var notice = document.createElement('div');
    notice.className = 'rate-limit-notice';
    notice.setAttribute('role', 'alert');
    notice.setAttribute('data-session-notice', '');
    notice.textContent = message + ' ';
    var link = document.createElement('a');
    link.href = linkHref;
    link.textContent = linkText;
    notice.appendChild(link);
    document.body.appendChild(notice);
  }

  // Bandeau en haut de page avec le message de l'API ; il disparaît seul après quelques secondes.
  async function showTooManyRequests(response) {
    var body = await response.json().catch(function () { return {}; });
    var notice = document.createElement('div');
    notice.className = 'rate-limit-notice';
    notice.setAttribute('role', 'alert');
    notice.textContent = body.detail || 'Trop de demandes en peu de temps. Réessaie dans une heure au plus.';
    document.body.appendChild(notice);
    setTimeout(function () { notice.remove(); }, 8000);
  }

  // Plusieurs appels partent en même temps au chargement d'une page : ils attendent tous la même
  // demande de jeton invité, au lieu d'en demander un chacun.
  var guestRequest = null;
  // Un compte, même dont la session a pris fin, ne reçoit jamais de jeton invité ici (issue #62) : il se
  // reconnecte, ou choisit de continuer sans compte (bandeau de endAccountSession).
  function ensureSession() {
    if (hasAccount() || hasGuestSession()) return Promise.resolve();
    if (!guestRequest) {
      guestRequest = requestGuestSession().finally(function () { guestRequest = null; });
    }
    return guestRequest;
  }
  // L'API pose le jeton invité dans le cookie ; le front ne garde que son heure de fin.
  async function requestGuestSession() {
    try {
      var response = await fetch(window.API_BASE + '/api/auth/guest', { method: 'POST', credentials: 'include' });
      if (response.ok) localStorage.setItem('guestExpiresAt', (await response.json()).expires_at);
    } catch (err) { /* API injoignable : l'appel qui suit échouera de lui-même, avec son propre message */ }
  }

  // ===== Session affichée =====
  // Ce que le front garde de la connexion, pour l'affichage seulement : nom et rôles, et si la session du
  // compte a pris fin. Rien de secret : c'est l'API qui décide des droits, en lisant les cookies.
  // sessionExpiresAt n'est plus écrit (issue #62) : il reste dans la liste pour être effacé des navigateurs
  // qui l'ont encore.
  var SESSION_KEYS = ['userId', 'username', 'userRoles', 'sessionExpiresAt', 'guestExpiresAt', 'accountSessionEnded'];

  function storeSession(user) {
    localStorage.setItem('userId', user.id);
    localStorage.setItem('username', user.username);
    localStorage.setItem('userRoles', (user.roles || []).join(','));
    localStorage.removeItem('sessionExpiresAt');
    localStorage.removeItem('accountSessionEnded');
    // Le cookie du compte a remplacé celui de l'invité.
    localStorage.removeItem('guestExpiresAt');
  }
  // Oublie tout ce que la page sait de la session (déconnexion, ou « continuer sans compte »).
  function forgetSession() {
    SESSION_KEYS.forEach(function (k) { localStorage.removeItem(k); });
  }
  // Une heure de fin (texte ISO) pas encore passée ? Le cookie expire au même moment.
  function isStillValid(expiresAt) {
    var time = Date.parse(expiresAt || '');
    return !isNaN(time) && time > Date.now();
  }
  // Un compte s'est connecté dans ce navigateur (sa session peut avoir pris fin depuis).
  function hasAccount() {
    return !!localStorage.getItem('username');
  }
  // Un compte connecté dont la session n'a pas pris fin. L'heure de fin n'est plus connue de la page : la
  // session se prolonge à chaque renouvellement, et c'est l'API qui dit quand elle prend fin (401 au refresh).
  function isLoggedIn() {
    return hasAccount() && !localStorage.getItem('accountSessionEnded');
  }
  function hasGuestSession() {
    return isStillValid(localStorage.getItem('guestExpiresAt'));
  }
  function getUsername() {
    return localStorage.getItem('username');
  }
  // Seule l'API peut effacer le cookie httpOnly : on le lui demande, puis on oublie la session affichée.
  async function logout() {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' });
    } catch (err) { /* API injoignable : la session affichée est quand même oubliée */ }
    forgetSession();
  }

  // ===== État de session dans le header (accueil / planificateur) =====
  // Le header est rendu par le serveur dans l'état déconnecté. Connecté, le lien
  // « Contributeur ? Connexion » disparaît au profit de l'avatar, dont le menu déroulant
  // porte l'espace contributeur, la création de voyage et la déconnexion.

  function initAccountMenu() {
    var account = document.querySelector('[data-account]');
    if (!account || !isLoggedIn()) return;

    // Le lien de connexion est rendu deux fois (nav desktop + panneau burger).
    document.querySelectorAll('[data-nav-anon]').forEach(function (el) {
      el.remove();
    });

    // Le burger ferait un second menu à côté de celui du compte, qui reprend les
    // liens publics (.account__menu-public) : on le retire, panneau compris.
    var burger = document.querySelector('[data-burger]');
    var panel = document.querySelector('[data-nav-panel]');
    if (burger) burger.style.display = 'none';
    if (panel) panel.remove();

    if ((localStorage.getItem('userRoles') || '').split(',').indexOf('admin') !== -1) {
      document.querySelectorAll('[data-admin-only]').forEach(function (el) { el.style.display = ''; });
    }

    var name = getUsername() || 'mon compte';
    account.querySelectorAll('[data-account-initials]').forEach(function (el) {
      el.textContent = name.slice(0, 2).toUpperCase();
    });
    account.style.display = 'flex';

    var toggle = account.querySelector('[data-account-toggle]');
    var menu = account.querySelector('[data-account-menu]');
    if (toggle && menu) {
      function close() {
        menu.classList.remove('is-open');
        toggle.setAttribute('aria-expanded', 'false');
      }
      toggle.addEventListener('click', function (e) {
        e.stopPropagation();
        var open = menu.classList.toggle('is-open');
        toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      });
      // Fermeture au clic en dehors (le clic sur le burger passe aussi par là).
      document.addEventListener('click', function (e) {
        if (!account.contains(e.target)) close();
      });
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') close();
      });
    }

    var logoutLink = account.querySelector('[data-account-logout]');
    if (logoutLink) {
      logoutLink.addEventListener('click', async function (e) {
        e.preventDefault();
        await logout();
        // Retour à l'accueil plutôt qu'un simple reload : la page courante peut
        // être réservée aux contributeurs (dashboard, ajout de spot/rando).
        window.location.href = window.APP_URLS.duration;
      });
    }
  }

  // ===== Progression du séjour (bandeaux desktop et mobile) =====
  // Le serveur ne connaît que l'étape affichée ; le nombre de jours et le rang du jour courant
  // vivent dans le navigateur (localStorage). Les deux bandeaux en tirent les mêmes chiffres.

  // Lit un nombre entier ≥ 1 dans localStorage, ou la valeur de secours.
  function storedNumber(key, fallback) {
    var v = parseInt(localStorage.getItem(key), 10);
    return isNaN(v) || v < 1 ? fallback : v;
  }

  // Où en est le séjour : { total: nombre de jours, current: jour composé, lastDone: dernier jour fini }.
  // onBook : la page est le carnet. On y repasse après CHAQUE journée pour lancer la suivante :
  // le jour courant y est donc fini, alors que sur les étapes 1 à 5 il est en cours.
  function tripProgress(onBook) {
    var total = storedNumber('selectedDays', 1);
    var current = Math.min(storedNumber('currentDay', 1), total);
    var lastDone = onBook ? current : current - 1;
    // Édition d'un jour déjà planifié (bouton « Modifier » du récap) : currentDay
    // vaut le jour rouvert, la progression réelle est dans editReturnDay. Le récap
    // la restaure lui aussi (results.js), mais après nous.
    if (localStorage.getItem('editingDay')) {
      lastDone = Math.max(lastDone, storedNumber('editReturnDay', 1));
    }
    return { total: total, current: current, lastDone: lastDone };
  }

  // ===== Timeline du séjour (header du wizard, desktop) =====
  // Le serveur rend le jour courant déplié en ses cinq étapes ; les pastilles des autres jours
  // sont insérées ici, de part et d'autre du jour déplié.
  function initDayTimeline() {
    var timeline = document.querySelector('[data-timeline]');
    if (!timeline) return;

    // Le carnet n'a pas de jour déplié (partials/day_timeline.html).
    var expanded = timeline.querySelector('.timeline__current');
    var progress = tripProgress(!expanded);
    var total = progress.total;
    var current = progress.current;
    var lastDone = progress.lastDone;

    var dayLabel = timeline.querySelector('[data-timeline-day]');
    if (dayLabel) dayLabel.textContent = 'Jour ' + current;

    // Nom de la ville du jour, tiré de la liste gardée par l'étape 1 (step1_city.js) :
    // le serveur ne connaît pas la ville choisie, elle vit dans localStorage.
    var cityLabel = timeline.querySelector('[data-timeline-city]');
    if (cityLabel) {
      try {
        var names = JSON.parse(localStorage.getItem('cityNames')) || {};
        var name = names[localStorage.getItem('selectedCityId')];
        if (name) {
          cityLabel.textContent = name;
          cityLabel.title = name;
        }
      } catch (e) { /* liste illisible : on garde « Ville » */ }
    }

    // Une pastille par jour. Quand la barre manque de place, le CSS masque le mot « Jour » (.timeline__word),
    // puis le numéro des jours finis (.timeline__num) : le libellé complet reste dans le title et l'aria-label.
    function chips(from, to) {
      var html = '';
      for (var d = from; d <= to; d++) {
        var done = d <= lastDone;
        var title = 'Jour ' + d + (done ? ' : composé' : ' : à composer');
        html += '<span class="timeline__chip' + (done ? ' is-done' : '') + '" title="' + title
          + '" aria-label="' + title + '">'
          + (done ? '<i class="fas fa-check" aria-hidden="true"></i> ' : '')
          + '<span class="timeline__word">Jour </span><span class="timeline__num">' + d + '</span></span>';
      }
      return html;
    }

    var book = timeline.querySelector('.timeline__chip--book');
    var html = chips(1, expanded ? current - 1 : total);
    if (html) (expanded || book).insertAdjacentHTML('beforebegin', html);

    // Jours restant à composer, entre le jour déplié et le carnet.
    if (expanded) {
      html = chips(current + 1, total);
      if (html) book.insertAdjacentHTML('beforebegin', html);
    }

    // Mesurée tout de suite, puis de nouveau une fois les polices chargées (elles changent la largeur
    // des libellés) et à chaque changement de taille de la fenêtre.
    fitDayTimeline(timeline);
    ['load', 'resize'].forEach(function (event) {
      window.addEventListener(event, function () { fitDayTimeline(timeline); });
    });

    // Séjour complet (toutes les journées composées) : le carnet devient une étape
    // franchie, coche comprise, comme les jours terminés. Vrai sur le carnet final,
    // mais aussi si on revient éditer un jour d'un séjour déjà bouclé. Sur les
    // carnets intermédiaires (on y repasse après chaque journée), lastDone < total :
    // le carnet reste à venir.
    if (book && lastDone >= total) {
      book.classList.add('is-done');
      var bookIcon = book.querySelector('i');
      if (bookIcon) bookIcon.className = 'fas fa-check';
    }
  }

  // Resserre la timeline tant qu'elle déborde de la barre, pour que tout le séjour reste visible
  // sans la faire défiler (un séjour de 7 jours sur un écran étroit). Les trois degrés sont décrits
  // dans app.css ; on repart du plus large à chaque appel et on n'ajoute un degré que s'il le faut.
  var TIMELINE_LEVELS = ['is-compact', 'is-tight', 'is-tightest'];
  function fitDayTimeline(timeline) {
    TIMELINE_LEVELS.forEach(function (level) { timeline.classList.remove(level); });
    TIMELINE_LEVELS.forEach(function (level) {
      if (timeline.scrollWidth > timeline.clientWidth) timeline.classList.add(level);
    });
  }

  // ===== Bandeau du séjour en mobile (partials/stepper.html) =====
  // Dit le jour composé (« Jour 2 sur 4 ») et pose une pastille par jour, puis le carnet :
  // le voyageur voit que les cinq étapes se rejouent pour chaque journée.
  function initMobileStepper() {
    var stepper = document.querySelector('[data-stepper-mobile]');
    if (!stepper) return;

    var bookLabel = stepper.querySelector('[data-stepper-book]');
    var progress = tripProgress(!!bookLabel);

    var dayLabel = stepper.querySelector('[data-stepper-day]');
    if (dayLabel) dayLabel.textContent = 'Jour ' + progress.current + ' sur ' + progress.total;
    if (bookLabel) bookLabel.textContent = 'Carnet · ' + composedDaysText(progress);

    var days = stepper.querySelector('[data-stepper-days]');
    if (days) days.innerHTML = mobileDayDots(progress, !bookLabel);
  }

  // « 1 jour sur 4 composé », « 4 jours sur 4 composés » : la phrase du carnet.
  function composedDaysText(progress) {
    var done = Math.min(progress.lastDone, progress.total);
    return done + (done > 1 ? ' jours' : ' jour') + ' sur ' + progress.total
      + (done > 1 ? ' composés' : ' composé');
  }

  // Les pastilles du bandeau mobile : une par jour (numéro, ou coche si fini), le jour en cours
  // mis en avant, puis le carnet, coché quand tout le séjour est composé.
  // dayInProgress : faux sur le carnet, où aucun jour n'est en train de se composer.
  function mobileDayDots(progress, dayInProgress) {
    var html = '';
    for (var d = 1; d <= progress.total; d++) {
      var done = d <= progress.lastDone;
      var isCurrent = dayInProgress && d === progress.current;
      var state = isCurrent ? ' is-active' : (done ? ' is-done' : '');
      var title = 'Jour ' + d + (isCurrent ? ' : en cours' : (done ? ' : composé' : ' : à composer'));
      html += '<span class="stepper-mobile__dot' + state + '" title="' + title + '" aria-label="' + title + '">'
        + (done && !isCurrent ? '<i class="fas fa-check" aria-hidden="true"></i>' : d) + '</span>';
    }
    var bookDone = progress.lastDone >= progress.total;
    html += '<span class="stepper-mobile__dot stepper-mobile__dot--book' + (bookDone ? ' is-done' : '')
      + '" title="Carnet" aria-label="Carnet"><i class="fas fa-book" aria-hidden="true"></i></span>';
    return html;
  }

  // ===== Dernière page du parcours visitée (issue #262) =====
  // Les pages du parcours (étapes 1 à 5 et carnet) sont celles qui affichent la timeline du séjour.
  // On note la dernière ouverte pendant un voyage : « Reprendre mon voyage » y ramène le voyageur,
  // là où il s'était arrêté (voir trip_resume.js).
  function rememberTripPage() {
    if (!document.querySelector('[data-timeline]')) return;
    if (!localStorage.getItem('planId')) return; // étape 1 avant la création du voyage : rien à reprendre
    localStorage.setItem('lastTripPage', window.location.pathname);
  }

  document.addEventListener('DOMContentLoaded', function () {
    initBurger();
    // La session du compte a pris fin sur une page précédente : chaque page le redit, jusqu'à ce que le
    // voyageur se reconnecte ou choisisse de continuer sans compte. Pas sur la page de connexion elle-même.
    if (hasAccount() && !isLoggedIn() && !document.getElementById('contribLoginForm')) showAccountEndedNotice();
    initAccountMenu();
    initDayTimeline();
    initMobileStepper();
    rememberTripPage();
  });

  // ===== Helpers exposés =====
  window.RVG = window.RVG || {};
  window.RVG.apiFetch = apiFetch;
  window.RVG.storeSession = storeSession;
  window.RVG.hasAccount = hasAccount;
  window.RVG.isLoggedIn = isLoggedIn;
  window.RVG.checkAccountSession = checkAccountSession;
  window.RVG.logout = logout;

  // Un séjour gratuit dure 7 jours au plus, comme l'API le vérifie (backend/api/trip_limits.py, issue #263).
  // Au-delà, le voyageur arrive sur la page de l'offre, avec le message propre aux séjours trop longs.
  window.RVG.MAX_FREE_TRIP_DAYS = 7;
  window.RVG.isTripTooLong = function (days) {
    return days > window.RVG.MAX_FREE_TRIP_DAYS;
  };
  window.RVG.showTripTooLong = function () {
    window.location.href = window.APP_URLS.freeLimit + '?reason=duration';
  };
})();
