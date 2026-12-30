# Livrer Randovango sur une autre machine

| | |
| --- | --- |
| **Objet** | Installer une version de Randovango sur une machine qui n'est pas le poste de développement, puis la mettre à jour |
| **Quand l'utiliser** | Pour la préproduction, sur le serveur de l'hébergeur ; pour répéter la livraison sur un autre ordinateur |
| **Ce qui est livré** | Trois images publiées par la chaîne, un fichier compose, un `.env` et la liste des personnes invitées, propres à la machine |

La livraison ne dépend d'aucun hébergeur : sur un serveur loué comme sur un ordinateur prêté, ce sont les mêmes
commandes. Le jour où l'hébergeur est choisi, seule l'adresse du site change dans le `.env` (`ALLOWED_ORIGINS`), et
le certificat HTTPS se pose devant nginx.

## 1. Ce qui est livré

| Pièce | D'où elle vient | Ce qu'elle contient |
| --- | --- | --- |
| `ghcr.io/natbediee/randovango-backend:VERSION` | construite et publiée par la chaîne | l'API et le travailleur des passages |
| `ghcr.io/natbediee/randovango-frontend:VERSION` | construite et publiée par la chaîne | les pages (Flask, servi par gunicorn) |
| `ghcr.io/natbediee/randovango-nginx:VERSION` | construite et publiée par la chaîne | le point d'entrée, avec la configuration du site |
| `docker-compose.preprod.yml` | le dépôt, à la même version | les services, leurs liens et leurs volumes |
| `.env` | écrit sur la machine, à partir de `.env.preprod.example` | les mots de passe, le secret des jetons, l'adresse du site |
| `access/invites` | écrit sur la machine (étape 3.3) | les identifiants des personnes invitées, avec leurs mots de passe hachés |

Aucun secret n'est dans les images ni dans git : ils sont tous dans ces deux fichiers de la machine.

Ce que le compose de préproduction change par rapport au poste de développement :

| | Poste de développement (`docker-compose.yml`) | Préproduction (`docker-compose.preprod.yml`) |
| --- | --- | --- |
| Images | construites sur le poste | téléchargées, publiées par la chaîne |
| Code | dossier `backend/` branché, `--reload` | dans l'image, aucun rechargement automatique |
| Front | serveur de développement de Flask | gunicorn |
| Entrée sur le site | libre | sur invitation : nginx demande un identifiant (partie 11) |
| Ports publiés | nginx (80) ; API (8000), MySQL, Mongo et Adminer sur `127.0.0.1` seulement, joignables depuis la machine elle-même | nginx seulement, sur `127.0.0.1` tant que le HTTPS n'est pas posé |
| Création des bases au démarrage | oui (`ENV=dev`) | non (`ENV=preprod`) : elles viennent d'un dump |
| Cookie de connexion | HTTP accepté (`COOKIE_SECURE=0`) | HTTPS seulement (`COOKIE_SECURE=1`) |
| Passages des agents | conteneur `passage_worker` | conteneur `passage_worker`, de la même façon |

## 2. Avant de commencer

Sur la machine :
- Docker et son extension compose (`docker compose version` répond) ;
- environ 10 Go libres (images et bases) ;
- la commande `htpasswd`, qui écrit la liste des personnes invitées : `sudo apt install apache2-utils` sur Ubuntu ou
  Debian ; elle est déjà sur un Mac ;
- un processeur Intel ou AMD (`uname -m` répond `x86_64`) : les images sont construites pour lui seulement.
  C'est le cas de la plupart des serveurs loués ; à vérifier au choix de l'offre, car certaines sont en ARM.
  Sur un Mac à puce Apple (`arm64`), Docker Desktop les fait tourner en émulation, plus lentement : avant
  l'étape 4, `export DOCKER_DEFAULT_PLATFORM=linux/amd64`.

Depuis le poste de développement :
- le fichier `docker-compose.preprod.yml`, le modèle `.env.preprod.example` et le script `scripts/invite.py`, pris à la
  version livrée ;
- les deux dumps de la préproduction, faits par ce script, conteneurs de développement démarrés :
  ```bash
  python3 scripts/dump_preprod.py --dossier ~/randovango-preprod-dump
  ```
  Il écrit `mysql.sql` et `mongo.archive.gz`. Aucune donnée de voyageur n'y est : les tables des voyages et des choix
  de carburant partent vides, et la base des comptes ne part pas (la préproduction a ses comptes de démonstration).

Dans les commandes, `VERSION` est la version livrée (par exemple `1.0.0`), celle des images publiées
(section 9).

## 3. Préparer le dossier et le `.env`

**3.1 Ranger les fichiers dans un dossier** de la machine, par exemple `~/randovango-preprod` :
`docker-compose.preprod.yml`, `.env.preprod.example`, `invite.py`, `mysql.sql` et `mongo.archive.gz`.
```bash
cd ~/randovango-preprod
```

**3.2 Écrire le `.env`** à partir du modèle, puis remplacer chaque `change` et remplir `JWT_SECRET` :
```bash
cp .env.preprod.example .env
```
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```
Pour une répétition sur un ordinateur, `ALLOWED_ORIGINS=http://localhost`. Sur le serveur, l'adresse du site.

**3.3 Inviter la première personne.** Sans cette étape, le site refuse tout le monde. Le script affiche le mot de passe
à garder ; la suite (envoyer, retirer) est en partie 11.
```bash
python3 invite.py testeur1
```

**3.4 Donner la version aux commandes de ce terminal**, pour ne pas la répéter :
```bash
export VERSION=1.0.0
```
```bash
export COMPOSE_FILE=docker-compose.preprod.yml
```

## 4. Télécharger les images et démarrer les bases

**4.1 Télécharger les images** de la version. Les images publiées sont publiques : aucune connexion au registre
n'est nécessaire.
```bash
docker compose pull
```
*Résultat attendu* : `Pulled` pour backend, passage_worker, frontend, nginx, db_randovango et mongo_randovango.

Si une image est privée dans le registre (section 9.3), `docker compose pull` répond `denied` ou `unauthorized` :
se connecter alors avec un jeton GitHub qui a le droit `read:packages`, puis relancer le téléchargement :
```bash
docker login ghcr.io -u natbediee
```

**4.2 Démarrer seulement les deux bases**, puis attendre qu'elles soient `(healthy)` :
```bash
docker compose up -d db_randovango mongo_randovango
```
```bash
docker compose ps
```

## 5. Remplir les bases

**5.1 MySQL**, depuis le dump. Le mot de passe est lu dans le conteneur : rien à taper.
```bash
docker compose exec -T db_randovango sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -u root "$MYSQL_DATABASE"' < mysql.sql
```

**5.2 Mongo**, depuis son dump (`--drop` remplace ce qui est déjà dans la base) :
```bash
docker compose exec -T mongo_randovango sh -c 'mongorestore --quiet --archive --gzip --drop -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin' < mongo.archive.gz
```

**5.3 Mettre la structure à jour** : les tables et colonnes ajoutées depuis le dump sont créées, sans toucher aux
données. À refaire à chaque livraison, avant de démarrer l'API.
```bash
docker compose run --rm --no-deps passage_worker python db_init/db_randovango.py
```
*Résultat attendu* : « Initialisation de la base terminée avec succès ».

**5.4 Créer les comptes de démonstration** (admin, contributeurs, voyageur), avec les mots de passe `SEED_…` du
`.env`. À la première installation :
```bash
docker compose run --rm --no-deps passage_worker python db_init/db_users.py
```
Sur une base déjà installée, relancer cette commande une fois, après avoir copié `storage/rando_users.sqlite` :
elle ajoute l'index qui refuse deux comptes au même nom à la casse près. Les comptes en place ne changent pas, mais
un compte de départ supprimé depuis est recréé. Si elle échoue sur `users_username_normalized`, deux comptes ont déjà
le même nom : choisir lequel garder, puis la relancer.

**5.5 Effacer les dumps** de la machine, puis du poste de développement (`~/randovango-preprod-dump`) :
```bash
rm mysql.sql mongo.archive.gz
```

## 6. Démarrer l'application et la contrôler

**6.1 Démarrer tout :**
```bash
docker compose up -d
```

**6.2 Seul nginx a un port publié**, et seulement sur la machine elle-même tant que le HTTPS n'est pas posé. Dans la
colonne `PORTS`, seul nginx montre `127.0.0.1:80->80/tcp` ; l'API, MySQL et Mongo ne montrent que leur port interne.
```bash
docker compose ps
```
Depuis un autre ordinateur du réseau, ni l'API ni le site ne répondent en direct (« connection refused ») :
```bash
curl -m 5 http://ADRESSE_DE_LA_MACHINE:8000/docs
```
```bash
curl -m 5 http://ADRESSE_DE_LA_MACHINE/duration
```
Sur la machine, le site refuse une demande sans identifiant (`401`) :
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost/duration
```

**6.3 Rien n'a été créé au démarrage**, et les passages tournent dans leur conteneur :
```bash
docker compose logs backend | grep -E "INIT|file des passages"
```
*Résultat attendu* : « auto-init des bases désactivée » et « file des passages non lancée sur cette API ».
```bash
docker compose logs passage_worker | grep "travailleur"
```

**6.4 Le parcours complet**, dans Firefox ou Chrome, sur la machine elle-même : http://localhost. Le navigateur demande
d'abord l'identifiant d'une personne invitée (étape 3.3), puis le garde jusqu'à sa fermeture. Le cookie de
connexion exige le HTTPS ; ces deux navigateurs font une exception pour `localhost`, Safari non. Depuis un autre
ordinateur, passer par un tunnel SSH (`ssh -L 8080:localhost:80 MACHINE`, puis http://localhost:8080) tant que le
HTTPS n'est pas posé.
Durée, ville, rando, spot, services, pépites, carnet PDF ; puis la connexion d'un compte de démonstration et la
supervision.

**6.5 Captures** à garder : `docker compose ps` (6.2), les deux journaux (6.3), une page de chaque étape du parcours.

## 7. Livrer une nouvelle version

Une nouvelle version ne coupe ni les passages des agents, ni ce que l'API est en train de faire.

**7.1 Télécharger la nouvelle version :**
```bash
export VERSION=1.1.0
```
```bash
docker compose pull
```

**7.2 Mettre la structure à jour** (comme en 5.3) :
```bash
docker compose run --rm --no-deps passage_worker python db_init/db_randovango.py
```

**7.3 Relancer l'API, le front et nginx**, sans toucher au travailleur des passages :
```bash
docker compose up -d --no-deps backend frontend nginx
```
L'API qui s'arrête finit d'abord les requêtes en cours (un envoi de randos, un carnet PDF), puis attend la fin des
recherches de pépites, jusqu'à 10 minutes. Pendant ce temps, le site répond « Impossible de joindre le serveur ».

**7.4 Relancer le travailleur des passages**, au moment choisi, de préférence quand aucun passage ne tourne (la
supervision le montre). Un passage coupé par cette relance reprend seul, sans repayer ses parties finies.
```bash
docker compose up -d --no-deps passage_worker
```

## 8. En cas de problème

| Ce qu'on voit | Cause probable | Que faire |
| --- | --- | --- |
| `indiquer la version à livrer` | `VERSION` n'est pas donnée | étape 3.4 |
| `manifest unknown` au téléchargement | cette version n'a pas été publiée | vérifier les versions dans les « Packages » du dépôt GitHub |
| `no matching manifest for linux/arm64` au téléchargement | processeur ARM (Mac à puce Apple, serveur ARM) | section 2 : `export DOCKER_DEFAULT_PLATFORM=linux/amd64`, puis reprendre l'étape 4.1 |
| L'API redémarre en boucle, `JWT_SECRET` dans son journal | secret vide ou trop court | étape 3.2, puis `docker compose up -d` |
| `Access denied` en 5.1 ou 5.2 | `.env` changé après le premier démarrage des bases | sur une machine neuve seulement, `docker compose down -v` efface les bases, puis reprendre à 4.2 (**jamais sur une machine qui a de vraies données**) |
| La connexion ne tient pas (retour à la page de connexion) | site ouvert en HTTP ailleurs que sur `localhost`, ou dans Safari | étape 6.4 |
| Le navigateur redemande sans fin l'identifiant | mauvais mot de passe, ou personne absente de la liste | relancer `invite.py` avec le même nom : la personne reçoit un nouveau mot de passe (partie 11) |
| `403 Forbidden` avec un bon identifiant | `access/invites` n'existe pas | étape 3.3 |
| `500 Internal Server Error` sur tout le site | nginx n'a pas le droit de lire `access/invites`, ou c'est un dossier | `chmod 755 access` puis `chmod 644 access/invites` |
| `Permission denied` en écrivant dans `access` | dossier créé par Docker, car absent au démarrage | `sudo chown "$USER" access`, puis étape 3.3 |
| `Table ... doesn't exist` dans le journal du travailleur | dump pas encore rechargé | étapes 5.1 à 5.3, puis `docker compose restart passage_worker` |

## 9. La chaîne qui construit et publie les images

### 9.1 Ce qu'elle fait

La chaîne (`.github/workflows/ci.yml`) tourne sur GitHub. Ses tâches, dans l'ordre :

| Tâche | Ce qu'elle fait | Quand elle tourne |
| --- | --- | --- |
| `Lint and Unit Tests` | ruff, tests unitaires, fonctionnels et d'intégration, seuil de couverture (9.5) | toujours |
| `Agent des services` | tests du jeu d'évaluation, tests de l'agent, évaluation comparée au seuil (partie 10) | toujours |
| `Image backend`, `Image frontend`, `Image nginx` | construit chaque image, après ces deux tâches vertes ; la publie sauf pour une PR | PR, fusion sur main, version, lancement à la main |
| `Note de version` | écrit la note de version : les PR fusionnées depuis la version précédente | version seulement |

| Déclencheur | Pourquoi | Étiquettes des images publiées |
| --- | --- | --- |
| une PR | vérifier que les images se construisent encore, avant la fusion | aucune : rien n'est publié |
| une fusion sur main | avoir toujours une image du dernier code testé, pour un essai | `main`, `sha-<commit>` |
| une étiquette de version `vX.Y.Z` | livrer une version connue, qu'on retrouve et qu'on peut remettre | `X.Y.Z`, `latest`, `sha-<commit>` |
| une étiquette de version d'essai `vX.Y.Z-rc.N` | essayer une livraison avant de fusionner, depuis une branche | `X.Y.Z-rc.N`, `sha-<commit>` |
| un lancement à la main (onglet Actions, « Run workflow ») | republier sans rien changer, par exemple après un échec du registre | `main`, `sha-<commit>` |
| chaque nuit | les tests et l'évaluation de l'agent seulement | aucune |

Aucun secret n'entre dans une image : le `.dockerignore` écarte tout `.env`, et la chaîne n'en a pas. Pour publier,
elle utilise le jeton que GitHub lui donne à chaque lancement, sans compte ni jeton à créer.

### 9.2 Sortir une version

Sur main à jour, quand tout ce qu'on veut livrer est fusionné. Le numéro suit la règle habituelle : le dernier
chiffre pour une correction, celui du milieu pour une fonction nouvelle, le premier pour un changement qui casse
l'installation.
```bash
git checkout main
```
```bash
git pull origin main
```
```bash
git tag v1.0.0
```
```bash
git push origin v1.0.0
```
Dans l'onglet Actions du dépôt, le lancement « v1.0.0 » doit finir en vert. Les images apparaissent dans
« Packages » (page d'accueil du dépôt, colonne de droite), et la note de version dans « Releases ».

Pour essayer une livraison avant de fusionner une PR, la même chose sur la branche, avec un numéro d'essai : les
images sont publiées sous ce numéro seulement, sans note de version et sans toucher à `latest`.
```bash
git tag v1.0.0-rc.1
```
```bash
git push origin v1.0.0-rc.1
```

### 9.3 Voir et régler les images publiées

Chaque image est un « package » du dépôt. Les trois images de Randovango sont publiques : on les télécharge sans
se connecter. Une image nouvelle, à sa première publication, est rendue privée par GitHub : il faudrait alors se
connecter pour la télécharger (étape 4.1). Pour la rendre publique : page du package, « Package settings »,
« Change visibility ». Le code étant déjà public, une image publique n'en dit pas plus ; elle ne contient aucun secret.

### 9.4 Essayer la chaîne

Une PR suffit : ses tâches « Image … » doivent finir en vert, sans rien publier. Pour la publication, une fusion
sur main, puis dans « Packages » l'image étiquetée `main` avec la date du jour.

### 9.5 Ce qui bloque une PR

La tâche `Lint and Unit Tests` échoue, et aucune image n'est construite, dès qu'une de ces vérifications échoue (la
tâche `Agent des services` bloque de la même façon, partie 10) :

| Étape | Ce qu'elle vérifie |
| --- | --- |
| `Ruff lint` | le code Python, avec les règles de `ruff.toml` : les erreurs de code de la famille F (import en double ou inutilisé, variable inutile, nom inconnu) et les règles stables de la famille E (imports en tête de fichier, une instruction par ligne, `except:` sans type d'erreur, noms ambigus…), sauf la longueur des lignes. Les espaces et les lignes vides ne sont pas vérifiés : ces règles sont encore en essai chez ruff |
| `Tests unitaires` | `tests/unit` : une fonction ou un module seul, sans base ni réseau |
| `Tests fonctionnels` | `tests/functional` : les scénarios de l'application vus de l'extérieur |
| `Tests d'intégration` | `tests/integration` : les routes appelées par le site, avec une vraie base MySQL |
| seuil de couverture | à la fin des trois séries, au moins 79 % des lignes du backend passées par un test |

Pour les tests d'intégration, GitHub démarre un serveur MySQL vide à côté de la tâche, puis le jette à la fin. Son
mot de passe n'ouvre que ce serveur : ce n'est pas un secret. Aucun de ces tests n'appelle un agent : la chaîne ne
fait aucun appel payant.

Le seuil de couverture est la valeur mesurée quand il a été posé, arrondie vers le bas. Il empêche la couverture de
baisser sans qu'on le voie ; quand elle monte, on le remonte à la main dans `ci.yml` (`--cov-fail-under`).

Pour voir le détail d'un échec : onglet Actions, le lancement, la tâche `Lint and Unit Tests`, puis l'étape en rouge.

### 9.6 La surveillance des dépendances

Dependabot, l'outil de GitHub, lit `.github/dependabot.yml`. Chaque lundi, il compare les versions écrites dans le
dépôt aux dernières publiées, pour trois familles : les bibliothèques Python (`requirements*.txt`), les actions de
la chaîne et l'image de départ des Dockerfile. S'il trouve plus récent, il ouvre une PR par famille. Cette PR passe
par la chaîne comme les autres : si elle est verte, on peut la fusionner ; si elle casse un test, on la ferme ou on
corrige.

Pour les bibliothèques Python, cette PR commune ne porte que les mises à jour mineures et correctives. Un saut de version
majeure arrive dans sa propre PR, tout comme `fastapi`, `uvicorn` et `ruff`, qui peuvent casser le code sans changer de
premier chiffre : on sait ainsi quelle bibliothèque casse quoi.

Les failles de sécurité connues se règlent dans le site : « Settings », « Code security », puis activer
« Dependabot alerts » et « Dependabot security updates ». Une faille arrive alors dans sa propre PR, sans attendre
le lundi.

Dependabot ne voit pas les bibliothèques gardées dans `frontend/static/vendor/` (cartes, icônes, polices) : leurs
versions se surveillent à la main. Pour en changer une, ajouter un dossier au nom de la nouvelle version, avec sa
licence, corriger les adresses dans les gabarits (et `fonts.css` pour les polices) et les empreintes dans
`tests/unit/frontend/test_vendor_files.py`, puis supprimer l'ancien dossier.

## 10. La chaîne de livraison de l'agent des services

### 10.1 Ce qu'elle protège

L'agent des services cherche les restaurants, commerces, supermarchés et laveries d'une commune
([architecture des agents](architecture_agents.md)). Il n'est pas un modèle entraîné : ce qu'on livre de lui, c'est
son **réglage**, rangé dans l'image du backend :

| Pièce du réglage | Où elle est | Ce qui la change |
| --- | --- | --- |
| les consignes de chaque catégorie, et leur numéro `prompt_version` | `backend/agents/find_restaurants.py`, `find_commerces.py`, `find_supermarches.py`, `find_laveries.py` | une consigne réécrite : le numéro monte d'un |
| le niveau (qualité ou rapide) et l'effort de chaque agent | `backend/agents/llm_config.py` | un agent passé en Sonnet, un effort baissé |
| la version exacte des deux modèles de Claude | le `.env` de la machine (`LLM_MODEL_QUALITE`, `LLM_MODEL_RAPIDE`) | un nouveau modèle |
| le jeu d'évaluation, des cas réels tranchés par un humain | `tests/evaluation/` | une reconstruction après de nouvelles décisions en supervision |

La chaîne garantit qu'une image du backend n'est publiée que si l'agent qu'elle porte tient son seuil de validation
sur ce jeu. Le jeu, les mesures et le seuil sont décrits dans le [plan de tests de l'agent](plan_tests_agent.md).

### 10.2 Les étapes

C'est la tâche `Agent des services` de `.github/workflows/ci.yml`. Ses étapes, dans l'ordre ; la première qui
échoue arrête la tâche :

| Étape | Ce qu'elle vérifie | Fichiers |
| --- | --- | --- |
| `Tests des données` | le jeu d'évaluation : format, champs obligatoires, pas de doublon, répartition des cas, aucune donnée personnelle | `tests/unit/agents/test_evaluation_data.py` |
| `Tests de l'agent` | le code de la chaîne, avec un moteur simulé : construction du jeu, message reçu par l'agent pour chaque cas, recherche, relecture, preuve, écriture des services, réglages | `tests/unit/agents/test_evaluation_set.py`, `test_evaluation_preparation.py`, `test_find_*.py` des services, `test_analyze_*.py`, `test_llm_config.py`, `tests/unit/services/test_service_store.py` |
| `Évaluation et validation` | le rejeu hors ligne du jeu, ses mesures comparées au seuil ; sous le seuil, la commande échoue | `backend/agents/evaluate_services.py` |
| `Version de l'agent` | lit la version des consignes des quatre catégories, pour l'image | `evaluate_services.prompt_versions` |
| `Résultat de l'évaluation` | garde les mesures et le réglage évalué avec le lancement, même après un échec | dossier `evaluation/` du lancement |

Puis, dans la tâche `Image backend`, le **packaging** et la **livraison** : l'image est construite seulement quand
`Agent des services` et `Lint and Unit Tests` sont vertes (`needs`), et publiée sauf pour une PR (partie 9).

Aucune étape n'appelle de modèle : le rejeu juge les règles du code sur des réponses déjà payées. La chaîne n'a
d'ailleurs aucune clé d'un modèle payant : son seul secret est le jeton que GitHub lui donne à chaque lancement.

### 10.3 Les déclencheurs

La tâche tourne à chaque lancement de la chaîne. Le rejeu ne coûte rien et prend quelques secondes : inutile de
chercher quels fichiers une PR touche.

| Déclencheur | Pourquoi |
| --- | --- |
| une PR, en particulier une qui touche les consignes, `llm_config.py` ou `tests/evaluation/` | refuser avant la fusion un changement qui fait reculer l'agent |
| une fusion sur main | ne publier l'image `main` que d'un agent validé |
| une étiquette de version `vX.Y.Z` | ne livrer une version que d'un agent validé |
| chaque nuit | revoir l'agent même sans changement du code, par exemple après une mise à jour d'une bibliothèque |
| un lancement à la main (onglet Actions, « Run workflow ») | relancer l'évaluation et republier sans rien changer |

L'**évaluation réelle**, qui appelle les vrais agents, n'est dans aucun déclencheur : elle est payante, lit la base
et se lance à la main dans le conteneur, sur une commune, après l'annonce de son coût
([plan de tests, l'évaluation réelle](plan_tests_agent.md#lévaluation-réelle-payante)). C'est elle qu'on lance avant
de fusionner une PR qui change des consignes ou un modèle : le rejeu ne les juge pas.

### 10.4 La version de l'agent

Chaque évaluation est gardée dans un fichier JSON, avec ses mesures et le **réglage évalué** : pour chaque catégorie,
la version des consignes, et pour chacun de ses trois agents (recherche, relecture, preuve) son niveau, son effort
et son modèle. Dans la chaîne, le fichier se télécharge depuis la page du lancement, en bas, rubrique
« Artifacts », `evaluation-agent-services`. Dans le conteneur, il est rangé dans `logs/evaluation/`.

L'image du backend porte la version des consignes de deux façons :

- une étiquette de plus, par exemple `agent-restaurants-13.commerces-4.supermarches-1.laveries-5` : elle désigne
  la dernière image publiée avec ces consignes ;
- la même valeur dans ses métadonnées, qu'on lit sur la machine :

```bash
docker inspect --format '{{ index .Config.Labels "org.randovango.agent.prompt-versions" }}' ghcr.io/natbediee/randovango-backend:main
```

### 10.5 Configuration

| Réglage | Où | Quand le changer |
| --- | --- | --- |
| les modèles notés avec les mesures | `env` de la tâche `Agent des services` dans `ci.yml` (les valeurs de `.env.example`) | en même temps que le `.env` de la préproduction, quand on change de modèle |
| le seuil de validation | `MIN_AGREEMENT`, `MAX_WRONGLY_SHOWN`, `MAX_FALSE_VERIFIED` dans `backend/agents/evaluate_services.py` | à relever quand une correction fait mieux ; jamais à baisser pour faire passer une PR |
| les tests de l'étape `Tests de l'agent` | la liste de l'étape dans `ci.yml` | quand un fichier de tests de la chaîne des services est ajouté |

Les noms des modèles ne sont pas des secrets : aucune valeur n'est à poser dans les réglages de GitHub.

### 10.6 Rendre une PR non fusionnable tant que l'agent n'est pas validé

Sans réglage, GitHub montre une PR rouge mais laisse la fusionner. Pour l'interdire, une règle sur la branche main,
posée une fois dans le site : « Settings », « Rules », « Rulesets », « New ruleset », « New branch ruleset ».
Donner un nom (« main protégée »), passer « Enforcement status » à « Active », dans « Target branches » ajouter
« Include default branch », puis cocher « Require status checks to pass » et ajouter les vérifications
`Agent des services` et `Lint and Unit Tests`. Enregistrer avec « Create ».

### 10.7 Installer et essayer la chaîne sur le poste

Il faut Python 3.12 et l'environnement de test ([plan de tests](plan_tests_agent.md#installation-de-lenvironnement-de-test)).
Les mêmes étapes que la chaîne, dans le même ordre :

```bash
.venv/bin/pytest tests/unit/agents/test_evaluation_data.py
```
```bash
.venv/bin/pytest tests/unit/agents/test_evaluation_set.py tests/unit/agents/test_evaluation_preparation.py tests/unit/agents/test_find_services.py tests/unit/services/test_service_store.py
```
```bash
cd backend && LLM_MODEL_QUALITE=claude-opus-5-5 LLM_MODEL_RAPIDE=claude-sonnet-5-5 ../.venv/bin/python -m agents.evaluate_services --jeu ../tests/evaluation --sortie ../evaluation; echo "code de sortie : $?"
```

La dernière commande affiche les mesures et les seuils non tenus, et finit par `code de sortie : 0` quand l'agent
est validé, `1` sinon. Le dossier `evaluation/` qu'elle crée n'est pas à commiter.

Pour voir la chaîne refuser une livraison : sur une branche d'essai, monter `MIN_AGREEMENT` à `0.9`, ouvrir une PR.
L'étape `Évaluation et validation` finit en rouge, les tâches `Image …` ne démarrent pas. Fermer ensuite la PR sans
la fusionner.

## 11. Les personnes invitées

La préproduction n'est ouverte qu'au jury et aux testeurs. nginx demande un identifiant avant toute page, tout fichier et
tout appel à l'API ; sans lui, il répond `401`. Cet identifiant ouvre la porte du site, c'est tout : il est distinct du
compte Randovango (contributeur, administratrice), qu'on utilise ensuite dans les pages.

| Pièce | Où elle est |
| --- | --- |
| la demande d'identifiant | `nginx/preprod/`, copié dans l'image nginx de préproduction ; le poste de développement ne le lit pas |
| la liste des personnes invitées | `access/invites`, sur la machine, hors image et hors git |

nginx relit la liste à chaque demande : un ajout ou un retrait compte tout de suite, sans reconstruire une image ni
relancer un conteneur. Si la liste manque ou ne peut pas être lue, le site refuse tout le monde.

Une fois la personne entrée, nginx garde son identifiant dans un cookie, effacé à la fermeture du navigateur. Sans lui,
Chrome oublierait l'identifiant chaque fois que l'application répond « pas connecté » (401), par exemple quand une
connexion de contributeur se renouvelle. Ce cookie est vérifié dans la liste à chaque demande, comme l'identifiant.

### 11.1 Ajouter, retirer, voir la liste

Les commandes se lancent dans le dossier de la préproduction (`~/randovango-preprod`). Un identifiant par personne, sans
son vrai nom (`jury1`, `testeur2`) : il est écrit dans le journal de nginx, avec l'adresse IP, à chaque page vue.

**Ajouter une personne.** Le script tire un mot de passe au hasard et affiche deux messages prêts à copier. Le mot de
passe n'est montré qu'une fois ; s'il est perdu, la même commande en donne un nouveau.
```bash
python3 invite.py jury1
```

**Retirer une personne** : sa prochaine demande est refusée, même si son navigateur avait gardé l'identifiant.
```bash
python3 invite.py --retirer jury1
```

**Voir qui est invité**, sans les mots de passe :
```bash
python3 invite.py --liste
```

### 11.2 Envoyer une invitation

- L'adresse et le nom d'utilisateur par mail, le mot de passe par un autre moyen (messagerie, téléphone) : un seul
  message lu par un autre ne suffit pas pour entrer.
- À chacun en privé, jamais dans un groupe.
- Le mot de passe d'invité n'ouvre que la porte du site. Celui du compte administratrice ne s'envoie jamais ; celui d'un
  compte contributeur de démonstration, seulement à la personne qui l'essaie.
- Retirer les testeurs à la fin des essais, et le jury après son passage.

La personne invitée n'a rien à installer : son navigateur demande le nom et le mot de passe à l'ouverture du site, et
propose de les enregistrer.

### 11.3 Quand le HTTPS est posé

Un identifiant envoyé en HTTP circule en clair. Le compose ne publie donc nginx que sur `127.0.0.1` : personne n'est
invité avant le HTTPS. En le posant, veiller à quatre choses :

- **Le port 80 redirige sans demander d'identifiant** : la réponse doit être `301`, jamais `401`. Sinon le navigateur
  enverrait le mot de passe en clair avant d'arriver en HTTPS.
- **Le certificat se renouvelle** : si nginx répond lui-même à l'autorité de certification, l'adresse
  `/.well-known/acme-challenge/` doit rester ouverte (`auth_request off`), et elle seule.
- **L'adresse du visiteur reste juste.** Avec un relais HTTPS devant nginx, tous les visiteurs auraient l'adresse du
  relais, donc un seul plafond pour tous ([plafonds](plafonds.md#ladresse-ip)). Le relais doit transmettre l'adresse du
  visiteur, et nginx ne la croire que de lui (`set_real_ip_from` avec l'adresse du relais, et `real_ip_header`).
- **Le port 80 du conteneur ne s'ouvre pas à Internet** tant qu'il sert le site en HTTP : le relais, sur la même machine,
  le joint par `127.0.0.1`.

À vérifier ensuite depuis un autre ordinateur : la première commande répond `301`, la seconde `401`.
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://ADRESSE_DU_SITE/duration
```
```bash
curl -s -o /dev/null -w "%{http_code}\n" https://ADRESSE_DU_SITE/duration
```
