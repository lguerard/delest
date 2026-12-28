"""Languages of a video file: its audio and subtitle tracks, read without ffmpeg.

A replacement must keep the languages of the current file (audio and
embedded subtitles). The current file's languages come from Radarr/Sonarr
(their ``mediaInfo``); the downloaded file's are read here, from its
tracks, before it is imported over the old one.
"""

import io
import struct
from typing import BinaryIO, Dict, Iterable, List, Optional, Set

from .common import env, fmt_size

# Langues comparées : vide = toutes celles du fichier actuel ; sinon
# seulement celles-ci (codes ISO 639-1, ex. "fr,en"), les autres pouvant
# disparaître.
SLIM_LANGUAGES = {c.strip().lower() for c in env("DELEST_LANGUAGES", "").split(",") if c.strip()}
SLIM_CHECK_LANGUAGES = env("DELEST_CHECK_LANGUAGES", "true").lower() in ("1", "true", "yes")
# Sous-titres exigés (parmi ceux de l'ancien fichier) : « fr » par défaut,
# « * » tous, vide aucun. La page peut le changer (voir slim_set_subtitles).
SLIM_SUBTITLES_ENV = env("DELEST_SUBTITLE_LANGUAGES", "fr")
SLIM_SUBTITLES = SLIM_SUBTITLES_ENV

# ISO 639-2 (B et T), ISO 639-1 et noms courants -> ISO 639-1.
_LANG_GROUPS = {
    "fr": "fre fra fr french français francais",
    "en": "eng en english anglais",
    "de": "ger deu de german deutsch allemand",
    "es": "spa es spanish español espanol espagnol castilian",
    "it": "ita it italian italien",
    "pt": "por pt portuguese portugais",
    "ja": "jpn ja japanese japonais",
    "ko": "kor ko korean coréen coreen",
    "zh": "chi zho zh chinese chinois mandarin cantonese",
    "ru": "rus ru russian russe",
    "nl": "dut nld nl dutch flemish néerlandais neerlandais",
    "ar": "ara ar arabic arabe",
    "cs": "cze ces cs czech tchèque tcheque",
    "el": "gre ell el greek grec",
    "fa": "per fas fa persian farsi",
    "ro": "rum ron ro romanian roumain",
    "sk": "slo slk sk slovak slovaque",
    "sq": "alb sqi sq albanian",
    "hy": "arm hye hy armenian",
    "eu": "baq eus eu basque",
    "ka": "geo kat ka georgian",
    "is": "ice isl is icelandic",
    "mk": "mac mkd mk macedonian",
    "ms": "may msa ms malay",
    "cy": "wel cym cy welsh",
    "pl": "pol pl polish polonais",
    "sv": "swe sv swedish suédois suedois",
    "no": "nor nob nno no nb nn norwegian norvégien norvegien",
    "da": "dan da danish danois",
    "fi": "fin fi finnish finnois",
    "hu": "hun hu hungarian hongrois",
    "tr": "tur tr turkish turc",
    "he": "heb he hebrew hébreu hebreu",
    "hi": "hin hi hindi",
    "th": "tha th thai",
    "vi": "vie vi vietnamese vietnamien",
    "uk": "ukr uk ukrainian ukrainien",
    "bg": "bul bg bulgarian bulgare",
    "hr": "hrv hr croatian croate",
    "sr": "srp sr serbian serbe",
    "sl": "slv sl slovenian slovene slovène",
    "id": "ind id indonesian indonésien",
    "et": "est et estonian",
    "lv": "lav lv latvian",
    "lt": "lit lt lithuanian",
    "ca": "cat ca catalan",
    "gl": "glg gl galician",
    "ta": "tam ta tamil",
    "te": "tel te telugu",
}
LANG_CODES = {alias: code for code, aliases in _LANG_GROUPS.items() for alias in aliases.split()}
# Pas une langue : « indéterminée », « plusieurs », « sans paroles »...
_NOT_A_LANGUAGE = {"", "und", "mul", "zxx", "mis", "qaa", "unknown", "undetermined", "none"}


def lang_code(value: Optional[str]) -> Optional[str]:
    """Pure : « fre », « fr-CA », « French » -> « fr » ; None si inconnu ou vide.

    Un code de 2 ou 3 lettres inconnu est gardé tel quel (comparé à
    l'identique) ; un nom inconnu est ignoré : mieux vaut ne pas exiger une
    langue que refuser à tort un fichier qui l'a.
    """
    v = (value or "").strip().lower().replace("_", "-")
    if v in LANG_CODES:
        return LANG_CODES[v]
    base = v.split("-")[0].split("(")[0].strip()
    if base in _NOT_A_LANGUAGE:
        return None
    if base in LANG_CODES:
        return LANG_CODES[base]
    return base if base.isalpha() and len(base) in (2, 3) else None


def lang_set(values) -> Set[str]:
    """Pure : « eng/fre », « English / French » ou une liste -> {"en", "fr"}."""
    if isinstance(values, str):
        values = values.replace(",", "/").split("/")
    return {c for c in (lang_code(v) for v in values or []) if c}


def subtitle_rule(spec: Optional[str]) -> Optional[Set[str]]:
    """Pure : « fr,en » -> {"fr", "en"} ; « * » -> None (tous) ; vide -> set() (aucun).

    Raises
    ------
    ValueError
        Une langue inconnue.
    """
    v = (spec or "").strip().lower()
    if v in ("*", "all", "toutes", "tous"):
        return None
    if v in ("", "-", "none", "aucune", "aucun"):
        return set()
    out = set()
    for part in v.replace(";", ",").replace(" ", ",").split(","):
        if part:
            code = lang_code(part)
            if not code:
                raise ValueError(f"langue inconnue : {part}")
            out.add(code)
    return out


def subtitle_spec(spec: Optional[str]) -> str:
    """Pure : forme normale d'un réglage de sous-titres (« * », « » ou « en,fr »)."""
    rule = subtitle_rule(spec)
    return "*" if rule is None else ",".join(sorted(rule))


def slim_langs_needed(files: Iterable[Dict]) -> Dict[str, Set[str]]:
    """Pure : langues audio et sous-titres de TOUS les fichiers actuels (``mediaInfo``).

    Un fichier sans ``mediaInfo`` (pas encore analysé par l'*arr) ne compte
    pas. Restreint à ``DELEST_LANGUAGES`` quand ce réglage est donné ; les
    sous-titres, en plus, à ceux du réglage des sous-titres (``SLIM_SUBTITLES``).
    """
    audio: Optional[Set[str]] = None
    subs: Optional[Set[str]] = None
    for f in files:
        info = f.get("mediaInfo")
        if not info:
            continue
        a, s = lang_set(info.get("audioLanguages")), lang_set(info.get("subtitles"))
        audio = a if audio is None else audio & a
        subs = s if subs is None else subs & s
    audio, subs = audio or set(), subs or set()
    if SLIM_LANGUAGES:                         # « fra », « French » ou « fr » : fr
        keep = {lang_code(c) or c for c in SLIM_LANGUAGES}
        audio, subs = audio & keep, subs & keep
    try:
        sub_rule = subtitle_rule(SLIM_SUBTITLES)
    except ValueError:                         # réglage illisible : tous, par prudence
        sub_rule = None
    if sub_rule is not None:
        subs = subs & sub_rule
    return {"audio": audio, "subs": subs}


def slim_audio_kept(audio: Set[str], keep_vf: Optional[bool], original: Optional[str]) -> Set[str]:
    """Pure : langues audio exigées, selon le profil du titre.

    Profil MULTi (``keep_vf`` vrai) ou inconnu (remplacement d'avant ce
    réglage) : toutes celles de l'actuel. Profil VO (``keep_vf`` faux) : la
    VF n'est pas du contenu (la release a été choisie ainsi) ; seule la VO
    est exigée, ou, langue originale inconnue, tout sauf le français.
    """
    if keep_vf is not False:
        return set(audio)
    if original and original in audio:
        return {original}
    return set(audio) - {"fr"}


def slim_langs_missing(needed: Dict[str, Set[str]], tracks: Dict[str, Set[str]]) -> List[str]:
    """Pure : ce qui manque au nouveau fichier, ex. ["sous-titres en"] ; vide = tout y est."""
    out = []
    for kind, label in (("audio", "audio"), ("subs", "sous-titres")):
        missing = set(needed.get(kind) or ()) - set(tracks.get(kind) or ())
        if missing:
            out.append(f"{label} {', '.join(sorted(missing))}")
    return out


def langs_text(langs: Dict) -> str:
    """Pure : {"audio": {"fr", "en"}, "subs": {"fr"}} -> « audio en, fr · sous-titres fr »."""
    parts = []
    for kind, label in (("audio", "audio"), ("subs", "sous-titres")):
        if langs.get(kind):
            parts.append(f"{label} {', '.join(sorted(langs[kind]))}")
    return " · ".join(parts)


# ---------------------------------------------------------------------------
# Pistes d'un fichier : Matroska (.mkv, .webm) et MP4 (.mp4, .m4v)

class UnreadableMedia(ValueError):
    """Fichier dont les pistes ne peuvent pas être lues (format, fichier abîmé)."""


_MAX_ELEMENT = 32 * 1024 * 1024       # pistes, index : quelques Ko en pratique

# Identifiants Matroska (EBML)
_EBML, _SEGMENT, _SEEKHEAD, _SEEK, _SEEKID, _SEEKPOS = (
    0x1A45DFA3, 0x18538067, 0x114D9B74, 0x4DBB, 0x53AB, 0x53AC)
_TRACKS, _TRACKENTRY, _TRACKTYPE, _LANGUAGE, _LANGUAGE_IETF, _CLUSTER = (
    0x1654AE6B, 0xAE, 0x83, 0x22B59C, 0x22B59D, 0x1F43B675)


def _vint(f: BinaryIO, keep_marker: bool):
    """Entier de taille variable EBML : (valeur, taille inconnue ?)."""
    b = f.read(1)
    if not b:
        raise EOFError
    first, mask, n = b[0], 0x80, 1
    while n <= 8 and not first & mask:
        mask >>= 1
        n += 1
    if n > 8:
        raise UnreadableMedia("EBML invalide")
    rest = f.read(n - 1)
    if len(rest) < n - 1:
        raise EOFError
    val = first if keep_marker else first & (mask - 1)
    for x in rest:
        val = (val << 8) | x
    unknown = not keep_marker and val == (1 << (7 * n)) - 1
    return val, unknown


def _ebml_children(data: bytes):
    """(id, contenu) des éléments d'un bloc EBML en mémoire."""
    f = io.BytesIO(data)
    while True:
        try:
            eid, _ = _vint(f, True)
            size, unknown = _vint(f, False)
        except EOFError:
            return
        if unknown:
            return
        yield eid, f.read(size)


def _uint(data: bytes) -> int:
    return int.from_bytes(data, "big") if data else 0


def _mkv_tracks_element(data: bytes) -> Dict[str, Set[str]]:
    out: Dict[str, Set[str]] = {"audio": set(), "subs": set()}
    for eid, entry in _ebml_children(data):
        if eid != _TRACKENTRY:
            continue
        kind, lang, ietf = 0, None, None
        for cid, value in _ebml_children(entry):
            if cid == _TRACKTYPE:
                kind = _uint(value)
            elif cid == _LANGUAGE:
                lang = value.rstrip(b"\0").decode("ascii", "replace")
            elif cid == _LANGUAGE_IETF:
                ietf = value.rstrip(b"\0").decode("ascii", "replace")
        # sans élément Language, la norme dit « eng »
        code = lang_code(ietf) if ietf else lang_code(lang if lang is not None else "eng")
        if code and kind in (2, 17):
            out["audio" if kind == 2 else "subs"].add(code)
    return out


def _mkv_element(f: BinaryIO, at: int):
    """(id, taille, taille inconnue ?, début du contenu) de l'élément à ``at``."""
    f.seek(at)
    eid, _ = _vint(f, True)
    size, unknown = _vint(f, False)
    return eid, size, unknown, f.tell()


def _mkv_tracks(f: BinaryIO) -> Dict[str, Set[str]]:
    eid, _ = _vint(f, True)
    if eid != _EBML:
        raise UnreadableMedia("pas un fichier Matroska")
    size, _ = _vint(f, False)
    f.seek(size, 1)
    eid, _ = _vint(f, True)
    if eid != _SEGMENT:
        raise UnreadableMedia("segment Matroska absent")
    seg_size, seg_unknown = _vint(f, False)
    seg_start = f.tell()
    seg_end = None if seg_unknown else seg_start + seg_size
    # Les pistes sont d'ordinaire en tête. Un fichier retouché après coup
    # (mkvpropedit) peut les avoir à la fin : elles sont alors dans l'index
    # (SeekHead), qui peut lui-même renvoyer à un second index.
    todo, seen = [], set()

    def index(data: bytes) -> None:
        for sid, seek in _ebml_children(data):
            if sid != _SEEK:
                continue
            fields = dict(_ebml_children(seek))
            at = seg_start + _uint(fields.get(_SEEKPOS, b""))
            if _uint(fields.get(_SEEKID, b"")) in (_TRACKS, _SEEKHEAD) and at not in seen:
                seen.add(at)
                todo.append(at)

    def tracks(size: int) -> Dict[str, Set[str]]:
        if size > _MAX_ELEMENT:
            raise UnreadableMedia("pistes trop grandes")
        return _mkv_tracks_element(f.read(size))

    at = seg_start                      # le premier bloc de données, une fois trouvé
    while seg_end is None or at < seg_end:
        try:
            eid, size, unknown, start = _mkv_element(f, at)
        except (EOFError, UnreadableMedia):
            break
        if eid == _TRACKS:
            return tracks(size)
        if eid == _SEEKHEAD and size <= _MAX_ELEMENT:
            index(f.read(size))
        if eid == _CLUSTER or unknown:
            break
        at = start + size
    while todo and len(seen) <= 16:
        try:
            eid, size, _, _ = _mkv_element(f, todo.pop(0))
        except (EOFError, UnreadableMedia):    # index faux ou fichier incomplet
            continue
        if eid == _TRACKS:
            return tracks(size)
        if eid == _SEEKHEAD and size <= _MAX_ELEMENT:
            index(f.read(size))
    # Index absent ou faux : les blocs de données sautés un à un.
    while seg_end is None or at < seg_end:
        try:
            eid, size, unknown, start = _mkv_element(f, at)
        except EOFError:
            break
        except UnreadableMedia:
            raise UnreadableMedia("données illisibles, fichier abîmé ou incomplet") from None
        if eid == _TRACKS:
            return tracks(size)
        if unknown:
            break
        at = start + size
    f.seek(0, 2)
    if seg_end is not None and f.tell() < seg_end:
        raise UnreadableMedia(f"fichier incomplet : {fmt_size(f.tell())} sur {fmt_size(seg_end)}")
    raise UnreadableMedia("pistes Matroska introuvables")


def _mp4_boxes(f: BinaryIO, end: Optional[int]):
    """(type, début du contenu, taille du contenu) des boîtes jusqu'à ``end``."""
    while end is None or f.tell() + 8 <= end:
        start = f.tell()
        head = f.read(8)
        if len(head) < 8:
            return
        size, kind = struct.unpack(">I4s", head)
        hdr = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            hdr = 16
        elif size == 0:
            here = f.tell()
            f.seek(0, 2)
            size = f.tell() - start
            f.seek(here)
        if size < hdr:
            raise UnreadableMedia("boîte MP4 invalide")
        yield kind, start + hdr, size - hdr
        f.seek(start + size)


def _mp4_tracks(f: BinaryIO) -> Dict[str, Set[str]]:
    out: Dict[str, Set[str]] = {"audio": set(), "subs": set()}
    for kind, start, size in _mp4_boxes(f, None):
        if kind != b"moov":
            continue
        if size > 4 * _MAX_ELEMENT:
            raise UnreadableMedia("index MP4 trop grand")
        f.seek(start)
        moov = io.BytesIO(f.read(size))
        for tkind, tstart, tsize in list(_mp4_boxes(moov, size)):
            if tkind != b"trak":
                continue
            moov.seek(tstart)
            for mkind, mstart, msize in list(_mp4_boxes(moov, tstart + tsize)):
                if mkind != b"mdia":
                    continue
                moov.seek(mstart)
                handler, lang = b"", None
                for bkind, bstart, bsize in list(_mp4_boxes(moov, mstart + msize)):
                    here = moov.tell()
                    moov.seek(bstart)
                    body = moov.read(min(bsize, 64))
                    moov.seek(here)
                    if bkind == b"hdlr" and len(body) >= 12:
                        handler = body[8:12]
                    elif bkind == b"mdhd" and body:
                        at = 32 if body[0] == 1 else 20
                        if len(body) >= at + 2:
                            packed = struct.unpack(">H", body[at:at + 2])[0]
                            lang = "".join(chr(((packed >> s) & 0x1F) + 0x60) for s in (10, 5, 0))
                code = lang_code(lang)
                if code and handler == b"soun":
                    out["audio"].add(code)
                elif code and handler in (b"sbtl", b"subt", b"text"):
                    out["subs"].add(code)
        return out
    raise UnreadableMedia("index MP4 (moov) introuvable")


def media_tracks(path: str) -> Dict[str, Set[str]]:
    """Langues des pistes audio et sous-titres d'un fichier .mkv ou .mp4.

    Raises
    ------
    OSError
        Fichier absent ou illisible (dossier non monté ?).
    UnreadableMedia
        Format non pris en charge ou fichier abîmé.
    """
    with open(path, "rb") as f:
        head = f.read(12)
        f.seek(0)
        try:
            if head[:4] == b"\x1a\x45\xdf\xa3":
                return _mkv_tracks(f)
            if head[4:8] in (b"ftyp", b"moov", b"free", b"mdat", b"wide", b"skip"):
                return _mp4_tracks(f)
        except EOFError:
            raise UnreadableMedia("fichier tronqué") from None
        except struct.error:
            raise UnreadableMedia("fichier tronqué") from None
    raise UnreadableMedia("format non lu (seuls .mkv et .mp4 le sont)")


_INFO, _TIMESTAMP_SCALE, _DURATION = 0x1549A966, 0x2AD7B1, 0x4489


def _mkv_minutes(f: BinaryIO) -> float:
    _vint(f, True)
    size, _ = _vint(f, False)
    f.seek(size, 1)
    if _vint(f, True)[0] != _SEGMENT:
        return 0.0
    _vint(f, False)
    while True:                          # Info est écrit en tête, avant les données
        eid, _ = _vint(f, True)
        size, unknown = _vint(f, False)
        if eid == _INFO and size <= _MAX_ELEMENT:
            info = dict(_ebml_children(f.read(size)))
            raw = info.get(_DURATION, b"")
            if len(raw) not in (4, 8):
                return 0.0
            ticks = struct.unpack(">f" if len(raw) == 4 else ">d", raw)[0]
            return ticks * (_uint(info.get(_TIMESTAMP_SCALE, b"")) or 1_000_000) / 6e10
        if eid == _CLUSTER or unknown:
            return 0.0
        f.seek(size, 1)


def _mp4_minutes(f: BinaryIO) -> float:
    for kind, start, size in _mp4_boxes(f, None):
        if kind != b"moov":
            continue
        f.seek(start)
        for k, at, _ in _mp4_boxes(f, start + size):
            if k == b"mvhd":
                f.seek(at)
                if f.read(4)[0] == 1:
                    f.seek(16, 1)
                    scale, length = struct.unpack(">IQ", f.read(12))
                else:
                    f.seek(8, 1)
                    scale, length = struct.unpack(">II", f.read(8))
                return length / scale / 60 if scale else 0.0
        return 0.0
    return 0.0


def media_minutes(path: str) -> float:
    """Durée d'un fichier .mkv ou .mp4, en minutes ; 0 si elle est inconnue."""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
            f.seek(0)
            minutes = _mkv_minutes(f) if head == b"\x1a\x45\xdf\xa3" else _mp4_minutes(f)
    except (OSError, EOFError, struct.error, UnreadableMedia, IndexError):
        return 0.0
    return minutes if 0 < minutes < 6000 else 0.0
