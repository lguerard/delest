"""Imports over the old file: hook, *arr queue; state taken over."""

import shutil
import time
from pathlib import Path, PurePosixPath
from typing import Dict, Optional, Set

from . import common, media, state
from .common import env, fmt_size, log, notify
from .state import load_slim_state, save_slim_state, _SLIM_LOCK, slim_record


def slim_import(hash_: Optional[str], folder: Optional[str] = None) -> bool:
    """Import forcé d'un remplacement attendu (voir ``slim_import_result``).

    Returns
    -------
    bool
        True une fois traité : importé, ou écarté (langues manquantes).
    """
    return bool(slim_import_result(hash_, folder))


def _inside(path, folder: str) -> bool:
    """Pure : ``path`` est ``folder`` (un fichier seul) ou dedans."""
    if not path:
        return False
    p, f = PurePosixPath(path), PurePosixPath(folder)
    return p == f or f in p.parents


# Garde-fou : un import n'est envoyé que pour des fichiers du téléchargement.
# Le premier allègement (flood-sync, décembre 2026) a importé des fichiers de
# la bibliothèque sur eux-mêmes : l'*arr supprimait l'ancien, puis ne trouvait
# plus le nouveau. Vide : les téléchargements ne sont pas bornés à un dossier
# (la bibliothèque, elle, l'est toujours).
SLIM_DOWNLOADS_DIR = env("DELEST_DOWNLOADS_DIR")
_slim_unsafe_told: Dict[str, float] = {}           # une alerte par titre et par jour


def slim_unsafe_paths(paths: list, library: list, downloads: str = "") -> list:
    """Pure : les fichiers qu'un import ne doit jamais toucher.

    Parameters
    ----------
    paths : list of str
        Fichiers proposés à l'import.
    library : list of str
        Dossiers de la bibliothèque : racines de l'*arr et dossier du titre.
        Une racine qui contient les téléchargements n'en est pas une ici
        (le dossier du titre, lui, compte toujours : il est en dernier).
    downloads : str, optional
        Dossier des téléchargements ; un fichier hors de lui est refusé.

    Returns
    -------
    list of str
        Fichiers dans la bibliothèque, hors des téléchargements, ou sans
        chemin absolu.
    """
    roots = [r for r in library[:-1] if r and not (downloads and _inside(downloads, r))]
    roots += [library[-1]] if library and library[-1] else []
    bad = []
    for path in paths:
        if not (path and PurePosixPath(path).is_absolute()) or ".." in PurePosixPath(path).parts \
                or any(_inside(path, r) for r in roots) \
                or (downloads and not _inside(path, downloads)):
            bad.append(path)
    return bad


def slim_library_dirs(target, entry: Dict) -> list:
    """Racines de l'*arr puis dossier du titre (erreurs remontées : rien n'est importé)."""
    roots = [r.get("path") for r in common.arr_api(target, "get", "/api/v3/rootfolder") or []]
    kind = "movie" if entry.get("kind") == "movie" else "series"
    item = common.arr_api(target, "get", f"/api/v3/{kind}/{entry['id']}") or {}
    if not item.get("path"):
        raise RuntimeError(f"{target[0]}: no folder for {entry.get('label')}")
    return roots + [item["path"]]


class SlimUnverifiable(RuntimeError):
    """Langues du téléchargement invérifiables pour l'instant : il attend."""


_slim_unverifiable_told: Dict[str, float] = {}     # une alerte par titre et par jour


def slim_check_languages(target, entry: Dict, files: list) -> str:
    """Ce que les nouveaux fichiers perdent en langues ; vide = rien.

    Les langues exigées sont celles de tous les fichiers actuels (encore en
    place : l'import ne les a pas remplacés), lues par l'*arr. Sans elles
    (fichiers pas encore analysés), rien n'est exigé.

    Raises
    ------
    SlimUnverifiable
        Un nouveau fichier ne peut pas être ouvert (dossier des
        téléchargements non monté dans Délest ?) : réessayé plus tard.
    """
    if not media.SLIM_CHECK_LANGUAGES:
        return ""
    if entry.get("kind") == "movie":
        current = common.arr_api(target, "get", "/api/v3/moviefile",
                                 params={"movieId": entry["id"]}) or []
    else:
        current = [f for f in common.arr_api(target, "get", "/api/v3/episodefile",
                                             params={"seriesId": entry["id"]}) or []
                   if f.get("seasonNumber") == entry.get("season")]
    needed = media.slim_langs_needed(current)
    if not (needed["audio"] or needed["subs"]):
        return ""
    problems = []
    for f in files:
        name = Path(f["path"]).name
        try:
            tracks = media.media_tracks(f["path"])
        except OSError as exc:
            msg = (f"{name} illisible pour Délest ({exc.strerror or exc}) : le dossier des "
                   "téléchargements est-il monté dans Délest, au même chemin que dans l'*arr ?")
            if time.time() - _slim_unverifiable_told.get(entry.get("key"), 0) > 86400:
                _slim_unverifiable_told[entry.get("key")] = time.time()
                log(f"slim: {entry.get('label')}: languages not checkable yet, waiting: {msg}")
                notify("slim", "Allègement : langues invérifiables",
                       f"{entry.get('label')}\n{msg}\nLe remplacement attend (rien n'est importé).",
                       ("warning",), 4)
            raise SlimUnverifiable(msg) from exc
        except media.UnreadableMedia as exc:
            problems.append(f"{name} : pistes illisibles ({exc})")
            continue
        missing = media.slim_langs_missing(needed, tracks)
        if missing:
            problems.append(f"{name} : sans {' ni '.join(missing)}")
    if not problems:
        return ""
    more = f" (et {len(problems) - 1} autre(s) fichier(s))" if len(problems) > 1 else ""
    return problems[0] + more


def slim_import_result(hash_: Optional[str], folder: Optional[str] = None) -> str:
    """Import forcé d'un remplacement attendu : remplace l'ancien fichier.

    Avant l'import, les pistes du téléchargement sont lues : il doit garder
    les langues audio et sous-titres de l'ancien fichier, sinon il est
    écarté (rien n'est importé, la release ne sera plus reprise).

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
    str
        « imported » une fois l'import envoyé ; « rejected » quand le
        téléchargement perdrait une langue (le hook le dit à flood-sync, qui
        le supprime au lieu de l'importer normalement). Vide quand ce n'est
        pas un remplacement attendu, ou qu'aucun fichier n'y correspond :
        l'import normal reste possible.

    Raises
    ------
    SlimUnverifiable
        Langues invérifiables pour l'instant : toujours attendu.
    """
    if not (state.SLIM_ENABLED and hash_):
        return ""
    h = hash_.upper()
    with _SLIM_LOCK:
        entry = load_slim_state()["pending"].get(h)
    if not entry:
        return ""
    movie = entry.get("kind") == "movie"
    target = common.RADARR if movie else common.SONARR
    # L'un ou l'autre : avec un downloadId, l'*arr prend le dossier de son
    # client (la seedbox) ; avec le film ou la série SANS downloadId, il
    # ignore le dossier et renvoie les fichiers déjà dans la bibliothèque
    # (ManualImportController de Radarr et Sonarr). Le dossier seul, donc,
    # et le tri ici.
    if folder:
        params = {"folder": folder, "filterExistingFiles": "false"}
    else:
        params = {"downloadId": h, "filterExistingFiles": "false"}
        params.update({"movieId": entry["id"]} if movie
                      else {"seriesId": entry["id"], "seasonNumber": entry["season"]})
    results = common.arr_api(target, "get", "/api/v3/manualimport", params=params) or []
    if folder:                         # jamais un fichier hors du téléchargement
        results = [r for r in results if _inside(r.get("path"), folder)]
    if movie:
        # titre non reconnu (movie vide) : c'est bien ce téléchargement, le
        # film est donné à l'import ; un autre film, non
        items = [r for r in results if (r.get("movie") or {}).get("id", entry["id"]) == entry["id"]]
        files = [{"path": r["path"], "folderName": r.get("folderName"),
                  "movieId": entry["id"], "quality": r.get("quality"),
                  "languages": r.get("languages"), "releaseGroup": r.get("releaseGroup"),
                  "indexerFlags": r.get("indexerFlags", 0), "downloadId": h}
                 for r in sorted(items, key=lambda r: -(r.get("size") or 0))[:1]]
    else:
        items = [r for r in results if (r.get("series") or {}).get("id") == entry["id"]
                 and r.get("episodes")
                 and r.get("seasonNumber", entry["season"]) == entry["season"]]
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
        return ""
    unsafe = slim_unsafe_paths([f["path"] for f in files], slim_library_dirs(target, entry),
                               SLIM_DOWNLOADS_DIR)
    if unsafe:
        files = [f for f in files if f["path"] not in unsafe]
        log(f"slim: {entry.get('label')}: REFUSED {len(unsafe)} file(s) outside the download "
            f"(library or elsewhere), never imported: {', '.join(unsafe[:3])}")
        if time.time() - _slim_unsafe_told.get(entry.get("key"), 0) > 86400:
            _slim_unsafe_told[entry.get("key")] = time.time()
            notify("slim", "Allègement : import refusé",
                   f"{entry.get('label')}\n{len(unsafe)} fichier(s) hors du téléchargement "
                   f"(bibliothèque ?) : jamais importés.\n{unsafe[0]}", ("warning",), 4)
        if not files:
            return ""
    lost = slim_check_languages(target, entry, files)
    with _SLIM_LOCK:          # réservé avant l'envoi : hook et file d'attente n'importent qu'une fois
        st = load_slim_state()
        if st["pending"].pop(h, None) is None:
            return ""
        if lost:
            now = time.time()
            st["failed"][entry.get("key")] = now
            bad = st.setdefault("rejected", {}).setdefault(entry.get("key"), [])
            if entry.get("title") and entry["title"] not in bad:
                bad.append(entry["title"])
                del bad[:-SLIM_REJECTED_KEPT]
        save_slim_state(st)
    if lost:
        log(f"slim: {entry.get('label')}: '{entry.get('title')}' rejected, not imported: {lost}")
        slim_record(entry.get("key"), {"at": time.time(), "result": "rejected",
                                       "label": entry.get("label"), "reason": lost},
                    f"écarté après téléchargement, l'ancien fichier reste : {lost}")
        notify("slim", "Allègement : release écartée",
               f"{entry.get('label')}\n{entry.get('title')}\n{lost}.\nL'ancien fichier reste ; "
               f"cette release ne sera plus reprise.", ("feather",))
        return "rejected"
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
    return "imported"


# Releases écartées gardées par titre (jamais reprises).
SLIM_REJECTED_KEPT = 20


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
