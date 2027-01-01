# Sécurité : les risques OWASP et leurs preuves

L'OWASP (*Open Worldwide Application Security Project*) publie les listes de risques de sécurité de référence. Deux
sont suivies ici : le top 10 des API (2023), pour l'API FastAPI, et le top 10 des applications à base de modèles de
langage (2025), pour les agents. Pour chaque risque, ce document dit la mesure prise, le code qui la porte et le
fichier de tests qui la prouve. Dans ce fichier, chaque test porte une phrase qui dit ce qu'il vérifie. Un fichier
se lance seul, par exemple :

```bash
pytest tests/unit/api/test_plan_access.py
```

Les niveaux d'accès de chaque route (public, voyageur, propriétaire du plan, compte, compte avec Vany, contributeur,
admin) sont décrits dans le README, section « Sécurité de l'API », et les plafonds de débit dans [plafonds.md](plafonds.md).

## API : le top 10 des API

### API1, autorisation au niveau de l'objet

Les numéros de plan se suivent : sans contrôle, changer le numéro dans l'adresse ouvrirait le voyage d'un autre.

- Un plan n'est lisible et modifiable que par le voyageur qui l'a créé ; sinon, refus 403. Un plan qui n'existe pas
  répond 404, et rien n'est créé (`backend/api/dependencies.py`, `require_plan_owner`).
- Le propriétaire d'un nouveau plan est lu dans le jeton, jamais dans ce qu'envoie le navigateur
  (`backend/api/routers/step1.py`).

Prouvé par `tests/unit/api/test_plan_access.py`, et sur toutes les routes de plan par
`tests/functional/test_api_access.py`.

### API2, authentification

**Le jeton**
- Le secret qui signe les jetons est obligatoire, de 32 caractères au moins : sans lui, l'API ne démarre pas
  (`backend/services/authentification.py`). Prouvé par `tests/unit/services/test_authentification.py`.
- Le jeton est rangé dans un cookie httpOnly, que le JavaScript des pages ne peut pas lire ; il ne voyage qu'en
  HTTPS, sauf sur le poste de développement, et n'est plus dans la réponse (`backend/api/routers/auth.py`). L'en-tête
  Authorization n'est plus accepté (`backend/api/cors.py`). Prouvé par `tests/unit/api/test_auth.py` et
  `tests/unit/api/test_cors.py`.

**Les sessions des comptes**
- Le jeton d'accès d'un compte ne vit que 15 minutes ; un jeton de rafraîchissement, dans un second cookie httpOnly,
  le renouvelle sans redemander le mot de passe.
- La session se ferme après 30 minutes sans activité pour un admin ou un contributeur, 2 heures pour un voyageur, et
  12 heures après la connexion dans tous les cas ; aussi à la déconnexion, et quand un jeton de rafraîchissement déjà
  servi revient (vol probable).
- La base ne garde que l'empreinte du jeton de rafraîchissement, et ce jeton n'ouvre aucune route de l'API
  (`backend/services/refresh_sessions.py`).

Prouvé par `tests/unit/api/test_refresh.py`.

**La connexion**
- Les essais manqués sont plafonnés : 5 en 15 minutes par compte, 20 par adresse, puis 429 ; un compte bloqué refuse
  même le bon mot de passe, le temps du blocage (`backend/api/rate_limit.py`). Prouvé par
  `tests/unit/api/test_login_rate_limit.py`.
- Un échec ne dit pas si le compte existe : même message et même durée, car un mot de passe est vérifié même pour un
  compte inconnu (`backend/api/routers/auth.py`). Prouvé par `tests/unit/api/test_auth.py`.
- L'identifiant se lit sans majuscules ni espaces autour : « Admin » et « admin » sont le même compte, à la connexion
  comme dans le compte des essais manqués (`get_user_by_username`, `backend/services/authentification.py`). Prouvé par
  `tests/unit/api/test_login_username.py`.
- Deux comptes ne peuvent pas avoir le même nom à la casse près : la base refuse le second (index unique
  `users_username_normalized`, `backend/db_init/db_users.py`). Prouvé par `tests/unit/db_init/test_db_users.py`.

**Le journal**
- Le journal des connexions ne garde pas le jeton. Chaque refus d'accès (401, 403) et chaque plafond atteint (429)
  y est noté, avec la route, le code et le compte quand le jeton en porte un (`backend/api/refusal_log.py`).
- Chaque ligne garde l'adresse du visiteur transmise par nginx (`X-Real-IP`), pas celle de nginx.

Prouvé par `tests/unit/api/test_refusal_log.py`, `tests/unit/api/test_auth.py` et
`tests/unit/db_init/test_db_users.py`.

### API4, consommation de ressources

- Les routes qui lancent les agents sont plafonnées par voyageur (un voyage par jour, 15 villes du jour par heure,
  30 spots du jour par heure), avec un message qui dit quand revenir ; les jetons invités sont plafonnés par adresse
  (10 par heure), pour qu'en demander un neuf ne remette pas les compteurs à zéro (`backend/api/rate_limit.py`).
  Prouvé par `tests/unit/api/test_rate_limit.py`.
- Un seul appel ne peut pas tout demander : 7 jours, un rayon de 25 km, 7 randonnées ; refus 422 avant toute écriture
  en base (`backend/api/trip_limits.py`). Prouvé par `tests/unit/api/test_trip_limits.py`.
- 3 carnets PDF par voyage, le 4ᵉ est refusé avec une explication (`backend/api/routers/result.py`). Prouvé par
  `tests/unit/api/test_pdf_booklets.py`.

### API5, autorisation au niveau de la fonction

- Le rôle admin est relu en base à chaque appel : un rôle retiré prend effet tout de suite
  (`backend/api/dependencies.py`). Prouvé par `tests/unit/api/test_dependencies.py`.
- Vany n'est ouvert qu'aux comptes qui l'ont débloqué, droit relu en base : le navigateur ne peut pas se le donner.
  Prouvé par `tests/unit/api/test_require_vany.py`.
- Un compte sans le rôle admin est refusé (403) sur toutes les routes de la supervision ; l'envoi de tracés GPX est
  réservé aux contributeurs et aux admins ; un invité est refusé sur les routes de compte. Prouvé sur chaque route par
  `tests/functional/test_api_access.py`.

### API8, mauvaise configuration

- CORS n'accepte que les origines listées ; « * » est refusé au démarrage, car il ouvrirait le cookie à tous les sites
  (`backend/api/cors.py`). Prouvé par `tests/unit/api/test_cors.py`.
- Une erreur interne n'est pas renvoyée au navigateur : le détail ne va qu'au journal. Prouvé par
  `tests/unit/api/test_plan_access.py` et `tests/unit/etl/test_gpx_upload.py`.
- Le nom d'un fichier envoyé est réduit à son seul nom : un `../../` ne sort pas du dossier d'attente
  (`backend/api/routers/etl.py`). Prouvé par `tests/unit/etl/test_gpx_upload.py`.

### API9, inventaire des routes

- Chaque route a un niveau d'accès lu dans ses dépendances ; une route ajoutée entre seule dans la grille de tests,
  et la documentation `/docs` dit le niveau d'accès de chaque route et ses refus possibles (`backend/api/access.py`).
  Prouvé par `tests/functional/test_api_access.py`.

## Pages : l'injection de code (XSS)

Un texte venu de l'extérieur (un nom de ville, de service) écrit tel quel dans la page avec `innerHTML` deviendrait du
code exécuté chez le voyageur. Deux protections s'ajoutent.

- **À l'affichage**, le texte passe par `escapeHtml` (`frontend/static/js/map-helpers.js`) et s'affiche en simple
  texte, guillemets compris ; `safeLink`, dans le même fichier, n'accepte un lien qu'en `http` ou `https` (étapes 3, 4
  et 5, et supervision), et le carnet PDF suit la même règle pour le lien d'un spot
  (`backend/services/pdf_service.py`). Le nom et le département d'une ville sont échappés partout à l'étape 1
  (`frontend/static/js/step1_city.js`) ; le nom, l'adresse, le type et la distance d'un service à l'étape 4, dont les
  boutons ne reçoivent que l'identifiant du service (`frontend/static/js/step4_services.js`). Les textes des randos et
  des spots le sont aux étapes 2 et 3 (`frontend/static/js/step2_hike.js`, `frontend/static/js/step3_spot.js`), jusque
  dans les bulles des jours déjà planifiés. Dans le carnet en ligne, la page échappe la ville et les bulles de la carte
  (`frontend/static/js/results.js`), et l'API échappe les textes du tableau, qu'elle envoie déjà mis en forme
  (`result_day_display`, dans `backend/utils/display_utils.py`). Prouvé par
  `tests/unit/frontend/test_step1_city_escaping.py`, `tests/unit/frontend/test_steps_2_3_escaping.py`,
  `tests/unit/frontend/test_step4_services_escaping.py`, `tests/unit/frontend/test_results_escaping.py`,
  `tests/unit/frontend/test_steps_4_5_links.py`, `tests/unit/utils/test_display_utils.py` et
  `tests/unit/services/test_pdf_service.py`.
- **À l'entrée**, en défense en profondeur, les textes sont contrôlés à un seul endroit
  (`backend/utils/text_rules.py`) : ce que tape l'administratrice dans la supervision, ce qu'apportent les
  chargements, et la sortie des agents, traitée comme une saisie extérieure. Un nom avec une balise, un lien
  `javascript:` ou un texte trop long sont refusés ; « Bar & Grill » ou « L'Escale » passent. Venu d'un chargement ou
  d'un agent, un lieu au nom refusé est écarté, un lien refusé est retiré, et chaque refus est noté avec sa source.
  Prouvé par `tests/unit/utils/test_text_rules.py`, et pour un chargement par `tests/unit/etl/test_etl_pharmacies.py`.

## Agents : le top 10 des applications à base de modèles de langage

- **LLM01, injection par une page lue.** La consigne de chaque agent dit qu'une page lue est une donnée, jamais une
  consigne, et l'agent n'a aucun outil d'écriture. Aucun test automatique : vérifié à la lecture des consignes.
- **LLM05, sortie mal traitée.** La réponse de l'agent doit suivre un schéma JSON ; une réponse coupée, un refus ou un
  JSON invalide sont rejetés (`backend/agents/llm_service.py`). Chaque page citée par l'agent est relue par le code,
  qui y cherche la citation (`backend/agents/service_chain.py`). Prouvé par `tests/unit/agents/test_llm_service.py` et
  `tests/unit/agents/test_find_restaurants.py`.
- **LLM09, informations fausses.** Pas de service montré au voyageur sans preuve ; un doute de l'agent va en relecture
  humaine (`backend/services/service_store.py`). Prouvé par `tests/unit/services/test_restaurant_service.py`.
- **LLM10, consommation sans limite.** Un budget du jour et du mois, en euros, arrête les passages payés à l'usage
  une fois atteint, et arrête aussi Vany au plafond du jour, tous voyageurs confondus
  (`backend/services/budget_service.py`) ; un seul passage des agents à la fois, un second lancement s'arrête tout de
  suite (`backend/agents/find_services.py`). Prouvé par `tests/unit/services/test_budget_service.py` et
  `tests/unit/agents/test_find_services.py`.

## Ce qui reste à faire

- **Journal des refus** : les refus d'accès (401, 403) et de plafond (429) sont notés, mais pas encore les requêtes
  refusées parce que mal formées (422).
- **Tests manquants** : la règle « une page lue est une donnée » n'a pas de test automatique.
