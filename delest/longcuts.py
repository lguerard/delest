"""Longer cuts: which movies exist in an extended / director's cut, never taken alone."""

import json
import threading
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

from . import common, state
from .common import fmt_size, log, notify
from .engine import _slim_title_releases, slim_ignored_tags, slim_indexer_trouble
from .rules import (slim_current_cut, slim_floors, slim_long_have, slim_long_rows,
                    slim_ignored, slim_movie_status, slim_new_kinds, _slim_poster)
from .state import (_SLIM_LOCK, load_slim_state, slim_record, _slim_paused_since, _slim_ui_cache,
                    SLIM_MAX_PAUSE_HOURS)

# ---------------------------------------------------------------------------
# Versions longues : signaler les films qui existent en version longue
# (extended, director's cut...), ou dans un autre montage que la version longue
# déjà là. Radarr en prendrait une qui
# sort, mais ne cherche jamais celles qui existent déjà ; Délest ne prend
# seul que les plus légères. Ici, rien n'est remplacé sans un choix.
#
# Deux sources : chaque vérification ou recherche d'un film (les releases
# sont déjà là, aucune requête de plus), et une recherche à part, à son
# rythme (state.SLIM_LONG_SCAN), pour les films que le tour ne visite pas.
# ---------------------------------------------------------------------------
LONG_RECHECK_DAYS = 60               # une version longue sort rarement : revu peu souvent
LONG_FAILED_RETRY_HOURS = 24
LONG_KEPT = 5                        # releases gardées par film
_LONG_LOCK = threading.Lock()


def _long_file() -> Path:
    return state.SLIM_STATE_FILE.with_name("slim_long.json")


def long_load() -> Dict:
    """``seen`` (clé -> heure), ``found`` (clé -> releases), ``hidden``,
    ``told`` (clé -> versions déjà notifiées), ``chosen``
    (clé -> choix fait à la main), ``last``."""
    try:
        d = json.loads(_long_file().read_text())
        d = d if isinstance(d, dict) else {}
    except Exception:
        d = {}
    for k in ("seen", "found", "hidden", "told", "chosen"):
        if not isinstance(d.get(k), dict):
            d[k] = {}
    d.setdefault("last", 0)
    return d


def _long_save(d: Dict) -> None:
    path = _long_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
    tmp.replace(path)


def long_note(key: str, item: Dict, files: list, releases: list, content, runtime,
              rejected=None, now: Optional[float] = None) -> int:
    """Noter les versions longues vues dans les releases d'un film ; jamais bloquant.

    Une notification par version (extended, director's cut...) encore jamais
    signalée pour ce film, même si elle disparaît puis revient ; rien pour un
    film masqué.

    Returns
    -------
    int
        Combien de releases en version longue.
    """
    try:
        now = time.time() if now is None else now
        rows = slim_long_rows(releases, files, content, runtime, rejected)
        have = sorted(slim_long_have(files, runtime) or ())
        current, before = slim_current_cut(files, runtime), sum(f.get("size") or 0 for f in files)
        label = f"{item.get('title')} ({item.get('year')})"
        with _LONG_LOCK:
            d = long_load()
            d["seen"][key] = now
            # choix fait, et arrivé : les montages écartés ce jour-là ne reviennent pas
            chosen = d["chosen"].get(key) or {}
            if chosen and chosen.get("file") != files[0].get("id"):
                rows = [r for r in rows if slim_new_kinds(r["long"], chosen.get("kinds") or ())]
            kinds = list(dict.fromkeys(k for r in rows for k in r["long"]))
            prev = d["found"].pop(key, None)
            if rows:
                d["found"][key] = {
                    "key": key, "label": label, "slug": item.get("titleSlug"),
                    "poster": _slim_poster(item), "at": (prev or {}).get("at") or now,
                    "seen": now, "file": files[0].get("id"),
                    "before": before, "current": current, "have": have, "kinds": kinds,
                    "count": len(rows), "rows": rows[:LONG_KEPT]}
            told = d["told"].get(key) or [k for r in (prev or {}).get("rows") or [] for k in r.get("long") or []]
            new = [] if key in d["hidden"] else slim_new_kinds(kinds, [*told, *have])
            if new or told:
                d["told"][key] = list(dict.fromkeys([*told, *new]))
            _long_save(d)
        _slim_ui_cache.clear()
        if new:
            best = next(r for r in rows if set(r["long"]) & set(new))
            kinds = ", ".join(new)
            text = (f"existe en {kinds} : {best['title']} ({fmt_size(best['size'])}, "
                    f"l'actuel : {fmt_size(before)}, {current})")
            log(f"slim: {label}: {len(rows)} longer cut(s) available, e.g. '{best['title']}'")
            slim_record(None, {"at": now, "result": "long", "label": label}, text)
            notify("slim", "Autre version longue disponible" if have else "Version longue disponible",
                   f"{label}\n{kinds} : {fmt_size(best['size'])} (l'actuel : "
                   f"{fmt_size(before)}, {current})\n{best['title']}\n"
                   + ("Durée vérifiée à l'arrivée : plus courte, elle est écartée.\n" if have else "") +
                   "À choisir dans Délest, rien n'est remplacé sans toi.", ("clapper",))
        return len(rows)
    except Exception as exc:
        log(f"slim: longer cuts of {key} not noted ({exc})")
        return 0


def long_chosen(key: str) -> None:
    """Une version longue de ``key`` vient d'être choisie : une fois arrivée,
    ni celle quittée ni celles laissées de côté ne sont reproposées. Tant que
    le fichier ne change pas (release écartée à l'import), rien ne change."""
    with _LONG_LOCK:
        d = long_load()
        e = d["found"].get(key)
        if e:
            d["chosen"][key] = {"file": e.get("file"), "kinds": [*(e.get("kinds") or ()), *(e.get("have") or ())]}
            _long_save(d)


def _long_votes(m: Dict) -> int:
    votes = [0]
    for src in (m.get("ratings") or {}).values():
        v = src.get("votes") if isinstance(src, dict) else None
        if isinstance(v, (int, float)):
            votes.append(int(v))
    return max(votes)


def long_wanted(m: Dict, st: Dict, hidden) -> bool:
    """Pure : film dont une version longue serait à signaler -- surveillé, avec
    son fichier, dont la version est connue, ni exclu ni masqué à la main."""
    key, f = f"movie:{m.get('id')}", m.get("movieFile") or {}
    return bool(m.get("monitored") and m.get("hasFile") and f.get("size")
                and key not in st.get("excluded", {}) and key not in hidden and not slim_ignored(m, st)
                and slim_long_have([f], m.get("runtime") or None) is not None)


def long_candidates(movies: list, st: Dict, d: Dict, floors: Dict, now: float) -> list:
    """Pure : films à chercher à part, (clé, film) : d'abord ceux que le tour
    ne visite pas (déjà légers), la version cinéma avant ceux déjà en version
    longue, et les plus connus -- ce sont eux qui ont d'autres montages."""
    out = []
    for m in movies:
        key = f"movie:{m.get('id')}"
        if not long_wanted(m, st, d["hidden"]) \
                or now - (d["seen"].get(key) or 0) < LONG_RECHECK_DAYS * 86400:
            continue
        status = slim_movie_status(m, st, floors, now)[0]
        if status == "pending":
            continue
        have = slim_long_have([m["movieFile"]], m.get("runtime") or None)
        out.append((status in ("candidate", "checked", "failed"), bool(have), -_long_votes(m), key, m))
    return [x[3:] for x in sorted(out, key=lambda x: x[:4])]


def long_due(now: Optional[float] = None) -> bool:
    """Une recherche à part est-elle à faire ?"""
    if not (state.SLIM_ENABLED and state.SLIM_LONG_SCAN and common.RADARR[1] and common.RADARR[2]):
        return False
    now = time.time() if now is None else now
    return now - (long_load()["last"] or 0) >= state.SLIM_LONG_SCAN


def long_tick(now: Optional[float] = None) -> Optional[str]:
    """Chercher les versions longues d'un film ; renvoie sa clé (None : rien fait)."""
    now = time.time() if now is None else now
    target = common.RADARR
    with _LONG_LOCK:                    # noté avant : un *arr en panne n'est pas harcelé
        d = long_load()
        d["last"] = now
        _long_save(d)
    trouble = slim_indexer_trouble(common.arr_api(target, "get", "/api/v3/health"))
    if trouble and now - _slim_paused_since.get(target[0], now) < SLIM_MAX_PAUSE_HOURS * 3600:
        log(f"slim: longer cuts: {target[0]} indexers unavailable ({trouble}), search skipped")
        return None
    movies = common.arr_api(target, "get", "/api/v3/movie") or []
    floors = slim_floors(common.arr_api(target, "get", "/api/v3/qualitydefinition"))
    with _SLIM_LOCK:
        st = load_slim_state()
    st["ignored_tags"] = slim_ignored_tags(target)
    known = {f"movie:{m.get('id')}" for m in movies}
    with _LONG_LOCK:                    # films retirés de Radarr, fichiers remplacés : oubliés
        d = long_load()
        if movies:
            now_files = {f"movie:{m.get('id')}": (m.get("movieFile") or {}).get("id") for m in movies}
            for key in [k for k, e in d["found"].items() if now_files.get(k) != e.get("file")]:
                del d["found"][key]
                d["seen"].pop(key, None)
            for part in ("seen", "hidden", "told", "chosen"):
                for key in [k for k in d[part] if k not in known]:
                    del d[part][key]
            _long_save(d)
    cands = long_candidates(movies, st, d, floors, now)
    if not cands:
        return None
    key, item = cands[0]
    log(f"slim: longer cuts: searching {item.get('title')} ({item.get('year')}) "
        f"({len(cands)} movie(s) left)")
    try:
        files, releases, content, runtime, _ = _slim_title_releases(target, "movie", item, None)
    except Exception as exc:            # indexeurs trop lents : un autre jour, au suivant
        log(f"slim: longer cuts: {key}: search failed ({exc}), retried in {LONG_FAILED_RETRY_HOURS} h")
        with _LONG_LOCK:
            d = long_load()
            d["seen"][key] = now - LONG_RECHECK_DAYS * 86400 + LONG_FAILED_RETRY_HOURS * 3600
            _long_save(d)
        return key
    long_note(key, item, files, releases, content, runtime, st.get("rejected", {}).get(key), now)
    return key


def long_hide(key, hidden, label: str = "") -> bool:
    """Ne plus signaler (ou signaler de nouveau) les versions longues d'un film.

    Raises
    ------
    ValueError
        Pas une clé de film, ou ``hidden`` illisible.
    """
    if not isinstance(key, str) or not key.startswith("movie:") or not key[6:].isdigit():
        raise ValueError("clé attendue : movie:<id>")
    if not isinstance(hidden, bool):
        raise ValueError("hidden (true/false) attendu")
    with _LONG_LOCK:
        d = long_load()
        if hidden == (key in d["hidden"]):
            return False
        if hidden:
            known = (d["found"].get(key) or {}).get("label")
            d["hidden"][key] = {"label": str(known or label or key)[:200], "at": time.time()}
        else:
            del d["hidden"][key]
        _long_save(d)
    _slim_ui_cache.clear()
    return True


def _long_settings() -> Tuple[float, float]:
    return state.SLIM_LONG_SCAN / 60, state.SLIM_LONG_SCAN_ENV / 60


def long_overview(movies: list, st: Dict, now: float) -> Dict:
    """Pour la page : films à signaler (le plus récent d'abord), masqués, avancement.

    Un film dont le fichier a changé depuis, en cours de remplacement ou
    exclu n'y est pas ; une release écartée après téléchargement non plus.
    """
    with _LONG_LOCK:
        d = long_load()
    pending = {p.get("key") for p in st["pending"].values()}
    items, total, seen = [], 0, 0
    for m in movies:
        key = f"movie:{m.get('id')}"
        if not long_wanted(m, st, d["hidden"]):
            continue
        total += 1
        seen += now - (d["seen"].get(key) or 0) < LONG_RECHECK_DAYS * 86400
        e = d["found"].get(key)
        if not e or key in pending or e.get("file") != (m.get("movieFile") or {}).get("id"):
            continue
        bad = set(st.get("rejected", {}).get(key) or ())
        rows = [r for r in e.get("rows") or [] if r.get("title") not in bad]
        if rows:
            items.append({**e, "kind": "movie", "rows": rows,
                          "count": max(len(rows), (e.get("count") or 0) - len(bad))})
    items.sort(key=lambda e: -(e.get("at") or 0))
    scan, scan_env = _long_settings()
    return {"items": items, "total": total, "seen": seen,
            "hidden": [{"key": k, "label": (v or {}).get("label") or k, "kind": "movie"}
                       for k, v in sorted(d["hidden"].items(), key=lambda x: str(x[1]))],
            "last": d["last"] or None, "recheck_days": LONG_RECHECK_DAYS,
            "scan_min": scan, "scan_env_min": scan_env,
            "scan_bounds": list(state.SLIM_LONG_SCAN_BOUNDS)}
