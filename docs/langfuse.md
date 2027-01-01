# Langfuse : relire les appels des agents

`llm_calls` garde le coût, les jetons et la durée de chaque appel d'agent, mais pas son contenu. Langfuse, installé
sur la machine (aucune donnée ne part chez un tiers), garde le reste : ce que l'agent a reçu, ce qu'il a répondu, et
l'enchaînement des appels d'un passage.

- **Un passage = une trace.** Son identifiant est le `passage_id` de `llm_calls`.
- **Un appel d'agent = une étape** (une « generation ») : consignes et question, réponse, modèle, jetons, coût,
  statut, et en métadonnées l'agent, l'étape (« zone 3 / 10 »), l'objet traité, les outils appelés, les recherches et
  les pages lues.
- **Le coût est celui de `llm_calls`**, recopié et non recalculé : le même chiffre des deux côtés. `llm_calls` reste
  la source du suivi des coûts et du budget.
- **Langfuse est facultatif.** Sans ses trois réglages dans le `.env`, ou s'il est arrêté, les agents tournent comme
  avant : l'envoi des traces se fait à part, et un échec ne laisse qu'un avertissement dans le journal.

Le branchement est à un seul endroit : `backend/agents/llm_service.py` (qui appelle `llm_trace.py`), pour les trois
moteurs. Aucun agent n'en sait rien.

## La mémoire qu'il faut

Mesurée avec `docker stats` sur le Mac de développement (Docker Desktop réglé à 12 Go) :

| Conteneurs | Au démarrage | En recevant des traces |
| --- | --- | --- |
| Langfuse : interface | 1,3 Go | 0,85 Go |
| Langfuse : worker | 0,9 Go | 0,9 Go |
| Langfuse : ClickHouse | 0,9 Go | 1,8 Go |
| Langfuse : PostgreSQL, MinIO, Redis | 0,2 Go | 0,25 Go |
| **Langfuse en tout** | **3,3 Go** | **3,8 Go** |
| Randovango (MySQL, Mongo, API, travailleur, front) | 1,0 à 1,5 Go | 1,0 à 1,5 Go |
| Un backend de branche en plus | 0,14 Go | 0,14 Go |

- **En local** : Docker Desktop doit avoir droit à 12 Go environ (Settings, Resources, Memory). Avec 7,7 Go, Langfuse
  et une branche en parallèle tenaient de justesse.
- **En préproduction** : Langfuse conseille une machine d'au moins 4 cœurs, 16 Go de mémoire et 100 Go de disque.
  Avec Randovango sur la même machine, 16 Go est le minimum raisonnable ; ClickHouse grossit avec le nombre de traces.

## Installer (une fois)

1. Démarrer Langfuse, depuis le dossier du projet :
   ```bash
   docker compose -f docker-compose.langfuse.yml up -d
   ```
   Il a son propre nom de projet (`randovango-langfuse`) : les conteneurs de Randovango ne sont pas touchés.
2. Ouvrir http://localhost:3100, créer un compte (il reste dans la base de Langfuse), une organisation et un projet.
3. Dans le projet : Settings, API Keys, Create new API key.
4. Ajouter au `.env` (voir `.env.example`) :
   ```
   LANGFUSE_PUBLIC_KEY=pk-lf-…
   LANGFUSE_SECRET_KEY=sk-lf-…
   LANGFUSE_BASE_URL=http://host.docker.internal:3100
   ```
   `host.docker.internal` est l'adresse du Mac vue depuis un conteneur : `localhost` ne marche pas ici, il désigne
   le conteneur lui-même.
5. Reconstruire l'image du backend (elle reçoit le paquet `langfuse`) et relancer l'API et le travailleur, **quand
   aucun passage ne tourne** (voir le guide d'exploitation) :
   ```bash
   docker compose build backend
   docker compose up -d backend passage_worker
   ```
   Le journal du travailleur dit alors « traces des appels envoyées à Langfuse » au premier appel d'agent.

Les ports 3100 (interface) et 9190 (exports) évitent 3000 et 9090, souvent pris par d'autres outils ;
`LANGFUSE_PORT` et `LANGFUSE_MINIO_PORT` les changent au besoin.

## Démarrer et arrêter

```bash
docker compose -f docker-compose.langfuse.yml up -d     # démarrer
docker compose -f docker-compose.langfuse.yml down      # arrêter (les traces restent dans les volumes)
```

## Ouvrir la trace d'un passage

1. Trouver l'identifiant du passage, par exemple les derniers passages des services :
   ```bash
   docker exec db_randovango sh -c 'mysql -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE" -e "SELECT passage_id, MIN(called_at) AS debut, COUNT(*) AS appels FROM llm_calls WHERE passage_id IS NOT NULL GROUP BY passage_id ORDER BY debut DESC LIMIT 5"'
   ```
2. Dans Langfuse : Tracing, Traces, puis chercher cet identifiant. La trace montre ses étapes dans l'ordre, avec la
   durée de chacune : on y voit l'étape qui coûte, les recherches refaites, l'appel où naît le doute.
3. Le filtre **Environment** sépare les traces de main (`dev`) de celles d'un backend de branche (`branche`).

## Comparer deux réglages

Langfuse range les comparaisons en **jeux de cas** (Datasets) et en **essais** (Experiments) :

1. Un jeu de cas : une commune par cas, par exemple `{"ville_id": 12, "nom": "Le Conquet"}` (Datasets, New dataset,
   puis Add item ; ou `create_dataset` et `create_dataset_item` depuis Python).
2. Un essai par réglage : un script lance le passage de chaque commune du jeu avec ce réglage.
   ```python
   from agents.llm_trace import langfuse_client

   dataset = langfuse_client().get_dataset("communes-de-test")
   dataset.run_experiment(name="reglage-sonnet", task=lancer_le_passage)  # task(item=…) lance le passage de item.input
   ```
   L'essai ouvre une trace par commune ; les étapes des agents s'y rangent d'elles-mêmes, et gardent leur
   `passage_id` dans leurs métadonnées.
3. Dans Langfuse : Datasets, le jeu, onglet des essais : on coche deux essais pour les comparer cas par cas (réponses,
   coût, durée).

## Exporter les traces

- **Depuis l'interface** : Tracing, Traces (ou Observations), filtrer, puis Export (CSV ou JSON). Le fichier est
  préparé dans MinIO, puis téléchargé par le navigateur.
- **Par l'API**, pour une analyse en Python : les étapes d'une trace, au format JSON.
  ```python
  from agents.llm_trace import langfuse_client

  steps = langfuse_client().api.observations.get_many(trace_id="<passage_id>", fields="core,basic,io,usage,metadata")
  ```
  La même chose en ligne de commande, avec les deux clés : `curl -u "<public>:<secret>"
  "http://localhost:3100/api/public/v2/observations?traceId=<passage_id>&fields=core,basic,io,usage,metadata"`.

## En préproduction

Chaque mot de passe interne de Langfuse reçoit une valeur secrète dans le `.env` (liste commentée dans
`.env.example`, `openssl rand -hex 32` pour la clé de chiffrement) : les valeurs par défaut du fichier compose ne
valent que pour une machine dont aucun port n'est ouvert vers l'extérieur.
