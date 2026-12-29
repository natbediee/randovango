# Tests

| Dossier | Ce qu'on y met | Ce qu'il faut pour les lancer |
| --- | --- | --- |
| `unit/` | Une fonction ou un module testé seul : ni base, ni réseau, ni navigateur, ni appel à un modèle. | Rien : `pytest tests/unit` |
| `functional/` | Le comportement de l'application vu de l'extérieur, décrit en scénarios (pytest-bdd). | Rien : `pytest tests/functional` |
| `integration/` | Les routes que le site appelle, avec une vraie base MySQL : route, droits, SQL, réponse. On y trouve la liste des villes, le voyage entier d'un voyageur (`test_trip_routes.py`), l'étape 4, les pépites et la supervision. Aucun agent n'est appelé. | Une base MySQL jetable (voir plus bas) : `pytest tests/integration` |
| `evaluation/` | Le jeu d'évaluation de la chaîne des services : des cas réels et la réponse attendue (`cases.json`, `terrain.json`), avec la trace du passage de chacun. Ce sont des données, lues par `unit/agents/test_evaluation_data.py`. | Rien à lancer. Pour le reconstruire : `backend/agents/evaluation_set.py` |
| `functional/parcours_complet.py` | Le parcours à travers les écrans, dans un vrai navigateur. | Les conteneurs démarrés : `.venv/bin/python tests/functional/parcours_complet.py` |

Un scénario s'écrit en français dans `functional/features/*.feature`, et ses phrases sont reliées
au code dans le fichier `test_*.py` du même nom.

## Lancer les tests d'intégration

Ils vident les tables entre deux tests : ils ne parlent donc jamais à la base du projet (port 3306), mais à un autre
serveur MySQL, jetable, sur le port 3307. Ses données restent en mémoire et disparaissent quand on l'arrête.

```bash
docker run --rm -d --name mysql_tests_integration -e MYSQL_ROOT_PASSWORD=tests-integration -p 127.0.0.1:3307:3306 --tmpfs /var/lib/mysql mysql:9.7
.venv/bin/python -m pytest tests/integration
docker stop mysql_tests_integration
```

Les tables sont créées par le vrai script (`backend/db_init/db_randovango.py`). `pytest` sans dossier ne lance pas ces
tests : ils ont besoin de cette base. Au premier démarrage, MySQL met quelques secondes à répondre ; si les tests ne
peuvent pas s'y connecter, les relancer.

### Le voyage rejoué en entier

`test_trip_routes.py` compose le voyage d'un voyageur sans compte, en appelant les routes dans l'ordre du site : créer un
voyage de deux jours, choisir la rando, le spot et un service, changer de ville le deuxième jour, puis lire le
récapitulatif et le carnet. Si une étape échoue, le journal la nomme (« Le voyage s'est arrêté ici :
jour 2, étape 3 (spot) »).

Trois choses n'y sont pas vérifiées : les pages et leur JavaScript, le tracé des randos (rangé dans Mongo) et la mise en
page du PDF. `functional/parcours_complet.py` les parcourt, à la main.

## Quand les tests tournent sur GitHub

La CI (`.github/workflows/ci.yml`) lance les tests unitaires, fonctionnels et d'intégration à chaque PR, à chaque fusion
sur main et chaque nuit. GitHub peut lancer celle de la nuit avec plusieurs heures de retard. Dans l'onglet Actions,
elle porte la mention « Scheduled ».
