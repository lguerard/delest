"""Bazarr : des sous-titres pour un remplacement qui n'en a pas d'intégrés.

Les sous-titres intégrés au fichier passent d'abord. Quand le nouveau
fichier n'a pas ceux de l'ancien (et rien d'autre ne manque), Bazarr est
interrogé : sa recherche manuelle passe sur tous ses fournisseurs, pour le
fichier encore dans la bibliothèque (Bazarr ne connaît pas le
téléchargement). S'il trouve des sous-titres à son score minimal dans
chaque langue qui manque, pour chaque épisode, le remplacement est importé
et Bazarr les récupère ensuite pour le nouveau fichier.

Une recherche peut durer plusieurs minutes (une par épisode pour une
saison) : elle tourne à part, le hook de flood-sync répond « attends » (503)
et la réponse sert à l'essai suivant.
"""

import threading
import time
from typing import Callable, Dict, Iterable, List, Optional, Set

from . import media
from .common import env, log

BAZARR_URL = env("DELEST_BAZARR_URL").rstrip("/")
BAZARR_API_KEY = env("DELEST_BAZARR_API_KEY")

SEARCH_TIMEOUT = 600         # une recherche manuelle : tous les fournisseurs
RETRY_MINUTES = 30           # Bazarr injoignable : nouvel essai (après le début du précédent)
TRIES = 3                    # puis la release est écartée, comme sans Bazarr
# Scores minimaux par défaut de Bazarr (Réglages > Sous-titres), quand ses
# réglages ne sont pas lisibles.
DEFAULT_MIN_SCORE = {"movie": 70, "episode": 90}

_jobs: Dict[str, Dict] = {}
_LOCK = threading.Lock()


class BazarrFailed(RuntimeError):
    """Bazarr n'a pas répondu après ``TRIES`` essais."""


def enabled() -> bool:
    return bool(BAZARR_URL and BAZARR_API_KEY)


def _get(path: str, params: Optional[Dict] = None, timeout: float = 30):
    import requests

    resp = requests.get(f"{BAZARR_URL}/api/{path}", params=params,
                        headers={"X-API-KEY": BAZARR_API_KEY}, timeout=timeout)
    if not resp.ok:
        raise RuntimeError(f"Bazarr {path} : HTTP {resp.status_code} {resp.text[:200].strip()}")
    return resp.json() if resp.content else None


def min_score(movie: bool) -> float:
    """Score minimal de Bazarr pour un téléchargement automatique (en %)."""
    kind = "movie" if movie else "episode"
    try:
        general = (_get("system/settings") or {}).get("general") or {}
        value = general.get("minimum_score_movie" if movie else "minimum_score")
        return float(value if value is not None else DEFAULT_MIN_SCORE[kind])
    except Exception as exc:
        log(f"bazarr: settings unreadable ({exc}), minimum score {DEFAULT_MIN_SCORE[kind]} %")
        return float(DEFAULT_MIN_SCORE[kind])


def usable_langs(rows: Optional[Iterable[Dict]], minimum: float) -> Set[str]:
    """Pure : langues des sous-titres trouvés que Bazarr prendrait de lui-même.

    Les sous-titres forcés (passages étrangers seulement) ne comptent pas,
    ni ceux sous le score minimal (Bazarr ne les téléchargerait pas seul).
    """
    out: Set[str] = set()
    for row in rows or ():
        if str(row.get("forced")).lower() == "true":
            continue
        try:
            score = float(row.get("score") or 0)
        except (TypeError, ValueError):
            continue
        code = media.lang_code(row.get("language"))
        if code and score >= minimum:
            out.add(code)
    return out


def search(movie: bool, ids: List[int]) -> Dict[int, Set[str]]:
    """Recherche manuelle de Bazarr : id Radarr du film, ou ids Sonarr des épisodes."""
    minimum = min_score(movie)
    found = {}
    for i in ids:
        if movie:
            data = _get("providers/movies", {"radarrid": i}, SEARCH_TIMEOUT)
        else:
            data = _get("providers/episodes", {"episodeid": i}, SEARCH_TIMEOUT)
        found[i] = usable_langs((data or {}).get("data"), minimum)
    return found


def _spawn(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True, name="bazarr-search").start()


def lookup(hash_: str, movie: bool, ids: List[int],
           now: Optional[float] = None) -> Optional[Dict[int, Set[str]]]:
    """Langues trouvées par Bazarr pour ces ids ; None : recherche en cours.

    La première demande lance la recherche (à part) ; les suivantes
    reçoivent None tant qu'elle tourne, puis le résultat.

    Raises
    ------
    BazarrFailed
        Bazarr injoignable ou en erreur, ``TRIES`` fois de suite.
    """
    now = time.time() if now is None else now
    ids = sorted(ids)
    with _LOCK:
        job = _jobs.get(hash_)
        if job and job["ids"] != ids:          # autres fichiers : tout reprendre
            job = None
        if job and job["state"] == "done":
            return job["found"]
        if job and job["state"] == "running":
            return None
        if job and job["state"] == "failed":
            if job["tries"] >= TRIES:
                raise BazarrFailed(job["error"])
            if now - job["at"] < RETRY_MINUTES * 60:
                return None
        job = {"state": "running", "ids": ids, "tries": (job or {}).get("tries", 0),
               "at": now, "error": "", "found": {}}
        _jobs[hash_] = job

    def run():
        try:
            found = search(movie, ids)
        except Exception as exc:
            with _LOCK:
                job.update(state="failed", error=str(exc), tries=job["tries"] + 1)
            log(f"bazarr: search failed ({exc}), try {job['tries']}/{TRIES}")
            return
        with _LOCK:
            job.update(state="done", found=found)

    _spawn(run)
    with _LOCK:                               # déjà fini (essais, recherche rapide)
        if job["state"] == "done":
            return job["found"]
        if job["state"] == "failed" and job["tries"] >= TRIES:
            raise BazarrFailed(job["error"])
    return None


def forget(hash_: str) -> None:
    """Le remplacement est tranché : sa recherche n'a plus d'usage."""
    with _LOCK:
        _jobs.pop(hash_, None)
