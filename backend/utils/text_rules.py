"""
Les règles d'un texte avant qu'il entre en base (issue #190) : un nom, un lien, un texte long.

POURQUOI : la protection principale contre un code piégé (XSS) est l'échappement à l'affichage (escapeHtml dans les
pages, html.escape dans le carnet PDF). Ces règles en sont la deuxième ligne : un texte piégé est arrêté à l'entrée,
même si un affichage oubliait un jour de l'échapper.

D'OÙ VIENNENT LES TEXTES : les chargements (OSM, Wikidata, FINESS, carburants, la source des spots), les agents
(Vany, restaurants, commerces…) et la supervision. La sortie d'un agent est traitée comme une saisie extérieure :
un agent qui lit une page piégée peut recopier du code (OWASP Top 10 pour les LLM, LLM05).

DEUX FAÇONS DE S'EN SERVIR :
- check_name, check_link, check_text lèvent RefusedText : la supervision montre le message à l'administratrice ;
- kept_name, kept_link, kept_text, pour les chargements et les agents, rendent None à la place d'un texte refusé
  et notent le refus dans le journal « text_rules », avec sa source : le reste du chargement continue.

LES LONGUEURS viennent de la base du 15 décembre 2026 : nom le plus long 108 caractères (un spot), description la
plus longue 4 092 (un spot), commentaire le plus long 2 459. Aucune balise HTML dans aucun texte ; des flèches, en
revanche (« Nantes => Rennes », « -> 20 emplacements », « véhicules < 3,5 T ») : un < ou un > seul reste permis dans
un texte long et une adresse.
"""
import re

from utils.logger_util import LoggerUtil

logger = LoggerUtil.get_logger("text_rules")

NAME_MAX_LENGTH = 150
# La colonne d'un lien en garde 512 ; on laisse une marge.
LINK_MAX_LENGTH = 490
TEXT_MAX_LENGTH = 5000
# Une adresse est une ligne de texte : la colonne en garde 512.
ADDRESS_MAX_LENGTH = 512

# Une balise HTML : un < suivi du nom d'une vraie balise (<script, <img, </b>) ou d'un commentaire (<!--).
# Les voyageurs écrivent des chevrons comme des guillemets : « manger au <bistrot du port> », « <contactez nous
# sur CCP> » (3 commentaires de spots en base, 15 décembre 2026). Ce ne sont pas des balises : ils restent permis,
# comme « <3 » ou « < 3,5 T ». La liste tient les balises qui exécutent du code ou chargent une page, et les plus courantes.
HTML_TAG_NAMES = ("script", "style", "iframe", "frame", "object", "embed", "svg", "math", "img", "image", "video",
                  "audio", "source", "link", "meta", "base", "form", "input", "button", "textarea", "select", "body",
                  "html", "head", "a", "b", "i", "u", "p", "br", "div", "span", "table", "details", "marquee")
HTML_TAG = re.compile(r"<\s*/?\s*(" + "|".join(HTML_TAG_NAMES) + r")\b|<!--", re.IGNORECASE)
# Un lien complet : http:// ou https://, puis au moins 4 caractères sans espace, guillemet ni chevron.
# javascript:, data: ou un lien sans adresse de site sont refusés.
FULL_LINK = re.compile(r"https?://[^\s\"'<>]{4,}")
# Un site écrit sans http (« www.kermoor.com », « cafelauca.fr ») : 7 sites d'OSM en base sont écrits ainsi.
BARE_SITE = re.compile(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}(/\S*)?", re.IGNORECASE)


class RefusedText(ValueError):
    """Un texte que les règles refusent ; le message dit pourquoi, en français."""


def check_name(value: str | None, min_length: int = 1) -> str:
    """
    Un nom (d'un lieu, d'une commune, d'une pépite) : une ligne de texte court, sans < ni >.
    Les espaces en trop sont retirés. & et ' sont permis : « Bar & Grill », « L'Escale ».
    """
    name = " ".join((value or "").split())
    if not min_length <= len(name) <= NAME_MAX_LENGTH or re.search(r"[<>]", name):
        raise RefusedText(f"Nom invalide : entre {min_length} et {NAME_MAX_LENGTH} caractères, sans < ni >")
    return name


def check_link(value: str | None) -> str:
    """
    Un lien : une adresse web complète en http ou https, et rien d'autre (javascript: est refusé).
    Une apostrophe ou un guillemet sont encodés comme le fait un navigateur : le lien Google Maps de « A Fleur d'Eau »
    contient « d'Eau » (8 novembre 2026). Encodés, ils ne peuvent plus sortir d'un attribut href.
    """
    link = (value or "").strip().replace("'", "%27").replace('"', "%22")
    # Un lien trop long a son propre message : la page le coupait en silence à 490 caractères, et le lien enregistré
    # ne menait plus au lieu (boucherie Chez Sylvain, n° 48016, 14 novembre 2026). Les liens de partage sont courts.
    if len(link) > LINK_MAX_LENGTH:
        raise RefusedText(f"Lien trop long ({len(link)} caractères, {LINK_MAX_LENGTH} au plus) : colle un lien plus "
                          "court ; dans Google Maps, « Partager » puis « Copier le lien » en donne un")
    if not FULL_LINK.fullmatch(link):
        raise RefusedText("Lien invalide : colle une adresse complète, qui commence par https://")
    return link


def check_text(value: str | None, max_length: int = TEXT_MAX_LENGTH) -> str:
    """
    Un texte long (description, « pourquoi », « à savoir ») ou une adresse : une longueur maximale, sans balise HTML.
    Un < ou un > seul reste permis : les descriptions des spots en ont (« -> 20 emplacements », « < 3,5 T »).
    """
    text = (value or "").strip()
    if len(text) > max_length:
        raise RefusedText(f"Texte trop long ({len(text)} caractères, {max_length} au plus)")
    if HTML_TAG.search(text):
        raise RefusedText("Texte invalide : une balise HTML (<…>) n'a rien à faire ici")
    return text


def with_scheme(value: str) -> str:
    """
    Ajoute https:// à un site écrit sans (« www.kermoor.com ») : le lien reste utile au lieu d'être refusé.
    Seulement pour les sources : un lien tapé par l'administratrice doit être complet.
    """
    link = (value or "").strip()
    if BARE_SITE.fullmatch(link):
        return f"https://{link}"
    return link


def check_source_link(value: str) -> str:
    """Le lien d'une source ou d'un agent : https:// ajouté à un site écrit sans, puis les règles de check_link."""
    return check_link(with_scheme(value))


def _kept(check, value, source: str, field: str, ref):
    """
    La valeur contrôlée par check, ou None si la règle la refuse. Le refus est noté dans le journal avec la source,
    le champ et l'identifiant du lieu, puis le chargement continue : un texte refusé ne bloque jamais les autres.
    Une valeur vide ou qui n'est pas du texte (None, NaN de pandas) est rendue telle quelle : il n'y a rien à contrôler.
    """
    if not isinstance(value, str) or not value.strip():
        return value
    try:
        return check(value)
    except RefusedText as refusal:
        # repr et les 120 premiers caractères : on voit le texte refusé sans remplir le journal.
        logger.warning(f"Texte refusé — source {source}, champ {field}, lieu {ref} : {refusal} — {value[:120]!r}")
        return None


def kept_name(value, source: str, field: str = "name", ref=None):
    """Le nom contrôlé par check_name, ou None s'il est refusé (refus journalisé)."""
    return _kept(check_name, value, source, field, ref)


def kept_link(value, source: str, field: str = "url", ref=None):
    """Le lien contrôlé par check_link, ou None s'il est refusé (refus journalisé). Un site sans http reçoit https://."""
    return _kept(check_source_link, value, source, field, ref)


def kept_text(value, source: str, field: str = "description", ref=None, max_length: int = TEXT_MAX_LENGTH):
    """Le texte long contrôlé par check_text, ou None s'il est refusé (refus journalisé)."""
    def check_this_text(text: str) -> str:
        """check_text avec la longueur maximale demandée."""
        return check_text(text, max_length)
    return _kept(check_this_text, value, source, field, ref)


def kept_address(value, source: str, field: str = "address", ref=None):
    """L'adresse contrôlée comme un texte d'une ligne (ADDRESS_MAX_LENGTH), ou None si elle est refusée."""
    return kept_text(value, source, field, ref, ADDRESS_MAX_LENGTH)


def refused(value, kept) -> bool:
    """
    Le texte d'origine a-t-il été refusé ? Oui s'il y avait un texte et que la règle a rendu None.
    Sert aux chargements : un lieu dont le nom est refusé n'entre pas en base, un lieu sans nom reste traité comme avant.
    """
    return isinstance(value, str) and bool(value.strip()) and kept is None


def checked_place(place: dict, source: str, ref=None) -> dict | None:
    """
    Un lieu prêt pour la table poi, ses textes passés aux règles : name, address, url, description, s'il les a.
    Rend None si son nom est refusé : le lieu n'entre pas en base. Un autre texte refusé est vidé (None).
    Sert aux chargements (FINESS, carburants) et aux agents des services, qui écrivent les mêmes colonnes.
    """
    name = kept_name(place.get("name"), source, ref=ref)
    if refused(place.get("name"), name):
        return None
    checked = {**place, "name": name}
    if "address" in place:
        checked["address"] = kept_address(place["address"], source, ref=ref)
    if "url" in place:
        checked["url"] = kept_link(place["url"], source, ref=ref)
    if "description" in place:
        checked["description"] = kept_text(place["description"], source, ref=ref)
    return checked


def kept_links(values, source: str, field: str = "sources", ref=None) -> list:
    """Une liste de liens (les sources d'un agent) : chaque lien contrôlé, ceux qui sont refusés retirés de la liste."""
    links = []
    for value in values or []:
        link = kept_link(value, source, field, ref)
        if link:
            links.append(link)
    return links
