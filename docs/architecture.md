# Cadre technique et flux de données

Ce document donne la vue d'ensemble de Randovango : les pièces qui tournent, ce dont elles dépendent, le chemin
que suivent les données et les choix faits pour consommer peu. Le détail de chaque sujet est dans le document qui
lui est consacré ; on y renvoie plutôt que de le recopier.

Chaque schéma est écrit en Mermaid, que GitHub dessine. Il porte un titre et une description lus par les lecteurs
d'écran (`accTitle`, `accDescr`), et il est suivi d'un texte qui dit la même chose en phrases, pour qui ne voit pas
le dessin ou lit le fichier brut.

## Sommaire

1. [Vue d'ensemble](#1-vue-densemble)
2. [Environnement d'exécution](#2-environnement-dexécution)
3. [Flux de données](#3-flux-de-données)
4. [Choix éco-responsables](#4-choix-éco-responsables)
5. [Préproduction et hébergement](#5-préproduction-et-hébergement)

## 1. Vue d'ensemble

```mermaid
flowchart TB
    accTitle: Architecture de Randovango
    accDescr: Le navigateur passe par nginx, qui sert les pages du front Flask et envoie les appels /api/ à l'API FastAPI. L'API lit et écrit dans MySQL, MongoDB et SQLite. Les agents sont lancés par l'API pour Vany et par le travailleur des passages pour les chaînes ; tous appellent le fournisseur d'IA par llm_service.py, qui note chaque appel pour le monitorage. Le serveur MCP donne aux agents les témoignages de la commune. La supervision lance les passages et lit le monitorage.

    NAV["Navigateur<br/>voyageur, contributeur, administratrice"]

    subgraph docker["Docker Compose"]
        NG["nginx<br/>point d'entrée, port 80"]
        FR["Front Flask<br/>pages Jinja2, carte Leaflet"]
        subgraph api["API FastAPI, port 8000"]
            ROUTES["Routes du voyage<br/>villes, randos, spots, services,<br/>Vany, carnet PDF"]
            SUP["Supervision<br/>passages, coûts, relecture,<br/>décisions de l'administratrice"]
        end
        W["Travailleur des passages<br/>passage_worker :<br/>la file, une ville à la fois"]
        AG["Agents<br/>services, spots, pépites de Vany"]
        LLMS["llm_service.py<br/>seul point d'appel au modèle"]
        MCP["Serveur MCP<br/>mcp_randovango.py :<br/>témoignages de la commune"]
        MY[("MySQL<br/>villes, randos, spots, services,<br/>voyages, passages, llm_calls")]
        MO[("MongoDB<br/>tracés GPX")]
        SQ[("SQLite<br/>comptes, rôles, sessions,<br/>journal des accès")]
    end

    IA["Fournisseurs d'IA<br/>Claude : API payée à l'usage<br/>ou programme claude et abonnement ;<br/>Perplexity : API payée à l'usage"]
    EXT["Sources extérieures<br/>OSM, Wikidata, Open-Meteo,<br/>données de l'État, BCE,<br/>source des spots, pages web"]
    MON["Monitorage<br/>llm_calls : coût, durée, tokens ;<br/>journaux logs/ ;<br/>Langfuse, facultatif"]

    NAV --> NG
    NG -- "pages" --> FR
    NG -- "/api/" --> ROUTES
    NG -- "/api/supervision" --> SUP
    ROUTES --> MY
    ROUTES --> MO
    ROUTES --> SQ
    ROUTES -- "Vany, pendant le voyage" --> AG
    SUP -- "lancer, reprendre<br/>(table passages)" --> W
    W -- "chaînes de la ville" --> AG
    EXT --> ROUTES
    EXT --> W
    AG --> LLMS
    LLMS --> IA
    LLMS -- "outil de verify_spots" --> MCP
    MCP --> MY
    LLMS -- "chaque appel" --> MON
    SUP -- "lit" --> MON
    W --> MY
```

**Ce que montre le schéma.** Tout passe par nginx, seul port ouvert : il sert les pages du front Flask et envoie
les appels `/api/` à l'API FastAPI. L'API range les données du voyage dans MySQL, les tracés GPX dans MongoDB et les
comptes dans SQLite. Les agents travaillent par deux portes : l'API appelle Vany pendant qu'un voyageur prépare son
séjour ; le travailleur des passages fait tourner les chaînes d'une ville (services, spots, pépites), que
l'administratrice lance ou reprend depuis la supervision. Quel que soit l'agent, l'appel au modèle passe par
`llm_service.py`, qui le note dans `llm_calls` (et dans Langfuse s'il est branché) : c'est le monitorage que la
supervision relit. Le serveur MCP donne à l'agent qui vérifie les spots les témoignages déjà connus de la commune.

- **Un seul point d'appel au modèle.** `agents/llm_service.py` est le seul fichier qui parle aux fournisseurs d'IA, et
  `agents/llm_config.py` dit quel modèle et quel effort sert à chaque agent. Le fournisseur se choisit dans le `.env` :
  `LLM_ENGINE` pour tous les agents, `LLM_ENGINE_PEPITES` pour les pépites d'un voyage. Changer de fournisseur ne
  touche à aucun agent. Le reste (chaînes, file, budget, versions des consignes) est dans
  [l'architecture des agents](architecture_agents.md).
- **La file à part de l'API.** L'API recharge son code à chaque modification ; la file des passages tourne dans son
  propre conteneur, pour qu'une mise à jour ne coupe pas un passage payant
  ([guide d'exploitation](exploitation.md#mettre-le-code-à-jour-sans-couper-les-passages-des-agents)).
- **Le serveur MCP.** Avec le programme `claude`, `agents/mcp_randovango.py` est un vrai serveur MCP que le programme
  interroge ; par l'API, le même outil est déclaré dans la requête et exécuté par notre code. Aucun serveur n'est
  exposé sur internet.
- **La supervision.** C'est l'espace de l'administratrice (routes `/api/supervision/…`, rôle admin relu en base) :
  elle y suit les passages et leur coût, relit ce que les agents ont trouvé et tranche les cas douteux. Ses décisions
  priment sur celles des agents. Le menu a six onglets : Accueil, Villes, Spots, Services, Pépites et Agents. Dans
  Spots et Services, la vue « Décisions passées » retrouve ce qui a été décidé ; sur un même spot ou service, seule la
  dernière décision s'annule.
- **Le monitorage.** Trois sources : la table `llm_calls` (chaque appel d'agent, réussi ou non, avec son coût, sa
  durée, ses tokens, ses recherches web, son passage et son étape), les journaux des conteneurs dans `logs/`, et
  Langfuse, facultatif, qui garde le contenu de chaque appel ([Langfuse](langfuse.md)). Les conteneurs des bases et
  de l'API ont aussi un test de santé dans le fichier compose : Docker les dit « healthy » ou non.

## 2. Environnement d'exécution

Il faut Docker et son extension compose ; tout le reste est dans les conteneurs. Les numéros de version sont ceux
des fichiers du dépôt (`docker-compose.yml`, `Dockerfile.*`, `requirements.*.txt`).

### Les conteneurs

| Conteneur | Image | Rôle | Port |
| --- | --- | --- | --- |
| `nginx_randovango` | `nginx:alpine` | point d'entrée unique : pages et `/api/` | 80 |
| `flask_frontend` | construite depuis `python:3.12` (`Dockerfile.frontend`) | les pages Jinja2 | 5000, interne seulement |
| `fastapi_backend` | construite depuis `python:3.12` (`Dockerfile.backend`) | l'API, l'ETL d'une rando envoyée, Vany | 8000, sur `127.0.0.1` seulement |
| `passage_worker` | la même image que l'API | la file des passages et les chaînes d'agents | aucun |
| `db_randovango` | `mysql:9.7` | la base principale | 3306, sur `127.0.0.1` seulement |
| `mongo_randovango` | `mongo:7.0` | les tracés GPX | 27017, sur `127.0.0.1` seulement |
| `adminer_randovango` | `adminer` | lire MySQL, sur le poste de développement seulement | `ADMINER_PORT`, sur `127.0.0.1` seulement |

- **SQLite n'a pas de conteneur** : c'est un fichier, `storage/rando_users.sqlite`, ouvert par l'API.
- **L'image du backend** ajoute à Python les bibliothèques de dessin du PDF, le navigateur Chromium (pour lire la
  source des spots) et le programme `claude` du fournisseur d'IA (pour le moteur par abonnement).
- **En préproduction**, les trois images construites (backend, front, nginx) sont téléchargées depuis le registre
  où la chaîne les publie, le front tourne sous gunicorn, l'API sans rechargement, et seul nginx publie un port ;
  Adminer n'y est pas ([livraison](livraison.md#1-ce-qui-est-livré)).
- **Langfuse**, facultatif, a son propre fichier compose (`docker-compose.langfuse.yml` : Langfuse 4, PostgreSQL 17,
  ClickHouse, Redis 7, MinIO) ; il ne tourne pas en préproduction tant qu'on ne l'y installe pas
  ([Langfuse](langfuse.md)).

### Les bibliothèques principales

| Bibliothèque | Version | Ce qu'elle fait dans Randovango |
| --- | --- | --- |
| FastAPI, uvicorn | 0.136.3, 0.58.0 | l'API et son serveur |
| Flask, gunicorn | 3.1.3, 23.0.0 | les pages, et leur serveur en préproduction |
| mysql-connector-python, pymongo | 9.4.0, 4.20.3 | l'accès à MySQL et à MongoDB |
| python-jose, bcrypt, slowapi | 3.5.0, 4.0.1, 0.1.10 | les jetons de connexion, les mots de passe, les plafonds de débit |
| anthropic | 0.125.0 | l'appel au modèle par l'API du fournisseur |
| mcp | 2.4.1 | le serveur MCP des agents |
| langfuse | 5.3.0 | les traces des appels d'agents, facultatives |
| selenium | 4.55.0 | la lecture de la source des spots par Chromium |
| gpxpy, geopy, pandas | 1.6.2, 2.5.0, 2.3.3 | la lecture des tracés et les calculs de distance |
| weasyprint, staticmap | 69.0, 0.5.7 | le carnet de route en PDF et sa carte |
| Leaflet, Leaflet.markercluster | 1.9.4, 1.5.3 | la carte des pages et ses groupes de marqueurs, servis par le site (`frontend/static/vendor/`) |
| Font Awesome Free, polices Archivo et Public Sans | 6.4.0, 6.0.1 | les icônes et les polices des pages, servies par le site (`frontend/static/vendor/`) |

La liste complète est dans `requirements.backend.txt` et `requirements.frontend.txt`, versions figées ; la
surveillance des dépendances est décrite dans [livraison](livraison.md#96-la-surveillance-des-dépendances).

### Les services extérieurs

| Service | Ce qu'il donne | Qui l'appelle |
| --- | --- | --- |
| Fournisseurs d'IA (Anthropic pour Claude, Perplexity) | les réponses des agents, la recherche web et la lecture de pages, faites chez eux | `agents/llm_service.py` seulement |
| OpenStreetMap | les lieux autour d'une ville (Overpass, deux serveurs, l'un en secours de l'autre) ; les tuiles des cartes | l'étape OSM de la file ; le navigateur et le carnet PDF pour les tuiles |
| Wikidata | les lieux connus et leurs liens | l'étape OSM de la file |
| Open-Meteo | les prévisions, la tendance et les archives météo | l'ETL d'une rando, puis l'API |
| Données de l'État | prix des carburants, pharmacies (FINESS), registre des entreprises et BODACC, découpage des communes, position d'une adresse ou d'une commune | les étapes de la file, la chaîne des services, l'ETL, l'étape 1 du voyage |
| Banque centrale européenne | le taux du dollar, pour afficher les coûts en euros | `services/exchange_rate_service.py` |
| La source des spots | les spots de nuit et leurs avis | l'étape de lecture de la file, par Chromium |
| Pages web des lieux | les preuves qu'un service existe | les agents, par la recherche web du fournisseur |

Les sites que les agents n'ont pas le droit de lire sont exclus à la source, puis contrôlés par le code
([architecture des agents](architecture_agents.md#les-trois-moteurs-et-la-recherche-web)).

## 3. Flux de données

```mermaid
flowchart LR
    accTitle: Flux de données de Randovango
    accDescr: Les sources (tracés GPX, OSM et Wikidata, données de l'État, Open-Meteo, source des spots, pages web) passent par l'ETL, qui remplit MongoDB et MySQL. Les agents lisent MySQL, cherchent sur le web et y écrivent leurs propositions. L'administratrice les relit en supervision et tranche ; ses décisions priment. L'API lit les bases et sert les écrans et le carnet de route en PDF.

    GPX["Tracés GPX<br/>page d'ajout,<br/>dossier d'attente"]
    OUV["Données ouvertes<br/>OSM, Wikidata, État,<br/>Open-Meteo"]
    SRC["Source des spots"]
    WEB["Pages web des lieux"]

    ETL["ETL<br/>extraire, transformer,<br/>charger"]
    MO[("MongoDB<br/>tracés")]
    MY[("MySQL<br/>villes, randos, spots,<br/>services, pépites")]
    AG["Agents<br/>proposent, avec preuves"]
    SUP["Supervision humaine<br/>relit et tranche"]
    API["API"]
    ECR["Écrans<br/>pages et carte"]
    PDF["Carnet de route<br/>en PDF"]

    GPX --> ETL
    OUV --> ETL
    SRC --> ETL
    ETL --> MO
    ETL --> MY
    MY --> AG
    WEB --> AG
    AG -- "propositions,<br/>doutes" --> MY
    MY --> SUP
    SUP -- "décisions,<br/>elles priment" --> MY
    MO --> API
    MY --> API
    API --> ECR
    API --> PDF
```

**Ce que montre le schéma.** Les données entrent par l'ETL : le tracé GPX va dans MongoDB, la rando, sa ville et sa
météo dans MySQL ; puis la file des passages charge, ville par ville, les lieux d'OSM et de Wikidata, les
carburants, les pharmacies et les spots. Les agents partent de ce qui est en base, cherchent sur le web et écrivent
leurs propositions dans MySQL, avec leurs preuves ; ce qui reste douteux attend l'administratrice, qui tranche en
supervision. L'API lit les deux bases, applique les décisions humaines avant celles des agents, et sert les pages,
la carte et le carnet de route en PDF. Les pépites de Vany suivent le même chemin, mais à la demande d'un voyage.

Le détail des étapes, de leur ordre et de ce que chaque passage laisse en base est dans
[l'architecture des agents](architecture_agents.md#les-schémas).

## 4. Choix éco-responsables

Un appel d'agent est la partie la plus coûteuse de l'application, en argent comme en calcul. Les choix suivants
visent à n'en faire que ceux qui servent.

- **Le gratuit d'abord.** Les étapes OSM, carburants et pharmacies ne passent par aucun agent : ce sont des données
  ouvertes, lues par le code.
- **Un agent seulement si c'est nécessaire.**
  - Une recherche de Vany est réutilisée pour toute ville à moins de 5 km, pendant un an (30 jours pour l'agenda),
    tant que ses consignes n'ont pas changé ; Vany reçoit les pépites déjà connues et ne cherche que ce qui manque.
  - Les services se préparent une fois par commune et ne sont jamais relancés seuls ; la chaîne des spots ne traite
    que les spots jamais harmonisés ou jamais vérifiés.
  - Une reprise ne repaie pas ce qui était fini : le carnet de bord JSON du passage garde chaque étape payée.
  - Les services d'une nouvelle ville peuvent attendre l'accord de l'administratrice (réglage « services après
    l'ETL »).
- **Un modèle et un effort par agent** (`agents/llm_config.py`). Deux niveaux : « rapide » quand le code peut
  contrôler le résultat (les recherches de services), « qualité » quand l'agent exerce un jugement que rien ne
  vérifie derrière. L'effort va de bas (choisir parmi une dizaine d'idées, harmoniser un texte) à élevé (vérifier un
  spot), et le nombre de recherches web par question est plafonné agent par agent. Passer un agent au niveau rapide
  demande d'abord une comparaison sur de vrais cas.
- **Des données relues au plus une fois par jour.** Les prix des carburants et les stations nouvelles, au début d'un
  voyage ; le fichier des pharmacies ; le taux de la BCE ; la météo, relue pour toutes les villes seulement quand la
  prévision à six jours manque. Au-delà de six jours, la tendance et le temps habituel sont demandés pour le voyage et
  ne sont pas gardés.
- **Des pages légères.** La bibliothèque des cartes n'est chargée que par les pages qui ont une carte ; l'accueil,
  une fois affiché, la met seulement dans le cache du navigateur pour l'étape 1. L'étape 4 ne construit la liste
  d'une catégorie de services qu'au moment où le voyageur l'ouvre. Des tests gardent ces deux comportements
  (`tests/unit/frontend/test_map_library_only_on_map_pages.py`, `tests/unit/frontend/test_step4_cards_on_open.py`).
- **Un budget qui arrête.** Le plafond du jour et l'enveloppe du mois retiennent les passages payés à l'usage, et les
  routes qui lancent Vany sont plafonnées par voyageur ([plafonds](plafonds.md)).
- **Mesurer pour décider.** Chaque appel est noté dans `llm_calls` : c'est sur ces mesures que les modèles, les
  efforts et les plafonds de recherche ont été réglés ([coût et budget](architecture_agents.md#le-coût-en-euros-et-le-budget)).

## 5. Préproduction et hébergement

- **La préproduction** tourne avec les images publiées par la chaîne de livraison, un fichier compose et un `.env`
  propre à la machine. La livraison a été répétée sur une autre machine : la marche à suivre, les différences avec le
  poste de développement et la chaîne qui publie les images sont dans [livraison](livraison.md).
- **Le remplissage des bases** de la préproduction, sans aucune donnée de voyageur, est dans le
  [guide d'exploitation](exploitation.md#peupler-la-préprod-ou-la-production).
- **L'hébergeur n'est pas encore choisi.** La livraison ne dépend d'aucun hébergeur : le jour du choix, seules
  l'adresse du site (`ALLOWED_ORIGINS`) et le certificat HTTPS devant nginx changent. Ce document sera complété à ce
  moment-là.
