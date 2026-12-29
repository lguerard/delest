"""The page (LAN, no login): overview, pace, exclusions."""

import json
import threading
import time
from pathlib import Path
from typing import Dict, Optional

from . import common, state
from .common import env, log
from .state import (
    load_slim_history, load_slim_state, _slim_alerts, SLIM_CONTENT_MIN_SCORE,
    SLIM_FAILED_RETRY_HOURS, _SLIM_HIST_LOCK, SLIM_INTERVAL_BOUNDS,
    SLIM_INTERVAL_ENV, _SLIM_LOCK, _slim_paused_since,
    SLIM_MAX_PENDING_BOUNDS, SLIM_MAX_PENDING_ENV, SLIM_RATIO_BOUNDS, SLIM_RATIO_ENV,
    SLIM_RECHECK_DAYS, SLIM_SCORE_SLACK, SLIM_SEASON_MIN_AGE_DAYS,
    slim_gains, slim_set_excluded, slim_version, _slim_ui_cache, SLIM_UI_CACHE_SECONDS,
)
from .rules import (
    _resolution, slim_floors, slim_movie_status, _slim_poster,
    slim_queue_order, slim_season_status,
)
from . import manual, media, space
from .engine import (_slim_check_long_scan, _slim_check_max_pending, _slim_check_minutes,
                     _slim_check_ratio, slim_set_interval, slim_set_long_scan, slim_set_max_pending,
                     slim_ignored_tags, slim_set_ratio, slim_set_stopped, slim_set_subtitles, slim_tick_now, _slim_settings_read, slim_sonarr_v5)
from .details import details
from .longcuts import long_hide, long_overview
from .hooks import guard_feed_snapshot
from .unmanaged import unmanaged_adopt, unmanaged_hide, unmanaged_lookup, unmanaged_overview

UNMANAGED_ROUTES = ("/api/unmanaged/lookup", "/api/unmanaged/adopt", "/api/unmanaged/hide")
POST_ROUTES = ("/api/settings", "/api/exclude", "/api/search", "/api/grab", "/api/requeue",
               "/api/abandon", "/api/long/hide", "/api/pause", "/api/tick") + UNMANAGED_ROUTES


# La page (LAN, sans connexion) : lecture, rythme, exclusions

SLIM_UI_PORT = int(env("DELEST_PORT", "8098") or 0)


def slim_overview(now: Optional[float] = None, refresh: bool = False) -> Dict:
    """Tout ce que montre l'interface : réglages, état, file d'attente, exclus,
    historique. Lecture seule : ne lance aucune recherche d'indexeur."""
    now = time.time() if now is None else now
    version = slim_version()            # avant de lire : un changement pendant la lecture se verra
    if not refresh and _slim_ui_cache.get("at", 0) > now - SLIM_UI_CACHE_SECONDS \
            and _slim_ui_cache["data"]["version"] == version:
        return _slim_ui_cache["data"]
    with _SLIM_LOCK:
        st = load_slim_state()
    with _SLIM_HIST_LOCK:
        hist = load_slim_history()
    rows, errors, movies, disks, low = [], {}, [], [], {}
    seen = movie_st = st                 # avec les étiquettes à ignorer de chaque *arr
    for kind, target in (("movie", common.RADARR), ("season", common.SONARR)):
        if not (target[1] and target[2]):
            continue
        try:
            floors = slim_floors(common.arr_api(target, "get", "/api/v3/qualitydefinition"))
            seen = {**st, "ignored_tags": slim_ignored_tags(target)}
            if kind == "movie":
                movie_st = seen
                movies = common.arr_api(target, "get", "/api/v3/movie") or []
                for m in movies:
                    status, reason, weight = slim_movie_status(m, seen, floors, now)
                    f = m.get("movieFile") or {}
                    rows.append({"key": f"movie:{m.get('id')}", "kind": kind,
                                 "exclude_key": f"movie:{m.get('id')}",
                                 "exclude_label": f"{m.get('title')} ({m.get('year')})",
                                 "label": f"{m.get('title')} ({m.get('year')})",
                                 "status": status, "reason": reason, "weight": round(weight, 2),
                                 "size": f.get("size") or 0, "resolution": _resolution(f),
                                 "slug": m.get("titleSlug"), "poster": _slim_poster(m)})
            else:
                anime_ok = slim_sonarr_v5(target)
                for se in common.arr_api(target, "get", "/api/v3/series") or []:
                    for season in se.get("seasons") or []:
                        n = season.get("seasonNumber") or 0
                        status, reason, weight = slim_season_status(se, season, seen, floors,
                                                                    now, anime_ok)
                        rows.append({"key": f"season:{se.get('id')}:{n}", "kind": kind,
                                     "exclude_key": f"series:{se.get('id')}",
                                     "exclude_label": str(se.get("title")),
                                     "label": f"{se.get('title')} S{n:02d}",
                                     "status": status, "reason": reason,
                                     "weight": round(weight, 2),
                                     "size": (season.get("statistics") or {}).get("sizeOnDisk") or 0,
                                     "slug": se.get("titleSlug"), "poster": _slim_poster(se)})
        except Exception as exc:
            errors[target[0]] = str(exc)
            continue
        try:
            found = space.roots(target)
            disks += found
            low[kind] = space.is_low(found)
        except Exception as exc:         # la place seule manquera
            log(f"slim: {target[0]} free space unreadable ({exc})")
    for kind in ("movie", "season"):
        queue = sorted((r for r in rows if r["kind"] == kind and r["status"] == "candidate"),
                       key=lambda r: slim_queue_order(r["key"], r["weight"], {**st, "by_size": low.get(kind)}, r["size"]))
        for i, r in enumerate(queue, 1):
            r["rank"] = i
            r["soon"] = r["key"] in st.get("soon", {})
    for r in rows:
        r["checked_at"] = st["checked"].get(r["key"])
        r["hand_excluded"] = r["exclude_key"] in st["excluded"]
        r["rejected"] = len(st.get("rejected", {}).get(r["key"]) or [])
    gains = slim_gains()
    data = {
        "generated": now, "version": version,
        "settings": {"enabled": state.SLIM_ENABLED, "ratio": state.SLIM_RATIO,
                     "ratio_env": SLIM_RATIO_ENV, "ratio_bounds": list(SLIM_RATIO_BOUNDS),
                     "ratio_overridden": "ratio_pct" in _settings_saved(),
                     "interval_min": state.SLIM_INTERVAL / 60, "interval_env_min": SLIM_INTERVAL_ENV / 60,
                     "interval_overridden": state.SLIM_INTERVAL != SLIM_INTERVAL_ENV
                     or "interval_min" in _settings_saved(),
                     "subtitles": media.SLIM_SUBTITLES, "subtitles_env": media.SLIM_SUBTITLES_ENV,
                     "subtitles_overridden": "subtitle_languages" in _settings_saved(),
                     "check_languages": media.SLIM_CHECK_LANGUAGES,
                     "interval_bounds": list(SLIM_INTERVAL_BOUNDS),
                     "recheck_days": SLIM_RECHECK_DAYS,
                     "max_pending": state.SLIM_MAX_PENDING, "max_pending_env": SLIM_MAX_PENDING_ENV,
                     "max_pending_bounds": list(SLIM_MAX_PENDING_BOUNDS),
                     "max_pending_overridden": "max_pending" in _settings_saved(),
                     "season_min_age_days": SLIM_SEASON_MIN_AGE_DAYS,
                     "failed_retry_hours": SLIM_FAILED_RETRY_HOURS,
                     "content_min_score": SLIM_CONTENT_MIN_SCORE, "score_slack": SLIM_SCORE_SLACK},
        "status": {"last_tick": state._slim_last or None,
                   "next_tick": (state._slim_last + state.SLIM_INTERVAL) if state._slim_last else None,
                   "running": bool(state._slim_thread and state._slim_thread.is_alive()),
                   "stopped_at": state.SLIM_STOPPED,
                   "next_kind": st["next"], "paused": dict(_slim_paused_since),
                   "alerts": dict(_slim_alerts), "errors": errors,
                   "full": len(st["pending"]) >= state.SLIM_MAX_PENDING},
        "links": {"movie": common.RADARR_PUBLIC_URL, "season": common.SONARR_PUBLIC_URL},
        "pending": list(st["pending"].values()),
        "rows": rows,
        "titles": hist["titles"],
        "events": hist["events"],
        "gains": gains,
        "disks": space.merge_disks(disks), "low_space": any(low.values()),
        "potential": space.potential(rows, hist["titles"], gains, st["checked"]),
        "ratio_preview": space.ratio_preview(rows, hist["titles"]),
        "unmanaged": unmanaged_overview(),
        "long": {**long_overview(movies, movie_st, now),
                 "scan_overridden": "long_scan_min" in _settings_saved()},
    }
    _slim_ui_cache.update(at=now, data=data)
    return data


def _settings_saved() -> Dict:
    try:
        return _slim_settings_read()
    except Exception:
        return {}


# Page de l'interface : tout le contenu venu des *arr/indexeurs y est inséré
# en texte (textContent), jamais en HTML.
SLIM_UI_HTML = (Path(__file__).with_name("ui.html")).read_text(encoding="utf-8")


# Polices et images de la page, servies ici : rien ne vient d'Internet.
FONTS = {f"/fonts/{f.name}": f.read_bytes()
         for f in Path(__file__).with_name("fonts").glob("*.woff2")}
IMAGE_TYPES = {".webp": "image/webp", ".png": "image/png"}
IMAGES = {f"/img/{f.name}": (f.read_bytes(), IMAGE_TYPES[f.suffix])
          for f in Path(__file__).with_name("img").iterdir() if f.suffix in IMAGE_TYPES}


def slim_ui_server(port: int):
    """Serveur HTTP de Délest : /, /api/slim et /api/details en lecture, /api/settings pour le
    rythme et les sous-titres exigés, /api/exclude pour exclure ou rétablir un
    film ou une série, /api/search et /api/grab pour chercher un titre à la
    main et prendre l'une de ses releases."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str,
                  cache: str = "no-store") -> None:
            import gzip

            self.send_response(code)
            if len(body) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                body = gzip.compress(body)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; img-src 'self' https: data:; font-src 'self'; "
                             "connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            path, _, query = self.path.partition("?")
            if path in ("/", "/index.html"):
                self._send(200, SLIM_UI_HTML.encode(), "text/html; charset=utf-8")
            elif path in FONTS:
                self._send(200, FONTS[path], "font/woff2", cache="max-age=604800")
            elif path in IMAGES:
                body, ctype = IMAGES[path]
                self._send(200, body, ctype, cache="max-age=604800")
            elif path == "/api/search":
                from urllib.parse import parse_qs
                try:
                    body = manual.search_get((parse_qs(query).get("key") or [""])[0])
                    code = 200
                except ValueError as exc:
                    body, code = {"error": str(exc)}, 400
                self._send(code, json.dumps(body, ensure_ascii=False).encode(),
                           "application/json; charset=utf-8")
            elif path == "/api/details":
                from urllib.parse import parse_qs
                try:
                    body, code = details((parse_qs(query).get("key") or [""])[0]), 200
                except ValueError as exc:
                    body, code = {"error": str(exc)}, 400
                except Exception as exc:
                    body, code = {"error": str(exc)}, 500
                self._send(code, json.dumps(body, ensure_ascii=False).encode(),
                           "application/json; charset=utf-8")
            elif path == "/api/version":     # légère : ni Radarr ni Sonarr
                self._send(200, json.dumps({"version": slim_version()}).encode(),
                           "application/json; charset=utf-8")
            elif path == "/api/slim":
                try:
                    data = dict(slim_overview(refresh="refresh=1" in query.split("&")))
                    data["seedbox_guard"] = guard_feed_snapshot()
                    self._send(200, json.dumps(data, ensure_ascii=False).encode(),
                               "application/json; charset=utf-8")
                except Exception as exc:
                    self._send(500, json.dumps({"error": str(exc)}).encode(),
                               "application/json; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")

        do_HEAD = do_GET

        def do_POST(self):  # noqa: N802
            """Réglages, exclusions, recherche et grab à la main.
            Protégés contre les requêtes envoyées par un autre site (CSRF) :
            JSON obligatoire (le navigateur ne l'envoie pas d'ailleurs sans
            pré-vérification, refusée ici) et origine égale à la page."""
            reply = lambda code, obj: self._send(code, json.dumps(obj, ensure_ascii=False).encode(),
                                                 "application/json; charset=utf-8")
            route = self.path.partition("?")[0]
            if route not in POST_ROUTES:
                return self._send(404, b"not found", "text/plain; charset=utf-8")
            origin, host = self.headers.get("Origin"), self.headers.get("Host") or ""
            if (origin and origin not in (f"http://{host}", f"https://{host}")) or \
                    (self.headers.get("Sec-Fetch-Site") or "same-origin") not in ("same-origin", "none"):
                return reply(403, {"error": "origine refusée"})
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return reply(415, {"error": "JSON attendu"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= (4096 if route in UNMANAGED_ROUTES + ("/api/grab",) else 1024):
                    raise ValueError("requête vide ou trop longue")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("objet JSON attendu")
                if route == "/api/unmanaged/lookup":
                    return reply(200, unmanaged_lookup(body.get("kind"), body.get("path"),
                                                       body.get("term")))
                if route == "/api/unmanaged/adopt":
                    return reply(200, unmanaged_adopt(body.get("kind"), body.get("path"),
                                                      body.get("id"), body.get("profile")))
                if route == "/api/unmanaged/hide":
                    return reply(200, {"changed": unmanaged_hide(body.get("path"), body.get("hidden"))})
                if route == "/api/search":
                    return reply(200, manual.search_start(body.get("key")))
                if route == "/api/requeue":
                    return reply(200, manual.requeue(body.get("key"),
                                                     body.get("retry_rejected", False)))
                if route == "/api/abandon":
                    return reply(200, manual.abandon(body.get("key")))
                if route == "/api/grab":
                    return reply(200, manual.grab(body.get("key"), body.get("guid")))
                if route == "/api/long/hide":
                    return reply(200, {"changed": long_hide(body.get("key"), body.get("hidden"),
                                                            body.get("label") or "")})
                if route == "/api/pause":
                    slim_set_stopped(body.get("paused"))
                    return reply(200, {"paused": bool(state.SLIM_STOPPED)})
                if route == "/api/tick":
                    return reply(200, slim_tick_now())
                if route == "/api/exclude":
                    if not isinstance(body.get("excluded"), bool):
                        raise ValueError("excluded (true/false) attendu")
                    changed = slim_set_excluded(body.get("key"), body["excluded"],
                                                body.get("label") or "")
                    return reply(200, {"key": body["key"], "excluded": body["excluded"],
                                       "changed": changed})
                if not {"interval_min", "subtitle_languages", "ratio_pct", "max_pending",
                        "long_scan_min"} & set(body):
                    raise ValueError("interval_min, subtitle_languages, ratio_pct, max_pending "
                                     "ou long_scan_min attendu")
                # tout vérifié avant d'appliquer : un refus ne change rien
                if body.get("interval_min") is not None:
                    _slim_check_minutes(body["interval_min"])
                if body.get("ratio_pct") is not None:
                    _slim_check_ratio(body["ratio_pct"])
                if body.get("max_pending") is not None:
                    _slim_check_max_pending(body["max_pending"])
                if body.get("long_scan_min") is not None:
                    _slim_check_long_scan(body["long_scan_min"])
                subs = body.get("subtitle_languages")
                if subs is not None:
                    if not isinstance(subs, str) or len(subs) > 100:
                        raise ValueError("langues des sous-titres : texte attendu (ex. fr, * ou vide)")
                    media.subtitle_spec(subs)
                if "interval_min" in body:
                    slim_set_interval(body["interval_min"])
                if "subtitle_languages" in body:
                    slim_set_subtitles(subs)
                if "ratio_pct" in body:
                    slim_set_ratio(body["ratio_pct"])
                if "max_pending" in body:
                    slim_set_max_pending(body["max_pending"])
                if "long_scan_min" in body:
                    slim_set_long_scan(body["long_scan_min"])
            except ValueError as exc:      # JSONDecodeError en hérite
                return reply(400, {"error": str(exc)})
            except Exception as exc:
                return reply(500, {"error": str(exc)})
            out = {"interval_min": state.SLIM_INTERVAL / 60}
            if "ratio_pct" in body:
                out["ratio"] = state.SLIM_RATIO
            if "subtitle_languages" in body:
                out["subtitle_languages"] = media.SLIM_SUBTITLES
            if "max_pending" in body:
                out["max_pending"] = state.SLIM_MAX_PENDING
            if "long_scan_min" in body:
                out["long_scan_min"] = state.SLIM_LONG_SCAN / 60
            reply(200, out)

        def log_message(self, *args):     # pas de journal par requête
            pass

    return ThreadingHTTPServer(("", port), Handler)


def slim_ui_start() -> None:
    if SLIM_UI_PORT <= 0:
        return
    try:
        server = slim_ui_server(SLIM_UI_PORT)
    except OSError as exc:
        log(f"page: port {SLIM_UI_PORT} unavailable ({exc}), no page")
        return
    threading.Thread(target=server.serve_forever, name="slim-ui", daemon=True).start()
    log(f"page: http://<server>:{SLIM_UI_PORT}/ (LAN only, no login; settings: the interval, titles excluded by hand)")
