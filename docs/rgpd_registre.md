# Registre des traitements de données personnelles

Ce registre (RGPD, article 30) liste ce que RandoVanGo garde sur les personnes : pourquoi, combien de temps, et qui
peut le lire. Il suit ce que fait le code, et renvoie pour chaque traitement aux fichiers qui le font. La page
« Confidentialité » du site (`frontend/templates/pages/privacy.html`) en est la version écrite pour le voyageur.

## Le responsable du traitement

- **Qui** : l'autrice du projet. RandoVanGo est un projet personnel réalisé dans le cadre d'une formation, sans but
  commercial.
- **Contact** : par le [dépôt GitHub du projet](https://github.com/natbediee/randovango).
- **Hébergement** : le site n'est pas encore en ligne publiquement ; il tourne pour les démonstrations de la
  formation.
- **Qui accède aux données** : l'administratrice, c'est-à-dire l'autrice. Elle seule a accès au serveur, aux bases
  (MySQL, SQLite, MongoDB) et aux pages de supervision. Aucune donnée n'est vendue ni cédée.
- **Durée de conservation** : sauf mention contraire, les données en base sont gardées le temps du projet de
  formation. Aucun effacement automatique n'est programmé à ce jour.

## Ce que le voyageur ne donne pas

Le voyageur n'a pas de compte : il ne donne ni nom, ni adresse électronique, ni téléphone, ni moyen de paiement.
Son voyage est rattaché à un identifiant tiré au hasard, pas à son identité.

## 1. Les comptes de supervision et de contribution

| | |
| --- | --- |
| **Personnes** | L'administratrice et les contributeurs (pas les voyageurs). |
| **Données** | Nom de compte, mot de passe chiffré (bcrypt, jamais en clair), rôles, compte actif ou non, date de création. Pour chaque session ouverte : l'empreinte SHA-256 du jeton de rafraîchissement (jamais le jeton lui-même), ses dates d'ouverture, de dernier usage et de fermeture. Le nom de l'admin est aussi noté sur chaque décision prise dans la supervision et sur chaque changement des réglages des agents. |
| **Finalité** | Réserver la supervision et l'ajout de randos aux personnes autorisées ; savoir qui a tranché quoi. |
| **Base légale** | Intérêt légitime : protéger l'outil d'administration et garder la trace des décisions. |
| **Durée** | Le temps du projet de formation. Le jeton d'accès vit 15 minutes, une session 12 heures au plus ; la suppression d'un compte efface ses sessions. |
| **Qui y accède** | L'administratrice. |
| **Dans le code** | `backend/db_init/db_users.py` (tables `users`, `roles`, `user_role`, `refresh_sessions`), `backend/services/authentification.py`, `backend/services/refresh_sessions.py` ; colonnes `decisions.decided_by` et `agent_settings.changed_by` dans `backend/db_init/db_randovango.py`. |

## 2. Le jeton invité

| | |
| --- | --- |
| **Personnes** | Les voyageurs. |
| **Données** | Un identifiant invité tiré au hasard par le serveur (UUID), dans un jeton signé. Le jeton voyage dans un cookie que le JavaScript de la page ne peut pas lire (`httponly`), envoyé seulement aux routes de l'API. L'identifiant est recopié dans le voyage (`trip_plans.user_token`) et dans le choix du carburant (`fuel_choices.user_token`). |
| **Finalité** | Rendre au voyageur son voyage, empêcher un autre visiteur de l'ouvrir, et compter le voyage gratuit du jour. |
| **Base légale** | Exécution du service demandé par le voyageur ; ce cookie est nécessaire au service. |
| **Durée** | Le cookie et le jeton durent 30 jours. L'identifiant recopié dans le voyage reste aussi longtemps que le voyage. |
| **Qui y accède** | Le navigateur du voyageur (qui le renvoie sans pouvoir le lire), le serveur ; l'administratrice en base. |
| **Dans le code** | `backend/services/authentification.py` (`create_guest_token`, `GUEST_TOKEN_EXPIRE_DAYS`), `backend/api/dependencies.py`. |

## 3. Le journal des connexions et des refus

| | |
| --- | --- |
| **Personnes** | Les comptes qui se connectent, et tout visiteur dont une requête est refusée (réponse 401, 403 ou 429). |
| **Données** | Compte (s'il est connu) et nom saisi, action (connexion réussie ou manquée, compte inactif, trop d'essais, session refusée, envoi ou suppression d'un fichier GPX, refus d'accès), route appelée sans ses paramètres, code de réponse, adresse IP, date et heure. Aucun jeton n'y est plus écrit ; ceux d'avant ont été effacés. |
| **Finalité** | Repérer une attaque (essais de mots de passe en série, accès refusés répétés) et savoir qui a ajouté ou retiré une rando. |
| **Base légale** | Intérêt légitime : la sécurité du site. |
| **Durée** | Le temps du projet de formation. |
| **Qui y accède** | L'administratrice, en lisant la base : aucune page du site ne l'affiche. |
| **Dans le code** | Table `auth_log` dans `backend/db_init/db_users.py` ; `insert_auth_log` dans `backend/services/authentification.py` ; `backend/api/refusal_log.py`, `backend/api/routers/auth.py`, `backend/api/routers/etl.py`. |

## 4. L'adresse IP

| | |
| --- | --- |
| **Personnes** | Tout visiteur. |
| **Données** | L'adresse IP transmise par nginx. |
| **Finalité** | Les plafonds de débit, qui protègent le site des envois en masse : nouveaux visiteurs par heure, essais de connexion manqués. Quand une requête vient sans cookie, c'est l'adresse qui est comptée. Elle sert aussi au journal des connexions et des refus (traitement 3). |
| **Base légale** | Intérêt légitime : la sécurité du site et la maîtrise des coûts des appels à l'IA. |
| **Durée** | Les compteurs restent en mémoire et s'effacent au redémarrage de l'API, ou plus tôt, à la fin de leur fenêtre (une heure, un jour). Dans le journal : la durée du traitement 3. Les journaux techniques des conteneurs (serveur web, API) peuvent aussi la noter : ils disparaissent quand le conteneur est recréé. |
| **Qui y accède** | Le serveur ; l'administratrice. |
| **Dans le code** | `backend/api/rate_limit.py` (`client_ip`, `traveller_key`, `login_counters`), `nginx/randovango.conf` (en-tête `X-Real-IP`). |

## 5. Les voyages

| | |
| --- | --- |
| **Personnes** | Les voyageurs. |
| **Données** | La ville de départ, la date de début et la durée, pour chaque jour : la ville, la rando, le spot de nuit, les services retenus, les pépites proposées et celles choisies ou vues ; le nombre de carnets PDF fabriqués, la date de création, le dernier carburant choisi. Le voyage est rattaché à l'identifiant invité (ou au compte), jamais à un nom. Une recherche de pépites garde la position et les dates du jour cherché. |
| **Finalité** | Composer le voyage, le rendre au voyageur, fabriquer son carnet, et suivre le coût des appels à l'IA par voyage. |
| **Base légale** | Exécution du service demandé par le voyageur. |
| **Durée** | Le temps du projet de formation. Supprimer un voyage efface ses jours, ses services retenus, ses pépites et ses recherches de pépites (cascade). |
| **Qui y accède** | Le voyageur qui détient le cookie du voyage (l'API refuse les autres) ; l'administratrice, en base et dans le coût des voyages de la supervision. |
| **Dans le code** | Tables `trip_plans`, `trip_days`, `trip_day_pois`, `trip_day_pepites`, `pepite_recherches`, `fuel_choices` dans `backend/db_init/db_randovango.py` ; `backend/services/plan_service.py`, `backend/api/dependencies.py` (le voyageur propriétaire). |

## 6. Ce qui reste dans le navigateur

| | |
| --- | --- |
| **Personnes** | Les voyageurs et les comptes. |
| **Données** | Dans le stockage local du navigateur : la ville choisie, la date de départ, le jour en cours, le numéro du voyage, les choix en cours (rando, spot), la date de fin du jeton invité ; pour un compte, son nom et ses rôles, pour afficher le bon menu. |
| **Finalité** | Reprendre le voyage là où on en était, sans le redemander au serveur. |
| **Durée** | Jusqu'à ce que le voyageur vide les données du site dans son navigateur. |
| **Qui y accède** | Le voyageur seul : ces données ne quittent pas son appareil. |
| **Dans le code** | `frontend/static/js/` (`localStorage.setItem`, `sessionStorage.setItem`). |

## 7. Les codes Vany et le droit d'utiliser Vany

| | |
| --- | --- |
| **Personnes** | Les comptes contributeurs ou admin qui reçoivent un code, et les comptes connectés qui en utilisent un. Un visiteur sans compte n'est pas concerné. |
| **Données** | Pour chaque code : le code, le compte qui l'a reçu, ses dates de création, d'expiration et d'utilisation. Pour chaque compte qui a débloqué Vany : l'origine de ce droit (un code ; le paiement n'existe pas encore), le code utilisé et la date. **En rapprochant les deux, on peut relier le compte qui a utilisé un code au contributeur qui l'a reçu.** |
| **Finalité** | Donner l'accès à Vany aux comptes qui y ont droit, et empêcher qu'un code serve deux fois. |
| **Base légale** | Exécution du service demandé, pour la personne qui saisit un code ; intérêt légitime, pour le suivi des codes donnés aux contributeurs. |
| **Durée** | Le temps du projet de formation. Un code ne peut plus servir 90 jours après sa création, mais il reste en base. Après la suppression d'un compte : voir ci-dessous. |
| **Qui y accède** | L'administratrice, qui crée les codes et peut lire la base. Aucune page ne montre à un contributeur ses codes ni qui les a utilisés. Un compte connecté sait seulement si Vany est débloqué pour lui. |
| **Dans le code** | Tables `vany_codes` et `vany_access` dans `backend/db_init/db_users.py` ; `backend/services/vany_codes.py`, `backend/services/vany_access.py`, `backend/api/routers/vany.py`. |

## Quand un compte est supprimé

Aucune page ne supprime un compte : l'administratrice le fait dans la base des comptes, sur demande. Les effacements
ci-dessous sont faits par la base elle-même (clés étrangères), à condition de les activer avant la suppression
(`PRAGMA foreign_keys = ON`) : SQLite ne les applique pas d'office.

- **Effacés avec le compte** : son nom et son mot de passe chiffré, ses rôles, ses sessions, son droit d'utiliser Vany,
  et les codes Vany qu'il a reçus, utilisés ou non.
- **Un code qu'il a utilisé** reste en base, marqué « utilisé », sans lien avec lui : il ne peut pas resservir.
- **Un autre compte, qui avait utilisé un code reçu par lui,** garde Vany, mais on ne sait plus de quel
  code ni de quel contributeur vient ce droit.
- **Restent, à effacer à part si la personne le demande** : ses lignes du journal (traitement 3), qui perdent leur lien
  avec le compte mais gardent le nom et l'adresse IP ; son nom sur les décisions et les réglages, pour une
  administratrice ; ses voyages et son choix de carburant, rattachés au seul numéro du compte.
- **Les sauvegardes chiffrées** faites avant la suppression contiennent encore le compte, jusqu'à ce que de plus
  récentes les remplacent (les 10 dernières sont gardées).

## Ce qui part chez le fournisseur d'IA

Les agents (Vany et ceux des services) interrogent un modèle de langage d'Anthropic, par son API ou par le programme
`claude` (`backend/agents/llm_config.py`). Ce fournisseur est établi aux États-Unis : c'est un transfert hors de
l'Union européenne.

Un second moteur, celui de Perplexity, cherche et choisit les pépites des voyages en production
(`LLM_ENGINE_PEPITES`) ; il pourrait servir d'autres agents, et n'est pas utilisé par défaut. Cette
entreprise est américaine, et transmet la question au fournisseur du modèle choisi (OpenAI) : c'est aussi un transfert
hors de l'Union européenne. Ses conditions excluent d'entraîner des modèles avec ce qu'on lui envoie, mais elle peut le
conserver un temps. Elle ne reçoit que les informations ci-dessous, qui ne disent pas qui voyage.

- **Pour un voyage**, les agents de Vany reçoivent : la commune et le centre de la recherche (le spot de nuit), les
  dates du séjour, le jour de la semaine, la rando du jour et sa durée, le temps libre, la météo, l'heure du coucher
  du soleil, le programme des autres jours et les idées déjà connues (`backend/agents/find_pepites.py`,
  `backend/agents/choose_pepites.py`).
- **Jamais** : l'identifiant invité, le jeton, l'adresse IP, un nom de compte. Rien dans le message ne permet de
  savoir qui voyage.
- **Pas de message libre** : la conversation avec Vany (voyage 100% IA) n'est pour l'instant qu'un aperçu scripté
  (`frontend/static/js/chat.js`). Ce que le voyageur y écrit ne quitte pas son navigateur et n'est envoyé nulle part.
- **Les agents des services** travaillent sur une commune, lancés depuis la supervision ou à la fin du chargement
  d'une ville : ils ne reçoivent rien d'un voyageur.
- **Les recherches sur le web** que fait l'agent portent sur ces mêmes informations (une commune, des dates).

Chaque appel laisse une ligne dans `llm_calls` (coût, jetons, durée, numéro du voyage pour un appel de Vany), et,
si Langfuse tourne, une trace qui garde la question et la réponse (`backend/agents/llm_trace.py`). Langfuse est
installé sur la même machine : ses traces ne partent chez aucun tiers et sont gardées le temps du projet de
formation. Seule l'administratrice y a accès.

## Ce que voient les autres serveurs

Sur les pages qui ont une carte, le navigateur du visiteur contacte un seul serveur extérieur, qui voit son adresse
IP et la zone affichée : celui d'OpenStreetMap France (`tile.openstreetmap.fr`), qui fournit le fond de carte.
RandoVanGo ne lui transmet rien d'autre. Les polices de caractères, les icônes et la bibliothèque des cartes sont
servies par le site lui-même (`frontend/static/vendor/`).

À l'étape 1, quand le voyageur tape une ville absente de l'application, le serveur de RandoVanGo la cherche dans le
géocodage de l'État (`data.geopf.fr`). Seul le nom tapé est transmis, pas l'adresse IP du voyageur.

## Les droits des personnes

Une personne peut demander à consulter ou à supprimer ce qui la concerne en écrivant à l'autrice par le dépôt
GitHub du projet. Le voyageur n'ayant pas de compte, il donne la date et la ville de son voyage pour qu'on le
retrouve ; la suppression du voyage efface tout ce qui en dépend. Si la réponse ne lui convient pas, il peut
s'adresser à la CNIL (cnil.fr).
