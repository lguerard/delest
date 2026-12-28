"""Rules: which titles to check, which release keeps the same content."""

import re
from typing import Dict, Optional, Set, Tuple

from . import state
from .common import fmt_size
from .media import slim_langs_needed
from .state import (
    SLIM_CONTENT_CFS, SLIM_CONTENT_LABELS, SLIM_CONTENT_MIN_SCORE,
    SLIM_FAILED_RETRY_HOURS, SLIM_RECHECK_DAYS, SLIM_SCORE_SLACK,
    SLIM_SEASON_MIN_AGE_DAYS,
)


# Règles : quels titres vérifier, quelle release garde le même contenu

def _slim_poster(item: Dict) -> str:
    for img in item.get("images") or []:
        url = img.get("remoteUrl") or ""
        if img.get("coverType") == "poster" and url.startswith("https://"):
            return url
    return ""


def slim_rate(size_bytes, minutes) -> float:
    """Débit en Mo par minute (0 si inconnu)."""
    try:
        return float(size_bytes) / 1e6 / float(minutes) if minutes else 0.0
    except (TypeError, ValueError):
        return 0.0


def slim_floors(qdefs: list) -> Dict[int, float]:
    """Plus petit minimum (Mo/min) par résolution, d'après les qualités de l'*arr.

    Un minimum à 0 n'est pas un plancher : c'est « pas de minimum ». Radarr
    en met à BR-DISK et Raw-HD, classées 1080p ; les compter faisait un
    plancher 1080p de 0, et chaque film 1080p était exclu (« plancher
    inconnu »).
    """
    floors: Dict[int, float] = {}
    for q in qdefs or []:
        res = ((q.get("quality") or {}).get("resolution")) or 0
        try:
            low = float(q.get("minSize") or 0)
        except (TypeError, ValueError):
            continue
        if res in (1080, 2160) and low > 0:
            floors[res] = min(floors.get(res, 1e9), low)
    return floors


def _cf_names(item: Dict) -> Set[str]:
    return {c.get("name") for c in item.get("customFormats") or [] if c.get("name")}


def _resolution(item: Dict) -> int:
    return (((item.get("quality") or {}).get("quality") or {}).get("resolution")) or 0


def _slim_state_status(key: str, st: Dict, now: float) -> Optional[Tuple[str, str]]:
    """Pure : titre en cours de remplacement, mis de côté ou vérifié récemment."""
    if any(p.get("key") == key for p in st["pending"].values()):
        return "pending", "remplacement en cours"
    if key in st.get("failed", {}) and now - st["failed"][key] < SLIM_FAILED_RETRY_HOURS * 3600:
        return "failed", "mis de côté 24 h (recherche en échec ou release écartée)"
    if key in st["checked"] and now - st["checked"][key] < SLIM_RECHECK_DAYS * 86400:
        return "checked", f"vérifié, revu après {SLIM_RECHECK_DAYS:g} jours"
    return None


def slim_ignored(item: Dict, st: Dict) -> str:
    """Pure : l'étiquette Radarr/Sonarr qui tient ce titre à l'écart ("" : aucune).

    ``st["ignored_tags"]`` : id -> nom, pour l'*arr de ce titre (engine.slim_ignored_tags).
    """
    tags = st.get("ignored_tags") or {}
    return next((tags[t] for t in item.get("tags") or [] if t in tags), "")


def slim_movie_status(m: Dict, st: Dict, floors: Dict[int, float],
                      now: float) -> Tuple[str, str, float]:
    """Pure : (statut, raison, lourdeur) d'un film ; « candidate » = à vérifier.

    Lourdeur : Mo par minute rapportés au plancher de sa résolution.
    """
    f = m.get("movieFile") or {}
    if f"movie:{m.get('id')}" in st.get("excluded", {}):
        return "excluded", "exclu à la main", 0.0
    if slim_ignored(m, st):
        return "excluded", f"exclu par étiquette ({slim_ignored(m, st)})", 0.0
    if not m.get("monitored"):
        return "excluded", "non surveillé", 0.0
    if not (m.get("hasFile") and f.get("size")):
        return "excluded", "pas de fichier", 0.0
    rate = slim_rate(f.get("size"), m.get("runtime"))
    floor = floors.get(_resolution(f)) or min(floors.values() or [0]) or 0
    weight = rate / floor if rate and floor else 0.0
    known = _slim_state_status(f"movie:{m.get('id')}", st, now)
    if known:
        return known[0], known[1], weight
    if not rate:
        return "excluded", "durée inconnue (Radarr)", 0.0
    if not floor:
        return "excluded", ("plancher inconnu : aucune taille minimale réglée dans "
                            "Radarr (Settings > Quality)"), 0.0
    if rate * state.SLIM_RATIO < floor:     # même 40 % plus léger, ce serait sous le plancher
        return "excluded", (f"déjà léger ({rate:.0f} Mo/min, plancher {floor:.0f} : "
                            f"{state.SLIM_RATIO:.0%} passerait dessous)"), weight
    return "candidate", "à vérifier", weight


def slim_movie_candidates(movies: list, st: Dict, floors: Dict[int, float],
                          now: float) -> list:
    """Films à vérifier : remis en tête à la main d'abord, puis du plus lourd
    (Mo/min rapporté au plancher) au plus léger."""
    out = []
    for m in movies:
        status, _, weight = slim_movie_status(m, st, floors, now)
        if status == "candidate":
            out.append((weight, f"movie:{m.get('id')}", m))
    return [(k, m) for _, k, m in sorted(out, key=lambda x: slim_queue_order(
        x[1], x[0], st, x[2]["movieFile"].get("size") or 0))]


def slim_queue_order(key: str, weight: float, st: Dict, size: float = 0) -> Tuple:
    """Pure : clé de tri de la file -- remis en tête à la main (le plus ancien
    d'abord), puis du plus lourd au plus léger ; en octets plutôt qu'en Mo par
    minute quand le disque est presque plein (``st["by_size"]``)."""
    soon = st.get("soon", {})
    return (0, soon[key], 0.0) if key in soon else (1, 0.0, -(size if st.get("by_size") else weight))


def slim_season_status(s: Dict, season: Dict, st: Dict, floors: Dict[int, float],
                       now: float, anime_ok: bool = False) -> Tuple[str, str, float]:
    """Pure : (statut, raison, lourdeur) d'une saison ; « candidate » = à vérifier.

    Animes exclus sauf `anime_ok` : Sonarr v4 cherche une saison d'anime
    épisode par épisode (SearchAnimeSeason), soit ~8 requêtes par épisode et
    par indexeur -- 200 pour une saison de 24, ce qui dépasse le délai de
    5 min et déclenche les limites des trackers (CZTeam « Rate limit
    reached », 11/12/2026). La v5 ne le fait plus pour une saison diffusée.
    """
    from datetime import datetime

    low = min(floors.values() or [0]) or 0
    runtime = s.get("runtime") or 0
    n = season.get("seasonNumber") or 0
    stats = season.get("statistics") or {}
    # comme Sonarr l'affiche : épisodes diffusés et surveillés (ou avec un
    # fichier) ; un épisode non surveillé et absent ne rend pas la saison
    # incomplète, un épisode pas encore diffusé non plus
    files, total = stats.get("episodeFileCount") or 0, stats.get("episodeCount") or 0
    if f"series:{s.get('id')}" in st.get("excluded", {}):
        return "excluded", "exclu à la main (série entière)", 0.0
    if slim_ignored(s, st):
        return "excluded", f"exclu par étiquette ({slim_ignored(s, st)})", 0.0
    if not s.get("monitored"):
        return "excluded", "série non surveillée", 0.0
    if not runtime:
        return "excluded", "durée des épisodes inconnue (Sonarr)", 0.0
    if not low:
        return "excluded", ("plancher inconnu : aucune taille minimale réglée dans "
                            "Sonarr (Settings > Quality)"), 0.0
    if s.get("seriesType") == "anime" and not anime_ok:
        return "excluded", "anime (Sonarr v4 : une recherche par épisode)", 0.0
    if n < 1:
        return "excluded", "épisodes spéciaux", 0.0
    if not season.get("monitored"):
        return "excluded", "saison non surveillée", 0.0
    if not total:
        return "excluded", "aucun épisode diffusé", 0.0
    if not files or files != total:
        return "excluded", f"saison incomplète ({files}/{total})", 0.0
    if stats.get("nextAiring"):
        return "excluded", "en cours de diffusion", 0.0    # le pack n'existe pas encore
    try:
        prev = stats.get("previousAiring")
        age = now - datetime.fromisoformat(prev.replace("Z", "+00:00")).timestamp()
    except Exception:
        age = 0
    if age < SLIM_SEASON_MIN_AGE_DAYS * 86400:
        return "excluded", f"terminée depuis moins de {SLIM_SEASON_MIN_AGE_DAYS:g} jours", 0.0
    rate = slim_rate(stats.get("sizeOnDisk"), runtime * files)
    weight = rate / low
    known = _slim_state_status(f"season:{s.get('id')}:{n}", st, now)
    if known:
        return known[0], known[1], weight
    if rate * state.SLIM_RATIO < low:
        return "excluded", (f"déjà léger ({rate:.0f} Mo/min, plancher {low:.0f} : "
                            f"{state.SLIM_RATIO:.0%} passerait dessous)"), weight
    return "candidate", "à vérifier", weight


def slim_season_candidates(series: list, st: Dict, floors: Dict[int, float],
                           now: float, anime_ok: bool = False) -> list:
    """Saisons complètes et terminées à vérifier, de la plus lourde à la plus légère."""
    out = []
    for s in series:
        for season in s.get("seasons") or []:
            status, _, weight = slim_season_status(s, season, st, floors, now, anime_ok)
            if status == "candidate":
                n = season.get("seasonNumber") or 0
                out.append((weight, f"season:{s.get('id')}:{n}", s, n,
                            (season.get("statistics") or {}).get("sizeOnDisk") or 0))
    return [(k, s, n) for _, k, s, n, _ in sorted(out, key=lambda x: slim_queue_order(x[1], x[0], st, x[4]))]


def _slim_rejection_ok(reasons) -> bool:
    """Seules les raisons « le fichier présent est déjà aussi bien » sont admises."""
    for r in reasons or []:
        r = str(r).lower()
        if "queue" in r or "blocklist" in r:
            return False
        if not ("existing file" in r or "upgrade" in r or "cutoff" in r):
            return False
    return True


def slim_content(profile: Optional[Dict]) -> Set[str]:
    """Pure : formats de contenu à ne jamais perdre pour ce profil.

    Ceux que le profil note au moins ``SLIM_CONTENT_MIN_SCORE`` : dans un
    profil VO, la VF (50) n'en fait pas partie, une VO seule plus légère
    peut donc remplacer une MULTi. Profil illisible : tous (prudence).
    """
    items = (profile or {}).get("formatItems") or []
    if not items:
        return set(SLIM_CONTENT_CFS)
    scores = {i.get("name"): i.get("score") or 0 for i in items}
    return {c for c in SLIM_CONTENT_CFS if scores.get(c, 0) >= SLIM_CONTENT_MIN_SCORE}


# Mots qui désignent une autre version du film (plus longue ou remontée), lus
# dans l'édition que Radarr extrait du nom (pas Remastered, IMAX, Theatrical,
# Anniversary : même montage).
_CUT_WORDS = {"extended": "extended", "director": "directors", "directors": "directors",
              "uncut": "uncut", "unrated": "unrated", "uncensored": "uncensored",
              "final": "final", "ultimate": "ultimate", "redux": "redux",
              "special": "special", "assembly": "assembly", "recut": "recut",
              "despecialized": "despecialized"}
# Fichier plus long que la durée TMDb d'au moins ça : version longue, même si
# son nom ne le dit pas.
SLIM_LONG_CUT_MINUTES = 5
SLIM_LONG_CUT_SHARE = 0.05


def _cut_key(edition: Optional[str]) -> Set[str]:
    """Pure : la version (director's cut, extended...) d'une édition Radarr."""
    words = re.findall(r"[a-z]+", str(edition or "").lower().replace("'", ""))
    return {_CUT_WORDS[w] for w in words if w in _CUT_WORDS}


def _runtime_minutes(media_runtime) -> float:
    """Pure : « 2:43:12 » / « 43:12 » (MediaInfo de Radarr) -> minutes ; 0 si illisible."""
    try:
        parts = [float(x) for x in str(media_runtime or "").split(":")]
    except ValueError:
        return 0.0
    if len(parts) == 3:
        return parts[0] * 60 + parts[1] + parts[2] / 60
    if len(parts) == 2:
        return parts[0] + parts[1] / 60
    return 0.0


def _slim_cut(files: list, runtime: Optional[float]) -> Tuple[bool, Set[str], float]:
    """Pure : (fichier en version longue ?, sa version connue, sa durée en minutes).

    Version longue si : format « Special Edition », édition Radarr qui nomme
    une version (director's cut, extended...), ou durée réelle (MediaInfo)
    au-delà de la durée TMDb de 5 min et 5 % -- pour un fichier dont le nom
    ne dit rien.
    """
    cut: Set[str] = set()
    long_cut, minutes = False, 0.0
    for f in files:
        cut |= _cut_key(f.get("edition"))
        if "Special Edition" in _cf_names(f):
            long_cut = True
        minutes = max(minutes, _runtime_minutes((f.get("mediaInfo") or {}).get("runTime")))
    if runtime and minutes >= runtime + max(SLIM_LONG_CUT_MINUTES, SLIM_LONG_CUT_SHARE * runtime):
        long_cut = True
    return long_cut or bool(cut), cut, minutes


# Versions plus longues à signaler, et leur nom. Pas « special » (une édition
# spéciale est souvent le même montage) ni « despecialized ».
SLIM_LONG_CUTS = {"extended": "version longue", "directors": "director's cut", "uncut": "uncut",
                  "unrated": "unrated", "uncensored": "non censurée", "final": "final cut",
                  "ultimate": "ultimate cut", "redux": "redux", "assembly": "assembly cut",
                  "recut": "recut"}
# Le titre lui-même, lu après l'année (avant, c'est le nom du film) : Radarr
# n'en tire une édition que pour certains mots anglais (« Director.Cut » sans
# s, « DC » ou « VERSION LONGUE » lui échappent).
_AFTER_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)(.*)", re.S)
_LONG_TITLE = [(cut, re.compile(rf"(?<![^\W_])(?:{words})(?![^\W_])")) for cut, words in (
    ("extended", r"extended|(?:version|edition|édition|v)[ ._-]?(?:longue|integrale|intégrale|etendue|étendue)"
                 r"|(?:edition|édition|version)[ ._-]rallong[eé]e"),
    ("directors", r"director'?s?[ ._-]?(?:cut|edition|version)|montage[ ._-]du[ ._-]r[eé]alisateur"
                  r"|version[ ._-](?:du[ ._-])?r[eé]alisateur"),
    ("uncut", r"uncut"), ("unrated", r"unrated"),
    ("uncensored", r"uncensored|(?:version[ ._-])?non[ ._-]censur[eé]e?"),
    ("final", r"final[ ._-]cut"), ("ultimate", r"ultimate[ ._-](?:cut|edition|version)"),
    ("redux", r"redux"), ("assembly", r"assembly[ ._-]cut"), ("recut", r"recut"))]
_DC = re.compile(r"(?<![^\W_])(?<!-)DC(?![^\W_])")   # director's cut : en capitales, pas le groupe « -DC »
_THEATRICAL = re.compile(r"theatrical|(?:version|montage)[ ._-]cin[eé]ma")


def _title_cuts(title: str) -> Set[str]:
    """Pure : les versions longues que nomme un titre, après l'année ; vide aussi
    quand il se dit version cinéma."""
    m = _AFTER_YEAR.search(title)
    after = m.group(1) if m else ""
    low = after.lower().replace("\u2019", "'")
    if _THEATRICAL.search(low):
        return set()
    return {cut for cut, words in _LONG_TITLE if words.search(low)} | ({"directors"} if _DC.search(after) else set())


def slim_long_kinds(r: Dict) -> list:
    """Pure : les versions longues que nomme une release ([] : aucune) : son
    titre d'abord, puis l'édition qu'en a tirée Radarr."""
    edition, title = str(r.get("edition") or ""), str(r.get("title") or "")
    if "theatrical" in edition.lower() or _THEATRICAL.search(title.lower()):
        return []
    cuts = _title_cuts(title) | _cut_key(edition)
    return [name for c, name in SLIM_LONG_CUTS.items() if c in cuts]


# Trois noms du même montage, selon l'éditeur.
_LONG_SAME = {"unrated": "uncut", "non censurée": "uncut"}


def slim_new_kinds(kinds, have) -> list:
    """Pure : les versions de ``kinds`` absentes de ``have``."""
    known = {_LONG_SAME.get(k, k) for k in have}
    return [k for k in kinds if _LONG_SAME.get(k, k) not in known]


def slim_long_have(files: list, runtime: Optional[float]) -> Optional[Set[str]]:
    """Pure : les versions longues que sont déjà les fichiers d'un film.

    Vide pour la version cinéma (ou une « édition spéciale » qui n'est pas
    plus longue). None quand le fichier est plus long, ou pourrait l'être,
    sans que son nom dise laquelle : une release serait peut-être la même.
    """
    kinds = set()
    for f in files:
        # tous les noms qu'il a eus : celui de la release dit la version quand
        # Radarr l'a renommé sans elle
        for name in ("", f.get("sceneName"), f.get("originalFilePath"), f.get("relativePath")):
            kinds |= set(slim_long_kinds({"edition": f.get("edition"), "title": name}))
    long_cut, _, minutes = _slim_cut(files, runtime)
    if kinds or not long_cut:
        return kinds
    normal = runtime and 0 < minutes < runtime + max(SLIM_LONG_CUT_MINUTES, SLIM_LONG_CUT_SHARE * runtime)
    return set() if normal else None


def hours_text(minutes: float) -> str:
    """Pure : 192.4 -> « 3 h 12 »."""
    return f"{round(minutes) // 60} h {round(minutes) % 60:02d}"


def slim_current_cut(files: list, runtime: Optional[float]) -> str:
    """Pure : ce qu'est le fichier actuel : « version longue, 3 h 12 au lieu de 2 h 24 sur TMDb »."""
    have = slim_long_have(files, runtime)
    minutes = _slim_cut(files, runtime)[2]
    kinds = [k for k in SLIM_LONG_CUTS.values() if k in (have or ())]
    text = ", ".join(kinds) or "version cinéma"
    if minutes:
        text += f", {hours_text(minutes)}" + (
            f" au lieu de {hours_text(runtime)} sur TMDb" if kinds and runtime else "")
    return text


def slim_files_seen(files: list) -> list:
    """Pure : les fichiers en place au moment du choix, [id, taille] chacun."""
    return [[f.get("id"), f.get("size") or 0] for f in files]


def slim_files_new(files: list, entry: Dict) -> list:
    """Pure : les fichiers en place arrivés depuis que ``entry`` a été choisie.

    Radarr/Sonarr donnent un nouvel id à chaque fichier importé. Le même id
    ou la même taille : c'est l'ancien (renommé, ou relu après un disque
    absent). Un fichier supprimé depuis ne compte pas. Choisie par un Délest
    qui ne notait pas les fichiers : la taille totale seule.
    """
    had = entry.get("had")
    if had is None:
        total = sum(f.get("size") or 0 for f in files)
        return list(files) if total and entry.get("before") and total != entry["before"] else []
    ids, sizes = {i for i, _ in had if i is not None}, {s for _, s in had if s}
    return [f for f in files if f.get("id") not in ids and (f.get("size") or 0) not in sizes]


# Étapes du tri d'une release (_slim_verdict), de la première écartée à la
# retenue : plus l'étape est haute, plus la release est passée près.
SLIM_STAGES = {1: "refusée par Radarr/Sonarr", 2: "pas un pack de la saison",
               3: "résolution plus basse", 4: "contenu perdu", 5: "autre version",
               6: "pas assez légère", 7: "score trop bas",
               8: "une meilleure release existe", 9: "retenue"}
SLIM_KEPT = 9
SLIM_MATCH = 6         # au-delà de « autre version » : même résolution, contenu, version


def _slim_context(releases: list, files: list, season: Optional[int],
                  content: Optional[Set[str]], runtime: Optional[float]) -> Optional[Dict]:
    """Pure : ce que les fichiers actuels imposent à une release (None sans fichier)."""
    if not files:
        return None
    content = SLIM_CONTENT_CFS if content is None else content
    long_cut, cut, minutes = _slim_cut(files, runtime)
    ctx = {"season": season, "size_now": sum(f.get("size") or 0 for f in files),
           "res_now": min(_resolution(f) for f in files),
           "keep": set.intersection(*[_cf_names(f) & content for f in files]),
           "long_cut": long_cut, "cut": cut, "minutes": minutes,
           "score_now": max(f.get("customFormatScore") or 0 for f in files)}
    acceptable = [r for r in releases if _slim_verdict(r, ctx, float("inf"), stop=3)[0] >= 3]
    ctx["best_score"] = max((r.get("customFormatScore") or 0 for r in acceptable), default=None)
    return ctx


def _slim_verdict(r: Dict, ctx: Dict, ratio: float, stop: int = SLIM_KEPT) -> Tuple[int, str]:
    """Pure : (étape atteinte, raison) pour une release ; SLIM_KEPT = retenue.

    Ordre des exigences : seules raisons de refus admises côté *arr « déjà
    aussi bien » ; pack de la bonne saison ; même résolution ou mieux ; tout
    le contenu valorisé par le profil (voir slim_content) ; jamais une
    version plus courte ni une autre version (voir _slim_cut) ; taille <=
    ``ratio`` ; score >= score actuel - SLIM_SCORE_SLACK ; et aucune autre
    release acceptable ne la dépasse de 500 (sinon l'*arr la remplacerait
    aussitôt). ``stop`` : s'arrêter avant cette étape (calcul du contexte).
    """
    if not (r.get("approved") or _slim_rejection_ok(r.get("rejections"))):
        bad = [str(x) for x in r.get("rejections") or [] if not _slim_rejection_ok([x])]
        return 1, (bad or ["refusée"])[0]
    season = ctx["season"]
    if season is not None and not (r.get("fullSeason")
                                   and (r.get("mappedSeasonNumber") or r.get("seasonNumber")) == season):
        return 2, ("épisode(s) seul(s)" if not r.get("fullSeason")
                   else f"pack d'une autre saison (S{r.get('seasonNumber') or 0:02d})")
    if stop <= 3:
        return 3, ""
    if _resolution(r) < ctx["res_now"]:
        return 3, f"{_resolution(r) or '?'}p au lieu de {ctx['res_now']}p"
    missing = ctx["keep"] - _cf_names(r)
    if missing:
        return 4, "sans " + ", ".join(SLIM_CONTENT_LABELS.get(c, c) for c in sorted(missing))
    rel_cut = _cut_key(r.get("edition"))
    if ctx["long_cut"] and not ("Special Edition" in _cf_names(r) or rel_cut):
        return 5, "version normale, l'actuelle est longue"   # version longue -> normale : jamais
    if not ctx["cut"] <= rel_cut:                            # director's cut -> extended : jamais
        return 5, ("version " + (", ".join(sorted(rel_cut)) or "normale")
                   + " au lieu de " + ", ".join(sorted(ctx["cut"])))
    size, size_now = r.get("size") or 0, ctx["size_now"]
    if not (size and size <= ratio * size_now):
        return 6, (f"{size / size_now:.0%} de l'actuel, il faut <= {ratio:.0%}"
                   if size and size_now else "taille inconnue")
    score = r.get("customFormatScore") or 0
    if score < ctx["score_now"] - SLIM_SCORE_SLACK:
        return 7, f"score {score}, l'actuel fait {ctx['score_now']} (écart max {SLIM_SCORE_SLACK})"
    if score + 500 <= (ctx["best_score"] or 0):
        return 8, (f"score {score}, une autre fait {ctx['best_score']} : "
                   "Radarr/Sonarr la reprendraient aussitôt")
    return SLIM_KEPT, ""


def _slim_matches(releases: list, files: list, season: Optional[int],
                  ratio: float, content: Optional[Set[str]] = None,
                  runtime: Optional[float] = None) -> list:
    """Releases au même contenu, classées comme l'*arr les garderait.

    ``files`` : fichiers actuels (un film, ou tous les épisodes de la saison).
    Exigences : voir _slim_verdict. ``runtime`` : durée TMDb du film, en minutes.
    """
    ctx = _slim_context(releases, files, season, content, runtime)
    if not ctx:
        return []
    picks = [r for r in releases if _slim_verdict(r, ctx, ratio)[0] == SLIM_KEPT]
    return sorted(picks, key=lambda r: (-(r.get("customFormatScore") or 0), r["size"]))


def slim_explain(releases: list, files: list, season: Optional[int] = None,
                 content: Optional[Set[str]] = None, runtime: Optional[float] = None,
                 limit: int = 10) -> Dict:
    """Pure : le détail d'une vérification, pour l'interface.

    ``closest`` : les releases passées le plus près d'être prises (étape la
    plus haute, puis la plus légère), chacune avec sa raison ; ``stages`` :
    combien se sont arrêtées à chaque étape.
    """
    ctx = _slim_context(releases, files, season, content, runtime)
    langs = slim_langs_needed(files)
    out: Dict = {"seen": len(releases), "stages": {}, "closest": [],
                 "langs": {k: sorted(v) for k, v in langs.items()},
                 "size": ctx["size_now"] if ctx else 0, "score": ctx["score_now"] if ctx else 0,
                 "keep": sorted(SLIM_CONTENT_LABELS.get(c, c) for c in ctx["keep"]) if ctx else [],
                 "cut": sorted(ctx["cut"]) if ctx else [],
                 "long_cut": bool(ctx and ctx["long_cut"])}
    if not ctx:
        return out
    rows = []
    for r in releases:
        stage, why = _slim_verdict(r, ctx, state.SLIM_RATIO)
        out["stages"][SLIM_STAGES[stage]] = out["stages"].get(SLIM_STAGES[stage], 0) + 1
        rows.append((stage, r, why))
    rows.sort(key=lambda x: (-x[0], x[1].get("size") or 0))
    for stage, r, why in rows[:limit]:
        out["closest"].append({
            "title": r.get("title"), "indexer": r.get("indexer"), "size": r.get("size") or 0,
            "score": r.get("customFormatScore") or 0, "resolution": _resolution(r),
            "formats": sorted(_cf_names(r)), "stage": stage, "step": SLIM_STAGES[stage],
            "why": why})
    return out


SLIM_REJECTED_REASON = "écartée après téléchargement (langues manquantes)"


def slim_mark_rejected(releases: list, titles) -> list:
    """Pure : les releases déjà écartées après téléchargement, refusées d'office."""
    titles = set(titles or ())
    return [{**r, "approved": False, "rejections": [SLIM_REJECTED_REASON]}
            if r.get("title") in titles else r for r in releases]


def slim_pick(releases: list, files: list, season: Optional[int] = None,
              content: Optional[Set[str]] = None,
              runtime: Optional[float] = None) -> Optional[Dict]:
    """Choisir la release qui allège sans rien perdre, ou None (voir _slim_matches)."""
    picks = _slim_matches(releases, files, season, state.SLIM_RATIO, content, runtime)
    return picks[0] if picks else None


def slim_why_not(releases: list, files: list, season: Optional[int] = None,
                 content: Optional[Set[str]] = None,
                 runtime: Optional[float] = None) -> str:
    """Pure : pourquoi rien n'a été pris, en une phrase (pour la notification)."""
    size_now = sum(f.get("size") or 0 for f in files)
    same = _slim_matches(releases, files, season, float("inf"), content, runtime)
    if not same:
        content = SLIM_CONTENT_CFS if content is None else content
        kept = set.intersection(*[_cf_names(f) & content for f in files]) if files else set()
        what = [SLIM_CONTENT_LABELS[c] for c in sorted(kept, key=list(SLIM_CONTENT_LABELS).index)]
        long_cut, cut, minutes = _slim_cut(files, runtime)
        if cut:
            what = [w for w in what if w != "version longue"]
            what.append("la même version (" + ", ".join(sorted(cut)) + ")")
        elif long_cut and "version longue" not in what:
            what.append(f"la version longue ({minutes:.0f} min)")
        return (f"aucune release ne garde {', '.join(what)} avec un score assez proche"
                if what else "aucune release acceptable avec un score assez proche")
    light = min(same, key=lambda r: r["size"])
    pct = light["size"] / size_now if size_now else 0
    return (f"la plus légère au même contenu fait {fmt_size(light['size'])} "
            f"({pct:.0%} de l'actuel), il faut <= {state.SLIM_RATIO:.0%}")


SLIM_LONG_HEAVY = 1.5                # au-delà de cette part de l'actuel : après les autres


def slim_long_rows(releases: list, files: list, content: Optional[Set[str]] = None,
                   runtime: Optional[float] = None, rejected=None) -> list:
    """Pure : les versions longues d'un film que le fichier actuel n'est pas.

    Même résolution ou mieux et même contenu (VF, HDR...) que l'actuel, à
    n'importe quelle taille : c'est un choix de l'utilisateur, pas un
    allègement. Une release que l'*arr refuse seulement pour sa taille
    maximale (calculée sur la durée de la version cinéma) reste proposée,
    avec la raison. D'abord celles à peine plus lourdes que l'actuel
    (SLIM_LONG_HEAVY), la mieux notée en tête, puis la plus légère. Quand
    l'actuel est déjà une version longue : les autres montages seulement (un
    director's cut face à un extended) -- leur durée n'est connue d'aucun
    indexeur -- et rien si son nom ne dit pas laquelle (voir slim_long_have).
    """
    ctx = _slim_context(releases, files, None, content, runtime)
    have = slim_long_have(files, runtime) if ctx else None
    if have is None:
        return []
    rejected, rows = set(rejected or ()), []
    for r in releases:
        kinds = slim_long_kinds(r)
        reasons = [] if r.get("approved") else [str(x) for x in r.get("rejections") or []]
        too_big = [x for x in reasons if "larger than maximum" in x.lower()]
        if not slim_new_kinds(kinds, have) or r.get("title") in rejected or not r.get("size") \
                or not (r.get("approved") or reasons) \
                or not _slim_rejection_ok([x for x in reasons if x not in too_big]) \
                or _resolution(r) < ctx["res_now"] or ctx["keep"] - _cf_names(r):
            continue
        notes = []
        if too_big:
            notes.append("au-dessus de la taille maximale réglée dans Radarr")
        score = r.get("customFormatScore") or 0
        if score + 500 <= max(ctx["best_score"] or 0, ctx["score_now"]):
            notes.append("moins bien notée : Radarr pourrait la remplacer ensuite")
        rows.append({
            "guid": r.get("guid"), "title": r.get("title"), "indexer": r.get("indexer"),
            "size": r["size"], "score": score, "resolution": _resolution(r),
            "formats": sorted(_cf_names(r)), "long": kinds, "why": " ; ".join(notes),
            "languages": [x.get("name") for x in r.get("languages") or []
                          if isinstance(x, dict) and x.get("name")],
            "seeders": r.get("seeders")})
    return sorted(rows, key=lambda x: (x["size"] > SLIM_LONG_HEAVY * ctx["size_now"], -x["score"], x["size"]))


def slim_search_rows(releases: list, files: list, season: Optional[int] = None,
                     content: Optional[Set[str]] = None, runtime: Optional[float] = None,
                     rejected=None, limit: int = 80) -> list:
    """Pure : les releases d'une recherche lancée à la main, pour en choisir une.

    Chacune avec l'étape où Délest s'arrêterait et sa raison. ``match`` :
    elle garde ce que le fichier actuel a -- pack de la bonne saison, pas
    refusée par l'*arr pour une raison bloquante, même résolution ou mieux,
    même contenu, même version. ``pickable`` : en plus, plus légère que
    l'actuel ; le reste (taille exacte, score) est le choix de l'utilisateur. Une release déjà
    écartée après téléchargement (``rejected``) reste proposée : les langues
    sont de toute façon vérifiées à l'import. ``auto`` : celle que Délest
    prendrait seul. ``long`` : pour un film, les versions longues que nomme
    la release et que l'actuel n'est pas (voir slim_long_rows) ; proposée même plus
    lourde.
    """
    ctx = _slim_context(releases, files, season, content, runtime)
    if not ctx:
        return []
    rejected = set(rejected or ())
    auto = slim_pick(slim_mark_rejected(releases, rejected), files, season, content, runtime)
    longs = {} if season is not None else {
        x["guid"]: x for x in slim_long_rows(releases, files, content, runtime) if x["guid"]}
    rows = []
    for r in releases:
        stage, why = _slim_verdict(r, ctx, state.SLIM_RATIO)
        size = r.get("size") or 0
        long_cut = longs.get(r.get("guid"))
        if long_cut and stage != SLIM_KEPT:
            why = " ; ".join(x for x in ("" if size < ctx["size_now"] else "plus lourde que l'actuelle",
                                         long_cut["why"]) if x)
        light = 0 < size < ctx["size_now"]
        match = stage >= SLIM_MATCH
        rows.append({
            "guid": r.get("guid"), "title": r.get("title"), "indexer": r.get("indexer"),
            "size": size, "score": r.get("customFormatScore") or 0, "resolution": _resolution(r),
            "formats": sorted(_cf_names(r)),
            "languages": [x.get("name") for x in r.get("languages") or []
                          if isinstance(x, dict) and x.get("name")],
            "protocol": r.get("protocol"), "seeders": r.get("seeders"), "age": r.get("age"),
            "stage": stage,
            "step": ", ".join(long_cut["long"]) if long_cut and stage != SLIM_KEPT else SLIM_STAGES[stage],
            "why": why or ("" if light or long_cut else "pas plus légère que l'actuelle"),
            "match": match or bool(long_cut), "long": long_cut["long"] if long_cut else [],
            "pickable": bool(r.get("guid") and r.get("indexerId") is not None
                             and (long_cut or match and light)),
            "auto": auto is r, "rejected_before": r.get("title") in rejected})
    rows.sort(key=lambda x: (not x["pickable"], -x["stage"], x["size"]))
    return rows[:limit]
