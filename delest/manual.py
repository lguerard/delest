"""A search started by hand from the page: the releases found, one picked."""

import re
import threading
import time
from typing import Dict, Optional, Tuple

from . import common
from .common import log
from .engine import _slim_take, _slim_title_releases, slim_ignored_tags, slim_sonarr_v5
from .importer import slim_forget
from .longcuts import long_chosen, long_note
from .rules import (_slim_poster, slim_explain, slim_floors, slim_movie_status,
                    slim_search_rows, slim_season_status)
from .state import _SLIM_LOCK, load_slim_state, save_slim_state, _slim_ui_cache, slim_record

# Une recherche à la main interroge les indexeurs (jusqu'à 5 min) : elle
# tourne à part, la page la suit. Ses résultats servent un moment, le temps
# d'en choisir une ; au-delà, on relance (les releases changent).
SLIM_SEARCH_KEEP_SECONDS = 3600
SLIM_SEARCH_MAX = 2                  # recherches en même temps, au plus
_searches: Dict[str, Dict] = {}
_SEARCH_LOCK = threading.Lock()
_KEY = re.compile(r"(movie):(\d+)|(season):(\d+):(\d+)")


def parse_key(key) -> Tuple[str, int, Optional[int]]:
    """Pure : « movie:12 » -> ("movie", 12, None) ; « season:3:1 » -> ("season", 3, 1).

    Raises
    ------
    ValueError
        Pas une clé de film ou de saison.
    """
    m = _KEY.fullmatch(key) if isinstance(key, str) else None
    if not m:
        raise ValueError("titre attendu (movie:<id> ou season:<id>:<saison>)")
    if m.group(1):
        return "movie", int(m.group(2)), None
    return "season", int(m.group(4)), int(m.group(5))


def _public(job: Optional[Dict], key: str) -> Dict:
    if not job:
        return {"key": key, "state": "none"}
    return {k: v for k, v in job.items() if not k.startswith("_")}


def search_get(key: str, now: Optional[float] = None) -> Dict:
    """L'état d'une recherche : none, running, done (avec ``rows``) ou error."""
    parse_key(key)
    now = time.time() if now is None else now
    with _SEARCH_LOCK:
        for k in [k for k, j in _searches.items()
                  if j["state"] != "running" and now - j.get("done", now) > SLIM_SEARCH_KEEP_SECONDS]:
            del _searches[k]
        return _public(_searches.get(key), key)


def search_start(key: str) -> Dict:
    """Lancer la recherche d'un titre (déjà en cours : rien de plus).

    Raises
    ------
    ValueError
        Clé invalide, ou trop de recherches en cours.
    """
    kind, id_, season = parse_key(key)
    with _SEARCH_LOCK:
        cur = _searches.get(key)
        if cur and cur["state"] == "running":
            return _public(cur, key)
        if sum(1 for j in _searches.values() if j["state"] == "running") >= SLIM_SEARCH_MAX:
            raise ValueError(f"déjà {SLIM_SEARCH_MAX} recherches en cours, réessaie dans un moment")
        job = {"key": key, "state": "running", "started": time.time()}
        _searches[key] = job
    threading.Thread(target=_run, args=(job, kind, id_, season), name="slim-search",
                     daemon=True).start()
    return _public(job, key)


def _run(job: Dict, kind: str, id_: int, season: Optional[int]) -> None:
    try:
        target = common.RADARR if kind == "movie" else common.SONARR
        if not (target[1] and target[2]):
            raise ValueError(f"{target[0]} n'est pas configuré")
        if kind == "movie":
            item = common.arr_api(target, "get", f"/api/v3/movie/{id_}") or {}
            label = f"{item.get('title')} ({item.get('year')})"
        else:
            item = common.arr_api(target, "get", f"/api/v3/series/{id_}") or {}
            label = f"{item.get('title')} S{season:02d}"
        if not item.get("id"):
            raise ValueError("titre introuvable")
        log(f"slim: {label}: search started by hand")
        files, releases, content, runtime, entry = _slim_title_releases(target, kind, item, season)
        if not files:
            raise ValueError("aucun fichier actuel : rien à alléger")
        with _SLIM_LOCK:
            rejected = load_slim_state().get("rejected", {}).get(job["key"])
        rows = slim_search_rows(releases, files, season, content, runtime, rejected)
        if kind == "movie":
            long_note(job["key"], item, files, releases, content, runtime, rejected)
        before = sum(f.get("size") or 0 for f in files)
        job.update({
            "label": label, "kind": kind, "before": before, "seen": len(releases), "rows": rows,
            "_target": target, "_entry": entry, "_releases": {r.get("guid"): r for r in releases},
            "_meta": {"kind": kind, "label": label, "id": item.get("id"),
                      "slug": item.get("titleSlug"), "poster": _slim_poster(item), "before": before,
                      "explain": slim_explain(releases, files, season, content, runtime)}})
        log(f"slim: {label}: {len(releases)} release(s) found, "
            f"{sum(1 for r in rows if r['pickable'])} can be picked")
        job.update(state="done", done=time.time())
    except Exception as exc:
        log(f"slim: search by hand of {job['key']} failed ({exc})")
        job.update(state="error", error=str(exc), done=time.time())


def grab(key: str, guid, now: Optional[float] = None) -> Dict:
    """Prendre la release ``guid`` d'une recherche faite à la main.

    Elle remplacera l'ancien fichier comme une release choisie par Délest :
    les langues sont vérifiées à l'import.

    Raises
    ------
    ValueError
        Pas de recherche récente, release absente ou pas proposable, ou un
        remplacement de ce titre déjà en attente.
    """
    parse_key(key)
    now = time.time() if now is None else now
    if not isinstance(guid, str) or not guid:
        raise ValueError("release attendue")
    with _SEARCH_LOCK:
        job = _searches.get(key)
        if not job or job["state"] != "done":
            raise ValueError("aucune recherche terminée pour ce titre : relance-la")
        if now - job["done"] > SLIM_SEARCH_KEEP_SECONDS:
            raise ValueError("résultats trop anciens : relance la recherche")
        if job.get("grabbed"):
            raise ValueError("une release a déjà été prise depuis cette recherche")
        row = next((r for r in job["rows"] if r["guid"] == guid), None)
        release = job["_releases"].get(guid)
        if not (row and release and row["pickable"]):
            raise ValueError("cette release ne peut pas être prise")
        job["grabbed"] = guid               # réservé : un seul grab, même à deux clics
    with _SLIM_LOCK:
        if any(p.get("key") == key for p in load_slim_state()["pending"].values()):
            job.pop("grabbed", None)
            raise ValueError("un remplacement de ce titre est déjà en attente")
    try:
        took = _slim_take(job["_target"], key, {**job["_meta"], "at": now}, job["_entry"],
                          release, now, by_hand=True, long=row.get("long"))
    except Exception:
        job.pop("grabbed", None)
        raise
    if row.get("long"):
        long_chosen(key)
    with _SLIM_LOCK:
        st = load_slim_state()
        st["checked"][key] = now
        st["failed"].pop(key, None)
        st.get("soon", {}).pop(key, None)
        bad = st.get("rejected", {}).get(key)
        if bad and release.get("title") in bad:     # choisie : plus refusée d'office
            bad.remove(release.get("title"))
        if took:
            st["pending"][took[0]] = took[1]
        save_slim_state(st)
    _slim_ui_cache.clear()
    return {"key": key, "label": job["label"], "title": release.get("title"),
            "size": release.get("size"), "tracked": bool(took)}


def abandon(key: str) -> Dict:
    """Ne plus attendre le remplacement de ce titre (torrent supprimé...)."""
    parse_key(key)
    lost = slim_forget(lambda h, p: p.get("key") == key,
                       "abandonné à la main ; l'ancien fichier reste")
    if not lost:
        raise ValueError("aucun remplacement de ce titre en attente")
    return {"key": key, "label": lost[0].get("label")}


SLIM_SOON_KEEP_DAYS = 30             # en tête mais jamais vérifié (exclu depuis) : oublié


def _status_now(kind: str, id_: int, season: Optional[int], st: Dict,
                now: float) -> Tuple[str, str, str]:
    """(statut, raison, titre) du titre d'après l'*arr, avec l'état ``st``."""
    target = common.RADARR if kind == "movie" else common.SONARR
    if not (target[1] and target[2]):
        raise ValueError(f"{target[0]} n'est pas configuré")
    floors = slim_floors(common.arr_api(target, "get", "/api/v3/qualitydefinition"))
    st = {**st, "ignored_tags": slim_ignored_tags(target)}
    if kind == "movie":
        m = common.arr_api(target, "get", f"/api/v3/movie/{id_}") or {}
        if not m.get("id"):
            raise ValueError("titre introuvable")
        return (*slim_movie_status(m, st, floors, now)[:2], f"{m.get('title')} ({m.get('year')})")
    s = common.arr_api(target, "get", f"/api/v3/series/{id_}") or {}
    se = next((x for x in s.get("seasons") or [] if x.get("seasonNumber") == season), None)
    if not (s.get("id") and se):
        raise ValueError("saison introuvable")
    return (*slim_season_status(s, se, st, floors, now, slim_sonarr_v5(target))[:2],
            f"{s.get('title')} S{season:02d}")


def requeue(key: str, retry_rejected: bool = False, now: Optional[float] = None) -> Dict:
    """Remettre un titre dans la file, en tête : vérifié au prochain tour de
    son genre (films et saisons alternent), avec les règles habituelles --
    seules les releases au même contenu, plus légères, sont prises.

    ``retry_rejected`` : oublier aussi les releases écartées après
    téléchargement (langues), pour qu'elles puissent être reprises -- par
    exemple après avoir assoupli la règle des sous-titres. Leurs langues
    seront revérifiées à l'import.

    Raises
    ------
    ValueError
        Titre en cours de remplacement, introuvable, ou qui ne serait pas
        vérifié même remis (exclu, déjà léger, saison incomplète...) : rien
        n'est changé.
    """
    kind, id_, season = parse_key(key)
    if not isinstance(retry_rejected, bool):
        raise ValueError("retry_rejected (true/false) attendu")
    now = time.time() if now is None else now
    with _SLIM_LOCK:
        st = load_slim_state()
    if any(p.get("key") == key for p in st["pending"].values()):
        raise ValueError("un remplacement de ce titre est déjà en attente")
    st["checked"].pop(key, None)
    st["failed"].pop(key, None)
    status, reason, label = _status_now(kind, id_, season, st, now)
    if status != "candidate":
        raise ValueError(f"ne serait pas vérifié : {reason}")
    with _SLIM_LOCK:                  # relu : une vérification a pu passer entre-temps
        st = load_slim_state()
        if any(p.get("key") == key for p in st["pending"].values()):
            raise ValueError("un remplacement de ce titre est déjà en attente")
        st["checked"].pop(key, None)
        st["failed"].pop(key, None)
        soon = st.setdefault("soon", {})
        for k in [k for k, at in soon.items() if now - at > SLIM_SOON_KEEP_DAYS * 86400]:
            del soon[k]
        soon.setdefault(key, now)
        forgot = len(st.get("rejected", {}).pop(key, None) or []) if retry_rejected else 0
        if retry_rejected:
            st.get("rejected_why", {}).pop(key, None)
        save_slim_state(st)
    _slim_ui_cache.clear()
    more = f", {forgot} release(s) écartée(s) retentée(s)" if forgot else ""
    log(f"slim: {label}: back in the queue by hand, first in line"
        + (f", {forgot} rejected release(s) forgotten" if forgot else ""))
    slim_record(None, {"at": now, "result": "settings", "label": label},
                f"remis en tête de file à la main{more}")
    return {"key": key, "label": label, "forgot": forgot}
