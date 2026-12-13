"""
Fonctions utilitaires pures (aucune dépendance à discord.py, Flask, ou
MongoDB) -- séparées de main.py pour pouvoir être testées sans avoir à
démarrer le bot ou se connecter à une base de données.
"""
import math
import re

URL_RE = re.compile(r"https?://([a-zA-Z0-9_\-\.]+)", re.IGNORECASE)

CAPS_MIN_LENGTH = 10
CAPS_RATIO_THRESHOLD = 0.7


def parse_duration(duration_str: str) -> int:
    """Convertit une durée humaine ('1h', '2d', '30m', '1w') en secondes. Retourne -1 si invalide."""
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    match = re.fullmatch(r"(\d+)([smhdw])", duration_str.strip().lower())
    if not match:
        return -1
    return int(match.group(1)) * units[match.group(2)]


def check_caps(content, cfg=None):
    """Détecte un message majoritairement en majuscules. cfg (optionnel) peut
    fournir un seuil personnalisé via automod_caps_ratio."""
    ratio_threshold = cfg.get("automod_caps_ratio", CAPS_RATIO_THRESHOLD) if cfg else CAPS_RATIO_THRESHOLD
    letters = [c for c in content if c.isalpha()]
    if len(content) < CAPS_MIN_LENGTH or len(letters) < CAPS_MIN_LENGTH:
        return False
    upper_count = sum(1 for c in letters if c.isupper())
    return (upper_count / len(letters)) > ratio_threshold


def check_banned_words(content, banned_words):
    """Détection simple par mot entier (insensible à la casse) — évite de
    flag un mot innocent qui contiendrait juste une sous-chaîne interdite."""
    if not banned_words:
        return False
    lowered = content.lower()
    for word in banned_words:
        if re.search(r"\b" + re.escape(word.lower()) + r"\b", lowered):
            return True
    return False


def check_banned_domains(content, banned_domains):
    """Extrait les domaines des liens présents dans le message et les compare
    à la liste noire (avec sous-domaines : 'evil.com' bloque aussi 'sub.evil.com')."""
    if not banned_domains:
        return False
    found_domains = {m.group(1).lower() for m in URL_RE.finditer(content)}
    for domain in found_domains:
        for banned in banned_domains:
            banned = banned.lower()
            if domain == banned or domain.endswith("." + banned):
                return True
    return False


def check_any_link(content):
    """Détecte n'importe quel lien http(s) dans le message (contrairement à
    check_banned_domains, qui ne matche que les domaines d'une liste noire).
    Utilisé par le feature toggle anti_link_global (/feature enable anti_link_global)."""
    return bool(URL_RE.search(content))


# Amorces de question courantes, FR + EN (le bot et ses serveurs sont bilingues).
_QUESTION_STARTERS = (
    "comment", "pourquoi", "est-ce que", "est ce que", "c'est quoi", "c'est quand",
    "c'est où", "quoi", "qui est", "où est", "où se", "quand est", "combien",
    "peut-on", "peut on", "pouvez-vous", "pouvez vous", "quel", "quelle",
    "how", "why", "what", "when", "where", "who", "which", "can you", "could you",
    "is there", "are there", "do you", "does",
)


def looks_like_question(content):
    """Détection simple (pas de NLP) : un message compte comme une question
    s'il contient un '?' ou commence par une amorce de question FR/EN connue."""
    if "?" in content:
        return True
    lowered = content.strip().lower()
    return lowered.startswith(_QUESTION_STARTERS)


def match_faq_entries(content, entries):
    """Retourne la liste des entrées FAQ (dicts avec une clé 'keywords') dont
    au moins un mot-clé apparaît en mot entier dans le message. Ordre d'entrée
    conservé -- utilisé par le cog FAQ pour savoir combien de réponses matchent."""
    if not entries:
        return []
    lowered = content.lower()
    matches = []
    for entry in entries:
        for keyword in entry.get("keywords", []):
            keyword = keyword.strip().lower()
            if keyword and re.search(r"\b" + re.escape(keyword) + r"\b", lowered):
                matches.append(entry)
                break
    return matches


def is_mention_spam(mention_count, has_mass_mention, threshold):
    """mention_count = nombre de mentions individuelles dans le message.
    has_mass_mention = True si @everyone/@here est utilisé (toujours flaggé,
    peu importe le seuil -- un seul @everyone suffit)."""
    if has_mass_mention:
        return True
    return mention_count >= threshold


# Formats de téléphone "haute confiance" : groupes bien séparés par espaces/points/tirets,
# avec ou sans indicatif international. Volontairement strict pour limiter les faux positifs
# (un numéro de case, une date, un ID Discord ne doivent pas matcher).
_PHONE_HIGH_CONFIDENCE_RE = re.compile(
    r"(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]){3,5}\d{2,4}"
)
# Juste une longue suite de chiffres (7+) sans séparateurs -- pourrait être un
# téléphone, mais aussi un ID Discord, un code, etc. Confiance basse seulement.
_PHONE_LOW_CONFIDENCE_RE = re.compile(r"\b\d{7,}\b")

_ADDRESS_STREET_WORDS = (
    "rue", "avenue", "boulevard", "allée", "allee", "impasse", "chemin", "route",
    "street", "st.", "avenue", "ave.", "road", "rd.", "drive", "lane", "apt", "appartement",
)


def detect_phone_number(content):
    """Retourne 'high' (format clairement structuré), 'low' (suite de chiffres
    ambiguë) ou None (rien trouvé). Jamais de faux 'high' sur un ID Discord
    (trop long, pas de séparateurs) ou une date (trop court)."""
    if _PHONE_HIGH_CONFIDENCE_RE.search(content):
        return "high"
    if _PHONE_LOW_CONFIDENCE_RE.search(content):
        return "low"
    return None


def detect_address_hint(content):
    """Signal bas niveau de confiance : un nombre suivi (à proximité) d'un mot
    de type voie. Les adresses sont trop variables pour une vraie détection
    fiable par regex -- ceci sert uniquement d'alerte, jamais de suppression auto."""
    lowered = content.lower()
    has_number = bool(re.search(r"\b\d{1,5}\b", lowered))
    has_street_word = any(re.search(r"\b" + re.escape(w) + r"\b", lowered) for w in _ADDRESS_STREET_WORDS)
    return has_number and has_street_word


def detect_raid_username_pattern(usernames):
    """True si plusieurs pseudos récents partagent un pattern suspect : même
    préfixe d'au moins 4 caractères, ou tous terminés par une longue suite de
    chiffres (pattern typique des comptes générés en masse)."""
    if len(usernames) < 3:
        return False
    lowered = [u.lower() for u in usernames]
    # préfixe commun
    for length in (6, 5, 4):
        prefixes = {u[:length] for u in lowered if len(u) >= length}
        for prefix in prefixes:
            if sum(1 for u in lowered if u.startswith(prefix)) >= max(3, len(lowered) // 2 + 1):
                return True
    # tous se terminent par 4+ chiffres (ex: "User8291", "Member4471"...)
    digit_suffix_count = sum(1 for u in lowered if re.search(r"\d{4,}$", u))
    return digit_suffix_count >= max(3, len(lowered) // 2 + 1)


def parse_bounded_number(raw, kind, lo, hi):
    """Parse une valeur de formulaire en int/float borné à [lo, hi].
    Accepte la virgule comme séparateur décimal ("0,7" -- clavier français).
    Lève ValueError si vide, pas un nombre, ou non fini (nan/inf)."""
    text = str(raw).strip().replace(",", ".")
    if not text:
        raise ValueError("empty")
    try:
        number = float(text)
    except ValueError:
        raise ValueError("not a number")
    if not math.isfinite(number):
        raise ValueError("not finite")
    if kind is int and not number.is_integer():
        raise ValueError("not an integer")
    value = int(number) if kind is int else number
    return max(lo, min(value, hi))


def normalize_banned_word(raw):
    """Même normalisation que /config badwords add."""
    return raw.strip().lower()


def normalize_domain(raw):
    """Même normalisation que /config domains add : retire http(s):// et
    www., coupe au premier '/', met en minuscules."""
    return raw.strip().lower().removeprefix("http://").removeprefix("https://").removeprefix("www.").split("/")[0]


def parse_lines_list(raw, normalizer, max_items, max_length):
    """Textarea 'une entrée par ligne' -> liste triée, sans doublons ni vides.
    Lève ValueError si trop d'entrées ou si une entrée dépasse max_length
    (plutôt que de la tronquer/ignorer en silence)."""
    seen = set()
    for line in raw.replace("\r", "").split("\n"):
        entry = normalizer(line)
        if not entry:
            continue
        if len(entry) > max_length:
            raise ValueError("entry too long")
        seen.add(entry)
    if len(seen) > max_items:
        raise ValueError("too many entries")
    return sorted(seen)


class AllStrategiesFailed(Exception):
    """Toutes les stratégies d'extraction ont échoué. .errors = [(stratégie, message), ...]"""
    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(f"{name}: {message}" for name, message in errors) or "no extraction strategy available")


def build_extraction_strategies(has_cookies, has_js_runtime, can_use_soundcloud):
    """Ordre de secours pour extraire une piste quand YouTube change ses règles :
    1. default    : le choix de yt-dlp lui-même (visionos sans runtime JS ; tv_samsung +
                    visionos + web avec). On ne force JAMAIS player_client ici.
    2. embedded   : client web_embedded -- nécessite un runtime JS, et ne marche que pour
                    les vidéos "embeddables".
    3. cookies    : compte connecté, seulement si des cookies sont configurés (en dernier
                    recours côté YouTube : un compte utilisé depuis un serveur peut être
                    suspendu, donc on évite de s'en servir tant que d'autres voies marchent).
    4. soundcloud : hors YouTube, uniquement pour une recherche texte (pas un lien direct)."""
    strategies = ["default"]
    if has_js_runtime:
        strategies.append("embedded")
    if has_cookies:
        strategies.append("cookies")
    if can_use_soundcloud:
        strategies.append("soundcloud")
    return strategies


def to_soundcloud_search(query):
    """'ytsearch:foo' -> 'scsearch1:foo'. None si ce n'est pas une recherche texte
    (lien direct, ou requête vide) : on ne sait alors pas quoi chercher ailleurs."""
    prefix = "ytsearch:"
    if query.startswith(prefix) and query[len(prefix):].strip():
        return "scsearch1:" + query[len(prefix):].strip()
    return None


def run_extraction_strategies(strategies, attempt, is_retryable):
    """Essaie chaque stratégie dans l'ordre. attempt(nom) retourne un résultat ou lève.
    Si l'exception vérifie is_retryable(exc), on passe à la suivante ; sinon on la
    relance telle quelle (bug réel, pas un échec d'extraction).
    Retourne (résultat, stratégie_gagnante, erreurs_des_stratégies_précédentes).
    Lève AllStrategiesFailed si toutes échouent."""
    errors = []
    for name in strategies:
        try:
            return attempt(name), name, errors
        except Exception as exc:
            if not is_retryable(exc):
                raise
            errors.append((name, str(exc)))
    raise AllStrategiesFailed(errors)


def format_uptime(total_seconds):
    """Formate un nombre de secondes en chaîne lisible ('2d 5h', '14m')."""
    total_seconds = int(total_seconds)
    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if not days:
        parts.append(f"{minutes}m")
    return " ".join(parts) or "0m"
