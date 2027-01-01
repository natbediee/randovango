# Plan de tests de l'agent des services

L'agent évalué est la **chaîne des services** : elle cherche sur le web les restaurants, commerces, supermarchés et
laveries d'une commune, avec une preuve pour chacun ([architecture des agents](architecture_agents.md)). Elle
n'apprend pas sur des données : son « entraînement » est son **réglage versionné**, c'est-à-dire ses consignes (le
numéro `prompt_version` de chaque catégorie), son modèle et son effort (`backend/agents/llm_config.py`). Tester
l'agent, c'est donc vérifier trois choses :

1. le **code** qui prépare ses demandes et contrôle ses réponses fait ce qu'il doit ;
2. le **jeu d'évaluation**, des cas réels tranchés par un humain, est sain ;
3. sur ce jeu, l'agent donne la bonne réponse **assez souvent**, et un changement de règle, de consignes ou de modèle
   ne le fait pas reculer.

Aucun test de la CI n'appelle de modèle : tout tourne sur des réponses simulées ou déjà payées. Seule l'évaluation
réelle appelle les vrais agents. Elle est payante et se lance à la main, sur une seule commune.

## La stratégie

| Niveau | Ce qu'on vérifie | Comment | Où |
| --- | --- | --- | --- |
| Règles du code | Chaque étape de la chaîne seule : le message envoyé, le registre lu, les pages contrôlées, les doublons, la preuve, ce qui part en relecture, ce qui est écrit en base | Un moteur simulé rend des réponses écrites dans le test, avec une fausse base | `tests/unit/agents/test_find_*.py`, `test_analyze_*.py`, `tests/unit/services/test_service_store.py` |
| Jeu de données | Le format du jeu, ses champs obligatoires, l'absence de doublon, la répartition des cas, l'absence de donnée personnelle | Lecture des fichiers du jeu | `tests/unit/agents/test_evaluation_data.py` |
| Préparation | Pour chaque passage du jeu, ce que l'agent reçoit : le message, le registre sans positions, les zones d'une grande ville | Le message est construit sans être envoyé | `tests/unit/agents/test_evaluation_preparation.py` |
| Évaluation hors ligne | L'accord avec la décision humaine, les lieux montrés à tort, les faux « Vérifié », les oublis, les doutes | Les règles d'aujourd'hui rejouées sur les traces des passages déjà payés | `tests/unit/agents/test_evaluation_offline.py` |
| Évaluation réelle | Les mêmes mesures, avec les vrais agents : la seule qui juge des consignes ou un modèle changés | `python -m agents.evaluate_services --reel`, à la demande | hors CI |
| Construction du jeu | L'outil qui tire les cas des décisions et des traces | Petites traces inventées, faux curseur MySQL | `tests/unit/agents/test_evaluation_set.py` |

Les autres chaînes d'agents (spots, pépites, liens) ont leurs propres tests dans `tests/unit/agents/`, sur le même
principe du moteur simulé. Elles ne sont pas dans ce jeu d'évaluation.

## Les cas testés

### Les règles du code (environ 300 tests)

| Partie visée | Exemples de cas |
| --- | --- |
| Le lancement d'un passage | Toutes les catégories sous un même identifiant, une commune demandée deux fois cherchée une fois, l'essai qui n'écrit rien, le verrou d'un seul lancement à la fois |
| Le registre et les zones | Une grande ville cherchée par zones, chaque zone limitée à ses lignes proches, un registre illisible qui arrête tout avant de payer |
| Le contrôle des pages | Un site exclu refusé, une citation absente de la page qui ne ferme rien, un annuaire qui ne prouve pas l'existence |
| La preuve | Le registre au même nom qui suffit, un lot de preuves trop lent relancé lieu par lieu, un lieu resté sans réponse qui part en relecture |
| Les doublons | Deux noms à la même adresse rapprochés, deux adresses jamais fusionnées, le doute envoyé en supervision |
| L'écriture | Le badge « Vérifié », la saison gardée seulement si la phrase est retrouvée, une décision humaine qui prime sur un nouveau passage |
| Le coût | Chaque appel mesuré et rangé sous son passage, le prix des modèles, le budget qui arrête une grande ville entre deux zones |

### Le jeu d'évaluation

Le jeu est rangé dans `tests/evaluation/` :

- `terrain.json` : les **cas terrain**, écrits à la main. Ce sont des lieux du Conquet et de Plougonvelin connus sur
  place, chacun avec la réponse attendue et sa raison : Ar Dagenta, Les Boucaniers, La Corniche, Café Konk, Riboul,
  La Balise (saisonnière) et Lagadec sont à montrer ; Sainte-Barbe (l'hôtel de La Corniche) et La Vinotière (pas un
  restaurant) sont à cacher.
- `cases.json` : tous les cas, terrain compris, construits par l'outil. Chaque cas donne sa catégorie, sa commune,
  la trace du passage qui l'a vu, la version des consignes de ce passage, la réponse attendue (« visible » et, si on
  la connaît, « saisonnier ») et sa source : la raison d'un cas terrain, ou les numéros des décisions de la
  supervision.
- `traces/` : la trace de chaque passage utilisé, allégée des réponses brutes des recherches, que le rejeu ne lit pas.

Les cas de la supervision viennent des services trouvés par la chaîne et tranchés **par un humain**. « Retirer »
veut dire que le lieu ne devait pas être montré. « Valider », « garder », ou corriger un nom ou un lien, veut dire
qu'il devait l'être. « Valider la saison » ou « pas saisonnier » donne la saison. Pour un même lieu, la dernière
décision l'emporte. Les décisions prises par une règle sont écartées, de même que les fusions avec un lieu d'une
autre source : elles ne jugent pas la chaîne. Un cas terrain l'emporte toujours sur une décision. Le jeu ne garde ni
l'auteur des décisions ni ses notes.

Au 29 novembre 2026, le jeu compte **29 cas** : 9 cas terrain et 20 cas de la supervision ; 13 commerces et
16 restaurants ; 23 services à montrer et 6 à cacher. Il grandit avec chaque décision prise en supervision : il
suffit de le reconstruire.

## Les mesures et le seuil de validation

Chaque cas reçoit un résultat, avec les règles qui décident de l'écriture en base :

| Résultat | Ce qu'il veut dire |
| --- | --- |
| montré | une page acceptée ou le registre à son nom, sans relecture : le voyageur le voit |
| relecture | la chaîne n'a pas tranché, un humain le relira |
| à prouver | au rejeu, les règles d'aujourd'hui demanderaient une recherche de preuve, donc un appel payant |
| absent | la chaîne ne l'a pas rendu, ou l'a rendu sans aucune preuve, ou il est liquidé au registre |

| Mesure | Définition | Mesuré le 29 novembre 2026 | Seuil |
| --- | --- | --- | --- |
| Accord | part des cas montrés ou cachés comme l'humain l'attendait | 76 % | au moins 75 % |
| Montrés à tort | lieux montrés qui ne devaient pas l'être | 1 (Aux Vieux Gréements) | 1 au plus |
| Faux « Vérifié » | parmi eux, ceux qui portaient le badge « Vérifié » | 1 | 1 au plus |
| Oublis | lieux à montrer que la chaîne a perdus | 1 (La Balise) | suivi, sans seuil |
| Doutes | part des cas laissés à un humain | 17 % | suivi : la relecture doit rester entre 10 et 20 % |
| Saison | lieux montrés dont la saison est juste | 1 sur 3 | suivi, sans seuil |

Le seuil interdit de faire pire que la mesure de départ : sous lui, `test_the_chain_holds_its_validation_threshold`
échoue, et la CI avec lui. Quand une correction fait mieux, on relève le seuil
(`MIN_AGREEMENT`, `MAX_WRONGLY_SHOWN` et `MAX_FALSE_VERIFIED` dans `backend/agents/evaluate_services.py`).

Le rejeu hors ligne juge les **règles du code** sur des réponses déjà payées : il ne dit rien de consignes ou d'un
modèle changés. Pour eux, il faut l'évaluation réelle.

## La couverture

Elle se mesure avec `pytest-cov`, sur tout le backend :

| Module | Visée | Obtenue le 29 novembre 2026 |
| --- | --- | --- |
| `agents/service_chain.py` (la chaîne commune) | 95 % | 99 % |
| `services/service_store.py` (l'écriture des services) | 90 % | 95 % |
| `agents/find_services.py`, `find_restaurants.py`, `find_commerces.py`, `find_supermarches.py`, `find_laveries.py` | 90 % | 92 à 100 % |
| `agents/evaluation_set.py`, `agents/evaluate_services.py` (le jeu et l'évaluation) | 80 % | 83 et 84 % |
| Tout le backend | 75 % | 76 % |

Ce qui reste hors couverture dans les modules de l'évaluation, ce sont les lignes qui lisent la vraie base et les
vrais fichiers de passage (`main`, `read_traces`) : elles ne tournent que dans le conteneur.

## Installation de l'environnement de test

Il faut Python 3.12. Les tests n'ont besoin ni de Docker, ni de base, ni de `.env` :

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements.dev.txt
```

## Lancer les tests

```bash
.venv/bin/ruff check backend frontend tests scripts
.venv/bin/pytest tests/unit tests/functional
```

Seulement l'agent des services et son évaluation :

```bash
.venv/bin/pytest tests/unit/agents/test_evaluation_data.py tests/unit/agents/test_evaluation_preparation.py tests/unit/agents/test_evaluation_offline.py
```

Les mesures du rejeu s'affichent avec `-s` :

```bash
.venv/bin/pytest tests/unit/agents/test_evaluation_offline.py -s -k threshold
```

La CI (`.github/workflows/ci.yml`) lance ruff, puis les tests unitaires, fonctionnels et d'intégration, à chaque PR,
à chaque fusion dans main et chaque nuit. Sa tâche `Agent des services` reprend le jeu, les tests de l'agent et
l'évaluation comme des étapes à part : sous le seuil, aucune image n'est publiée ([la chaîne de livraison de l'agent](livraison.md#10-la-chaîne-de-livraison-de-lagent-des-services)).

## Calculer la couverture

```bash
.venv/bin/pytest tests/unit tests/functional --cov=backend --cov-report=term-missing
```

La colonne `Missing` donne les lignes qu'aucun test n'a fait tourner. La CI affiche le même tableau dans son journal.

## Reconstruire le jeu d'évaluation

L'outil lit la base et les traces des passages : il tourne donc dans le conteneur du backend. Il n'appelle aucun
agent.

```bash
docker cp tests/evaluation/terrain.json fastapi_backend:/tmp/terrain.json
docker exec fastapi_backend sh -c "rm -rf /tmp/evaluation && python -m agents.evaluation_set --terrain /tmp/terrain.json --sortie /tmp/evaluation"
rm -r tests/evaluation/traces
docker cp fastapi_backend:/tmp/evaluation/. tests/evaluation/
```

Une ligne finale donne le nombre de cas et les lieux qu'aucun passage n'a vus. Ensuite, on relance les tests : un jeu
qui a grandi peut changer les mesures, et donc le seuil à tenir.

## L'évaluation réelle, payante

Elle cherche à nouveau, avec les vrais agents, une commune du jeu (le nom de son passage), puis note les réponses
comme le rejeu. Sans `--oui`, elle annonce seulement le coût estimé, d'après la moyenne des passages des 30 derniers
jours, et ne paie rien :

```bash
docker cp tests/evaluation/. fastapi_backend:/tmp/evaluation/
docker exec fastapi_backend python -m agents.evaluate_services --reel --commune Plougonvelin
docker exec fastapi_backend python -m agents.evaluate_services --reel --commune Plougonvelin --oui
```

Rien n'est écrit en base, sauf la mesure des appels dans `llm_calls` ; la trace du passage s'écrit dans `logs/`
comme pour tout passage. Le résultat est gardé dans
`logs/evaluation/`, avec la version des consignes et le modèle de chaque agent : deux réglages se comparent ainsi
sur les mêmes cas. Le rejeu hors ligne s'y range aussi quand on le lance depuis le conteneur :

```bash
docker exec fastapi_backend python -m agents.evaluate_services
```
