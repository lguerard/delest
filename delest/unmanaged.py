"""Folders no Radarr/Sonarr follows: listed, and attached one by one on request.

Radarr and Sonarr report, for each root folder, the sub-folders that match
none of their titles ("unmapped folders"). Délest lists them; nothing
happens to them unless someone chooses, folder by folder, to attach one:
the title is then added to Radarr/Sonarr at that very folder (no search,
no file moved), the *arr links the file it finds there, and Délest checks
it like any other title.
"""

import json
import re
import threading
import time
from collections import Counter
from typing import Dict, List, Optional, Tuple

from . import common, state
from .common import log
from .rules import _slim_poster
from .state import _slim_ui_cache, slim_record

APPS = ("movie", "series")
_HIDDEN_LOCK = threading.Lock()
# Restes de NAS, corbeilles : jamais des titres.
_NOISE = re.compile(r"^(\.|@|#recycle$|\$recycle\.bin$|lost\+found$|system volume information$)", re.I)


def _app(kind: str):
    if kind not in APPS:
        raise ValueError("kind attendu : movie ou series")
    target = common.RADARR if kind == "movie" else common.SONARR   # relu : les tests le remplacent
    if not (target[1] and target[2]):
        raise ValueError(f"{target[0]} n'est pas configuré")
    return target


def _hidden_file():
    return state.SLIM_STATE_FILE.with_name("unmanaged_hidden.json")   # relu : les tests le déplacent


def unmanaged_hidden() -> List[str]:
    try:
        data = json.loads(_hidden_file().read_text())
        return [p for p in data if isinstance(p, str)]
    except Exception:
        return []


def unmanaged_folders(kind: str) -> List[Dict]:
    """Les dossiers des dossiers racine de l'*arr qu'aucun de ses titres n'utilise."""
    target = _app(kind)
    out = []
    for root in common.arr_api(target, "get", "/api/v3/rootfolder") or []:
        for f in root.get("unmappedFolders") or []:
            name, path = str(f.get("name") or ""), str(f.get("path") or "")
            if name and path.startswith("/") and not _NOISE.match(name):
                out.append({"kind": kind, "app": target[0], "name": name, "path": path,
                            "root": root.get("path")})
    return out


def unmanaged_overview() -> Dict:
    """Pour la page : les dossiers non suivis, masqués à part ; les erreurs par appli."""
    hidden = set(unmanaged_hidden())
    items, errors = [], {}
    for kind, target in (("movie", common.RADARR), ("series", common.SONARR)):
        if not (target[1] and target[2]):
            continue
        try:
            for f in unmanaged_folders(kind):
                items.append({**f, "hidden": f["path"] in hidden})
        except Exception as exc:
            errors[target[0]] = str(exc)
    items.sort(key=lambda f: f["name"].lower())
    return {"items": items, "errors": errors}


def _find(kind: str, path: str) -> Dict:
    """Le dossier demandé, seulement s'il est l'un des dossiers non suivis."""
    if not isinstance(path, str):
        raise ValueError("chemin attendu")
    for f in unmanaged_folders(kind):
        if f["path"] == path:
            return f
    raise ValueError("ce dossier n'est pas (ou plus) un dossier non suivi")


def unmanaged_hide(path: str, hidden: bool) -> bool:
    """Masquer un dossier de la liste (ou le remontrer). Rien d'autre ne change."""
    if not isinstance(path, str) or not path.startswith("/") or len(path) > 2048:
        raise ValueError("chemin absolu attendu")
    if not isinstance(hidden, bool):
        raise ValueError("hidden (true/false) attendu")
    with _HIDDEN_LOCK:
        current = unmanaged_hidden()
        if hidden == (path in current):
            return False
        current = sorted(set(current) | {path}) if hidden else [p for p in current if p != path]
        f = _hidden_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=1, ensure_ascii=False))
        tmp.replace(f)
    _slim_ui_cache.clear()
    return True


_BRACKETS = re.compile(r"[\[{].*?[\]}]")
_YEAR = re.compile(r"(?<!\d)(19\d\d|20\d\d)(?!\d)")
_TAGS = re.compile(r"\b(2160p|1080p|720p|4k|uhd|hdr\d*|dv|bluray|blu-ray|remux|web-?dl|webrip|"
                   r"x26[45]|h\.?26[45]|hevc|multi|vff|vfq|vf2?|vostfr|truefrench|french|"
                   r"integrale|intégrale|complete|saison|season|s\d{1,2}|"
                   r"\d+\s*films?|collection)\b.*$", re.I)


def clean_folder_name(name: str) -> Tuple[str, Optional[int]]:
    """Pure : « Dune.Part.Two.2024.MULTi.2160p » -> (« Dune Part Two », 2024)."""
    s = _BRACKETS.sub(" ", name or "")
    s = re.sub(r"[._]+", " ", s)
    year = None
    m = next((m for m in reversed(list(_YEAR.finditer(s))) if s[:m.start()].strip()), None)
    if m:                             # la dernière année qui n'ouvre pas le nom (« 1917 »)
        year = int(m.group(1))
        s = s[:m.start()]
    s = _TAGS.sub("", s)
    s = re.sub(r"[()\-–]+\s*$", "", re.sub(r"\s+", " ", s)).strip(" -–()")
    return (s or (name or "").strip()), year


def _poster(item: Dict) -> str:
    url = item.get("remotePoster") or ""
    return url if url.startswith("https://") else _slim_poster(item)


def unmanaged_lookup(kind: str, path: str, term: Optional[str] = None) -> Dict:
    """Ce qu'il faut pour choisir : fichiers du dossier, titres possibles, profils.

    ``term`` : une autre recherche que le nom du dossier (ex. « tmdb:438631 »).

    Returns
    -------
    dict
        ``files`` (nom, taille), ``adoptable`` et sa raison sinon,
        ``matches`` (id TMDb ou TVDB, titre, année, affiche, déjà dans
        l'*arr ?), ``profiles`` et ``profile`` (celui de la plupart des
        titres).
    """
    target = _app(kind)
    folder = _find(kind, path)
    items = common.arr_api(target, "get", "/api/v3/manualimport",
                           params={"folder": path, "filterExistingFiles": "false"}) or []
    files = [{"name": str(i.get("relativePath") or i.get("name") or i.get("path") or ""),
              "size": i.get("size") or 0} for i in items
             if "sample" not in str(i.get("path") or "").lower()]
    if term is not None and (not isinstance(term, str) or not term.strip() or len(term) > 200):
        raise ValueError("recherche : 1 à 200 caractères")
    title, year = clean_folder_name(folder["name"])
    if term:
        title = term = term.strip()
    else:
        term = f"{title} {year}" if year else title
    if kind == "movie":
        found = common.arr_api(target, "get", "/api/v3/movie/lookup", params={"term": term}) or []
        library = common.arr_api(target, "get", "/api/v3/movie") or []
        idkey = "tmdbId"
    else:
        found = common.arr_api(target, "get", "/api/v3/series/lookup", params={"term": title}) or []
        library = common.arr_api(target, "get", "/api/v3/series") or []
        idkey = "tvdbId"
    matches = [{"id": m.get(idkey), "title": m.get("title"), "year": m.get("year"),
                "poster": _poster(m), "overview": str(m.get("overview") or "")[:240],
                "in_library": bool(m.get("id")), "library_path": m.get("path") if m.get("id") else None}
               for m in found[:8] if m.get(idkey)]
    profiles = [{"id": p.get("id"), "name": p.get("name")}
                for p in common.arr_api(target, "get", "/api/v3/qualityprofile") or []]
    used = Counter(t.get("qualityProfileId") for t in library if t.get("qualityProfileId"))
    ids = [p["id"] for p in profiles]
    profile = next((pid for pid, _ in used.most_common() if pid in ids), ids[0] if ids else None)
    adoptable, why = True, ""
    if not files:
        adoptable, why = False, f"aucun fichier vidéo que {target[0]} sache lire dans ce dossier"
    elif kind == "movie" and len(files) > 1:
        adoptable, why = False, (f"{len(files)} fichiers vidéo : sans doute plusieurs films. Radarr "
                                 "veut un dossier par film : à ranger d'abord")
    return {"kind": kind, "app": target[0], "name": folder["name"], "path": path,
            "query": term, "files": files, "adoptable": adoptable, "why": why,
            "matches": matches, "profiles": profiles, "profile": profile}


def _arr_add(target, path: str, payload: Dict) -> Dict:
    """POST d'ajout ; un refus de l'*arr (400) remonte avec son propre message."""
    try:
        return common.arr_api(target, "post", path, json=payload) or {}
    except Exception as exc:
        resp = getattr(exc, "response", None)
        try:
            body = resp.json() if resp is not None else None
        except Exception:
            body = None
        msgs = [str(e.get("errorMessage")) for e in body if isinstance(e, dict) and e.get("errorMessage")] \
            if isinstance(body, list) else []
        if resp is not None and resp.status_code == 400 and msgs:
            raise ValueError(f"{target[0]} refuse : {' ; '.join(msgs)}") from exc
        raise


def unmanaged_adopt(kind: str, path: str, ext_id, profile) -> Dict:
    """Rattacher un dossier non suivi à Radarr/Sonarr, sur demande et un à la fois.

    Le titre est ajouté au dossier même (``path``) : rien n'est déplacé ni
    recherché ; l'*arr analyse le dossier et y reconnaît le fichier.
    Surveillé, il entre dans les vérifications de Délest comme les autres.
    """
    target = _app(kind)
    folder = _find(kind, path)
    if not isinstance(ext_id, int) or isinstance(ext_id, bool) or ext_id <= 0:
        raise ValueError("identifiant TMDb/TVDB attendu")
    if not isinstance(profile, int) or isinstance(profile, bool):
        raise ValueError("profil de qualité attendu")
    if profile not in {p.get("id") for p in common.arr_api(target, "get", "/api/v3/qualityprofile") or []}:
        raise ValueError("profil de qualité inconnu")
    if kind == "movie":
        files = [i for i in common.arr_api(target, "get", "/api/v3/manualimport",
                                           params={"folder": path, "filterExistingFiles": "false"}) or []
                 if "sample" not in str(i.get("path") or "").lower()]
        if len(files) != 1:
            raise ValueError("un seul fichier vidéo attendu dans le dossier d'un film")
        found = common.arr_api(target, "get", "/api/v3/movie/lookup/tmdb", params={"tmdbId": ext_id})
        item = found[0] if isinstance(found, list) and found else found
        if not item or item.get("tmdbId") != ext_id:
            raise ValueError("film introuvable sur TMDb")
        if item.get("id"):
            raise ValueError(f"déjà dans Radarr (dossier {item.get('path')})")
        payload = {**item, "qualityProfileId": profile, "rootFolderPath": folder["root"],
                   "path": path, "monitored": True, "minimumAvailability": "released",
                   "addOptions": {"searchForMovie": False, "monitor": "movieOnly"}}
        payload.pop("id", None)
        added = _arr_add(target, "/api/v3/movie", payload)
        label = f"{added.get('title') or item.get('title')} ({added.get('year') or item.get('year')})"
    else:
        found = common.arr_api(target, "get", "/api/v3/series/lookup", params={"term": f"tvdb:{ext_id}"}) or []
        item = next((s for s in found if s.get("tvdbId") == ext_id), None)
        if not item:
            raise ValueError("série introuvable sur TVDB")
        if item.get("id"):
            raise ValueError(f"déjà dans Sonarr (dossier {item.get('path')})")
        payload = {**item, "qualityProfileId": profile, "rootFolderPath": folder["root"],
                   "path": path, "monitored": True, "seasonFolder": True,
                   # épisodes présents et à venir : pas de chasse aux manquants
                   "addOptions": {"monitor": "existing", "searchForMissingEpisodes": False,
                                  "searchForCutoffUnmetEpisodes": False}}
        payload.pop("id", None)
        try:                          # Sonarr v3 : profil de langue obligatoire
            langs = common.arr_api(target, "get", "/api/v3/languageprofile") or []
            if langs and not payload.get("languageProfileId"):
                payload["languageProfileId"] = langs[0].get("id")
        except Exception:
            pass
        added = _arr_add(target, "/api/v3/series", payload)
        label = str(added.get("title") or item.get("title"))
    _slim_ui_cache.clear()
    log(f"unmanaged: {folder['name']} attached to {target[0]} as {label} ({path})")
    slim_record(None, {"at": time.time(), "result": "adopted", "label": label},
                f"dossier « {folder['name']} » rattaché à {target[0]}, sans recherche "
                "ni déplacement")
    return {"label": label, "app": target[0], "id": added.get("id")}
