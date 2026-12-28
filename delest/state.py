"""Settings, state, titles excluded by hand, history."""

import json
import re
import threading
import time
import zlib
from pathlib import Path
from typing import Dict, Optional

from .common import CONFIG_DIR, env, log


# ---------------------------------------------------------------------------
# Réglages et état : remplacer un film ou une saison complète par une
# release plus légère au contenu identique (VF, 2160p, HDR, version longue
# conservés). Radarr/Sonarr ne remplacent jamais un fichier pour sa taille :
# Délest cherche (un titre à la fois), grabbe, et force l'import
# (ManualImport, qui remplace l'ancien fichier sans repasser par « not an
# upgrade »).
# ---------------------------------------------------------------------------
SLIM_ENABLED = env("DELEST_ENABLED", "false").lower() in ("1", "true", "yes")
SLIM_INTERVAL = float(env("DELEST_INTERVAL_MINUTES", "30") or 30) * 60
SLIM_INTERVAL_ENV = SLIM_INTERVAL      # valeur du .env ; la page peut la remplacer
SLIM_INTERVAL_BOUNDS = (5, 720)        # minutes acceptées depuis Délest
SLIM_RATIO = float(env("DELEST_RATIO", "0.6") or 0.6)          # nouvelle taille <= 60 %
SLIM_RATIO_ENV = SLIM_RATIO            # valeur du .env ; la page peut la remplacer
SLIM_RATIO_BOUNDS = (20, 90)           # pourcentages acceptés depuis Délest
SLIM_RECHECK_DAYS = float(env("DELEST_RECHECK_DAYS", "14") or 14)
SLIM_SEASON_MIN_AGE_DAYS = float(env("DELEST_SEASON_MIN_AGE_DAYS", "14") or 14)
SLIM_MAX_PENDING = int(env("DELEST_MAX_PENDING", "3") or 3)
SLIM_MAX_PENDING_ENV = SLIM_MAX_PENDING  # valeur du .env ; la page peut la remplacer
SLIM_MAX_PENDING_BOUNDS = (1, 10)        # remplacements en parallèle acceptés depuis Délest
# Recherche à part des versions longues (longcuts) : un film toutes les N
# minutes, 0 = jamais ; la page peut la remplacer.
SLIM_LONG_SCAN = max(0.0, float(env("DELEST_LONG_SCAN_MINUTES", "120") or 0)) * 60
SLIM_LONG_SCAN_ENV = SLIM_LONG_SCAN
SLIM_LONG_SCAN_BOUNDS = (30, 1440)
# Étiquettes Radarr/Sonarr des titres auxquels Délest ne touche jamais.
SLIM_IGNORE_TAGS = [t.strip().lower() for t in env("DELEST_IGNORE_TAG", "delest-ignore").split(",") if t.strip()]
# Sous cette place libre (octets, 0 = jamais), les titres qui en libèrent le
# plus passent d'abord, au lieu des plus lourds par minute.
SLIM_LOW_SPACE = max(0.0, float(env("DELEST_LOW_SPACE_GB", "100") or 0)) * 1024 ** 3
SLIM_STATE_FILE = CONFIG_DIR / "slim_state.json"
SLIM_PENDING_DAYS = 7
# Formats qui disent ce qu'il y a DANS le fichier : jamais perdus en allégeant,
# du moins ceux que le profil du titre valorise (voir slim_content) : la VF
# compte dans un profil MULTi (2500), pas dans un profil VO (50).
SLIM_CONTENT_CFS = {"Language: Original + French", "HDR", "Special Edition", "2160p"}
SLIM_CONTENT_LABELS = {"Language: Original + French": "VF", "2160p": "2160p",
                       "HDR": "HDR", "Special Edition": "version longue"}
# Valeur à partir de laquelle un format compte : le seuil de remplacement de
# Recyclarr (min_upgrade_format_score).
SLIM_CONTENT_MIN_SCORE = 500
# Écart de score toléré (groupe, streaming...) : sous le seuil de 500 de
# Recyclarr, sinon Radarr/Sonarr reprendraient l'ancienne release ensuite.
SLIM_SCORE_SLACK = 400
# Titre dont la recherche a échoué (indexeurs trop lents...) : mis de côté
# un jour, le tour suivant passe au titre d'après au lieu de buter dessus.
SLIM_FAILED_RETRY_HOURS = 24
# Contrôles de santé Radarr/Sonarr qui signalent un indexeur en panne : on
# ne cherche pas avec des résultats incomplets (le titre serait marqué « rien
# de plus léger » pour 14 jours).
# Pas IndexerLongTermStatusCheck : un indexeur mort depuis plus de 6 h ne
# reviendra pas de sitôt, attendre ne changerait rien. Et au-delà de
# SLIM_MAX_PAUSE_HOURS de pause, on vérifie quand même.
SLIM_INDEXER_CHECKS = {"IndexerStatusCheck", "IndexerSearchCheck"}
SLIM_MAX_PAUSE_HOURS = 24
_slim_paused_since: Dict[str, float] = {}
# Alerte déjà notifiée, par appli (une par série d'échecs, pas une par tour).
_slim_alerts: Dict[str, str] = {}
_slim_last = 0.0
_SLIM_LOCK = threading.Lock()          # état partagé : vérification, imports, page
_slim_thread: Optional[threading.Thread] = None
# Vue d'ensemble de la page, gardée un moment (elle interroge les *arr).
SLIM_UI_CACHE_SECONDS = 120
# Pause choisie dans Délest : depuis quand (None : pas de pause).
SLIM_STOPPED: Optional[float] = None
# Écart minimal entre deux vérifications demandées à la main.
SLIM_TICK_GAP = 120
_SLIM_START_LOCK = threading.Lock()
_slim_ui_cache: Dict = {}


def load_slim_state() -> Dict:
    try:
        st = json.loads(SLIM_STATE_FILE.read_text())
    except Exception:
        st = {}
    st.setdefault("checked", {})
    st.setdefault("pending", {})
    st.setdefault("next", "movie")
    st.setdefault("failed", {})
    # Exclus à la main (Délest) : leur propre fichier, que la page modifie
    # pendant qu'une vérification tient l'état en mémoire ; jamais réécrits
    # depuis cet état.
    st["excluded"] = slim_excluded()
    return st


def save_slim_state(st: Dict) -> None:
    SLIM_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SLIM_STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: v for k, v in st.items() if k != "excluded"},
                              indent=1, sort_keys=True))
    tmp.replace(SLIM_STATE_FILE)


# Titres exclus à la main depuis Délest : un film ("movie:<id>" Radarr) ou
# une série entière ("series:<id>" Sonarr), jamais vérifiés ni remplacés.
_SLIM_EXCL_LOCK = threading.Lock()
SLIM_EXCLUDE_KEY = re.compile(r"^(movie|series):\d+$")


def _slim_excluded_file() -> Path:
    return SLIM_STATE_FILE.with_name("slim_excluded.json")


def slim_excluded() -> Dict[str, Dict]:
    """Exclus à la main : clé -> ``{"label", "at"}``."""
    try:
        data = json.loads(_slim_excluded_file().read_text())
        return {k: v for k, v in data.items() if SLIM_EXCLUDE_KEY.match(k)}
    except Exception:
        return {}


def slim_set_excluded(key: str, excluded: bool, label: str = "") -> bool:
    """Exclut (ou rétablit) un film ou une série depuis Délest.

    Parameters
    ----------
    key : str
        ``movie:<id Radarr>`` ou ``series:<id Sonarr>`` (toutes ses saisons).
    excluded : bool
        True pour exclure, False pour rétablir.
    label : str, optional
        Le titre, pour la page et le journal.

    Returns
    -------
    bool
        Whether anything changed.

    Raises
    ------
    ValueError
        For any other key.
    """
    if not isinstance(key, str) or not SLIM_EXCLUDE_KEY.match(key):
        raise ValueError("clé attendue : movie:<id> ou series:<id>")
    label = str(label or key)[:200]
    with _SLIM_EXCL_LOCK:
        current = slim_excluded()
        if excluded == (key in current):
            return False
        if excluded:
            current[key] = {"label": label, "at": time.time()}
        else:
            label = current.pop(key).get("label") or label
        path = _slim_excluded_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=1, sort_keys=True, ensure_ascii=False))
        tmp.replace(path)
    _slim_ui_cache.clear()
    what = "série entière" if key.startswith("series:") else "film"
    log(f"slim: {label} {'excluded' if excluded else 'back'} from Délest ({key})")
    slim_record(None, {"result": "settings", "label": label},
                f"{'exclu' if excluded else 'rétabli'} à la main ({what})")
    return True


# Historique pour l'interface (slim_history.json, à côté de l'état) : le
# dernier résultat de chaque titre, avec le détail des releases vues, et un
# journal des derniers évènements.
SLIM_HISTORY_EVENTS = 300
_SLIM_HIST_LOCK = threading.Lock()


def _slim_history_file() -> Path:
    return SLIM_STATE_FILE.with_name("slim_history.json")


def load_slim_history() -> Dict:
    try:
        h = json.loads(_slim_history_file().read_text())
    except Exception:
        h = {}
    h.setdefault("titles", {})
    h.setdefault("events", [])
    return h


# Registre des gains (slim_gains.json) : un remplacement importé par ligne,
# jamais effacé. ``titles`` ne garde que le DERNIER résultat d'un titre : revu
# 14 jours plus tard (« rien de plus léger »), son gain y disparaissait.
_GAIN_TEXT = re.compile(r"\(([\d.]+) (o|Ko|Mo|Go|To) -> ([\d.]+) (o|Ko|Mo|Go|To)\)")
_UNITS = {u: 1024 ** i for i, u in enumerate(("o", "Ko", "Mo", "Go", "To"))}


def _slim_gains_file() -> Path:
    return SLIM_STATE_FILE.with_name("slim_gains.json")


def _gain(key: str, t: Dict) -> Dict:
    return {"key": key, "label": t.get("label"), "at": t.get("at"), "before": t["before"], "after": t["after"],
            **({"long": t["long"]} if t.get("long") else {})}


def slim_gains_from_history(h: Dict) -> list:
    """Pure : les gains retrouvés dans un historique d'avant le registre.

    Exacts pour un titre dont le dernier résultat est un import ; sinon lus
    dans le journal (« 64.0 Go -> 13.0 Go »), à l'arrondi près. Plus lourd
    qu'avant : une version longue choisie à la main.
    """
    out, seen = [], set()
    for key, t in h["titles"].items():
        if t.get("result") == "imported" and t.get("before") and t.get("after"):
            out.append(_gain(key, t))
            seen.add((key, round(t.get("at") or 0)))
    for e in h["events"]:
        if e.get("result") != "imported" or not e.get("key") or (e["key"], round(e.get("at") or 0)) in seen:
            continue
        m = _GAIN_TEXT.search(e.get("text") or "")
        if m:
            before, after = float(m[1]) * _UNITS[m[2]], float(m[3]) * _UNITS[m[4]]
            out.append(_gain(e["key"], {**e, "before": before, "after": after,
                                        "long": ["version longue"] if after >= before else None}))
    return sorted(out, key=lambda g: g["at"] or 0)


def _slim_gains(h: Dict) -> list:
    """Le registre (verrou de l'historique tenu) ; sans fichier, repris de ``h``."""
    try:
        data = json.loads(_slim_gains_file().read_text())
        if not isinstance(data, list):
            raise ValueError("liste attendue")
        return [g for g in data if isinstance(g, dict) and g.get("key") and g.get("before") and g.get("after")]
    except FileNotFoundError:
        return slim_gains_from_history(h)


def _slim_gains_write(gains: list) -> None:
    path = _slim_gains_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(gains, ensure_ascii=False, separators=(",", ":")))
    tmp.replace(path)


def slim_gains_init() -> None:
    """Au démarrage : créer le registre avant que l'historique n'oublie."""
    try:
        with _SLIM_HIST_LOCK:
            if not _slim_gains_file().exists():
                gains = _slim_gains(load_slim_history())
                _slim_gains_write(gains)
                log(f"slim: {len(gains)} past replacement(s) copied to the gains file")
    except Exception as exc:
        log(f"slim: gains file not created ({exc})")


def slim_gains() -> list:
    """Tous les remplacements importés, du plus ancien au plus récent."""
    with _SLIM_HIST_LOCK:
        h = load_slim_history()
        try:
            return _slim_gains(h)
        except Exception as exc:             # abîmé : jamais réécrit, l'historique en attendant
            log(f"slim: gains file unreadable ({exc}), using the history")
            return slim_gains_from_history(h)


def slim_version() -> str:
    """Change dès que la page a du nouveau à montrer : à comparer, rien d'autre.

    L'état, l'historique et les réglages sont des fichiers : leurs dates
    suffisent. Les relevés de la seedbox (chaque minute) ne comptent pas.
    """
    seen = []
    for f in sorted(SLIM_STATE_FILE.parent.glob("*.json")):
        if f.name == "seedbox_guard.json":
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        seen.append((f.name, st.st_mtime_ns, st.st_size))
    seen.append((bool(_slim_thread and _slim_thread.is_alive()), _slim_last, sorted(_slim_alerts.items())))
    return f"{zlib.crc32(repr(seen).encode()):08x}"


def slim_record(key: Optional[str], entry: Dict, text: str = "") -> None:
    """Noter un résultat (titre ``key``) ou un évènement (key None) ; jamais bloquant."""
    try:
        with _SLIM_HIST_LOCK:
            h = load_slim_history()
            if key:              # importé/abandonné complètent le grab, le reste remplace
                prev = h["titles"].get(key, {}) if entry.get("result") in ("imported", "lost") else {}
                h["titles"][key] = {**prev, **entry, "key": key}
            h["events"].insert(0, {"at": entry.get("at") or time.time(), "key": key,
                                   "label": entry.get("label") or (h["titles"].get(key) or {}).get("label"),
                                   "result": entry.get("result"), "text": text})
            del h["events"][SLIM_HISTORY_EVENTS:]
            path = _slim_history_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            t = h["titles"].get(key) or {}
            new_gain = entry.get("result") == "imported" and t.get("before") and t.get("after")
            tmp.write_text(json.dumps(h, ensure_ascii=False, separators=(",", ":")))
            tmp.replace(path)
            if new_gain:
                gains = _slim_gains(h)                     # sans fichier : repris de h, ce gain compris
                if not (_slim_gains_file().exists() and any(g["key"] == key and g.get("at") == t.get("at") for g in gains)):
                    _slim_gains_write([g for g in gains if (g["key"], g.get("at")) != (key, t.get("at"))] + [_gain(key, t)])
    except Exception as exc:
        log(f"slim: history not saved ({exc})")
