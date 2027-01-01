# RandoVango

Application de planification de randonnées en itinérance en van : le voyageur choisit une ville, ses randos, ses spots
pour la nuit et les services utiles autour, et Vany lui propose des pépites pour chaque jour.

Vany est l'assistante de voyage de l'application : un agent qui cherche, près de la ville choisie, des lieux qui
valent le détour (les pépites), et peut composer tout le séjour à partir de celles que le voyageur a gardées.

Trois sortes de personnes s'en servent :

| Qui | Ce qu'il fait |
| --- | --- |
| Le voyageur | prépare son voyage, avec un compte ou sans (invité) ; repart avec son carnet de route en PDF |
| Le contributeur | envoie des tracés GPX de randonnées, qui font entrer de nouvelles villes |
| L'administratrice | suit et relance les agents depuis la supervision, relit et tranche leurs propositions, tient le budget |

## Architecture

Le schéma détaillé, l'environnement d'exécution, le flux de données et les choix éco-responsables sont dans le
[cadre technique](docs/architecture.md).

```mermaid
flowchart TB
    NAV["Navigateur<br/>voyageur, contributeur, admin"]
    subgraph docker["Docker Compose"]
        NG["nginx<br/>port 80"]
        FR["Front Flask<br/>pages Jinja2"]
        API["API FastAPI<br/>port 8000"]
        ETL["ETL<br/>la rando, sa ville, sa météo"]
        FILE["File des passages<br/>une file par étape,<br/>une ville à la fois"]
        AG["Agents<br/>services, spots, pépites de Vany"]
        MY[("MySQL<br/>villes, randos, spots,<br/>services, voyages, passages")]
        MO[("MongoDB<br/>tracés GPX")]
        SQ[("SQLite<br/>comptes, rôles, sessions,<br/>journal des accès")]
    end
    EXT["Sources extérieures<br/>OpenStreetMap, Wikidata, Open-Meteo,<br/>données de l'État, BCE,<br/>source des spots, pages web"]
    LLM["Modèle de langage"]
    SAV["Sauvegarde chiffrée<br/>hors de la machine"]

    NAV --> NG
    NG -- "pages" --> FR
    NG -- "/api/" --> API
    API --> ETL
    ETL --> FILE
    API -- "supervision :<br/>lancer, reprendre" --> FILE
    FILE --> AG
    AG --> LLM
    EXT --> ETL
    EXT --> FILE
    API --> MY
    API --> MO
    API --> SQ
    FILE --> MY
    MY -.-> SAV
```

- **Une rando envoyée** (page d'ajout, ou dossier d'attente) est lue et chargée tout de suite, avec la météo de sa
  ville. Le reste (OSM et Wikidata, carburants, pharmacies, spots, pépites, services) part dans la
  [file des passages](docs/architecture_agents.md#la-file-des-passages) : chaque étape prend une ville à la fois.
  Les services ne partent seuls que si le réglage « services après l'ETL » est actif ; sinon ils attendent
  l'administratrice.
- **Les agents proposent, le code contrôle, l'humain tranche** : chaque appel au modèle est mesuré, son coût est suivi
  en euros sous un budget, et les décisions de la supervision priment sur les agents
  ([architecture des agents](docs/architecture_agents.md)).
- **Chaque route a un niveau d'accès** (public, voyageur, propriétaire du plan, contributeur, admin), et les routes coûteuses
  sont plafonnées ([plafonds](docs/plafonds.md)).
- **Chaque base garde ce qui lui va** : MySQL tout ce que l'application relie entre soi (villes, randos, spots,
  services, voyages, passages des agents) ; MongoDB les tracés GPX, des documents lus d'un bloc ; SQLite, un simple
  fichier (`storage/rando_users.sqlite`), les comptes, leurs rôles, leurs sessions et le journal des accès, à part
  des données du voyage.
- **Les trois bases se sauvegardent chiffrées hors de la machine**, avant chaque gros passage
  ([exploitation](docs/exploitation.md)).

## Installation

Il faut Docker et Docker Compose : Python, Chromium, MySQL et MongoDB sont dans les conteneurs.

```bash
git clone <repo-url>
cd randovango
cp .env.example .env      # puis remplir les mots de passe et les clés
docker compose up -d
```

| Quoi | Adresse |
| --- | --- |
| L'application | http://localhost |
| La documentation de l'API (chaque route y affiche son niveau d'accès) | http://localhost:8000/docs |
| Adminer, pour lire MySQL (serveur `db_randovango`) | http://localhost:`ADMINER_PORT` (voir `.env`) |

Sur le poste de développement (`ENV=dev`), l'API crée la structure MySQL (`backend/db_init`) à son premier
démarrage, une seule fois : elle pose alors le fichier `storage/.randovango_db_initialized` et ne relance plus le
script. Quand une mise à jour apporte des tables, des colonnes ou des index nouveaux, on lance le script à la main ;
il ajoute ce qui manque, sans rien renommer ni supprimer :
```bash
docker exec fastapi_backend python db_init/db_randovango.py
```

## Ajouter des données

En temps normal, tout passe par l'interface : la page d'ajout pour une rando, la supervision pour relancer une chaîne.
Les fichiers GPX du dossier d'attente se chargent aussi à la main :

```bash
docker compose exec backend python3 -m etl.etl_pipeline
```

`etl_pipeline` demande les chaînes de chaque nouvelle ville à la file du backend principal. Une chaîne manquante ou
en échec sur une ville déjà en base (OSM, source des spots, carburants, FINESS, pépites, services) se relance depuis
la supervision, par la même file (`POST /api/supervision/passages`).

La météo n'a rien à lancer : elle se charge avec la rando, puis le tour quotidien relit les 7 jours qui suivent
(J à J+6) pour toutes les villes. Pour la ville choisie, la page demande la météo des jours du voyage
(`GET /api/step1/trip-meteo/{city_id}`) : la prévision jusqu'à J+6, la tendance d'Open-Meteo de J+7 à J+15, et
au-delà le temps habituel à cette période, moyenne des cinq dernières années (archives d'Open-Meteo). Ces jours
lointains ne sont pas rangés en base.

À l'étape 1, une ville absente de l'application se cherche dans le géocodage de l'État (`GET /api/step1/commune`,
service gratuit de la Géoplateforme) : la page propose alors les villes disponibles autour d'elle. Seul le nom tapé
est transmis. Si le service ne répond pas en 3 secondes, la page affiche seulement « Ville introuvable ».

## Sécurité de l'API

Le jeton de connexion (JWT) est posé par l'API dans un cookie httpOnly `access_token` : le JavaScript des
pages ne le voit pas. Un voyageur sans compte l'obtient par `POST /api/auth/guest`, pour 30 jours.

Un compte l'obtient par `POST /api/auth/login`, pour 15 minutes seulement : volé, il ne sert pas longtemps. Un
second cookie, `refresh_token`, lu seulement sous `/api/auth`, le renouvelle sans redemander le mot de passe
(`POST /api/auth/refresh`). Chaque appareil connecté a sa session, rangée dans la base SQLite (table
`refresh_sessions`, avec l'empreinte du jeton, jamais le jeton lui-même). La session se ferme :
- après 30 minutes sans activité pour un admin ou un contributeur, 2 heures pour un voyageur ;
- 12 heures après la connexion, dans tous les cas ;
- quand un jeton de rafraîchissement déjà servi revient : quelqu'un l'a copié, la session se ferme pour tous ;
- à la déconnexion (`POST /api/auth/logout`).

Le détail est dans `backend/services/refresh_sessions.py`.

Chaque route a un niveau d'accès, lu dans ses dépendances
(`backend/api/access.py`) et vérifié route par route par `tests/functional/test_api_access.py` :

| Niveau | Routes | Il faut | Sinon |
| --- | --- | --- | --- |
| public | connexion, villes, randos, spots, services | rien | |
| voyageur | création du plan, idées « en chemin » | un jeton, de compte ou d'invité | 401 |
| propriétaire du plan | choix du jour, carnet, PDF, pépites du séjour | un jeton, et le plan à ce voyageur | 401, 404, 403 |
| compte | saisie d'un code Vany | un compte connecté | 401, 403 |
| compte avec Vany | le futur chat de Vany | un compte qui a débloqué Vany, droit relu en base | 401, 403 |
| contributeur | envoi d'un tracé GPX | un compte connecté, au rôle contributeur ou admin | 401, 403 |
| admin | supervision, suppression d'un tracé, création d'un code Vany | le rôle admin, relu en base | 401, 403 |

Les routes qui lancent les recherches de Vany et les essais de connexion manqués sont plafonnés
(429 au-delà, `backend/api/rate_limit.py`, liste dans [docs/plafonds.md](docs/plafonds.md)) ;
`RATE_LIMIT_ENABLED=0` coupe ces plafonds sur le poste de développement. CORS n'accepte que les origines
de `ALLOWED_ORIGINS` (`backend/api/cors.py`).

Chaque risque du top 10 OWASP suivi, avec sa mesure et les tests qui la prouvent, est dans
[docs/securite.md](docs/securite.md).

## Structure du projet

```
randovango/
├── backend/
│   ├── api/              # routes FastAPI, niveaux d'accès, plafonds
│   ├── agents/           # agents : services, spots, pépites de Vany ; llm_service, seul point d'appel au modèle
│   ├── services/         # règles métier : file des passages, budget, voyage, supervision
│   ├── etl/              # extraction, transformation, chargement (extract/, transform/, load/)
│   ├── db_init/          # création des tables MySQL et SQLite
│   ├── utils/            # connexion aux bases, journal, heure de Paris
│   ├── assets/           # les images du carnet PDF (logo et Vany), la liste officielle des codes postaux
│   ├── passage_worker.py # le programme du conteneur passage_worker, qui fait tourner la file des passages
│   └── main.py           # point d'entrée de l'API
├── frontend/             # Flask : templates/ (pages Jinja2), static/ (CSS, JavaScript, images), app.py
├── nginx/                # le point d'entrée unique, port 80
├── scripts/              # sauvegarde et restauration des bases, dump de la préproduction, invitations, mise à jour des codes postaux
├── tests/                # unit/, functional/, integration/ et evaluation/ (voir tests/README.md)
├── docs/                 # la documentation (voir la section Documentation)
├── .github/workflows/    # la CI : contrôle du code, tests, publication des images
├── data/                 # le dossier d'attente des tracés GPX, monté dans le backend (hors git)
├── storage/              # la base SQLite et les fichiers de travail, monté dans le backend (hors git)
├── logs/                 # journaux des conteneurs (hors git)
├── Dockerfile.backend, .frontend, .nginx  # les trois images Docker
├── docker-compose.yml          # l'application principale
├── docker-compose.branche.yml  # un backend de branche, et son front au besoin, à côté du principal
├── docker-compose.langfuse.yml # Langfuse, pour relire les appels aux agents (facultatif, voir docs/langfuse.md)
├── docker-compose.preprod.yml  # la préproduction, avec les images publiées (voir docs/livraison.md)
├── requirements*.txt           # les dépendances Python : backend, frontend, outils de test (dev), et l'ensemble
├── pytest.ini, ruff.toml       # les réglages des tests et du contrôle du code
├── .env.example                # les réglages à recopier dans .env
└── .env.preprod.example        # les réglages de la préproduction
```

MySQL et MongoDB gardent leurs données dans des volumes Docker nommés (`mysql_data`, `mongo_data`).

## Tests

```bash
pytest tests/unit          # rien à lancer : ni base, ni réseau, ni modèle
pytest tests/functional    # les scénarios de l'application vus de l'extérieur
```

Les tests d'intégration passent par les routes jusqu'à une vraie base MySQL. Ils vident les tables entre deux tests :
ils ne parlent jamais à la base du projet, mais à un serveur MySQL jetable, sur le port 3307, lancé juste pour eux.
`pytest` sans dossier ne les lance donc pas :
```bash
docker run --rm -d --name mysql_tests_integration -e MYSQL_ROOT_PASSWORD=tests-integration -p 127.0.0.1:3307:3306 --tmpfs /var/lib/mysql mysql:9.7
pytest tests/integration
docker stop mysql_tests_integration
```

Le détail est dans [tests/README.md](tests/README.md). La CI lance les trois familles à chaque PR, à chaque
fusion sur main et chaque nuit.
L'agent des services a son plan de tests, son jeu de cas réels et son seuil de validation :
[plan de tests de l'agent](docs/plan_tests_agent.md).

## Documentation

| Document | Ce qu'on y trouve |
| --- | --- |
| [Cadre technique](docs/architecture.md) | l'architecture d'ensemble, les conteneurs et leurs versions, les services extérieurs, le flux de données, les choix éco-responsables |
| [Architecture des agents](docs/architecture_agents.md) | les chaînes d'agents, la file des passages, les trois moteurs, le coût en euros et le budget |
| [Plan de tests de l'agent](docs/plan_tests_agent.md) | comment la chaîne des services est évaluée, sur quels cas réels, avec quel seuil |
| [Sécurité](docs/securite.md) | les risques OWASP suivis, la mesure prise pour chacun et le fichier de tests qui la prouve |
| [Plafonds de l'API](docs/plafonds.md) | les routes plafonnées, leurs limites et la réponse 429 |
| [Registre des traitements](docs/rgpd_registre.md) | les données personnelles gardées (RGPD, article 30) : pourquoi, combien de temps, qui peut les lire |
| [Guide d'exploitation](docs/exploitation.md) | les commandes du quotidien : lancer, reprendre et rejouer un passage, ses traces et son coût, mise à jour sans couper les agents, rattrapages, sauvegardes |
| [Restaurer les bases](docs/restore_instruction.md) | remettre MySQL, MongoDB et SQLite depuis une sauvegarde |
| [Livraison](docs/livraison.md) | installer Randovango sur une autre machine avec les images publiées |
| [Langfuse](docs/langfuse.md) | relire ce que chaque agent a reçu et répondu |
| [Tests](tests/README.md) | les familles de tests et comment les lancer |
| La documentation de l'API | sur http://localhost:8000/docs, une fois l'application lancée |

## Développement

### Mettre le code à jour sans couper les passages des agents

L'API (`fastapi_backend`) recharge son code dès qu'un fichier Python change : un `git pull` suffit. Les passages des
agents, eux, tournent dans le conteneur `passage_worker`, qui ne recharge rien tout seul : un `git pull` ne les coupe
pas. Pour que les agents prennent le code mis à jour, relancer le travailleur au moment choisi :
```bash
docker compose restart passage_worker
```
Un passage coupé par cette relance est repris seul, sans refaire ce qu'il avait fini. La procédure complète (mise en
route, vérifications, essai sans rien payer) est dans le [guide d'exploitation](docs/exploitation.md).

### Tester une branche à côté du projet principal

Chaque chantier a son dossier de branche (un worktree git), rangé à côté du dossier principal :
```
~/Dev/randovango        le projet principal, sur main : bases, front, nginx, backend sur le port 8000, le seul .env
~/Dev/randovango-carburants   la branche carburants, backend sur le port 8001
~/Dev/randovango-meteo        une autre branche, backend sur le port 8002
```
`docker-compose.branche.yml` y lance un deuxième backend avec le code de la branche, branché sur les mêmes bases
MySQL et Mongo, et, si on le demande, un front de branche. Le backend principal, les bases, le front et nginx ne
sont pas touchés.

- **Un port par branche** (8001, 8002…) : deux backends de branche ne peuvent pas partager le même port.
- **Un seul `.env`** : le fichier monte `../randovango/.env`, celui du dossier principal. Aucune copie dans les
  dossiers de branche, d'où la place imposée à côté de `~/Dev/randovango`.
- **L'image `randovango-backend`** est celle du projet principal : quand les dépendances changent, la reconstruire
  d'abord depuis `~/Dev/randovango` (`docker compose build backend`).

La base des comptes (`storage/rando_users.sqlite`) est propre à chaque dossier : sans elle, personne ne peut se
connecter sur la branche. Depuis le dossier du worktree, la copier du projet principal avant le premier lancement :
```bash
mkdir -p storage && cp ../randovango/storage/rando_users.sqlite storage/
```
Cette copie contient de vraies données personnelles : les comptes, leurs mots de passe hachés (jamais en clair), leurs
rôles, leurs sessions, les codes Vany et le journal des accès, avec les adresses IP. Elle reste sur la machine
(`storage/` est hors git) et disparaît avec le dossier de la branche. On se connecte avec ses identifiants habituels ;
un compte créé ou modifié sur la branche ne change pas le projet principal. Relancer la commande remplace la copie par
une neuve.

Puis lancer le backend de la branche :
```bash
BRANCHE=carburants PORT=8001 docker compose -f docker-compose.branche.yml up -d
```
L'API de la branche est alors sur http://localhost:8001/docs ; celle du projet principal reste sur le port 8000.

Pour voir aussi les pages et le JavaScript de la branche, ajouter son front (profil `front`, port `FRONT_PORT`,
5001 par défaut) : il appelle le backend de la branche. Sans lui, le navigateur montre les pages de main. On s'y
connecte une fois avec son compte.
```bash
BRANCHE=carburants PORT=8001 FRONT_PORT=5001 docker compose -f docker-compose.branche.yml --profile front up -d
```
Les pages de la branche sont alors sur http://localhost:5001.

Le backend de branche ne fait pas tourner la file des passages : la base est commune, et il prendrait sinon les
passages du backend principal pour les faire avec le code de la branche. Une ville ajoutée depuis la branche entre en
file et part depuis le backend principal. Pour essayer la file de la branche, le demander au lancement :
```bash
PASSAGE_QUEUE_ENABLED=1 BRANCHE=carburants PORT=8001 docker compose -f docker-compose.branche.yml up -d
```
Les tables nouvelles de la branche se créent quand on le décide :
```bash
docker exec fastapi_backend_carburants python db_init/db_randovango.py
```
Pour arrêter les conteneurs de la branche seulement (backend, et front s'il tourne) :
```bash
BRANCHE=carburants docker compose -f docker-compose.branche.yml --profile front down
```
Le `--profile front` fait arrêter le front de branche avec le backend.
Toujours avec `-f` : sans lui, `docker compose` lirait `docker-compose.yml`, celui du projet principal.

### Journaux

Les journaux sont écrits dans le dossier `logs/` et affichés dans la console des conteneurs.

## Auteurs

[![GitHub](https://img.shields.io/badge/GitHub-Nathalie%20Bédiée-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/natbediee/)  
En formation développeur IA   
ISEN Brest
