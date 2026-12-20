/* Front RandoVanGo - page d'accès à Vany (/unlock-vany).
   Le droit d'utiliser Vany est tenu par le serveur, sur le compte (issue #23) : la page ne garde rien elle-même.
   Elle demande à l'API si le voyageur a un compte et s'il a déjà Vany (GET /api/auth/me), puis montre une des
   trois parties de la carte du code : « connecte-toi », le formulaire du code, ou « Vany est débloqué ».
   Le code saisi est vérifié par l'API (POST /api/vany/redeem), qui dit pourquoi elle le refuse. */
(function () {
  'use strict';
  var form = document.querySelector('[data-unlock-form]');
  if (!form) return;

  // Montre une seule partie de la carte du code : 'guest', 'form' ou 'done'.
  function show(part) {
    document.querySelector('[data-unlock-loading]').hidden = true;
    ['guest', 'form', 'done'].forEach(function (name) {
      document.querySelector('[data-unlock-' + name + ']').hidden = name !== part;
    });
  }

  // Affiche un refus sous le champ du code (code inconnu, déjà servi, expiré, trop d'essais).
  function showError(message) {
    var box = document.querySelector('[data-unlock-error]');
    box.textContent = message;
    box.style.display = message ? 'block' : 'none';
  }

  // Demande à l'API où en est le voyageur. Sans réponse lisible, on le traite comme sans compte.
  async function askServer() {
    try {
      var response = await window.RVG.apiFetch('/api/auth/me');
      if (!response.ok) return { account: false, vany: false };
      return await response.json();
    } catch (err) {
      return { account: false, vany: false };
    }
  }

  // Envoie le code à l'API. Un refus garde le formulaire ouvert, avec le message de l'API.
  async function sendCode(event) {
    event.preventDefault();
    var input = document.querySelector('[data-unlock-input]');
    var submit = document.querySelector('[data-unlock-submit]');
    var code = input.value.trim();
    if (!code) return;
    showError('');
    submit.disabled = true;
    try {
      var response = await window.RVG.apiFetch('/api/vany/redeem', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code })
      });
      var data = await response.json().catch(function () { return {}; });
      if (response.ok) { show('done'); return; }
      showError(data.detail || 'Ce code n\'a pas pu être vérifié. Réessaie dans un moment.');
    } catch (err) {
      showError('Impossible de joindre le serveur. Réessaie plus tard.');
    }
    submit.disabled = false;
  }

  form.addEventListener('submit', sendCode);
  askServer().then(function (me) {
    if (!me.account) show('guest');
    else show(me.vany ? 'done' : 'form');
  });
})();
