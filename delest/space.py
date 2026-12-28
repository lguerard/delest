"""Disk space: free room, what is left to gain, what another size limit would change."""

from typing import Dict, List, Optional

from . import common, state
from .common import fmt_size, log
from .rules import SLIM_KEPT
from .state import SLIM_RATIO_BOUNDS, SLIM_SCORE_SLACK

GB = 1024 ** 3
# Étape « pas assez légère » de _slim_verdict : tout le reste convient déjà.
TOO_HEAVY = 6


def roots(target) -> List[Dict]:
    """Les dossiers racine d'un *arr et la place libre qu'il y voit."""
    if not (target[1] and target[2]):
        return []
    return [{"path": r.get("path"), "free": r["freeSpace"]}
            for r in common.arr_api(target, "get", "/api/v3/rootfolder") or []
            if r.get("accessible", True) and isinstance(r.get("freeSpace"), (int, float))]


def merge_disks(found: List[Dict]) -> List[Dict]:
    """Pure : un disque par ligne, du plus juste au plus libre.

    Les *arr ne disent pas quel disque porte un dossier : la même place libre,
    à 1 Go près, veut dire le même disque (films et séries le partagent
    souvent, et ne doivent pas compter double).
    """
    out: List[Dict] = []
    for r in sorted(found, key=lambda r: r["free"]):
        if out and r["free"] - out[-1]["free"] < GB:
            if r["path"] not in out[-1]["paths"]:
                out[-1]["paths"].append(r["path"])
        else:
            out.append({"free": r["free"], "paths": [r["path"]]})
    return out


def is_low(found: List[Dict]) -> bool:
    """Pure : un disque passe-t-il sous le seuil (DELEST_LOW_SPACE_GB) ?"""
    return bool(state.SLIM_LOW_SPACE and any(r["free"] < state.SLIM_LOW_SPACE for r in found))


def low_space(target) -> bool:
    """Le disque de cet *arr est-il presque plein ? Illisible : non."""
    if not state.SLIM_LOW_SPACE:
        return False
    try:
        found = roots(target)
    except Exception as exc:
        log(f"slim: {target[0]} free space unreadable ({exc}), usual order")
        return False
    if not is_low(found):
        return False
    log(f"slim: {target[0]} disk almost full ({fmt_size(min(r['free'] for r in found)) or '0'} free): largest titles first")
    return True


def potential(rows: List[Dict], titles: Dict, gains: List[Dict], checked: Dict) -> Optional[Dict]:
    """Pure : ce que les titres jamais vérifiés devraient encore libérer.

    Leur taille, multipliée par la part des titres vérifiés que Délest a pu
    alléger et par le gain moyen de ceux-là. None tant qu'il y a trop peu de
    résultats pour que le chiffre veuille dire quelque chose.
    """
    real = [g for g in gains if not g.get("long")]
    done = {g["key"] for g in real}
    tried = done | set(checked) | {k for k, t in titles.items() if t.get("result") in ("nothing", "rejected", "lost")}
    if len(done) < 3 or len(tried) < 10:
        return None
    before = sum(g["before"] for g in real)
    share = len(done) / len(tried) * (before - sum(g["after"] for g in real)) / before
    new = [r for r in rows if r["status"] == "candidate" and r["key"] not in tried]
    return {"bytes": round(sum(r["size"] for r in new) * share), "titles": len(new),
            "lightened": len(done), "tried": len(tried)}


def ratio_preview(rows: List[Dict], titles: Dict) -> List[Dict]:
    """Pure : ce que donnerait chaque taille maximale, de 5 en 5 %.

    ``queue`` : titres qui auraient leur place dans la file (assez lourds pour
    rester au-dessus du plancher de qualité) ; ``near`` et ``near_bytes`` :
    titres déjà vérifiés dont une release, trop lourde aujourd'hui, passerait
    -- telle qu'elle était à la dernière vérification.
    """
    weights = [r["weight"] for r in rows if r["weight"] and r["status"] in ("candidate", "excluded")
               and not r.get("hand_excluded")]
    best = []                                          # (part de l'actuel, place gagnée) par titre
    for t in titles.values():
        e = t.get("explain") or {}
        size = e.get("size") or 0
        if t.get("result") != "nothing" or not size:
            continue
        fits = [c["size"] for c in e.get("closest") or [] if c.get("stage") == TOO_HEAVY and c.get("size")
                and (c.get("score") or 0) >= (e.get("score") or 0) - SLIM_SCORE_SLACK]
        if fits:
            best.append((min(fits) / size, size - min(fits)))
    lo, hi = SLIM_RATIO_BOUNDS
    steps = sorted({*range(lo, hi + 1, 5), round(state.SLIM_RATIO * 100)})
    return [{"pct": p, "queue": sum(w * p >= 100 for w in weights),
             "near": sum(s * 100 <= p for s, _ in best),
             "near_bytes": sum(g for s, g in best if s * 100 <= p)} for p in steps]


assert TOO_HEAVY < SLIM_KEPT
