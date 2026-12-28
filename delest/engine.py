"""Checking one title: search, grab, alerts, pace."""

import json
import threading
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

from . import common, media, state
from .common import fmt_size, log, notify
from .state import (
    load_slim_state, save_slim_state, _slim_alerts, SLIM_FAILED_RETRY_HOURS,
    SLIM_INDEXER_CHECKS, SLIM_INTERVAL_BOUNDS, SLIM_INTERVAL_ENV, _SLIM_LOCK,
    SLIM_RATIO_BOUNDS, SLIM_RATIO_ENV, SLIM_MAX_PENDING_BOUNDS, SLIM_MAX_PENDING_ENV,
    SLIM_MAX_PAUSE_HOURS, _slim_paused_since,
    SLIM_PENDING_DAYS, SLIM_RECHECK_DAYS, slim_record, _slim_ui_cache,
)
from .rules import (
    slim_content, slim_explain, slim_files_seen, slim_floors, slim_long_have, slim_long_kinds,
    slim_mark_rejected, slim_movie_candidates, slim_new_kinds, slim_pick, _slim_poster, slim_season_candidates, slim_why_not,
)

from .space import low_space


# Vérification d'un titre : recherche, grab, alertes, rythme

SLIM_VF_CF = "Language: Original + French"

def _slim_grab(target, release: Dict) -> Optional[str]:
    """Grabber la release (même si l'*arr la refuse) ; renvoie son hash."""
    common.arr_api(target, "post", "/api/v3/release",
                   json={"guid": release["guid"], "indexerId": release["indexerId"]})
    h = (release.get("infoHash") or "").upper()
    if h:
        return h
    for _ in range(3):
        time.sleep(2)
        hist = common.arr_api(target, "get", "/api/v3/history",
                              params={"page": 1, "pageSize": 20, "sortKey": "date",
                                      "sortDirection": "descending", "eventType": 1}) or {}
        for rec in hist.get("records") or []:
            if rec.get("sourceTitle") == release.get("title") and rec.get("downloadId"):
                return rec["downloadId"].upper()
    return None


def _slim_title_releases(target, kind: str, item: Dict, season: Optional[int]):
    """Fichiers actuels et releases d'un titre (recherche d'indexeurs : jusqu'à 5 min).

    Returns
    -------
    tuple
        (fichiers, releases, contenu exigé, durée du film ou None, entrée
        ``{"id"}`` ou ``{"id", "season"}``).
    """
    try:
        pid = item.get("qualityProfileId")
        profile = common.arr_api(target, "get", f"/api/v3/qualityprofile/{pid}") if pid else None
    except Exception as exc:          # illisible : tout le contenu est exigé
        log(f"slim: quality profile unreadable ({exc}), keeping all content")
        profile = None
    content = slim_content(profile)
    # langues audio exigées à l'import : comme au choix de la release (profil
    # VO : la VF n'est pas du contenu, seule la VO compte)
    langs = {"keep_vf": SLIM_VF_CF in content,
             "original": media.lang_code((item.get("originalLanguage") or {}).get("name"))}
    if kind == "movie":
        files = common.arr_api(target, "get", "/api/v3/moviefile", params={"movieId": item["id"]}) or []
        releases = common.arr_api(target, "get", "/api/v3/release", params={"movieId": item["id"]},
                                  timeout=300) or []
        return files, releases, content, item.get("runtime") or None, {
            "id": item["id"], "had": slim_files_seen(files), **langs}
    files = [f for f in common.arr_api(target, "get", "/api/v3/episodefile",
                                       params={"seriesId": item["id"]}) or []
             if f.get("seasonNumber") == season]
    releases = common.arr_api(target, "get", "/api/v3/release",
                              params={"seriesId": item["id"], "seasonNumber": season},
                              timeout=300) or []
    return files, releases, content, None, {"id": item["id"], "season": season,
                                            "had": slim_files_seen(files), **langs}


def _slim_take(target, key: str, meta: Dict, entry: Dict, pick: Dict, now: float,
               by_hand: bool = False, long: Optional[list] = None) -> Optional[Tuple[str, Dict]]:
    """Grabber ``pick`` pour le titre ``key`` : journal, historique, notification.

    ``long`` : les versions longues qu'elle nomme, choisie pour remplacer
    un autre montage (elle peut être plus lourde).

    Returns
    -------
    tuple or None
        (hash, entrée attendue) à ranger dans ``pending`` ; None si le hash
        reste inconnu (l'import normal s'en chargera, ou rien).
    """
    label, before = meta["label"], meta.get("before") or 0
    how = (" (version longue choisie à la main)" if long else
           " (choisie à la main)" if by_hand else "")
    h = _slim_grab(target, pick)
    log(f"slim: {label}: {fmt_size(before)} -> {fmt_size(pick['size'])} "
        f"with '{pick.get('title')}' (score {pick.get('customFormatScore')}){how}, "
        f"hash {h or 'unknown'}")
    slim_record(key, {**meta, "result": "grabbed", "reason": "", "after": pick["size"],
                      "release": pick.get("title"), "by_hand": by_hand, "long": long or []},
                f"{fmt_size(before)} -> {fmt_size(pick['size'])} : {pick.get('title')}{how}")
    notify("slim", "Version longue" if long else "Allègement",
           f"{label}\n{fmt_size(before)} → {fmt_size(pick['size'])}\n"
           f"{pick.get('title')}{how}", ("feather",))
    if not h:
        return None
    return h, {**entry, "key": key, "kind": meta["kind"], "label": label, "since": now,
               "before": before, "after": pick["size"], "title": pick.get("title"), "long": long or []}


def slim_sonarr_v5(target) -> bool:
    """Sonarr >= 5 : une saison d'anime diffusée se cherche en une requête."""
    try:
        version = (common.arr_api(target, "get", "/api/v3/system/status") or {}).get("version") or ""
        return int(version.split(".")[0]) >= 5
    except Exception:
        return False


def slim_ignored_tags(target) -> Dict[int, str]:
    """Les étiquettes à ignorer (DELEST_IGNORE_TAG) de cet *arr : id -> nom.

    Une erreur remonte : sans elles, mieux vaut ne rien vérifier que
    remplacer un titre que l'on voulait garder.
    """
    if not state.SLIM_IGNORE_TAGS:
        return {}
    return {t["id"]: t["label"] for t in common.arr_api(target, "get", "/api/v3/tag") or []
            if str(t.get("label") or "").lower() in state.SLIM_IGNORE_TAGS}


def slim_indexer_trouble(health) -> str:
    """Pure : message de santé d'un indexeur en panne, ou "" si tout va bien."""
    msgs = [h.get("message") or h.get("source") for h in health or []
            if isinstance(h, dict) and h.get("source") in SLIM_INDEXER_CHECKS]
    return "; ".join(m for m in msgs if m)


def _slim_alert_once(who: str, title: str, message: str) -> None:
    """Notifier une alerte d'allègement une seule fois tant qu'elle dure."""
    if _slim_alerts.get(who) == title:
        return
    _slim_alerts[who] = title
    notify("slim", title, message, ("warning",), 2)
    slim_record(None, {"result": "alert", "label": who}, f"{title} : {message}")


def _slim_alert_clear(who: str) -> None:
    title = _slim_alerts.pop(who, "")
    if title:
        log(f"slim: {who} back to normal ({title})")


def slim_tick(now: Optional[float] = None) -> None:
    """Un titre vérifié par intervalle (films et saisons en alternance)."""
    now = time.time() if now is None else now
    if not state.SLIM_ENABLED or state.SLIM_STOPPED or now - state._slim_last < state.SLIM_INTERVAL:
        return
    state._slim_last = now
    with _SLIM_LOCK:
        st = load_slim_state()
        for h, p in list(st["pending"].items()):
            if now - p.get("since", now) > SLIM_PENDING_DAYS * 86400:
                del st["pending"][h]          # jamais revenu : on oublie
                slim_record(p.get("key"), {"at": now, "result": "lost", "label": p.get("label")},
                            f"jamais rapatrié en {SLIM_PENDING_DAYS} jours, abandonné")
        save_slim_state(st)
    if len(st["pending"]) >= state.SLIM_MAX_PENDING:
        return
    found: Dict = {}
    order = ["movie", "season"] if st["next"] == "movie" else ["season", "movie"]
    for kind in order:
        target = common.RADARR if kind == "movie" else common.SONARR
        if not (target[1] and target[2]):
            continue
        trouble = slim_indexer_trouble(common.arr_api(target, "get", "/api/v3/health"))
        if not trouble:
            _slim_paused_since.pop(target[0], None)
            if _slim_alerts.get(target[0]) == "Allègement en pause":
                _slim_alert_clear(target[0])
        elif now - _slim_paused_since.setdefault(target[0], now) >= SLIM_MAX_PAUSE_HOURS * 3600:
            log(f"slim: {target[0]} indexers still unavailable after "
                f"{SLIM_MAX_PAUSE_HOURS} h ({trouble}), checking anyway")
            trouble = ""
        if trouble:
            log(f"slim: {target[0]} indexers unavailable ({trouble}), check skipped")
            _slim_alert_once(target[0], "Allègement en pause",
                             f"{target[0]} : {trouble}\nReprise automatique quand les "
                             "indexeurs reviennent (rien n'est marqué vérifié d'ici là).")
            continue
        floors = slim_floors(common.arr_api(target, "get", "/api/v3/qualitydefinition"))
        st["ignored_tags"] = slim_ignored_tags(target)
        st["by_size"] = low_space(target)     # st n'est pas réenregistré : relu plus bas
        if kind == "movie":
            cands = slim_movie_candidates(common.arr_api(target, "get", "/api/v3/movie") or [],
                                          st, floors, now)
        else:
            cands = slim_season_candidates(common.arr_api(target, "get", "/api/v3/series") or [],
                                           st, floors, now, slim_sonarr_v5(target))
        if not cands:
            continue
        found["next"] = "season" if kind == "movie" else "movie"
        log(f"slim: checking the heaviest {'movie' if kind == 'movie' else 'season'} "
            f"({len(cands)} candidate(s))")
        key, item = cands[0][0], cands[0][1]
        if kind == "movie":
            label = f"{item.get('title')} ({item.get('year')})"
        else:
            label = f"{item.get('title')} S{cands[0][2]:02d}"
        meta = {"at": now, "kind": kind, "label": label, "id": item.get("id"),
                "slug": item.get("titleSlug"), "poster": _slim_poster(item)}
        try:
            files, releases, content, runtime, entry = _slim_title_releases(
                target, kind, item, None if kind == "movie" else cands[0][2])
            releases = slim_mark_rejected(releases, st.get("rejected", {}).get(key))
            pick = slim_pick(releases, files, entry.get("season"), content, runtime)
        except Exception as exc:          # indexeurs trop lents, *arr injoignable
            found["failed"] = key
            log(f"slim: {key}: search failed ({exc}), set aside for "
                f"{SLIM_FAILED_RETRY_HOURS} h, the next title is checked next time")
            slim_record(key, {**meta, "result": "failed", "reason": str(exc)},
                        f"recherche en échec, mis de côté {SLIM_FAILED_RETRY_HOURS} h : {exc}")
            _slim_alert_once(target[0], "Allègement : vérification impossible",
                             f"{exc}\nTitre mis de côté {SLIM_FAILED_RETRY_HOURS} h, le "
                             f"suivant est vérifié dans {state.SLIM_INTERVAL / 60:g} min.")
            break
        _slim_alert_clear(target[0])
        _slim_alert_clear("slim")
        found["checked"] = key
        # Les releases sont là : ses versions longues aussi, sauf s'il en prend une plus légère.
        if kind == "movie" and not slim_new_kinds(slim_long_kinds(pick or {}),
                                                  slim_long_have(files, runtime) or ()):
            from .longcuts import long_note
            long_note(key, item, files, releases, content, runtime,
                      st.get("rejected", {}).get(key), now)
        before = sum(f.get("size") or 0 for f in files)
        meta["before"] = before
        meta["explain"] = slim_explain(releases, files, entry.get("season"), content,
                                       runtime if kind == "movie" else None)
        if not pick:
            why = slim_why_not(releases, files, entry.get("season"), content,
                               runtime if kind == "movie" else None)
            slim_record(key, {**meta, "result": "nothing", "reason": why, "after": None,
                              "release": None}, f"rien de plus léger : {why}")
            log(f"slim: {label}: nothing lighter with the same content "
                f"({fmt_size(before)} now, {len(releases)} release(s) checked): {why}")
            notify("slim", "Allègement : rien de plus léger",
                   f"{label} ({fmt_size(before)})\n{len(releases)} release(s) vues : {why}.\n"
                   f"Revu dans {SLIM_RECHECK_DAYS:g} jours.", ("feather",), 2)
            break
        took = _slim_take(target, key, meta, entry, pick, now)
        if took:
            found["pending"] = took
        break
    with _SLIM_LOCK:                      # relu : l'import a pu le modifier entre-temps
        st = load_slim_state()
        if "next" in found:
            st["next"] = found["next"]
        if "checked" in found:
            st["checked"][found["checked"]] = now
            st["failed"].pop(found["checked"], None)
            st.get("soon", {}).pop(found["checked"], None)
        if "failed" in found:
            st["failed"][found["failed"]] = now
            st.get("soon", {}).pop(found["failed"], None)
        if "pending" in found:
            st["pending"][found["pending"][0]] = found["pending"][1]
        save_slim_state(st)


def slim_start() -> None:
    """Lancer la vérification dans un fil à part : une recherche d'indexeurs
    peut prendre plusieurs minutes, et ne doit jamais bloquer les imports ni
    la page (10/12/2026, encore dans flood-sync : sa boucle figée)."""
    with state._SLIM_START_LOCK:          # la boucle et « vérifier maintenant » : jamais deux à la fois
        _slim_start()


def slim_tick_now(now: Optional[float] = None) -> Dict:
    """Vérifier le prochain titre sans attendre son tour, sur demande.

    Raises
    ------
    ValueError
        Refusé, avec la raison : coupé, en pause, déjà en cours, trop de
        remplacements en cours, ou à peine deux minutes après la précédente
        (chaque vérification interroge tous les indexeurs).
    """
    now = time.time() if now is None else now
    with state._SLIM_START_LOCK:
        if not state.SLIM_ENABLED:
            raise ValueError("Délest est coupé (DELEST_ENABLED=false)")
        if state.SLIM_STOPPED:
            raise ValueError("Délest est en pause")
        if state._slim_thread and state._slim_thread.is_alive():
            raise ValueError("une vérification est déjà en cours")
        with _SLIM_LOCK:
            n = len(load_slim_state()["pending"])
        if n >= state.SLIM_MAX_PENDING:
            raise ValueError(f"{n} remplacement(s) déjà en cours, le maximum")
        wait = state._slim_last + state.SLIM_TICK_GAP - now
        if wait > 0:
            raise ValueError(f"dernière vérification à l'instant, réessaie dans {int(wait) + 1} s")
        last, state._slim_last = state._slim_last, 0.0
        log("slim: check asked from Délest")
        if not _slim_start():
            state._slim_last = last
    return {"started": True}


def _slim_start() -> bool:
    """Lancer le fil (verrou de départ tenu) ; faux : rien à faire."""
    if not state.SLIM_ENABLED or state.SLIM_STOPPED or (state._slim_thread and state._slim_thread.is_alive()):
        return False
    from .longcuts import long_due, long_tick

    tour = time.time() - state._slim_last >= state.SLIM_INTERVAL
    if not tour and not long_due():
        return False

    def run():
        if not tour:                      # la vérification d'abord ; jamais deux à la fois
            try:
                long_tick()
            except Exception as exc:
                log(f"slim: longer cuts: {exc}, next try in {state.SLIM_LONG_SCAN / 60:g} min")
            return
        try:
            slim_tick()
        except Exception as exc:  # indexeurs ou *arr injoignables : au prochain tour
            log(f"slim: check failed: {exc}")
            _slim_alert_once("slim", "Allègement : vérification impossible",
                             f"{exc}\nNouvel essai dans {state.SLIM_INTERVAL / 60:g} min.")

    state._slim_thread = threading.Thread(target=run, name="slim", daemon=True)
    state._slim_thread.start()
    return True


def _slim_settings_file() -> Path:
    return state.SLIM_STATE_FILE.with_name("slim_settings.json")


def _slim_settings_read() -> Dict:
    """Les réglages choisis dans Délest ({} : ceux du .env)."""
    try:
        data = json.loads(_slim_settings_file().read_text())
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}


def _slim_settings_write(**changes) -> None:
    """Changer des réglages choisis dans Délest ; None = revenir au .env."""
    try:
        data = _slim_settings_read()
    except Exception:                    # fichier abîmé : on repart de zéro
        data = {}
    data.update(changes)
    data = {k: v for k, v in data.items() if v is not None}
    path = _slim_settings_file()
    if not data:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def slim_settings_load() -> None:
    """Appliquer les réglages choisis dans Délest (ils priment sur le .env)."""
    state.SLIM_INTERVAL, media.SLIM_SUBTITLES = SLIM_INTERVAL_ENV, media.SLIM_SUBTITLES_ENV
    state.SLIM_RATIO, state.SLIM_MAX_PENDING = SLIM_RATIO_ENV, SLIM_MAX_PENDING_ENV
    state.SLIM_LONG_SCAN, state.SLIM_STOPPED = state.SLIM_LONG_SCAN_ENV, None
    try:
        data = _slim_settings_read()
    except Exception as exc:
        log(f"slim: settings unreadable ({exc}), using the .env values")
        return
    try:
        if data.get("interval_min") is not None:
            state.SLIM_INTERVAL = _slim_check_minutes(data["interval_min"]) * 60
    except Exception as exc:
        log(f"slim: interval setting unreadable ({exc}), using the .env interval")
    try:
        if data.get("subtitle_languages") is not None:
            media.SLIM_SUBTITLES = media.subtitle_spec(data["subtitle_languages"])
    except Exception as exc:
        log(f"slim: subtitle setting unreadable ({exc}), using the .env value")
    try:
        if data.get("ratio_pct") is not None:
            state.SLIM_RATIO = _slim_check_ratio(data["ratio_pct"]) / 100
    except Exception as exc:
        log(f"slim: size limit setting unreadable ({exc}), using the .env value")
    try:
        if data.get("max_pending") is not None:
            state.SLIM_MAX_PENDING = _slim_check_max_pending(data["max_pending"])
    except Exception as exc:
        log(f"slim: parallel replacements setting unreadable ({exc}), using the .env value")
    try:
        if data.get("stopped_at") is not None:
            state.SLIM_STOPPED = float(data["stopped_at"]) or None
    except Exception as exc:
        log(f"slim: pause setting unreadable ({exc}), not paused")
    try:
        if data.get("long_scan_min") is not None:
            state.SLIM_LONG_SCAN = _slim_check_long_scan(data["long_scan_min"]) * 60
    except Exception as exc:
        log(f"slim: longer cuts setting unreadable ({exc}), using the .env value")


def slim_set_stopped(stopped: bool) -> None:
    """Mettre en pause les vérifications automatiques, ou les reprendre.

    La pause survit aux redémarrages. Ce qui est déjà en cours arrive et
    remplace l'ancien fichier ; chercher à la main reste possible.
    """
    if not isinstance(stopped, bool):
        raise ValueError("paused (true/false) attendu")
    if stopped == bool(state.SLIM_STOPPED):
        return
    since = time.time() if stopped else None
    _slim_settings_write(stopped_at=since)
    state.SLIM_STOPPED = since
    _slim_ui_cache.clear()
    log("slim: automatic checks " + ("paused" if stopped else "resumed") + " from Délest")
    slim_record(None, {"result": "settings", "label": "Délest"},
                "vérifications mises en pause" if stopped else "vérifications reprises")


def _slim_check_long_scan(minutes) -> float:
    """Pure : minutes valides entre deux recherches de versions longues (0 :
    jamais), sinon ValueError."""
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
        raise ValueError("nombre de minutes attendu")
    lo, hi = state.SLIM_LONG_SCAN_BOUNDS
    if minutes != 0 and not lo <= minutes <= hi:
        raise ValueError(f"0 (jamais), ou entre {lo} et {hi} minutes")
    return float(minutes)


def slim_set_long_scan(minutes: Optional[float]) -> None:
    """Rythme de la recherche des versions longues, choisi dans Délest ; 0 =
    jamais (celles vues pendant les vérifications restent signalées) ; None =
    revenir au .env."""
    if minutes is None:
        _slim_settings_write(long_scan_min=None)
        state.SLIM_LONG_SCAN = state.SLIM_LONG_SCAN_ENV
    else:
        minutes = _slim_check_long_scan(minutes)
        _slim_settings_write(long_scan_min=minutes)
        state.SLIM_LONG_SCAN = minutes * 60
    _slim_ui_cache.clear()
    text = f"un film toutes les {state.SLIM_LONG_SCAN / 60:g} min" if state.SLIM_LONG_SCAN else "arrêtée"
    log(f"slim: longer cuts search set to {state.SLIM_LONG_SCAN / 60:g} min from Délest"
        + (" (back to the .env value)" if minutes is None else ""))
    slim_record(None, {"result": "settings", "label": "Délest"},
                f"recherche des versions longues : {text}"
                + (" (valeur du .env)" if minutes is None else ""))


def _slim_check_max_pending(n) -> int:
    """Pure : nombre valide de remplacements en parallèle, sinon ValueError."""
    if isinstance(n, bool) or not isinstance(n, (int, float)) or n != int(n):
        raise ValueError("nombre entier de remplacements attendu")
    lo, hi = SLIM_MAX_PENDING_BOUNDS
    if not lo <= n <= hi:
        raise ValueError(f"entre {lo} et {hi} remplacements")
    return int(n)


def slim_set_max_pending(n: Optional[int]) -> None:
    """Remplacements en parallèle au plus (grabbés, pas encore importés),
    choisi dans Délest ; None = revenir au .env. Baisser ne touche pas à
    ceux déjà en cours : les vérifications attendent qu'il en reste moins."""
    if n is None:
        _slim_settings_write(max_pending=None)
        state.SLIM_MAX_PENDING = SLIM_MAX_PENDING_ENV
    else:
        n = _slim_check_max_pending(n)
        _slim_settings_write(max_pending=n)
        state.SLIM_MAX_PENDING = n
    _slim_ui_cache.clear()
    log(f"slim: at most {state.SLIM_MAX_PENDING} replacements in flight, set from Délest"
        + (" (back to the .env value)" if n is None else ""))
    slim_record(None, {"result": "settings", "label": "Délest"},
                f"remplacements en parallèle : {state.SLIM_MAX_PENDING} au plus"
                + (" (valeur du .env)" if n is None else ""))


def _slim_check_ratio(pct) -> int:
    """Pure : pourcentage valide pour la taille maximale, sinon ValueError."""
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or pct != int(pct):
        raise ValueError("pourcentage entier attendu")
    lo, hi = SLIM_RATIO_BOUNDS
    if not lo <= pct <= hi:
        raise ValueError(f"entre {lo} et {hi} %")
    return int(pct)


def slim_set_ratio(pct: Optional[int]) -> None:
    """Taille maximale d'une release (en % de l'actuelle), choisie dans
    Délest ; None = revenir au .env. Vaut pour les vérifications à venir :
    les titres déjà vérifiés le sont de nouveau à leur tour (ou « revérifier »)."""
    if pct is None:
        _slim_settings_write(ratio_pct=None)
        state.SLIM_RATIO = SLIM_RATIO_ENV
    else:
        pct = _slim_check_ratio(pct)
        _slim_settings_write(ratio_pct=pct)
        state.SLIM_RATIO = pct / 100
    _slim_ui_cache.clear()
    log(f"slim: size limit set to {state.SLIM_RATIO:.0%} from Délest"
        + (" (back to the .env value)" if pct is None else ""))
    slim_record(None, {"result": "settings", "label": "Délest"},
                f"taille maximale : {round(state.SLIM_RATIO * 100)} % de l'actuelle"
                + (" (valeur du .env)" if pct is None else ""))


def _slim_check_minutes(minutes) -> float:
    """Pure : minutes valides pour le rythme, sinon ValueError."""
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
        raise ValueError("nombre de minutes attendu")
    lo, hi = SLIM_INTERVAL_BOUNDS
    if not lo <= minutes <= hi:          # rejette aussi NaN
        raise ValueError(f"entre {lo} et {hi} minutes")
    return float(minutes)


def slim_set_interval(minutes: Optional[float]) -> None:
    """Rythme choisi dans Délest ; None = revenir à la valeur du .env."""
    if minutes is None:
        _slim_settings_write(interval_min=None)
        state.SLIM_INTERVAL = SLIM_INTERVAL_ENV
    else:
        minutes = _slim_check_minutes(minutes)
        _slim_settings_write(interval_min=minutes)
        state.SLIM_INTERVAL = minutes * 60
    _slim_ui_cache.clear()
    log(f"slim: interval set to {state.SLIM_INTERVAL / 60:g} min from Délest"
        + (" (back to the .env value)" if minutes is None else ""))
    slim_record(None, {"result": "settings", "label": "Délest"},
                f"rythme : un titre toutes les {state.SLIM_INTERVAL / 60:g} min"
                + (" (valeur du .env)" if minutes is None else ""))


def subtitles_text(spec: str) -> str:
    """Pure : « fr » -> « sous-titres exigés : fr » (pour l'historique)."""
    return ("sous-titres exigés : tous ceux de l'ancien fichier" if spec == "*"
            else "sous-titres jamais exigés" if not spec
            else f"sous-titres exigés : {spec.replace(',', ', ')} (si l'ancien fichier les a)")


def slim_set_subtitles(spec: Optional[str]) -> None:
    """Sous-titres exigés, choisis dans Délest ; None = revenir au .env.

    Raises
    ------
    ValueError
        Réglage illisible (type, langue inconnue).
    """
    if spec is None:
        _slim_settings_write(subtitle_languages=None)
        media.SLIM_SUBTITLES = media.SLIM_SUBTITLES_ENV
    else:
        if not isinstance(spec, str) or len(spec) > 100:
            raise ValueError("langues des sous-titres : texte attendu (ex. fr, * ou vide)")
        spec = media.subtitle_spec(spec)
        _slim_settings_write(subtitle_languages=spec)
        media.SLIM_SUBTITLES = spec
    _slim_ui_cache.clear()
    log(f"slim: subtitles required set to '{media.SLIM_SUBTITLES}' from Délest"
        + (" (back to the .env value)" if spec is None else ""))
    slim_record(None, {"result": "settings", "label": "Délest"},
                subtitles_text(media.SLIM_SUBTITLES) + (" (valeur du .env)" if spec is None else ""))
