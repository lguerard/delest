"""Checking one title: search, grab, alerts, pace."""

import json
import threading
import time
from pathlib import Path
from typing import Dict, Optional

from . import common, state
from .common import fmt_size, log, notify
from .state import (
    load_slim_state, save_slim_state, _slim_alerts, SLIM_FAILED_RETRY_HOURS,
    SLIM_INDEXER_CHECKS, SLIM_INTERVAL_BOUNDS, SLIM_INTERVAL_ENV, _SLIM_LOCK,
    SLIM_MAX_PAUSE_HOURS, SLIM_MAX_PENDING, _slim_paused_since,
    SLIM_PENDING_DAYS, SLIM_RECHECK_DAYS, slim_record, _slim_ui_cache,
)
from .rules import (
    slim_content, slim_explain, slim_floors, slim_mark_rejected, slim_movie_candidates, slim_pick,
    _slim_poster, slim_season_candidates, slim_why_not,
)


# Vérification d'un titre : recherche, grab, alertes, rythme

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


def slim_sonarr_v5(target) -> bool:
    """Sonarr >= 5 : une saison d'anime diffusée se cherche en une requête."""
    try:
        version = (common.arr_api(target, "get", "/api/v3/system/status") or {}).get("version") or ""
        return int(version.split(".")[0]) >= 5
    except Exception:
        return False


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
    if not state.SLIM_ENABLED or now - state._slim_last < state.SLIM_INTERVAL:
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
    if len(st["pending"]) >= SLIM_MAX_PENDING:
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
            try:
                pid = item.get("qualityProfileId")
                profile = common.arr_api(target, "get", f"/api/v3/qualityprofile/{pid}") if pid else None
            except Exception as exc:          # illisible : tout le contenu est exigé
                log(f"slim: quality profile unreadable ({exc}), keeping all content")
                profile = None
            content = slim_content(profile)
            runtime = None
            if kind == "movie":
                key, m = cands[0]
                files = common.arr_api(target, "get", "/api/v3/moviefile", params={"movieId": m["id"]}) or []
                releases = common.arr_api(target, "get", "/api/v3/release", params={"movieId": m["id"]},
                                          timeout=300) or []
                releases = slim_mark_rejected(releases, st.get("rejected", {}).get(key))
                runtime = m.get("runtime") or None
                pick, entry = (slim_pick(releases, files, content=content, runtime=runtime),
                               {"id": m["id"]})
            else:
                key, s, n = cands[0]
                files = [f for f in common.arr_api(target, "get", "/api/v3/episodefile",
                                                   params={"seriesId": s["id"]}) or []
                         if f.get("seasonNumber") == n]
                releases = common.arr_api(target, "get", "/api/v3/release",
                                          params={"seriesId": s["id"], "seasonNumber": n},
                                          timeout=300) or []
                releases = slim_mark_rejected(releases, st.get("rejected", {}).get(key))
                pick, entry = (slim_pick(releases, files, season=n, content=content),
                               {"id": s["id"], "season": n})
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
        h = _slim_grab(target, pick)
        log(f"slim: {label}: {fmt_size(before)} -> {fmt_size(pick['size'])} "
            f"with '{pick.get('title')}' (score {pick.get('customFormatScore')}), "
            f"hash {h or 'unknown'}")
        slim_record(key, {**meta, "result": "grabbed", "reason": "", "after": pick["size"],
                          "release": pick.get("title")},
                    f"{fmt_size(before)} -> {fmt_size(pick['size'])} : {pick.get('title')}")
        if h:
            entry.update({"key": key, "kind": kind, "label": label, "since": now,
                          "before": before, "after": pick["size"], "title": pick.get("title")})
            found["pending"] = (h, entry)
        notify("slim", "Allègement", f"{label}\n{fmt_size(before)} → {fmt_size(pick['size'])}\n"
               f"{pick.get('title')}", ("feather",))
        break
    with _SLIM_LOCK:                      # relu : l'import a pu le modifier entre-temps
        st = load_slim_state()
        if "next" in found:
            st["next"] = found["next"]
        if "checked" in found:
            st["checked"][found["checked"]] = now
            st["failed"].pop(found["checked"], None)
        if "failed" in found:
            st["failed"][found["failed"]] = now
        if "pending" in found:
            st["pending"][found["pending"][0]] = found["pending"][1]
        save_slim_state(st)


def slim_start() -> None:
    """Lancer la vérification dans un fil à part : une recherche d'indexeurs
    peut prendre plusieurs minutes, et ne doit jamais bloquer les imports ni
    la page (10/12/2026, encore dans flood-sync : sa boucle figée)."""
    if not state.SLIM_ENABLED or (state._slim_thread and state._slim_thread.is_alive()):
        return
    if time.time() - state._slim_last < state.SLIM_INTERVAL:
        return

    def run():
        try:
            slim_tick()
        except Exception as exc:  # indexeurs ou *arr injoignables : au prochain tour
            log(f"slim: check failed: {exc}")
            _slim_alert_once("slim", "Allègement : vérification impossible",
                             f"{exc}\nNouvel essai dans {state.SLIM_INTERVAL / 60:g} min.")

    state._slim_thread = threading.Thread(target=run, name="slim", daemon=True)
    state._slim_thread.start()


def _slim_settings_file() -> Path:
    return state.SLIM_STATE_FILE.with_name("slim_settings.json")


def slim_settings_load() -> None:
    """Appliquer le rythme choisi dans Délest (il prime sur le .env)."""
    try:
        minutes = json.loads(_slim_settings_file().read_text()).get("interval_min")
        state.SLIM_INTERVAL = _slim_check_minutes(minutes) * 60 if minutes is not None else SLIM_INTERVAL_ENV
    except FileNotFoundError:
        state.SLIM_INTERVAL = SLIM_INTERVAL_ENV
    except Exception as exc:
        log(f"slim: settings unreadable ({exc}), using the .env interval")
        state.SLIM_INTERVAL = SLIM_INTERVAL_ENV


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
    path = _slim_settings_file()
    if minutes is None:
        path.unlink(missing_ok=True)
        state.SLIM_INTERVAL = SLIM_INTERVAL_ENV
    else:
        minutes = _slim_check_minutes(minutes)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"interval_min": minutes}))
        tmp.replace(path)
        state.SLIM_INTERVAL = minutes * 60
    _slim_ui_cache.clear()
    log(f"slim: interval set to {state.SLIM_INTERVAL / 60:g} min from Délest"
        + (" (back to the .env value)" if minutes is None else ""))
    slim_record(None, {"result": "settings", "label": "Délest"},
                f"rythme : un titre toutes les {state.SLIM_INTERVAL / 60:g} min"
                + (" (valeur du .env)" if minutes is None else ""))
