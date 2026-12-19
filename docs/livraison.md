# Livrer Randovango sur une autre machine

| | |
| --- | --- |
| **Objet** | Installer une version de Randovango sur une machine qui n'est pas le poste de développement, puis la mettre à jour |
| **Quand l'utiliser** | Pour la préproduction, sur le serveur de l'hébergeur ; pour répéter la livraison sur un autre ordinateur |
| **Ce qui est livré** | Trois images publiées par la chaîne, un fichier compose, un `.env` propre à la machine |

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

Aucun secret n'est dans les images ni dans git : ils sont tous dans le `.env` de la machine.

Ce que le compose de préproduction change par rapport au poste de développement :

| | Poste de développement (`docker-compose.yml`) | Préproduction (`docker-compose.preprod.yml`) |
| --- | --- | --- |
| Images | construites sur le poste | téléchargées, publiées par la chaîne |
| Code | dossier `backend/` branché, `--reload` | dans l'image, aucun rechargement automatique |
| Front | serveur de développement de Flask | gunicorn |
| Ports publiés | nginx (80) ; API (8000), MySQL, Mongo et Adminer sur `127.0.0.1` seulement, joignables depuis la machine elle-même | nginx seulement |
| Création des bases au démarrage | oui (`ENV=dev`) | non (`ENV=preprod`) : elles viennent d'un dump |
| Cookie de connexion | HTTP accepté (`COOKIE_SECURE=0`) | HTTPS seulement (`COOKIE_SECURE=1`) |
| Passages des agents | conteneur `passage_worker` | conteneur `passage_worker`, de la même façon |

## 2. Avant de commencer

Sur la machine :
- Docker et son extension compose (`docker compose version` répond) ;
- environ 10 Go libres (images et bases).
- un processeur Intel ou AMD (`uname -m` répond `x86_64`) : les images sont construites pour lui seulement.
  C'est le cas de la plupart des serveurs loués ; à vérifier au choix de l'offre, car certaines sont en ARM.
  Sur un Mac à puce Apple (`arm64`), Docker Desktop les fait tourner en émulation, plus lentement : avant
  l'étape 4, `export DOCKER_DEFAULT_PLATFORM=linux/amd64`.

Depuis le poste de développement :
- le fichier `docker-compose.preprod.yml` et le modèle `.env.preprod.example`, pris à la version livrée ;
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
`docker-compose.preprod.yml`, `.env.preprod.example`, `mysql.sql` et `mongo.archive.gz`.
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

**3.3 Donner la version aux commandes de ce terminal**, pour ne pas la répéter :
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
`.env`. Seulement à la première installation.
```bash
docker compose run --rm --no-deps passage_worker python db_init/db_users.py
```

**5.5 Effacer les dumps** de la machine, puis du poste de développement (`~/randovango-preprod-dump`) :
```bash
rm mysql.sql mongo.archive.gz
```

## 6. Démarrer l'application et la contrôler

**6.1 Démarrer tout :**
```bash
docker compose up -d
```

**6.2 Seul nginx a un port publié.** Dans la colonne `PORTS`, seul nginx montre `0.0.0.0:80->80/tcp` ; l'API, MySQL
et Mongo ne montrent que leur port interne.
```bash
docker compose ps
```
Depuis un autre ordinateur du réseau, l'API ne répond pas en direct (« connection refused »), le site répond :
```bash
curl -m 5 http://ADRESSE_DE_LA_MACHINE:8000/docs
```
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://ADRESSE_DE_LA_MACHINE/duration
```

**6.3 Rien n'a été créé au démarrage**, et les passages tournent dans leur conteneur :
```bash
docker compose logs backend | grep -E "INIT|file des passages"
```
*Résultat attendu* : « auto-init des bases désactivée » et « file des passages non lancée sur cette API ».
```bash
docker compose logs passage_worker | grep "travailleur"
```

**6.4 Le parcours complet**, dans Firefox ou Chrome, sur la machine elle-même : http://localhost. Le cookie de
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
| `indiquer la version à livrer` | `VERSION` n'est pas donnée | étape 3.3 |
| `manifest unknown` au téléchargement | cette version n'a pas été publiée | vérifier les versions dans les « Packages » du dépôt GitHub |
| `no matching manifest for linux/arm64` au téléchargement | processeur ARM (Mac à puce Apple, serveur ARM) | section 2 : `export DOCKER_DEFAULT_PLATFORM=linux/amd64`, puis reprendre l'étape 4.1 |
| L'API redémarre en boucle, `JWT_SECRET` dans son journal | secret vide ou trop court | étape 3.2, puis `docker compose up -d` |
| `Access denied` en 5.1 ou 5.2 | `.env` changé après le premier démarrage des bases | sur une machine neuve seulement, `docker compose down -v` efface les bases, puis reprendre à 4.2 (**jamais sur une machine qui a de vraies données**) |
| La connexion ne tient pas (retour à la page de connexion) | site ouvert en HTTP ailleurs que sur `localhost`, ou dans Safari | étape 6.4 |
| `Table ... doesn't exist` dans le journal du travailleur | dump pas encore rechargé | étapes 5.1 à 5.3, puis `docker compose restart passage_worker` |

## 9. La chaîne qui construit et publie les images

### 9.1 Ce qu'elle fait

La chaîne (`.github/workflows/ci.yml`) tourne sur GitHub. Ses tâches, dans l'ordre :

| Tâche | Ce qu'elle fait | Quand elle tourne |
| --- | --- | --- |
| `Lint and Unit Tests` | ruff, tests unitaires, fonctionnels et d'intégration, seuil de couverture (9.5) | toujours |
| `Image backend`, `Image frontend`, `Image nginx` | construit chaque image, après des tests verts ; la publie sauf pour une PR | PR, fusion sur main, version, lancement à la main |
| `Note de version` | écrit la note de version : les PR fusionnées depuis la version précédente | version seulement |

| Déclencheur | Pourquoi | Étiquettes des images publiées |
| --- | --- | --- |
| une PR | vérifier que les images se construisent encore, avant la fusion | aucune : rien n'est publié |
| une fusion sur main | avoir toujours une image du dernier code testé, pour un essai | `main`, `sha-<commit>` |
| une étiquette de version `vX.Y.Z` | livrer une version connue, qu'on retrouve et qu'on peut remettre | `X.Y.Z`, `latest`, `sha-<commit>` |
| une étiquette de version d'essai `vX.Y.Z-rc.N` | essayer une livraison avant de fusionner, depuis une branche | `X.Y.Z-rc.N`, `sha-<commit>` |
| un lancement à la main (onglet Actions, « Run workflow ») | republier sans rien changer, par exemple après un échec du registre | `main`, `sha-<commit>` |
| chaque nuit | les tests seulement | aucune |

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

La tâche `Lint and Unit Tests` échoue, et aucune image n'est construite, dès qu'une de ces vérifications échoue :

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

Les failles de sécurité connues se règlent dans le site : « Settings », « Code security », puis activer
« Dependabot alerts » et « Dependabot security updates ». Une faille arrive alors dans sa propre PR, sans attendre
le lundi.
