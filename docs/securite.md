# Sécurité : les risques OWASP et leurs preuves

L'OWASP (*Open Worldwide Application Security Project*) publie les listes de risques de sécurité de référence. Deux
sont suivies ici : le top 10 des API (2023), pour l'API FastAPI, et le top 10 des applications à base de modèles de
langage (2025), pour les agents. Pour chaque risque, ce document dit la mesure prise dans le code et le test qui la
prouve. Un test se lance seul, par exemple :

```bash
pytest tests/unit/api/test_plan_access.py::test_guest_refused_on_another_guest_plan
```

Les niveaux d'accès de chaque route (public, voyageur, propriétaire du plan, compte, compte avec Vany, admin) sont décrits dans le
README, section « Sécurité de l'API », et les plafonds de débit dans [plafonds.md](plafonds.md).

## API : le top 10 des API

### API1, autorisation au niveau de l'objet

Les numéros de plan se suivent : sans contrôle, changer le numéro dans l'adresse ouvrirait le voyage d'un autre.

| Mesure | Code | Test qui la prouve |
| --- | --- | --- |
| Un plan n'est lisible et modifiable que par le voyageur qui l'a créé : 403 sinon | `backend/api/dependencies.py`, `require_plan_owner` | `tests/unit/api/test_plan_access.py::test_guest_refused_on_another_guest_plan`, `test_account_refused_on_another_account_plan` |
| Un plan qui n'existe pas répond 404, et rien n'est créé | même fonction | `tests/unit/api/test_plan_access.py::test_missing_plan_is_404` |
| Le propriétaire d'un nouveau plan est lu dans le jeton, jamais dans le corps envoyé | `backend/api/routers/step1.py`, `create_plan` | `tests/unit/api/test_plan_access.py::test_owner_sent_in_the_body_is_ignored` |
| Le refus vaut pour toutes les routes de plan | grille d'accès | `tests/functional/test_api_access.py::test_plan_of_another_traveller_is_refused` |

### API2, authentification

| Mesure | Code | Test qui la prouve |
| --- | --- | --- |
| Le secret qui signe les jetons est obligatoire, de 32 caractères au moins : sans lui, l'API ne démarre pas | `backend/services/authentification.py`, `load_jwt_secret` | `tests/unit/services/test_authentification.py::test_missing_secret_stops_the_api`, `test_short_secret_stops_the_api` |
| Le jeton est rangé dans un cookie httpOnly, que le JavaScript des pages ne peut pas lire, et n'est plus dans la réponse | `backend/api/routers/auth.py` | `tests/unit/api/test_auth.py::test_login_puts_the_token_in_an_httponly_cookie`, `test_login_answer_has_no_token` |
| Le cookie ne voyage qu'en HTTPS, sauf sur le poste de développement | même fichier | `tests/unit/api/test_auth.py::test_cookie_is_secure_by_default` |
| L'en-tête Authorization n'est plus accepté : le jeton passe par le cookie | `backend/api/cors.py` | `tests/unit/api/test_cors.py::test_authorization_header_is_refused` |
| Le journal des connexions ne garde pas le jeton | `backend/services/authentification.py`, `insert_auth_log` | `tests/unit/api/test_auth.py::test_login_journal_holds_no_token` |
| Chaque refus d'accès (401, 403) et chaque plafond atteint (429) est noté dans le journal (`auth_log`), avec la route, le code et le compte quand le jeton en porte un | `backend/api/refusal_log.py` | `tests/unit/api/test_refusal_log.py::test_missing_token_is_logged_with_route_code_and_address`, `test_forbidden_account_route_is_logged_for_the_guest`, `test_rate_limit_refusal_is_logged` |
| Chaque ligne du journal garde l'adresse du visiteur transmise par nginx (`X-Real-IP`), pas celle de nginx | `backend/services/authentification.py`, `insert_auth_log` | `tests/unit/db_init/test_db_users.py::test_log_line_keeps_the_visitor_address`, `tests/unit/api/test_auth.py::test_login_journal_keeps_the_address_sent_by_nginx` |
| Le jeton d'accès d'un compte ne vit que 15 minutes ; un jeton de rafraîchissement, dans un second cookie httpOnly, le renouvelle sans redemander le mot de passe | `backend/services/authentification.py`, `backend/api/routers/auth.py` | `tests/unit/api/test_refresh.py::test_login_sets_a_short_access_token_and_a_refresh_token`, `test_refresh_gives_new_tokens` |
| La session d'un compte se ferme après 30 minutes sans activité pour un admin ou un contributeur, 2 heures pour un voyageur, et 12 heures après la connexion dans tous les cas | `backend/services/refresh_sessions.py` | `tests/unit/api/test_refresh.py::test_admin_session_ends_after_30_minutes_idle`, `test_traveller_session_ends_after_two_hours_idle`, `test_session_ends_twelve_hours_after_login` |
| Un jeton de rafraîchissement déjà servi qui revient (vol probable) ferme toute la session ; la déconnexion la ferme aussi | même fichier | `tests/unit/api/test_refresh.py::test_reused_refresh_token_closes_the_session`, `test_logout_closes_the_session` |
| La base ne garde que l'empreinte du jeton de rafraîchissement, et ce jeton n'ouvre aucune route de l'API | même fichier | `tests/unit/api/test_refresh.py::test_refresh_token_is_never_stored_in_clear`, `test_refresh_token_opens_no_api_route` |
| Les essais de connexion manqués sont plafonnés : 5 en 15 minutes par compte, 20 par adresse, puis 429 | `backend/api/rate_limit.py` | `tests/unit/api/test_login_rate_limit.py::test_sixth_failure_on_an_account_is_refused`, `test_address_is_capped_across_account_names` |
| Un compte bloqué refuse même le bon mot de passe, le temps du blocage | même fichier | `tests/unit/api/test_login_rate_limit.py::test_blocked_account_refuses_even_the_right_password` |
| Un échec ne dit pas si le compte existe : même message, et même durée, car un mot de passe est vérifié même pour un compte inconnu | `backend/api/routers/auth.py`, `UNKNOWN_ACCOUNT_HASH` | `tests/unit/api/test_auth.py::test_unknown_account_and_wrong_password_get_the_same_answer`, `test_unknown_account_still_checks_a_password` |

### API4, consommation de ressources

| Mesure | Code | Test qui la prouve |
| --- | --- | --- |
| Les routes qui lancent les agents sont plafonnées par voyageur (un voyage par jour, 15 villes du jour par heure, 30 spots du jour par heure), avec un message qui dit quand revenir | `backend/api/rate_limit.py` | `tests/unit/api/test_rate_limit.py::test_second_plan_of_the_day_is_refused`, `test_plan_refusal_says_why_and_when`, `test_day_city_is_capped`, `test_day_spot_is_capped` |
| Les jetons invités sont plafonnés par adresse (10 par heure) : en demander un neuf ne remet pas les compteurs à zéro | même fichier | `tests/unit/api/test_rate_limit.py::test_guest_tokens_are_capped_by_address` |
| Un seul appel ne peut pas tout demander : 7 jours, un rayon de 25 km, 7 randonnées ; refus 422 avant toute écriture en base | `backend/api/trip_limits.py` | `tests/unit/api/test_trip_limits.py::test_eight_day_trip_is_refused_with_a_clear_message`, `test_huge_trip_writes_nothing`, `test_radius_outside_the_limit_is_refused`, `test_trail_tips_for_eight_hikes_are_refused` |
| 3 carnets PDF par voyage, le 4ᵉ est refusé avec une explication | `backend/api/routers/result.py` | `tests/unit/api/test_pdf_booklets.py::test_fourth_booklet_is_refused_with_an_explanation` |

### API5, autorisation au niveau de la fonction

| Mesure | Code | Test qui la prouve |
| --- | --- | --- |
| Le rôle admin est relu en base à chaque appel : un rôle retiré prend effet tout de suite | `backend/api/dependencies.py`, `require_admin` | `tests/unit/api/test_dependencies.py::test_admin_role_is_read_from_the_database` |
| Un compte sans le rôle admin est refusé (403) sur toutes les routes de la supervision | grille d'accès | `tests/functional/test_api_access.py::test_account_without_admin_role_refused_on_admin_routes` |
| L'envoi de tracés GPX est réservé aux contributeurs et aux admins | `require_contributor` | `tests/functional/test_api_access.py::test_account_without_contributor_role_refused_on_contributor_routes` |
| Vany n'est ouvert qu'aux comptes qui l'ont débloqué, droit relu en base : le navigateur ne peut pas se le donner | `require_vany` | `tests/unit/api/test_require_vany.py::test_vany_route_refuses_an_account_without_the_right`, `test_vany_route_lets_an_account_with_the_right_in` |
| Un invité est refusé sur les routes de compte | `get_current_user` | `tests/functional/test_api_access.py::test_guest_refused_on_account_routes` |

### API8, mauvaise configuration

| Mesure | Code | Test qui la prouve |
| --- | --- | --- |
| CORS n'accepte que les origines listées ; « * » est refusé au démarrage, car il ouvrirait le cookie à tous les sites | `backend/api/cors.py` | `tests/unit/api/test_cors.py::test_wildcard_origin_stops_the_api`, `test_other_site_is_refused` |
| Une erreur interne n'est pas renvoyée au navigateur : le détail ne va qu'au journal | création du plan, envoi GPX | `tests/unit/api/test_plan_access.py::test_a_failed_plan_creation_does_not_show_the_internal_error`, `tests/unit/etl/test_gpx_upload.py::test_a_failed_upload_does_not_show_the_internal_error` |
| Le nom d'un fichier envoyé est réduit à son seul nom : un `../../` ne sort pas du dossier d'attente | `backend/api/routers/etl.py`, `safe_gpx_name` | `tests/unit/etl/test_gpx_upload.py::test_the_received_name_keeps_no_path`, `test_a_name_climbing_up_folders_stays_in_the_waiting_folder` |

### API9, inventaire des routes

| Mesure | Code | Test qui la prouve |
| --- | --- | --- |
| Chaque route a un niveau d'accès lu dans ses dépendances ; une route ajoutée entre seule dans la grille de tests | `backend/api/access.py` | `tests/functional/test_api_access.py::test_every_route_is_in_the_grid`, `test_protected_route_refuses_without_token`, `test_protected_route_refuses_a_fake_token` |
| La documentation `/docs` dit le niveau d'accès de chaque route et ses refus possibles | `backend/api/access.py`, `document_access` | `tests/functional/test_api_access.py::test_openapi_documents_each_access_level`, `test_openapi_describes_the_cookie` |

## Pages : l'injection de code (XSS)

Un texte venu de l'extérieur (un nom de ville, de service) écrit tel quel dans la page avec `innerHTML` deviendrait du
code exécuté chez le voyageur. Il passe par `escapeHtml` (`frontend/static/js/map-helpers.js`) et s'affiche en simple
texte ; un lien n'est accepté qu'en `http` ou `https` (`safeLink`, dans la supervision). En défense en profondeur, les
textes sont aussi contrôlés à l'entrée, à un seul endroit (`backend/utils/text_rules.py`) : ce que tape
l'administratrice dans la supervision, ce qu'apportent les chargements, et la sortie des agents, traitée comme une
saisie extérieure.

| Mesure | Code | Test qui la prouve |
| --- | --- | --- |
| Le nom et le département d'une ville sont échappés partout à l'étape 1 | `frontend/static/js/step1_city.js` | `tests/unit/frontend/test_step1_city_escaping.py::test_city_name_and_department_are_always_escaped` |
| Le nom, l'adresse, le type et la distance d'un service sont échappés à l'étape 4 ; ses boutons ne reçoivent que l'identifiant du service | `frontend/static/js/step4_services.js` | `tests/unit/frontend/test_step4_services_escaping.py::test_service_texts_are_always_escaped`, `test_buttons_receive_only_the_service_id` |
| Un nom avec une balise, un lien `javascript:` ou un texte trop long sont refusés à l'entrée ; « Bar & Grill » ou « L'Escale » passent | `backend/utils/text_rules.py` | `tests/unit/utils/test_text_rules.py::test_a_name_with_a_tag_is_refused`, `test_a_real_name_with_ampersand_or_apostrophe_is_kept`, `test_a_javascript_or_broken_link_is_refused`, `test_a_tag_in_a_description_is_refused` |
| Venu d'un chargement ou d'un agent, un lieu au nom refusé est écarté, un lien refusé est retiré, et chaque refus est noté avec sa source | même fichier | `tests/unit/utils/test_text_rules.py::test_a_place_with_a_refused_name_is_left_out`, `test_a_place_keeps_its_name_and_loses_only_its_bad_link`, `test_a_refused_text_from_a_source_is_logged_with_its_source`, `tests/unit/etl/test_etl_pharmacies.py::test_a_pharmacy_with_a_tag_in_its_name_is_not_written` |

## Agents : le top 10 des applications à base de modèles de langage

| Risque | Mesure | Code | Test qui la prouve |
| --- | --- | --- | --- |
| LLM01, injection par une page lue | La consigne de chaque agent dit qu'une page lue est une donnée, jamais une consigne ; l'agent n'a aucun outil d'écriture | `backend/agents/find_*.py` | aucun test automatique : vérifié à la lecture des consignes |
| LLM05, sortie mal traitée | La réponse de l'agent doit suivre un schéma JSON ; une réponse coupée, un refus ou un JSON invalide sont rejetés | `backend/agents/llm_service.py` | `tests/unit/agents/test_llm_service.py::test_complete_json_constrains_the_output_format`, `test_complete_json_rejects_a_truncated_response` |
| LLM05, sortie mal traitée | Chaque page citée par l'agent est relue par le code, qui y cherche la citation | `backend/agents/service_chain.py`, `control_row` | `tests/unit/agents/test_find_restaurants.py::test_every_kept_page_is_controlled_once_with_its_citation` |
| LLM09, informations fausses | Pas de service montré au voyageur sans preuve ; un doute de l'agent va en relecture humaine | `backend/services/service_store.py`, `save_commune` | `tests/unit/services/test_restaurant_service.py::test_a_place_without_an_accepted_page_is_not_kept`, `test_a_place_the_agent_could_not_settle_waits_for_a_review` |
| LLM10, consommation sans limite | Un budget du jour et du mois, en euros, arrête les passages des agents une fois atteint, et arrête aussi Vany au plafond du jour, tous voyageurs confondus | `backend/services/budget_service.py` | `tests/unit/services/test_budget_service.py::test_the_chains_daily_limit_blocks_until_tomorrow`, `test_the_month_envelope_keeps_vany_share`, `test_vany_stops_at_the_daily_cap_until_tomorrow` |
| LLM10, consommation sans limite | Un seul passage des agents à la fois : un second lancement s'arrête tout de suite | `backend/agents/find_services.py` | `tests/unit/agents/test_find_services.py::test_a_second_launch_stops_at_once_and_searches_nothing` |

## Ce qui reste à faire

- **Journal des refus** : les refus d'accès (401, 403) et de plafond (429) sont notés, mais pas encore les requêtes
  refusées parce que mal formées (422).
- **Échappement aux étapes 2 et 3** : les noms et les liens des randos et des spots y sont encore écrits sans
  `escapeHtml`.
- **Tests manquants** : `safeLink` et la règle « une page lue est une donnée » n'ont pas de test automatique.
