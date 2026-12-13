"""Imports over the old file: hook, *arr queue; state taken over."""

import shutil
import time
from pathlib import Path
from typing import Dict, Optional, Set

from . import common, state
from .common import env, fmt_size, log
from .state import load_slim_state, save_slim_state, _SLIM_LOCK, slim_record


def slim_import(hash_: Optional[str], folder: Optional[str] = None) -> bool:
    """Import forcé d'un remplacement attendu : remplace l'ancien fichier.

    Parameters
    ----------
    hash_ : str or None
        Hash du torrent (download id de l'*arr).
    folder : str, optional
        Dossier du téléchargement tel que l'*arr le voit (hook de
        flood-sync). Sans lui, l'*arr retrouve le téléchargement par son
        hash, dans sa file d'attente.

    Returns
    -------
    bool
        True une fois l'import envoyé. False quand ce n'est pas un
        remplacement attendu, ou qu'aucun fichier n'y correspond : l'import
        normal reste possible.
    """
    if not (state.SLIM_ENABLED and hash_):
        return False
    h = hash_.upper()
    with _SLIM_LOCK:
        entry = load_slim_state()["pending"].get(h)
    if not entry:
        return False
    movie = entry.get("kind") == "movie"
    target = common.RADARR if movie else common.SONARR
    # avec un downloadId, l'*arr ignorerait le dossier donné pour celui de
    # son client (la seedbox) : l'un ou l'autre
    params = {"folder": folder} if folder else {"downloadId": h}
    params["filterExistingFiles"] = "false"
    params.update({"movieId": entry["id"]} if movie
                  else {"seriesId": entry["id"], "seasonNumber": entry["season"]})
    results = common.arr_api(target, "get", "/api/v3/manualimport", params=params) or []
    if movie:
        items = [r for r in results if (r.get("movie") or {}).get("id") == entry["id"]]
        files = [{"path": r["path"], "folderName": r.get("folderName"),
                  "movieId": entry["id"], "quality": r.get("quality"),
                  "languages": r.get("languages"), "releaseGroup": r.get("releaseGroup"),
                  "indexerFlags": r.get("indexerFlags", 0), "downloadId": h}
                 for r in sorted(items, key=lambda r: -(r.get("size") or 0))[:1]]
    else:
        items = [r for r in results if (r.get("series") or {}).get("id") == entry["id"]
                 and r.get("episodes")]
        files = [{"path": r["path"], "folderName": r.get("folderName"),
                  "seriesId": entry["id"], "episodeIds": [e["id"] for e in r["episodes"]],
                  "quality": r.get("quality"), "languages": r.get("languages"),
                  "releaseGroup": r.get("releaseGroup"),
                  "indexerFlags": r.get("indexerFlags", 0),
                  "releaseType": r.get("releaseType", "seasonPack"), "downloadId": h}
                 for r in items]
    if not files:
        if folder:                    # la file d'attente le dit une fois, elle
            log(f"slim: {entry.get('label')}: no file matched in {folder}, "
                "left to the normal import")
        return False
    with _SLIM_LOCK:          # réservé avant l'envoi : hook et file d'attente n'importent qu'une fois
        st = load_slim_state()
        if st["pending"].pop(h, None) is None:
            return False
        save_slim_state(st)
    try:
        common.arr_api(target, "post", "/api/v3/command",
                       json={"name": "ManualImport", "files": files, "importMode": "Move"})
    except Exception:
        with _SLIM_LOCK:      # pas parti : toujours attendu
            st = load_slim_state()
            st["pending"].setdefault(h, entry)
            save_slim_state(st)
        raise
    log(f"slim: {entry.get('label')}: {len(files)} file(s) imported over the old ones "
        f"({fmt_size(entry.get('before'))} -> {fmt_size(entry.get('after'))})")
    slim_record(entry.get("key"), {"at": time.time(), "result": "imported",
                                   "label": entry.get("label")},
                f"importé, remplace l'ancien fichier ({fmt_size(entry.get('before'))} -> "
                f"{fmt_size(entry.get('after'))})")
    return True


def slim_pending_hashes() -> list:
    """Hashes des remplacements attendus (pour le hook)."""
    with _SLIM_LOCK:
        return sorted(load_slim_state()["pending"])


# Import depuis la file d'attente de l'*arr : un remplacement téléchargé par
# son client est bloqué (« pas une amélioration ») ; Délest l'importe par son
# hash. Sans effet quand un hook (flood-sync) s'en charge : la file ne voit
# alors aucun fichier, Délest réessaie au plus toutes les 10 minutes.
SLIM_QUEUE_IMPORT = env("DELEST_QUEUE_IMPORT", "true").lower() in ("1", "true", "yes")
SLIM_QUEUE_RETRY_MINUTES = 10
_SLIM_QUEUE_WAITING = {"importpending", "importblocked"}
SLIM_QUEUE_CHECK_SECONDS = 120
_slim_queue_tried: Dict[str, float] = {}
_slim_queue_last = 0.0


def slim_queue_waiting(queue: Optional[Dict], hashes: Set[str]) -> Set[str]:
    """Pure : remplacements attendus téléchargés que l'*arr n'importe pas."""
    out = set()
    for item in (queue or {}).get("records") or []:
        h = str(item.get("downloadId") or "").upper()
        if h in hashes and str(item.get("trackedDownloadState") or "").lower() in _SLIM_QUEUE_WAITING:
            out.add(h)
    return out


def slim_queue_imports(now: Optional[float] = None) -> int:
    """Importer les remplacements bloqués dans la file de Radarr/Sonarr."""
    global _slim_queue_last
    if not (state.SLIM_ENABLED and SLIM_QUEUE_IMPORT):
        return 0
    now = time.time() if now is None else now
    if now - _slim_queue_last < SLIM_QUEUE_CHECK_SECONDS:
        return 0
    _slim_queue_last = now
    with _SLIM_LOCK:
        pending = load_slim_state()["pending"]
    done = 0
    for movie, target in ((True, common.RADARR), (False, common.SONARR)):
        hashes = {h for h, e in pending.items() if (e.get("kind") == "movie") == movie
                  and now - _slim_queue_tried.get(h, 0) >= SLIM_QUEUE_RETRY_MINUTES * 60}
        if not hashes or not (target[1] and target[2]):
            continue
        try:
            queue = common.arr_api(target, "get", "/api/v3/queue", params={"page": 1, "pageSize": 2000})
        except Exception as exc:
            log(f"slim: {target[0]} queue unreadable ({exc})")
            continue
        for h in sorted(slim_queue_waiting(queue, hashes)):
            first = h not in _slim_queue_tried
            _slim_queue_tried[h] = now
            try:
                if slim_import(h):
                    done += 1
                elif first:
                    log(f"slim: {pending[h].get('label')}: blocked in the {target[0]} queue, "
                        f"no file there yet (retried every {SLIM_QUEUE_RETRY_MINUTES} min)")
            except Exception as exc:          # *arr injoignable : au prochain essai
                log(f"slim: {pending[h].get('label')}: import from the {target[0]} queue failed "
                    f"({exc}), retried in {SLIM_QUEUE_RETRY_MINUTES} min")
    for h in [h for h in _slim_queue_tried if h not in pending]:
        del _slim_queue_tried[h]
    return done


# Reprise de l'état de l'allègement de flood-sync (même format de fichiers),
# une seule fois : dès que Délest a son propre état, plus rien n'est copié.
LEGACY_DIR = env("DELEST_LEGACY_DIR")
LEGACY_FILES = ("slim_history.json", "slim_settings.json", "slim_excluded.json",
                "slim_state.json")             # l'état en dernier : il marque la reprise faite


def migrate_legacy(legacy: Optional[Path], dest: Path) -> list:
    """Copier l'état de ``legacy`` dans ``dest`` s'il n'y en a pas encore.

    Returns
    -------
    list
        Les fichiers copiés (vide quand rien n'est à reprendre).
    """
    if not legacy or (dest / "slim_state.json").exists() \
            or not (legacy / "slim_state.json").is_file():
        return []
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in LEGACY_FILES:
        if (legacy / name).is_file():
            shutil.copyfile(legacy / name, dest / name)
            copied.append(name)
    return copied
