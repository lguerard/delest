"""Hook for the downloader (flood-sync): imports, seedbox-guard state."""

import json
import re
import threading
import time
from typing import Dict, Optional

from . import state
from .common import env, log
from .importer import (SlimUnverifiable, slim_gone, slim_import_result, slim_pending_hashes,
                       slim_pending_since)


# ---------------------------------------------------------------------------
# Hook des outils qui rapatrient les téléchargements (flood-sync), sur un
# port à part que seul le réseau docker voit (jamais publié) : il passe les
# téléchargements arrivés et l'état de seedbox-guard, affiché dans la page.
# ---------------------------------------------------------------------------
HOOK_PORT = int(env("DELEST_HOOK_PORT", "0") or 0)
HOOK_MAX_BYTES = 64 * 1024
_HOOK_HASH = re.compile(r"^[0-9A-Za-z]{8,128}$")
# État de seedbox-guard envoyé par flood-sync à chaque tour : sans nouvelles
# depuis ce délai, la page le dit au lieu d'afficher un état périmé.
GUARD_FEED_STALE_MINUTES = 15
_guard_feed: Dict = {"snapshot": None, "at": None, "loaded": False, "saved": 0.0}
# Gardé sur disque : après un redémarrage de Délest, la page montre le
# dernier état connu (marqué périmé s'il l'est) au lieu de rien.
GUARD_FEED_SAVE_SECONDS = 300


def _guard_feed_file():
    return state.SLIM_STATE_FILE.with_name("seedbox_guard.json")


def _guard_feed_store(snapshot: Dict, now: float) -> None:
    """Retenir l'état reçu ; sur disque au plus toutes les 5 min (ou s'il change)."""
    changed = snapshot != _guard_feed["snapshot"]
    _guard_feed.update(snapshot=snapshot, at=now, loaded=True)
    if not changed and now - _guard_feed["saved"] < GUARD_FEED_SAVE_SECONDS:
        return
    try:
        path = _guard_feed_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"snapshot": snapshot, "at": now}))
        tmp.replace(path)
        _guard_feed["saved"] = now
    except OSError as exc:
        log(f"hook: seedbox-guard state not saved ({exc})")


def _guard_feed_load() -> None:
    """Le dernier état gardé sur disque, une fois au démarrage."""
    _guard_feed["loaded"] = True
    try:
        data = json.loads(_guard_feed_file().read_text())
        if isinstance(data.get("snapshot"), dict) and isinstance(data.get("at"), (int, float)):
            _guard_feed.update(snapshot=data["snapshot"], at=float(data["at"]), saved=float(data["at"]))
    except (OSError, ValueError, AttributeError):
        pass


def guard_feed_snapshot(now: Optional[float] = None) -> Optional[Dict]:
    """Ce que la page montre de seedbox-guard ; None sans flood-sync."""
    if not _guard_feed["loaded"]:
        _guard_feed_load()
    snap, at = _guard_feed["snapshot"], _guard_feed["at"]
    if snap is None:
        return None
    now = time.time() if now is None else now
    return {**snap, "received": at, "stale": now - at > GUARD_FEED_STALE_MINUTES * 60}


def _pending_reply() -> Dict:
    """Remplacements attendus, et l'heure de leur grab (``pending_since``) :
    flood-sync rapatrie de nouveau un torrent déjà rapatrié une fois par
    grab, pas une fois pour toutes."""
    return {"pending": slim_pending_hashes(), "pending_since": slim_pending_since()}


def _gone(value) -> Dict[str, int]:
    """Torrents disparus d'après le rapatrieur : hash -> heure du grab."""
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(
            _HOOK_HASH.match(h) and isinstance(at, int) and not isinstance(at, bool)
            for h, at in value.items()):
        raise ValueError("gone : {hash: heure du grab} attendu")
    return value


def hook_server(port: int):
    """``POST /hook/sync`` ``{"seedbox_guard": {...}, "gone": {hash: grab}}`` -> ``{"pending": [...]}`` ;
    ``POST /hook/import`` ``{"hash", "path"}`` -> ``{"imported": bool, "pending": [...]}``."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            self._reply(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            route = self.path.partition("?")[0]
            if route not in ("/hook/sync", "/hook/import"):
                return self._reply(404, {"error": "not found"})
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._reply(415, {"error": "JSON attendu"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= HOOK_MAX_BYTES:
                    raise ValueError("requête vide ou trop longue")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("objet JSON attendu")
                if route == "/hook/sync":
                    guard = body.get("seedbox_guard")
                    if guard is not None and not isinstance(guard, dict):
                        raise ValueError("seedbox_guard : objet attendu")
                    if guard is not None:
                        _guard_feed_store(guard, time.time())
                    slim_gone(_gone(body.get("gone")))
                    return self._reply(200, _pending_reply())
                hash_, path = body.get("hash"), body.get("path")
                if not isinstance(hash_, str) or not _HOOK_HASH.match(hash_):
                    raise ValueError("hash attendu")
                if not isinstance(path, str) or not path.startswith("/") or len(path) > 4096:
                    raise ValueError("chemin absolu attendu")
                # écarté : « importé » pour un flood-sync plus ancien (pas
                # d'import normal), « rejected » pour qu'il le supprime
                done = slim_import_result(hash_, folder=path)
                return self._reply(200, {"imported": bool(done), "rejected": done == "rejected",
                                         **_pending_reply()})
            except ValueError as exc:      # JSONDecodeError en hérite
                return self._reply(400, {"error": str(exc)})
            except SlimUnverifiable as exc:  # attend : le rapatrieur réessaie
                return self._reply(503, {"error": str(exc)})
            except Exception as exc:       # *arr injoignable : le rapatrieur réessaie
                return self._reply(502, {"error": str(exc)})

        def log_message(self, *args):     # pas de journal par requête
            pass

    return ThreadingHTTPServer(("", port), Handler)


def hook_start() -> None:
    if HOOK_PORT <= 0:
        return
    try:
        server = hook_server(HOOK_PORT)
    except OSError as exc:
        log(f"hook: port {HOOK_PORT} unavailable ({exc}), no hook")
        return
    threading.Thread(target=server.serve_forever, name="hook", daemon=True).start()
    log(f"hook: listening on port {HOOK_PORT} (docker network only: never publish it)")
