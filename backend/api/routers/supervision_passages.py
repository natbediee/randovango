"""
Les passages des chaînes d'agents, lancés et suivis depuis la supervision (issue #204, section « Passages » de /docs).

Une chaîne (la chaîne des services : restaurants, commerces, supermarchés, laveries ; et, depuis #276, les chaînes
gratuites de l'ajout d'une ville : OSM, pharmacies FINESS, carburants) se lance sur une ville sans ouvrir le conteneur. Le lancement répond tout de suite (202) : le passage entre dans la
file de son étape (services/passage_queue.py), part à son tour, parfois pour des heures sur une grande ville, et
l'écran relit son état. Les règles sont dans services/passage_service.py.

Un lancement fait toujours une vraie mise à jour, payante : l'essai et le rejeu des règles restent des outils de la
ligne de commande. Le budget des agents (issue #211, services/budget_service.py) se règle ici aussi, et un lancement
est refusé quand il est atteint. Les mises à jour jamais lancées dans une ville (issue #382,
services/never_run_service.py) se lisent ici, pour les lancer de l'accueil. Les modèles des agents et leur tarif
(issue #364, services/model_prices_service.py) se lisent ici, en lecture seule : ils changent dans le code, avec le
coût moyen d'une ville et d'un voyage (services/llm_calls_service.py).
Toutes les routes sont réservées aux admins (require_admin).
"""
from fastapi import APIRouter, Depends, HTTPException

from api.dependencies import require_admin
from api.models.supervision import AgentSettingsRequest, PassageRequest
from services import budget_service, llm_calls_service, model_prices_service, never_run_service, passage_queue, passage_service
from services.exchange_rate_service import RateUnavailable
from services.passage_service import PassageConflict

router = APIRouter()

# Les champs du réglage, tels que la page les envoie (en français), et la colonne de agent_settings de chacun.
SETTING_COLUMNS = {"services_apres_etl": "services_after_etl", "enveloppe_du_mois_eur": "monthly_budget_eur",
                   "plafond_du_jour_eur": "daily_budget_eur", "reserve_vany_eur": "vany_reserve_eur"}

CONFLICT = {409: {"description": "La chaîne est déjà demandée sur la ville, le budget est atteint, ou ce passage ne se reprend pas : le message dit pourquoi."}}
NOT_FOUND = {404: {"description": "Ce passage n'existe pas."}}


@router.post("/passages", status_code=202, responses=CONFLICT,
             summary="Lance un passage d'une chaîne d'agents sur une ville : il entre dans la file de son étape.")
def post_passage(body: PassageRequest, _admin=Depends(require_admin)):
    """
    Écrit le passage demandé et réveille la file, qui le fait partir au tour de son étape ; répond tout de suite par son
    état (« en_file »), avec son identifiant (passage_id), à relire ensuite avec GET /passages/{passage_id}.
    {"chaine": "services", "ville_id": 12, "categories": ["restaurants", "laveries"]}
    Les chaînes et leurs catégories se lisent dans GET /passages/chains : {"chaine": "osm", "ville_id": 12} relance OSM.
    Une chaîne, une ville ou une catégorie inconnue est refusée (422). Si une des catégories choisies est déjà à venir,
    en attente ou en cours sur cette ville, le lancement est refusé (409) avec un message qui les nomme, en clair ;
    les autres catégories de la chaîne, ou une autre ville, ne le retiennent pas.
    """
    try:
        passage_id = passage_service.create_passage(body.chaine, body.ville_id, body.categories, origin="supervision")
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PassageConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    passage_queue.wake()
    return passage_service.read_passage(passage_id)


@router.get("/passages", responses={422: {"description": "Un objet d'un type inconnu, ou sans son objet_id."}},
            summary="Les passages en cours, en file d'attente, et les derniers finis ou en échec.")
def get_passages(limite: int = 20, objet: str | None = None, objet_id: int | None = None, _admin=Depends(require_admin)):
    """
    Ce que montre le panneau « En cours et file d'attente » de l'espace Agents, la liste des derniers passages, et le
    tableau des villes non faites avec leur raison (budget atteint, attend la fin du passage en cours, mise à jour
    automatique coupée, échec) : {"en_cours": [...], "en_file": [...], "derniers": [...], "villes_en_attente": [...]},
    chacun au format de GET /passages/{passage_id}, avec son origine (supervision, ajout, etl) ; une ville non faite y ajoute
    sa « raison ». `limite` borne chaque liste, sauf les échecs à reprendre, qui y sont tous.
    Les villes ajoutées par l'ETL entrent dans la file et partent seules, l'une après l'autre.
    Chaque passage donne le nombre de ses trouvailles (nombre_trouvailles) ; leur détail est dans GET /passages/{passage_id}.

    Pour une information, le passage qui l'a apportée : ?objet=spot&objet_id=3893 (objet : service, spot ou pepite).
    La réponse garde la même forme, réduite aux passages qui ont ajouté ou modifié cet objet, du plus récent au plus
    ancien ; chacun donne ses trouvailles sur cet objet seul (la partie qui l'a fait, ajout ou modification, quand).
    Un lancement en ligne de commande ou une action d'un voyageur y figure aussi, dans « derniers », sans chaîne ni ville.
    """
    try:
        return passage_service.list_passages(limite, objet, objet_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


# Les routes des chaînes, du réglage et des mises à jour jamais lancées sont déclarées avant /passages/{passage_id} :
# sinon « chains », « settings » ou « never-run » serait lu comme l'identifiant d'un passage.
@router.get("/passages/chains", summary="Les chaînes qu'on peut lancer sur une ville, gratuites ou payantes.")
def get_chains(_admin=Depends(require_admin)):
    """
    Chaque chaîne, avec sa clé à envoyer dans « chaine » de POST /passages, son libellé, si elle est payante (des agents,
    retenue par le budget du jour) ou gratuite (OSM, fichiers de l'État), et ses parties, à envoyer dans « categories ».
    [{"chaine": "osm", "libelle": "Lieux d'OpenStreetMap", "payant": false, "categories": [{"cle": "osm", ...}]}, ...]
    """
    return passage_service.list_chains()


@router.get("/passages/never-run",
            summary="Les mises à jour jamais lancées, ville par ville, gratuites ou payantes, à lancer avec POST /passages.")
def get_never_run(_admin=Depends(require_admin)):
    """
    Pour chaque ville qui en a, les mises à jour (parties des chaînes) qui n'y ont jamais tourné : ni dans un passage,
    quel que soit son état, ni par une trace en base laissée avant les passages. Une ville absente n'a rien à lancer.
    [{"ville": {"id": 140, "nom": "Penmarch", "commune": "Penmarch"}, "mises_a_jour": [{"chaine": "services",
      "libelle_chaine": "Recherche des services", "cle": "supermarches", "libelle": "Recherche des supermarchés",
      "payant": true}]}]
    Pour en lancer une : POST /passages avec {"chaine": ..., "ville_id": ..., "categories": [cle]} ; une mise à jour
    payante y est refusée (409) quand le budget des agents est atteint, comme tout lancement.
    La recherche des services se fait par commune : elle n'est donnée qu'une fois, sur la ville qui porte son nom.
    Un agent des spots n'est pas proposé dans une ville qui n'a aucun spot à lui donner.
    """
    return never_run_service.list_never_run()


@router.get("/passages/settings", summary="Le réglage des agents et le budget : réglé, dépensé, restant.")
def get_settings(_admin=Depends(require_admin)):
    """
    Ce que montre le panneau « Budget du jour » de l'espace Agents : la mise à jour automatique à la fin de l'ETL
    (activée ou coupée), l'enveloppe du mois, le plafond du jour, la part gardée pour Vany, ce qui est dépensé et ce
    qui reste le jour et le mois, et, si le budget est atteint, la raison (budget_atteint), sinon null.
    La dépense est donnée à part pour les chaînes d'agents (depense_chaines_…) et pour les voyages de Vany
    (depense_vany_…) ; depense_du_jour_… et depense_du_mois_… gardent le tout. Chacune a deux parts : ce qui est à
    payer (…_facturee_eur), le seul que comptent les restes et les raisons, et ce qui est compris dans l'abonnement
    (…_equivalent_eur). Sur le mois, les chaînes ont droit à
    permis_aux_chaines_du_mois_eur : l'enveloppe moins la part de Vany, ou moins ce qu'elle a dépensé si elle a dépassé
    sa part ; reste_du_mois_eur est leur reste, reste_vany_du_mois_eur celui de la part de Vany.
    Sur le jour, chaînes et Vany se comptent ensemble, et Vany passe en priorité : une chaîne ne part que sous
    seuil_chaines_du_jour_eur (reste_du_jour_eur), Vany cherche jusqu'au plafond (reste_vany_du_jour_eur).
    vany_atteint dit pourquoi Vany ne cherche plus, alerte_plafond_du_jour prévient quand le plafond approche, et
    reprise dit en une ligne qui reprend et quand (null sinon). chaines_payantes vaut false quand les chaînes passent
    par l'abonnement : le budget ne les retient pas.
    Les montants sont en euros TTC estimés ; la dépense est aussi donnée en dollars, la monnaie du fournisseur, avec le
    taux de la BCE utilisé (taux). Sans aucun taux connu, les dépenses et les restes sont null et budget_atteint dit
    pourquoi.
    budget_actif vaut false quand AGENT_BUDGET_ENABLED=0 coupe le budget (poste de développement) : les dépenses sont
    toujours données, mais rien ne retient la file ni Vany, et budget_atteint et vany_atteint valent null.
    """
    return budget_service.budget_state()


@router.get("/passages/models", summary="Les modèles des agents et leur tarif, en lecture seule.")
def get_models(_admin=Depends(require_admin)):
    """
    Ce que montre le tableau « Tarifs des modèles » : une ligne par usage (la base au niveau qualité, au niveau rapide,
    les pépites d'un voyage) avec ses agents, son fournisseur, son modèle exact, et son tarif en dollars par million de
    tokens (input, output, cache_read, cache_write), chacun converti en euros TTC, le prix de 1 000
    recherches web (recherches_web_par_mille) et la date du relevé de ces prix (releve_le) ; puis le taux de la BCE de
    la conversion (taux). alertes : une phrase par usage mal réglé dans le .env (erreur) ou sans tarif.
    Rien ne se change ici : le fournisseur et le modèle sont dans le .env, le tarif dans le code.
    """
    return model_prices_service.models_state()


@router.get("/passages/costs/averages", summary="Le coût moyen d'une ville et d'un voyage.")
def get_average_costs(_admin=Depends(require_admin)):
    """
    Ce qu'a coûté en moyenne une ville (dès qu'un agent a travaillé pour elle) et un voyage préparé par Vany : le coût
    facturé et l'équivalent API à part, les tokens d'entrée et de sortie et les recherches web, et sur combien de
    villes ou de voyages la moyenne est faite (nombre). À lire à côté des totaux du mois.
    """
    return llm_calls_service.average_costs()


@router.put("/passages/settings", responses={422: {"description": "Un montant négatif, des montants qui ne vont pas ensemble, ou une enveloppe du mois à 0 sans raison."},
                                            503: {"description": "Aucun taux de la BCE connu : les euros ne peuvent pas être convertis."}},
            summary="Change le réglage des agents : mise à jour automatique, enveloppe, plafond, part de Vany.")
def put_settings(body: AgentSettingsRequest, admin=Depends(require_admin)):
    """
    Avant de changer le réglage, lisez le réglage actuel par GET /api/supervision/passages/settings.
    Seuls les champs envoyés changent : n'envoyez que ceux à changer, les autres gardent leur valeur. Le changement
    vaut tout de suite, sans redémarrer l'application. L'ancien réglage reste en base, avec le nom de l'admin qui l'a
    changé. Répond par le nouvel état, comme GET /passages/settings.
    {"services_apres_etl": false} ou {"plafond_du_jour_eur": 5, "raison": "test du budget atteint"}
    Les montants sont en euros TTC. Un plafond du jour ou une part de Vany plus grands que l'enveloppe du mois sont
    refusés (422), comme une enveloppe du mois mise à 0 sans raison écrite. Sans aucun taux de la BCE connu, rien
    n'est écrit (503).
    """
    sent = body.model_dump(exclude_none=True)
    reason = sent.pop("raison", None)
    changes = {SETTING_COLUMNS[field]: value for field, value in sent.items()}
    try:
        return budget_service.save_settings(changes, admin["username"], reason)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except RateUnavailable as error:
        raise HTTPException(status_code=503, detail=f"Taux du dollar inconnu : {error}.")


@router.get("/passages/{passage_id}", responses=NOT_FOUND, summary="L'état d'un passage, catégorie par catégorie.")
def get_passage(passage_id: str, _admin=Depends(require_admin)):
    """
    Où en est un passage : la ville, l'origine (supervision, ajout, etl) et s'il passe devant l'ETL (prioritaire),
    l'état (en_file, en_cours, fini, echec), le coût et les appels lus dans llm_calls, la raison d'un échec, et pour
    chaque catégorie son état, son étape (recherches, analyse, preuves, enregistrement), son coût et le bilan de son
    enregistrement. Une catégorie « reprise » n'a jamais commencé ici : refaite_par donne le passage qui l'a refaite.
    Une reprise donne le passage qu'elle reprend (reprise_de), et dit s'il avait été coupé par un redémarrage du
    serveur et repris seul par la file (repris_apres_redemarrage). Pour chaque catégorie, elle dit ce qu'elle a gardé
    du passage repris et ce qu'elle a refait (reprise) : les appels, leur coût et leurs étapes, et une phrase.
    Ce qu'il a trouvé (trouvailles) : chaque service, spot ou pépite qu'il a ajouté ou modifié, avec son nom, la partie
    qui l'a fait et l'heure.
    """
    passage = passage_service.read_passage(passage_id)
    if passage is None:
        raise HTTPException(status_code=404, detail="Passage introuvable")
    return passage


@router.post("/passages/{passage_id}/resume", status_code=202, responses=NOT_FOUND | CONFLICT,
             summary="Relance une ville non faite : reprend un échec sans repayer, ou lance une ville en attente.")
def post_resume(passage_id: str, _admin=Depends(require_admin)):
    """
    Un passage en échec : crée un nouveau passage qui ne refait que ses catégories non finies (reprise_de le relie à
    lui), qui entre dans la file et part à son tour, même si la même étape tourne sur une autre ville. Dans la
    catégorie interrompue, il ne repaie ni les zones finies, ni les recherches, l'analyse et les lots de preuves déjà
    payés. Un échec payant n'est jamais relancé tout
    seul : c'est cette route qui le reprend.
    Un passage en attente (l'ETL l'a gardé quand la mise à jour automatique était coupée) : il retourne en file.
    Refusé (409), avec le motif : un passage ni en échec ni en attente, un échec déjà repris, un budget atteint.
    """
    try:
        resumed = passage_service.resume_passage(passage_id, origin="supervision")
    except PassageConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    if resumed is None:
        raise HTTPException(status_code=404, detail="Passage introuvable")
    passage_queue.wake()
    return passage_service.read_passage(resumed)
