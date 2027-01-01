# Architecture des agents et de la file des passages

Les agents de Randovango travaillent en chaînes, une ville à la fois : la chaîne des services cherche sur le web
les restaurants, commerces, supermarchés et laveries, avec une preuve pour chacun ; celle des spots harmonise,
date et vérifie les spots de la source des spots ; celle des pépites prépare les idées de Vany. Chaque chaîne
passe par la file des passages, qu'elle soit demandée par l'envoi d'une rando ou par l'administratrice depuis la
supervision. Les schémas suivent la chaîne des services ; les autres suivent le même chemin.

Le principe, pour tous les agents : **l'agent propose, le code contrôle, l'humain tranche.**

## Les schémas

### 1. D'où viennent les passages

Trois entrées remplissent la même file. Les demandes faites depuis le front par un compte admin (origines
`supervision` et `ajout`) sont prioritaires ; l'envoi en masse et les randos des contributeurs gardent l'ordre
d'envoi (origine `etl`).

```mermaid
flowchart LR
    ADD["Rando envoyée<br/>depuis la page d'ajout"] --> ETL["ETL de la rando<br/>lecture, chargement,<br/>météo"]
    BULK["Envoi en masse<br/>fichiers déposés dans<br/>le dossier d'attente,<br/>traités un à un en fond"] --> ETL
    ETL -- "nouvelle commune" --> ASK["Chaînes de la commune<br/>seulement ce qui n'a<br/>jamais été fait"]
    ASK --> FILE[["File des passages"]]
    ADMIN["Administratrice<br/>supervision : lancer,<br/>reprendre"] --> FILE
```

### 2. Le principe de la file

Chaque étape a sa propre file : elle prend une ville à la fois, les demandes prioritaires d'abord, puis dans l'ordre
d'envoi. Elle n'attend jamais les étapes qui viennent après elle.

```mermaid
flowchart TD
    ENV["Envoi de randos : villes dans l'ordre d'arrivée"]

    subgraph GRATUIT["Étapes gratuites : elles enchaînent les villes sans attendre la suite"]
        OSM["OSM et Wikidata : seul appel Overpass, une ville à la fois"]
        CARB["Carburants (fichier de l'État et stations OSM déjà chargées)"]
        FIN["FINESS (pharmacies)"]
        SRC["Lecture de la source des spots, un navigateur à la fois"]
    end

    subgraph PAYANT["Étapes payantes : elles attendent le quota ou le budget sans échouer"]
        HAR["Harmonisation des spots"] --> OUV["Lecture des ouvertures"] --> VER["Vérification des spots"]
        PEP["Pépites de la ville"]
        SER["Services : restaurants, commerces, supermarchés, laveries"]
    end

    ENV --> OSM
    ENV --> SRC
    OSM -->|"ville N prête"| CARB
    OSM -->|"ville N prête"| FIN
    OSM -->|"ville N prête"| PEP
    OSM -->|"ville N prête"| SER
    SRC -->|"ville N prête"| HAR
    SRC -->|"ville N prête"| SER

    OSM -.->|"N fini : prend N+1"| OSM
    SRC -.->|"N fini : prend N+1"| SRC
    CARB -.->|"N fini : prend N+1 si prête"| CARB
    FIN -.->|"N fini : prend N+1 si prête"| FIN
    PEP -.->|"N fini : prend N+1 si prête"| PEP
    SER -.->|"N fini : prend N+1 si prête"| SER
    HAR -.->|"N fini : prend N+1 si prête"| HAR
```

Les flèches pointillées : chaque étape, dès qu'elle a fini la ville N, prend la ville N+1 si celle-ci est prête pour
elle. Les étapes de tête (OSM, source des spots) n'attendent personne ; les autres attendent seulement que leur étape
d'avant ait fini cette ville-là. Les services en attendent deux : OSM et la lecture de la source des spots, pour
qu'une grande ville soit cherchée autour de ses spots (`services/passage_steps.py`).

Exemple dans le temps, trois villes envoyées ensemble (durées inventées, FINESS omis) :

```mermaid
gantt
    title Trois villes envoyées ensemble
    dateFormat HH:mm
    axisFormat %H:%M
    section OSM (Overpass)
    Ville 1 :o1, 00:00, 5m
    Ville 2 :o2, after o1, 5m
    Ville 3 :o3, after o2, 5m
    section Carburants
    Ville 1 :c1, after o1, 2m
    Ville 2 :c2, after o2, 2m
    Ville 3 :c3, after o3, 2m
    section Pépites (payant)
    Ville 1 :p1, after o1, 15m
    Ville 2 :p2, after p1, 15m
    Ville 3 :p3, after p2, 15m
    section Services (payant)
    Ville 1 :s1, after o1, 20m
    Ville 2 :s2, after s1, 20m
    Ville 3 :s3, after s2, 20m
    section Source des spots
    Ville 1 :r1, 00:00, 4m
    Ville 2 :r2, after r1, 4m
    Ville 3 :r3, after r2, 4m
    section Agents des spots (payant)
    Ville 1 :a1, after r1, 12m
    Ville 2 :a2, after a1, 12m
    Ville 3 :a3, after a2, 12m
```

OSM a fini les trois villes en un quart d'heure, pendant que les pépites et les services de la ville 1 tournent
encore : les étapes payantes prennent la ville suivante à leur rythme.

### 3. La chaîne des services, étape par étape

Pour chaque catégorie (restaurants, commerces, supermarchés, laveries), les agents et le code se relaient :
l'agent propose, le code contrôle, et ce qui reste douteux part en supervision, où l'humain tranche.

```mermaid
flowchart TB
    S1["1. Recherches en parallèle<br/>agent find_…"] --> S2["2. Contrôle des pages<br/>par le code"]
    S2 --> S3["3. Relecture de chaque lieu<br/>agent analyze_…"]
    S3 --> S4["4. Preuves par petits lots<br/>agent prove_…"]
    S4 --> S5["5. Contrôle des détails<br/>et lecture du registre, par le code"]
    S5 --> STORE["6. Enregistrement<br/>met à jour un service existant,<br/>n'en crée jamais un en double"]
    S3 -- "doute" --> SUP["Supervision<br/>l'humain tranche"]
    S5 -- "doute" --> SUP

    classDef agent fill:#E3EEF8,stroke:#2F6496,color:#22424B
    classDef code fill:#F0EEE3,stroke:#8A877A,color:#22424B
    class S1,S3,S4 agent
    class S2,S5,STORE code
```

En bleu, ce que fait un agent ; en gris, ce que fait le code.

### 4. Ce que chaque passage laisse derrière lui

```mermaid
flowchart TB
    RUN["Un passage"] --> PASS[("passages, passage_parts<br/>la demande, l'état,<br/>la raison d'un échec")]
    RUN --> CALLS[("llm_calls<br/>tokens, durée et coût<br/>de chaque appel")]
    RUN --> SERV[("Services<br/>ce que voit le voyageur")]
    RUN --> ITEMS[("passage_items<br/>ce que le passage a<br/>ajouté ou modifié")]
    RUN --> TRACE["Carnet de bord JSON<br/>reprise et rejeu<br/>sans repayer"]
```

L'onglet Agents de la supervision lit ces traces (`GET /api/supervision/agents/passages`) pour montrer l'état d'un
passage, ce que chaque étape a apporté et ce qu'il a coûté, pour toutes les chaînes. Il compte aussi les notes que
l'administratrice donne aux propositions des agents (`GET /api/supervision/agents/ratings`).

**Le socle commun.** Tous les agents appellent le modèle de langage par un seul fichier, `agents/llm_service.py`,
et `agents/llm_config.py` dit quel modèle sert à chaque agent : changer de fournisseur ne touche à aucun agent. Un
nouveau fournisseur demande une classe dans le premier, son nom dans le second, son tarif dans `agents/llm_prices.py`,
et sa place parmi les dépenses réelles (`services/llm_calls_service.py`, `services/agent_settings_store.py`).

## Ce qu'il faut retenir

- **Lancer.** `POST /api/supervision/passages` reçoit la chaîne, la ville et les catégories
  (`{"chaine": "services", "ville_id": 12, "categories": ["restaurants"]}`). La demande est écrite dans `passages`, puis
  elle entre dans la file de son étape et part à son tour : la route répond tout de suite, une grande ville pouvant
  prendre des heures.
  C'est toujours une vraie mise à jour : l'essai et le rejeu restent des outils de la ligne de commande
  (`python -m agents.find_services --essai`, `--rejouer`).
- **Un seul passage à la fois par étape.** Deux passages des services en même temps créeraient le même service deux
  fois. Un verrou tenu par MySQL l'empêche, pour l'API comme pour la ligne de commande. Un lancement qui redemande une
  catégorie déjà à venir, en attente ou en cours sur la même ville est refusé (409), avec un message qui nomme ces
  catégories et leur état en français ; les autres catégories de la chaîne, ou une autre ville, attendent leur tour
  dans la file.
- **Suivre.** L'état vient de deux tables : `passages` et `passage_parts` disent ce qui a été demandé et où en est
  chaque catégorie ; `llm_calls` donne le coût et l'étape de chaque appel d'agent, sous le même identifiant de passage.
  Pour une reprise, les étapes payées par le passage repris donnent, catégorie par catégorie, ce qu'elle a gardé
  (étapes qu'elle n'a pas rappelées) et ce qu'elle a refait (étapes payées deux fois), avec leur coût.
- **Attendre le fournisseur.** Si le quota des agents est atteint, ou s'ils reçoivent trop d'appels à la fois, la
  catégorie en cours n'échoue pas. Le service d'accès au modèle (`agents/llm_service.py`), seul à connaître le
  fournisseur, en fait une limite neutre avec son heure de retour ; le passage retourne en file, et les étapes payantes
  attendent cette heure (`services/agents_pause.py`). Elles repartent seules, sans repayer ce qui est fait.
- **Échouer et reprendre.** Une autre erreur (délai dépassé, crédit de l'API épuisé) fait passer la catégorie en
  échec avec une raison lisible, et le passage s'arrête. Les catégories finies restent enregistrées. La reprise
  (`POST /api/supervision/passages/ID/resume`) ne refait que les catégories non finies. Dans la catégorie
  interrompue, elle ne repaie pas non plus ce qui était fini : le fichier JSON du passage est écrit après chaque
  recherche, chaque analyse et chaque lot de preuves, même si le serveur s'arrête net ensuite, et la reprise y relit
  les zones finies d'une grande ville, puis les recherches, l'analyse et les lots de preuves déjà payés. Elle est
  acceptée même quand la même étape tourne sur une autre ville.
  La reprise est un nouveau passage : dans l'échec, les catégories jamais commencées passent à « reprise », avec le
  lien vers le passage qui les refait (`refaite_par`) ; une catégorie « à faire » veut donc toujours dire qu'il reste
  du travail. Les passages repris avant cette règle sont rattrapés au démarrage de la file.
- **Une chaîne en paramètre.** Les chaînes (`CHAINS` dans `passage_service.py`) se lancent toutes par les mêmes
  routes : services, spots, pépites, et les chaînes gratuites de l'ajout d'une ville (OSM, carburants, FINESS).
- **Ce qu'un passage a trouvé.** Chaque service, spot ou pépite qu'un passage ajoute ou modifie est noté dans
  `passage_items`, avec la partie qui l'a écrit. `GET /api/supervision/passages/ID` donne la liste de ses trouvailles ;
  la liste des passages, filtrée sur un objet, dit quel passage a apporté une information. Un lancement en ligne de
  commande ou une action d'un voyageur y figure aussi, sous son identifiant, sans ligne dans `passages`.
- **Une écriture à la fois.** Les étapes de la file écrivent chacune à son tour : avant d'écrire, une étape demande à
  MySQL un verrou nommé commun à toutes (`randovango_ecriture_file`), et la suivante attend que la première ait fini,
  dix minutes au plus. Les sites extérieurs (positions, communes) s'interrogent avant de prendre ce verrou, pas pendant.
  Les pépites, qu'un voyageur attend, ne patientent que dix secondes, puis s'enregistrent sans lui : leur recherche est
  déjà payée. Si MySQL annule malgré tout une écriture pour interblocage, elle est refaite, trois fois au
  plus ; le passage n'échoue plus pour cela. Les écritures du journal des passages passent sous le même verrou.
- **Les mesures.** `llm_calls` garde chaque appel, réussi ou non : son coût en dollars, sa durée, ses tokens,
  ses recherches web et ses pages lues, son passage et son étape. Avec le programme `claude`, chercher et lire une
  page sont des outils de l'agent (WebSearch, WebFetch) : les deux nombres se comptent sur ses outils appelés. C'est
  la source du suivi des coûts dans la supervision ; le bilan par agent se lit aussi en ligne de commande
  (`python -m services.llm_calls_service agent`, depuis `backend/`).
  Le contenu de chaque appel (consignes, réponse) et l'enchaînement d'un passage se relisent dans Langfuse
  ([langfuse.md](langfuse.md)), facultatif.

## La file des passages

Une ville ajoutée par l'envoi d'une rando demande ses chaînes à la file (`services/passage_queue.py`). Chaque étape
(`services/passage_steps.py`) a sa propre file et son propre fil de fond : elle prend une ville à la fois, dans l'ordre
d'envoi, et n'attend jamais les étapes qui viennent après elle.

Le passage des services d'une ville nouvelle dépend du réglage « services après l'ETL » (`services_apres_etl` dans
`PUT /api/supervision/passages/settings`, actif par défaut). Actif, le passage entre en file comme les autres. Coupé,
il est créé « en attente » (`services/passage_service.py`) : il ne part pas seul, la ville figure dans les villes en
attente de la supervision, et l'administratrice le lance quand elle le décide. Les autres chaînes de la ville ne
dépendent pas de ce réglage.

| Étape | Elle attend, pour la ville | Payante |
|---|---|---|
| OSM et Wikidata (seul appel à Overpass) | rien | non |
| Lecture de la source des spots (un navigateur à la fois) | rien | non |
| Carburants, pharmacies FINESS | OSM et Wikidata | non |
| Pépites de la ville, services | OSM et Wikidata | oui |
| Agents des spots : harmonisation, puis ouvertures, puis vérification | la lecture de la source | oui |

- Une demande faite depuis le front avec un compte admin passe devant les envois en masse de l'ETL dans son étape :
  une demande ou une reprise depuis la supervision (origine `supervision`), une rando envoyée par un compte admin
  depuis la page d'ajout (origine `ajout`). Elle ne coupe pas le passage en cours : elle part juste après lui. Entre
  deux demandes admin, l'ordre d'envoi est gardé ; le budget et le quota s'appliquent comme aux autres. Une rando d'un
  compte contributeur, le dossier d'attente et les reprises faites seules par la file gardent l'origine `etl` et
  l'ordre d'envoi. La supervision le montre dans le champ `prioritaire` de chaque passage.
- Une ville pas prête pour une étape (son OSM pas fini, ou en échec) est sautée : l'étape prend la suivante, et
  seule cette ville attend.
- Quand le quota ou le budget des agents est atteint, seules les étapes payantes attendent ; les étapes
  gratuites continuent. Au retour, elles repartent de la ville la plus ancienne.
- Une partie gratuite en échec (OSM, carburants, FINESS, ou la lecture de la source des spots) est reprise seule un
  quart d'heure plus tard, deux fois au plus, sauf si la même chaîne est déjà en file ou en cours sur la ville, ou si
  cette partie a été refaite depuis. Seuls les échecs des envois de l'ETL sont repris ainsi, sauf FINESS, repris
  aussi quand le passage vient de la supervision ou de l'ajout d'une rando : son échec ne vient que d'une panne de
  data.gouv.fr. Un échec sur une partie payante attend toujours l'administratrice. Un échec vieux de plus de
  24 heures n'est plus repris seul (`AUTO_RESUME_HOURS` dans `services/passage_queue.py`) : l'administratrice a pu
  décider entre-temps, et c'est à elle de le relancer.
- Wikidata est lu dans l'étape OSM, juste après OpenStreetMap. S'il refuse la demande ou ne répond pas, l'étape finit
  quand même et les suivantes partent : la supervision le dit à côté des lieux chargés (« 40 lieux chargés, mais
  Wikidata a refusé la demande (erreur 403). »), et l'administratrice peut relancer OSM plus tard.
- Un passage resté « en cours » alors que plus rien ne le fait tourner (serveur redémarré, programme arrêté) est
  marqué « interrompu » par la file elle-même, au tour suivant, puis repris aussitôt, payant ou gratuit, sans clic de
  l'administratrice : il n'a pas échoué de lui-même. La reprise garde son origine (une demande de la supervision reste
  prioritaire) et sa place dans la file (elle repart avant les villes arrivées après le passage coupé), ne refait
  que ses parties pas finies, et attend le budget en file comme tout passage payant. Elle n'est pas faite s'il a déjà été repris deux fois, si la même chaîne est déjà en file ou en cours sur la ville, ou s'il a été marqué « interrompu » il y a plus de 24 heures. La
  supervision le dit dans le champ `repris_apres_redemarrage` de la reprise. Un passage qui tourne tient un verrou MySQL à son identifiant
  (`randovango_passage_<identifiant>`) : « en cours » sans ce verrou tenu, il est coupé. Le verrou de la chaîne ne
  suffit pas à le dire, car les services, la source des spots et les agents des spots en ont un seul pour toutes les
  villes : un passage coupé paraîtrait tourner tant qu'une autre ville tient ce verrou.
- La file tourne dans un programme à part de l'API, le travailleur des passages (`backend/passage_worker.py`, conteneur
  `passage_worker`). L'API tourne en local avec `uvicorn --reload` : un `git pull` qui change un fichier Python la
  redémarre, et coupait les passages quand la file tournait chez elle. Le travailleur n'a pas de rechargement
  automatique : il garde le code chargé à son démarrage, et prend le code mis à jour quand on le relance
  (`docker compose restart passage_worker`). L'API ne lance donc aucun fil (`PASSAGE_QUEUE_ENABLED=0` dans
  `docker-compose.yml`) ; un passage qu'elle demande part au plus tard 15 secondes après, au prochain regard de la file.
- Un backend de branche (`docker-compose.branche.yml`) partage la base commune mais ne lance aucun fil non plus : il
  ne prend pas les passages pour les faire avec le code de sa branche. Une ville ajoutée depuis une branche entre en
  file et part depuis le travailleur du projet principal.
- **Les mises à jour jamais lancées.** `GET /api/supervision/passages/never-run` donne, ville par ville, les
  parties des chaînes qui n'y ont jamais tourné, gratuites ou payantes (`services/never_run_service.py`). Une partie
  compte comme lancée si un passage l'a demandée, ou si une trace en base montre qu'elle a tourné avant les passages :
  des lieux rattachés à la ville (OSM, FINESS, carburants, agents des services), des spots lus, ce que chaque agent des
  spots écrit sur un spot, une recherche des lieux de Vany faite près de la ville. Comme ces traces ne gardent que
  les nouveautés, les recherches des services d'avant les passages, même sans résultat, sont relevées une fois dans
  les fichiers des agents et écrites en passages finis d'origine « ancien », datés de leur fichier : la file et les
  reprises ne les prennent pas, les listes des derniers passages non plus, par leur date antérieure aux passages,
  mais la liste et l'ETL les voient comme faites.
  La recherche des services n'est
  donnée qu'une fois par commune, et un agent des spots n'est pas proposé là où aucun spot n'a de quoi l'occuper.
  L'administratrice la lance avec `POST /api/supervision/passages`, retenue par le budget comme tout lancement.

## Les trois moteurs et la recherche web

- **Trois moteurs, choisis dans le `.env`.** `claude-api` : Claude, payé à l'usage avec la clé `ANTHROPIC_API_KEY` ;
  `claude-code` : Claude, par le programme du fournisseur et l'abonnement ; `perplexity` : un second
  fournisseur, payé à l'usage avec la clé `PERPLEXITY_API_KEY`. Un service ouvert au public passe par une API. Dans le
  code et dans `llm_calls`, `claude-api` s'appelle `api`.
- **Deux réglages.** `LLM_ENGINE` vaut pour tous les agents. `LLM_ENGINE_PEPITES`, facultatif, vaut pour les pépites
  d'un voyage (`find_pepites` et `choose_pepites`) : en production, elles passent par Perplexity, moins cher, pendant
  que Claude prépare la base. `discover_places`, dont les lieux servent à tous les voyageurs, reste avec `LLM_ENGINE`.
  Le `.env` est lu au démarrage : après un changement, relancer l'API et `passage_worker`.
- **Le second fournisseur.** Le moteur `perplexity` montre que les agents ne dépendent pas d'un seul fournisseur, et
  sert à chercher un coût plus bas. Perplexity héberge les modèles de plusieurs fournisseurs et leur donne sa propre
  recherche web et sa lecture de page : `choose_pepites` comme `find_pepites` tournent dessus sans être modifiés. Le
  modèle est dans le `.env` (`LLM_MODEL_PERPLEXITY`), le même pour les deux niveaux. Un agent qui se sert de nos propres outils est
  refusé avec un message clair. `max_uses` y plafonne les tours de recherche, pas chaque recherche. Les sites exclus
  sont écartés de sa recherche, mais sa lecture de page ne sait pas les refuser.
- **Trop d'appels chez Perplexity.** Un compte neuf est limité à une requête par seconde pour toute l'application. Un
  appel refusé est renvoyé après le délai demandé, plus un temps au hasard, pendant 30 secondes au plus
  (`PERPLEXITY_MAX_WAIT`) : le voyageur attend un peu plus longtemps. Au-delà, le code choisit seul parmi les idées déjà
  connues, et une recherche est notée en pause.
- **La recherche web par l'API d'Anthropic.** Un agent réglé `web=True` dans `agents/llm_config.py` reçoit deux outils exécutés
  chez le fournisseur : la recherche et la lecture de page. Chacun est plafonné à `max_uses` appels par question,
  réglé agent par agent. La recherche web doit être autorisée pour l'organisation dans la console du fournisseur.
- **Les sites exclus, bloqués à la source.** L'API d'Anthropic refuse de montrer ou d'ouvrir les domaines tirés de
  `pepite_common.EXCLUDED_SITES`. Le code juge quand même chaque adresse rendue (`is_excluded_site`) : c'est la
  garantie, quel que soit le moteur.
- **Une question qui dure.** Quand la boucle des outils du fournisseur atteint sa limite, la réponse revient « en
  pause » : le service la renvoie telle quelle et l'API reprend. Une recherche en erreur ne lève pas d'exception :
  elle est repérée à son code et notée au journal.
- **Nos propres outils.** L'outil des témoignages de la commune (`agents/mcp_randovango.py`, pour `verify_spots`) est
  un serveur MCP pour le programme `claude`. Par l'API, il est déclaré dans la requête et notre code l'exécute : pas
  de serveur à exposer sur internet.
- **Les mesures** de chaque appel (tokens, recherches, pages lues, outils, coût, durée) vont dans `llm_calls` sous
  les mêmes noms pour tous les moteurs : `WebSearch` et `WebFetch` pour les outils web.

## Le coût en euros et le budget

- **En dollars dans la base.** Le fournisseur des agents facture en dollars : `llm_calls.cost_usd` garde le coût de
  chaque appel dans cette monnaie. Par l'abonnement, c'est ce qu'aurait coûté l'appel par l'API, donné par le
  programme du fournisseur installé sur la machine : un équivalent, pas une dépense. Par l'API, c'est
  une dépense réelle, calculée avec le tarif de chaque modèle (`agents/llm_prices.py`, à tenir à jour à la main).
- **Un modèle sans tarif.** Avec le moteur `api`, un modèle absent de `llm_prices.py` donnerait un coût inconnu, que le
  budget compterait pour zéro : les passages payants attendent donc qu'un tarif lui soit ajouté, et la raison du
  blocage le nomme. Avec l'abonnement, le programme du fournisseur donne lui-même le prix de chaque appel, comme le
  fait Perplexity : le tarif manquant est seulement signalé (`services/model_prices_service.py`). Un modèle et son
  tarif changent ensemble ; la vue Réglages de l'onglet Agents les montre en lecture seule, usage par usage (la base,
  les pépites d'un voyage), avec le fournisseur, la date du relevé de ses tarifs et le prix de ses recherches web
  (`GET /api/supervision/passages/models`). Dans la vue Coûts, chaque appel montre son fournisseur et ses recherches.
- **En euros à l'écran.** La conversion se fait à la lecture, jamais dans `llm_calls` : dollars ÷ taux × 1,20 (TVA),
  au taux de référence de la Banque centrale européenne du jour de l'appel. C'est une estimation : la banque applique
  son propre taux et ses frais. Le taux est lu une fois par jour sur le fichier public de la BCE (90 derniers jours) et
  gardé dans `exchange_rates` (`services/exchange_rate_service.py`). Un jour sans taux (week-end, jour férié, taux du
  jour pas encore publié), le dernier taux connu sert, et le libellé le dit (« dernier connu »).
- **Ce qui s'affiche.** Le coût d'un passage et de chaque catégorie (`GET /api/supervision/passages/ID`) et les
  lignes du journal des agents donnent les dollars, les euros TTC, le taux avec sa date, et ce que vaut le coût :
  « dépense réelle » ou « équivalent API, abonnement ».
- **Seulement ce qui est à payer.** Les jauges, le message et le blocage du budget ne comptent que les appels payés à
  l'usage. Ce qui passe par l'abonnement n'est jamais facturé : la supervision le montre à part, en petit (« compris
  dans l'abonnement »), et le budget ne retient jamais un agent qui passe par lui. La vue Coûts sépare de même ce qui
  est à payer et ce qui est compris, dans le total et pour chaque appel.
- **Le budget.** L'administratrice règle en euros TTC l'enveloppe du mois, le plafond du jour et la part gardée pour
  Vany (`GET` et `PUT /api/supervision/passages/settings`). La dépense du jour et du mois est convertie jour par jour,
  chacun à son taux : le plafond ne bouge pas quand le dollar varie. Un passage payant ne part pas quand le budget
  est atteint (`services/budget_service.py`). Les montants sont aussi écrits en dollars dans `agent_settings`, pour le
  code qui lit encore les anciennes colonnes.
- **Vany d'abord, les chaînes avec ce qui reste.** Ce qui distingue l'application, c'est Vany : le budget lui est
  réservé en priorité. Sur le jour, chaînes et Vany se comptent ensemble. Une chaîne ne part que si la journée a coûté
  moins que le seuil des chaînes (`CHAINS_DAILY_LIMIT_EUR` dans le `.env`, 1 € par défaut), alors que Vany cherche
  jusqu'au plafond du jour. Sur le mois, les chaînes ont droit à l'enveloppe moins la part de Vany, et Vany à toute
  l'enveloppe. Ce plafond, tous voyageurs confondus, protège le budget d'un abus réparti sur beaucoup d'adresses, que
  les plafonds de débit par voyageur ne voient pas.
- **Une enveloppe du mois à zéro demande une raison.** Elle bloque tous les passages payants : un changement qui la
  met à 0 sans raison écrite (champ `raison`, des espaces seuls ne comptent pas) est refusé (422). Les montants qui ne
  vont pas ensemble le sont aussi : un plafond du jour ou une part de Vany plus grands que l'enveloppe du mois.
- **Le budget coupé, sur le poste de développement.** `AGENT_BUDGET_ENABLED=0`
  coupe le plafond du jour et l'enveloppe du mois : plus aucun passage n'attend à
  cause du budget, et Vany n'est plus arrêtée. Les dépenses restent comptées et affichées, et `budget_actif` vaut `false` dans
  `GET /api/supervision/passages/settings`. Sans ce réglage, le budget est actif (préprod, prod). Le réglage se lit
  au démarrage du conteneur de l'API : on le change avant un gros envoi, pas pendant un passage.
- **Sans aucun taux.** Si le site de la BCE n'a jamais pu être lu, la dépense ne peut pas se compter en euros : les
  passages payants attendent, un changement de montant est refusé (503), et les coûts gardent leurs seuls dollars.

## Les versions des consignes

Chaque agent qui garde une trace de son travail a un numéro de version de ses consignes (`PROMPT_VERSION` dans son
fichier, ou `prompt_version` dans la catégorie d'un service), augmenté à chaque modification. Chaque recherche,
service, spot ou pépite garde en base la version qui l'a fait.

**Une nouvelle version s'applique d'abord à ce qui arrive** : les nouvelles villes, les nouveaux spots, les prochains
voyages. Ce qui a été fait avant garde son ancienne version et reste montré. Le reprendre est un choix de
l'administratrice : comment le faire est dans [exploitation.md](exploitation.md#lancer-un-rattrapage-des-agents-sans-mauvaise-surprise).

| Agent | La version gardée dans | Ce que le code relance seul après une nouvelle version |
|---|---|---|
| Lieux de Vany (`discover_places`) | `pepite_recherches.prompt_version` | la recherche de la zone, au prochain voyage qui choisit la ville (étape 1) ou un spot (étape 3), et au prochain passage de la chaîne des pépites de la ville |
| Agenda de Vany (`find_pepites`) | `pepite_recherches.prompt_version` | la recherche de l'agenda, au prochain voyage qui choisit la ville |
| Position des pépites (`locate_pepites`) | `pepites.located_version` | les lieux à la position approximative de la zone, après chaque recherche des lieux |
| Choix des pépites du jour (`choose_pepites`) | nulle part | rien : la nouvelle version sert au prochain jour préparé |
| Services : restaurants, commerces, supermarchés, laveries (`find_services`) | `prompt_version` de chaque service | rien |
| Liens des commerces (`find_service_links`) | `poi_checks` (source `agent`), champ `version` | rien |
| Harmonisation des spots (`harmonize_spots`) | `spots.prompt_version` | rien : la chaîne des spots d'une ville ne traite que les spots jamais harmonisés |
| Vérification des spots (`verify_spots`) | `spot_verifications.prompt_version` | rien : la chaîne des spots d'une ville ne vérifie que les spots jamais vérifiés |

- **Pourquoi les recherches de Vany sont relancées seules.** Les pépites se cherchent à la demande d'un voyage. Au
  choix d'une ville, le code regarde si une recherche récente couvre déjà la zone : à moins de 5 km, de moins d'un an
  pour les lieux (30 jours pour l'agenda), et faite avec la version d'aujourd'hui. Une recherche faite avec une
  ancienne version ne compte pas : Vany est rappelée, de l'ordre d'un dollar, pour qu'une amélioration des consignes
  arrive tout de suite chez le voyageur. Pour les lieux, la version qui couvre une zone peut rester en arrière
  (`PLACES_COVERAGE_VERSION`) : la version 11 rend seulement Vany plus exigeante, et les zones déjà cherchées en
  version 10 ne sont pas recherchées de nouveau.
- **Une zone déjà couverte ne reçoit que des lieux majeurs.** Quand Vany connaît déjà au moins 10 lieux dans la zone,
  le message le lui dit, et le code ne garde que les nouveaux lieux notés 8 ou plus : pas de pompe, de lavoir ni de
  cadran solaire pour atteindre le compte. Elle peut en rendre moins de 10, voire aucun.
- **Le petit patrimoine courant n'est plus proposé seul.** Les recherches plus anciennes ont laissé en base des pompes,
  des lavoirs ou des croix. Le code les reconnaît à leur nom et ne les soumet plus au choix de Vany
  (`pepite_service.is_minor_heritage`), sauf un point de vue ou un lieu noté 8 ou plus. Ils restent en base et servent
  aux conseils « En chemin » d'une rando.
- **Ce qui est déjà connu n'est pas refait.** Vany reçoit la liste des pépites déjà connues de la zone, à ne pas
  reproposer : elle cherche seulement ce qui manque (en version 10, les musées pour les jours de pluie). Les pépites
  déjà en base ne sont ni cherchées de nouveau, ni modifiées, et gardent leur ancienne version. Une pépite reproposée
  malgré tout est mise à jour, jamais créée en double.
- **Pourquoi les services ne sont pas relancés seuls.** Ils sont préparés à l'avance par la chaîne d'une commune, et
  le voyageur lit ce qui est en base : aucun voyage ne déclenche leur recherche. Une commune coûte aussi bien plus
  qu'une recherche de Vany (recherche, relecture, preuves lot par lot, zones d'une grande ville). Relancer une commune
  fait retravailler tous ses agents ; ils reçoivent les services déjà en base, et un service connu est mis à jour,
  jamais créé en double.
- **L'harmonisation entraîne la vérification.** Un spot vérifié avant sa dernière harmonisation est à vérifier de
  nouveau : reprendre l'harmonisation des spots rend aussi à reprendre leur vérification.
- **Un passage des services arrêté en route ne reprend pas sous une nouvelle version.** La reprise à partir du fichier
  du passage (`--reprendre`, et la reprise de la supervision pour une grande ville) n'accepte qu'un fichier fait avec
  les consignes d'aujourd'hui : sinon, la commune repart du début, et ses agents sont payés de nouveau. `--rejouer`
  ne rejoue un fichier fait avec d'anciennes consignes qu'avec `--essai`, sans rien écrire.
- **Les mises à jour jamais lancées ne regardent pas la version.** `GET /api/supervision/passages/never-run`
  compte comme lancée une partie qui a tourné une fois, avec n'importe quelle version.
- **Les rattrapages en ligne de commande ne regardent pas le budget.** Le plafond du jour et l'enveloppe du mois ne
  retiennent que les passages de la file ; un agent lancé à la main s'arrête à la fin de sa liste ou à sa limite.
