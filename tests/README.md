# Tests

| Dossier | Ce qu'on y met | Ce qu'il faut pour les lancer |
| --- | --- | --- |
| `unit/` | Une fonction ou un module testé seul : ni base, ni réseau, ni navigateur, ni appel à un modèle. | Rien : `pytest tests/unit` |
| `functional/` | Le comportement de l'application vu de l'extérieur, décrit en scénarios (pytest-bdd). | Rien : `pytest tests/functional` |
| `integration/` | Les routes que le site appelle pour les textes des agents (pépites, étape 4, supervision) et pour la liste des villes, avec une vraie base MySQL : route, droits, SQL, réponse. Aucun agent n'est appelé. | Une base MySQL jetable (voir plus bas) : `pytest tests/integration` |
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
