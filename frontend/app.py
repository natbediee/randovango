import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request, url_for

# Le .env du dossier du front (front principal) ou, s'il n'y est pas, d'un dossier au-dessus.
load_dotenv()
# Le .env rangé à côté du code (front de branche, voir docker-compose.branche.yml). Il est lu à part, car un dossier de
# branche déjà lancé garde un frontend/.env vide, créé par Docker : load_dotenv() s'arrêterait à ce fichier vide.
# Une variable déjà posée n'est pas remplacée ; un fichier absent est ignoré.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

app = Flask(__name__)

# Configuration
app.config['STATIC_FOLDER'] = 'static'
app.config['TEMPLATES_FOLDER'] = 'templates'

# URL de l'API FastAPI, telle que le NAVIGATEUR doit la joindre (distincte d'une éventuelle
# URL interne Docker) : injectée dans tous les templates via window.API_BASE (voir base.html).
PUBLIC_API_BASE_URL = os.getenv('PUBLIC_API_BASE_URL', 'http://localhost:8000')

# Front unique : identité Vany, templates sous templates/ et assets sous static/.
def page(name, **values):
    """Rend le template d'une page du front ('pages/<name>.html'), avec les valeurs qu'il attend s'il en a."""
    return render_template(f'pages/{name}.html', **values)


@app.context_processor
def inject_public_api_base_url():
    return {
        'public_api_base_url': PUBLIC_API_BASE_URL,
    }


@app.route('/')
def index():
    """Page d'accueil - Redirection vers le planificateur"""
    return redirect(url_for('duration'))

# ===== PLANIFICATEUR PRINCIPAL ====

@app.route('/duration')
def duration():
    """Étape 1 - Durée du séjour"""
    return page('step_duration')

@app.route('/step1')
def step1():
    """Étape 1 - Choix de la ville"""
    return page('step1_city')

@app.route('/step2')
def step2():
    """Étape 2 - Choix de la randonnée"""
    return page('step2_hike')

@app.route('/step3')
def step3():
    """Étape 3 - Choix des spots/nuits"""
    return page('step3_spot')

@app.route('/step4')
def step4():
    """Étape 4 - Services et POI"""
    return page('step4_services')

@app.route('/step5')
def step5():
    """Étape 5 - Les pépites de Vany (idées en plus de la journée)"""
    return page('step5_pepites')

@app.route('/results')
def results():
    """Résultat final du planning"""
    return page('results')


# ===== PAGES ANNEXES =====

@app.route('/how-it-works')
def how_it_works():
    """Comment ça marche - présentation des 6 étapes, FAQ"""
    return page('how_it_works')

# ===== PAGES LÉGALES (issue #214) =====
# Liées depuis le pied de page de toutes les pages (partials/footer.html).

@app.route('/mentions-legales')
def legal_notice():
    """Mentions légales : éditrice, hébergeur, contact"""
    return page('legal_notice')

@app.route('/confidentialite')
def privacy():
    """Confidentialité : données gardées, durées, contact et suppression"""
    return page('privacy')

@app.route('/sources')
def sources():
    """Sources et crédits : origine et licence des données, place de l'IA"""
    return page('sources')

@app.route('/chat')
def chat():
    """Voyage 100% IA - conversation avec Vany"""
    return page('chat')

@app.route('/contributor/login')
def contributor_login():
    """Connexion contributeur"""
    return page('contrib_login')

@app.route('/contributor')
def contributor_dashboard():
    """Espace contributeur - tableau de bord"""
    return page('contrib_dashboard')

@app.route('/contributor/add-spot')
def contributor_add_spot():
    """Ajout d'un spot : masqué tant que rien n'enregistre le spot en base (issue #265).

    La page montrait un formulaire et répondait « Merci ! » sans rien envoyer. L'adresse reste connue
    (favoris, anciens liens) : elle ramène à l'espace contributeur, où l'ajout d'une randonnée marche."""
    return redirect(url_for('contributor_dashboard'))

@app.route('/contributor/add-hike')
def contributor_add_hike():
    """Ajout d'une randonnée par un contributeur"""
    return page('add_hike')

@app.route('/supervision/accueil')
def supervision_home():
    """Supervision (admin) : l'accueil, ce qu'il y a dans la base, ce qui est à relancer, à décider, et ce qui a tourné"""
    return page('supervision_accueil')

@app.route('/supervision/villes')
def supervision_cities():
    """Supervision (admin) : où en est une ville, ce qu'elle a, ce qui y est à trancher et ce qui y a tourné"""
    return page('supervision_villes')

@app.route('/supervision')
def supervision():
    """Supervision (admin) : file de relecture des propositions des agents"""
    return page('supervision')

@app.route('/supervision/spots/tous')
def supervision_all_spots():
    """Supervision (admin) : chercher et corriger n'importe quel spot, même sans rien à trancher"""
    return page('supervision_all', section='spots')

@app.route('/supervision/services')
def supervision_services():
    """Supervision (admin) : relecture des liens, fermetures et saisons des services"""
    return page('supervision_services')

@app.route('/supervision/bilan')
def supervision_bilan():
    """L'ancien onglet « Bilan », remplacé par l'accueil : son adresse reste connue (favoris, anciens liens)."""
    return redirect(url_for('supervision_home'))

@app.route('/supervision/services/tous')
def supervision_all_services():
    """Supervision (admin) : chercher et corriger n'importe quel service, même sans signal à relire"""
    return page('supervision_all', section='services')

@app.route('/supervision/spots/decisions')
def supervision_spots_decisions():
    """Supervision, Spots : les décisions déjà prises, ouvertures comprises, à relire et à annuler."""
    return page('supervision_decisions', section='spots')

@app.route('/supervision/services/decisions')
def supervision_services_decisions():
    """Supervision (admin) : relire et annuler les décisions déjà prises sur les services"""
    return page('supervision_decisions', section='services')

@app.route('/supervision/pepites')
def supervision_pepites():
    """Supervision (admin) : parcourir les pépites trouvées par Vany, sans rien modifier"""
    return page('supervision_pepites')

@app.route('/supervision/modifier')
def supervision_old_edit_page():
    """L'ancien onglet « Modifier », rangé dans Spots et dans Services : son adresse reste connue (favoris, anciens liens).

    Il s'ouvrait sur les services : elle mène donc à « Tous les services », avec la ville demandée (?ville=…&lieu=…)."""
    kept = {name: request.args[name] for name in ('ville', 'commune', 'lieu') if name in request.args}
    return redirect(url_for('supervision_all_services', **kept))

@app.route('/supervision/agents')
def supervision_agents():
    """Supervision (admin) : les passages des agents, les notes de leurs propositions, leurs coûts et leurs réglages"""
    return page('supervision_agents')

@app.route('/limite-gratuite')
def free_limit():
    """Voyage gratuit du jour déjà composé : la limite expliquée, l'offre illimitée annoncée (carte #21)"""
    return page('free_limit')

@app.route('/unlock-vany')
def unlock_vany():
    """Accès à Vany - paiement unique ou code contributeur"""
    return page('unlock_vany')


if __name__ == '__main__':
    # Mode debug piloté par variable d'environnement, DÉSACTIVÉ par défaut : le
    # débogueur Werkzeug permet l'exécution de code arbitraire et ne doit JAMAIS
    # être actif sur une instance exposée (ngrok, prod). En local, mettre
    # FLASK_DEBUG=1 dans le .env pour retrouver le reload + les tracebacks.
    debug_mode = os.getenv('FLASK_DEBUG', '0') == '1'
    app.run(host='0.0.0.0', port=5000, debug=debug_mode)
