"""What a title's current file is: quality, tracks, version (shown by the page and the app)."""

import re
from collections import Counter
from typing import Dict, Iterable, List, Optional

from . import common
from .common import fmt_size
from .state import _SLIM_HIST_LOCK, _SLIM_LOCK, load_slim_history, load_slim_state, slim_gains
from .manual import parse_key
from .media import lang_code
from .rules import _slim_poster

_NAMES = {
    "fr": "Français", "en": "Anglais", "de": "Allemand", "es": "Espagnol", "it": "Italien", "pt": "Portugais",
    "ja": "Japonais", "ko": "Coréen", "zh": "Chinois", "ru": "Russe", "nl": "Néerlandais", "ar": "Arabe",
    "cs": "Tchèque", "el": "Grec", "fa": "Persan", "ro": "Roumain", "sk": "Slovaque", "sq": "Albanais",
    "hy": "Arménien", "eu": "Basque", "ka": "Géorgien", "is": "Islandais", "mk": "Macédonien", "ms": "Malais",
    "cy": "Gallois", "pl": "Polonais", "sv": "Suédois", "no": "Norvégien", "da": "Danois", "fi": "Finnois",
    "hu": "Hongrois", "tr": "Turc", "he": "Hébreu", "hi": "Hindi", "th": "Thaï", "vi": "Vietnamien",
    "uk": "Ukrainien", "bg": "Bulgare", "hr": "Croate", "sr": "Serbe", "sl": "Slovène", "id": "Indonésien",
    "et": "Estonien", "lv": "Letton", "lt": "Lituanien", "ca": "Catalan", "gl": "Galicien", "ta": "Tamoul",
    "te": "Télougou",
}
_HDR = {"DV": "Dolby Vision", "HDR10Plus": "HDR10+"}
_EPISODE = re.compile(r"[sS]\d+((?:[ ._-]?[eE]\d+)+)")


def lang_name(value: Optional[str]) -> str:
    """Pure : « fre » -> « Français » ; un code inconnu en majuscules."""
    code = lang_code(value)
    return _NAMES.get(code, code.upper()) if code else "Langue non précisée"


def _uniq(values: Iterable) -> List:
    return list(dict.fromkeys(v for v in values if v))


def _sound(codec, channels) -> str:
    """Pure : (« TrueHD Atmos », 7.1) -> « TrueHD Atmos 7.1 »."""
    try:
        ch = f"{float(channels):.1f}" if channels else ""
    except (TypeError, ValueError):
        ch = ""
    return " ".join(x for x in (str(codec or ""), ch) if x)


def _split(value) -> List[str]:
    return [v.strip() for v in str(value or "").replace(",", "/").split("/") if v.strip()]


def audio_tracks(info: Dict) -> List[str]:
    """Pure : une ligne par piste (« Français · TrueHD Atmos 7.1 »).

    Radarr/Sonarr récents détaillent chaque piste (``audioStreams``) ; les
    autres ne donnent que les langues, et le format de la piste principale.
    """
    streams = info.get("audioStreams")
    if streams:
        return _uniq(" · ".join(x for x in (lang_name(t.get("language")), _sound(t.get("codec"), t.get("channels")),
                                            str(t.get("title") or "")[:60]) if x) for t in streams)
    names = _uniq(lang_name(v) for v in _split(info.get("audioLanguages")))
    main = _sound(info.get("audioCodec"), info.get("audioChannels"))
    if len(names) == 1 and main:
        return [f"{names[0]} · {main}"]
    return names + ([f"Piste principale : {main}"] if main else [])


def subtitle_tracks(info: Dict) -> List[str]:
    """Pure : « Français », « Français (forcés) », « Anglais (malentendants) »."""
    streams = info.get("subtitleStreams")
    if not streams:
        return _uniq(lang_name(v) for v in _split(info.get("subtitles")))
    out = []
    for t in streams:
        kind = "forcés" if t.get("forced") else "malentendants" if t.get("hearingImpaired") else ""
        out.append(lang_name(t.get("language")) + (f" ({kind})" if kind else ""))
    return _uniq(out)


def video_text(info: Dict) -> str:
    """Pure : « HEVC 10 bits · Dolby Vision, HDR10 · 3840x1600 · 23,976 i/s »."""
    codec = str(info.get("videoCodec") or "")
    if codec and info.get("videoBitDepth"):
        codec += f" {info['videoBitDepth']} bits"
    hdr = str(info.get("videoDynamicRangeType") or info.get("videoDynamicRange") or "")
    fps = info.get("videoFps")
    return " · ".join(x for x in (
        codec, ", ".join(_HDR.get(p, p) for p in hdr.split()), str(info.get("resolution") or ""),
        f"{fps:g}\u00a0i/s".replace(".", ",") if isinstance(fps, (int, float)) and fps else "") if x)


def _name(f: Dict) -> str:
    return str(f.get("relativePath") or f.get("path") or f.get("sceneName") or "").replace("\\", "/").split("/")[-1]


def _quality(f: Dict) -> str:
    return str(((f.get("quality") or {}).get("quality") or {}).get("name") or "")


def _langs(f: Dict, field: str, streams: str) -> List[str]:
    info = f.get("mediaInfo") or {}
    values = [t.get("language") for t in info.get(streams) or []] or _split(info.get(field))
    return _uniq(lang_name(v) for v in values)


def _counted(values: List[str], total: int) -> List[str]:
    """Pure : les valeurs, la plus fréquente d'abord ; « (3 sur 10) » si pas partout."""
    return [v + ("" if n == total else f" ({n} sur {total})") for v, n in Counter(v for v in values if v).most_common()]


def movie_facts(f: Dict) -> List[Dict]:
    """Pure : ce qu'il y a à savoir du fichier d'un film, dans l'ordre d'affichage."""
    info = f.get("mediaInfo") or {}
    missing = "" if info else "pas encore analysé"
    rows = [
        ("Qualité", [_quality(f)]), ("Taille", [fmt_size(f.get("size")).replace(".", ",")]),
        ("Vidéo", [video_text(info) or missing]), ("Audio", audio_tracks(info) or [missing or "aucune piste"]),
        ("Sous-titres", [", ".join(subtitle_tracks(info)) or missing or "aucun intégré"]),
        ("Version", [str(f.get("edition") or "")]),
        ("Formats", [", ".join(str(c.get("name")) for c in f.get("customFormats") or [] if c.get("name"))]),
        ("Groupe", [str(f.get("releaseGroup") or "")]), ("Ajouté le", [_day(f.get("dateAdded"))]),
        ("Fichier", [_name(f)]),
    ]
    return [{"label": k, "values": [x for x in v if x]} for k, v in rows if any(v)]


def _day(value) -> str:
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", str(value or ""))
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else ""


def season_facts(files: List[Dict]) -> List[Dict]:
    """Pure : la même chose pour une saison ; « (3 sur 10) » quand ses épisodes diffèrent."""
    n = len(files)
    infos = [f.get("mediaInfo") or {} for f in files]
    size = sum(f.get("size") or 0 for f in files)

    def langs(field, streams, none):
        return ", ".join(_counted([v for f in files for v in _langs(f, field, streams)], n)) or none
    known = any(infos)
    short = [" · ".join(x for x in video_text({**i, "resolution": "", "videoFps": None}).split(" · ")) for i in infos]
    rows = [
        ("Qualité", _counted([_quality(f) for f in files], n)),
        ("Taille", [f"{fmt_size(size)}, {fmt_size(size / n)} par épisode".replace(".", ",") if n and size else ""]),
        ("Vidéo", _counted(short, n)),
        ("Audio", [langs("audioLanguages", "audioStreams", "aucune piste" if known else "pas encore analysé")]),
        ("Sous-titres", [langs("subtitles", "subtitleStreams", "aucun intégré" if known else "pas encore analysé")]),
        ("Groupe", _counted([str(f.get("releaseGroup") or "") for f in files], n)),
    ]
    return [{"label": k, "values": [x for x in v if x]} for k, v in rows if any(v)]


def episode_row(f: Dict) -> Dict:
    """Pure : un fichier de la saison (« E03 », qualité, taille, langues)."""
    m = _EPISODE.search(_name(f))
    label = "-".join("E" + d for d in re.findall(r"\d+", m.group(1))) if m else _name(f)
    subs = _langs(f, "subtitles", "subtitleStreams")
    text = [_quality(f), fmt_size(f.get("size")).replace(".", ","),
            "audio " + ", ".join(_langs(f, "audioLanguages", "audioStreams")).lower(),
            "sous-titres " + ", ".join(subs).lower() if subs else ""]
    return {"label": label, "text": " · ".join(x for x in text if x and x != "audio "), "name": _name(f)}


def title_history(key: str, limit: int = 12) -> Dict:
    """Ce que Délest a fait de ce titre : ses évènements (le plus récent
    d'abord) et ses releases écartées après téléchargement, avec la raison.

    Le journal ne garde que les derniers évènements, tous titres confondus :
    ses remplacements plus anciens viennent du registre des gains.
    """
    with _SLIM_HIST_LOCK:
        events = [e for e in load_slim_history()["events"] if e.get("key") == key]
    rows = [{"at": e.get("at"), "result": e.get("result"), "text": e.get("text") or ""} for e in events]
    known = {round(r["at"] or 0) for r in rows if r["result"] == "imported"}
    rows += [{"at": g.get("at"), "result": "imported", "text": f"{fmt_size(g['before'])} -> {fmt_size(g['after'])}"}
             for g in slim_gains() if g["key"] == key and round(g.get("at") or 0) not in known]
    with _SLIM_LOCK:
        st = load_slim_state()
    why = st.get("rejected_why", {}).get(key) or {}
    rejected = [{"title": t, "why": (why.get(t) or {}).get("why") or "", "at": (why.get(t) or {}).get("at")}
                for t in reversed(st.get("rejected", {}).get(key) or [])]
    return {"history": sorted(rows, key=lambda r: -(r["at"] or 0))[:limit], "rejected": rejected}


def details(key) -> Dict:
    """La fiche d'un film ou d'une saison : le titre, et la version présente sur le serveur.

    Lue dans Radarr/Sonarr à la demande ; aucune recherche d'indexeur.

    Raises
    ------
    ValueError
        Clé invalide, *arr non configuré, ou titre inconnu.
    """
    kind, id_, season = parse_key(key)
    target = common.RADARR if kind == "movie" else common.SONARR
    if not (target[1] and target[2]):
        raise ValueError(f"{target[0]} n'est pas configuré")
    path = f"/api/v3/{'movie' if kind == 'movie' else 'series'}/{id_}"
    try:
        item = common.arr_api(target, "get", path) or {}
    except Exception as exc:
        if getattr(getattr(exc, "response", None), "status_code", None) == 404:
            raise ValueError(f"ce titre n'est plus dans {target[0]}") from exc
        raise
    if not item.get("id"):
        raise ValueError(f"ce titre n'est plus dans {target[0]}")
    out = {"key": key, "kind": kind, "app": target[0], "slug": item.get("titleSlug"), "poster": _slim_poster(item),
           "year": item.get("year") or None, "runtime": item.get("runtime") or None,
           "genres": [str(g) for g in (item.get("genres") or [])[:3]], "overview": str(item.get("overview") or ""),
           "episodes": [], **title_history(key)}
    if kind == "movie":
        files = common.arr_api(target, "get", "/api/v3/moviefile", params={"movieId": id_}) or []
        return {**out, "label": f"{item.get('title')} ({item.get('year')})",
                "facts": movie_facts(files[0]) if files else []}
    files = sorted((f for f in common.arr_api(target, "get", "/api/v3/episodefile", params={"seriesId": id_}) or []
                    if f.get("seasonNumber") == season), key=_name)
    return {**out, "label": f"{item.get('title')} S{season:02d}", "facts": season_facts(files) if files else [],
            "episodes": [episode_row(f) for f in files]}
