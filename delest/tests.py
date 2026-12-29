"""Dependency-free self test: ``python -m delest --selftest``."""

import json
import re
import threading
import time
from pathlib import Path

from . import common, state, importer
from .state import (
    load_slim_history, load_slim_state, save_slim_state, _slim_alerts,
    SLIM_CONTENT_CFS, slim_excluded, _slim_excluded_file, SLIM_INTERVAL_ENV,
    _slim_paused_since, SLIM_RATIO,
)
from .rules import (
    _cut_key, _runtime_minutes, slim_content, slim_explain, slim_floors,
    _slim_matches, slim_movie_candidates, slim_movie_status, slim_pick,
    slim_rate, _slim_rejection_ok, slim_season_candidates, slim_season_status,
    slim_why_not,
)
from .engine import (
    slim_indexer_trouble, _slim_settings_file, slim_settings_load,
    slim_sonarr_v5, slim_start, slim_tick,
)
from .importer import (
    migrate_legacy, slim_import, slim_pending_hashes, slim_queue_imports,
    _slim_queue_tried, slim_queue_waiting,
)
from .hooks import (
    _guard_feed, guard_feed_snapshot, HOOK_MAX_BYTES, hook_server,
)
from .web import slim_overview, slim_ui_server


def selftest() -> None:
    """Sanity-check the rules, the state, the page and the imports (no network)."""
    import tempfile

    # allègement : choix de la release, sans réseau
    G = 1024 ** 3
    def rel(title, size, score, cfs, res=2160, rej=None, approved=False, full=False, season=None):
        return {"title": title, "guid": title, "indexerId": 1, "size": size * G,
                "customFormatScore": score, "customFormats": [{"name": c} for c in cfs],
                "quality": {"quality": {"resolution": res}}, "rejections": rej or [],
                "approved": approved, "fullSeason": full, "seasonNumber": season}
    film = [{"size": 20 * G, "customFormatScore": 4300,
             "customFormats": [{"name": n} for n in ("Language: Original + French", "HDR", "2160p", "WEB Tier 01")],
             "quality": {"quality": {"resolution": 2160}}}]
    same = "Existing file on disk is of equal or higher preference"
    full = ["Language: Original + French", "HDR", "2160p"]
    assert slim_pick([rel("leger", 8, 4150, full, rej=[same])], film)["title"] == "leger"
    assert slim_pick([rel("trop gros", 14, 4300, full, rej=[same])], film) is None       # > 60 %
    assert slim_pick([rel("sans HDR", 6, 3800, full[:1] + ["2160p"], rej=[same])], film) is None
    assert slim_pick([rel("VO", 6, 450, ["HDR", "2160p"], rej=[same])], film) is None     # VF perdue
    assert slim_pick([rel("1080p", 4, 3300, full[:1], res=1080, rej=[same])], film) is None
    assert slim_pick([rel("trop petit", 2, 4150, full, rej=["Size too small"])], film) is None
    assert slim_pick([rel("groupe faible", 8, 3800, full, rej=[same])], film) is None   # -500 : retour
    # profil VO : la VF (50) n'est pas du contenu à garder, une VO seule plus
    # légère remplace une MULTi ; profil MULTi (2500) : jamais
    vo = slim_content({"formatItems": [{"name": "Language: Original + French", "score": 50},
                                       {"name": "2160p", "score": 1000}, {"name": "HDR", "score": 500},
                                       {"name": "Special Edition", "score": 500}]})
    multi = slim_content({"formatItems": [{"name": "Language: Original + French", "score": 2500},
                                          {"name": "2160p", "score": 1000}, {"name": "HDR", "score": 500},
                                          {"name": "Special Edition", "score": 500}]})
    assert vo == {"2160p", "HDR", "Special Edition"} and multi == SLIM_CONTENT_CFS
    assert slim_content(None) == SLIM_CONTENT_CFS                    # illisible : prudence
    vo_only = rel("VO légère", 8, 4250, ["HDR", "2160p"], rej=[same])
    assert slim_pick([vo_only], film, content=vo)["title"] == "VO légère"
    assert slim_pick([vo_only], film, content=multi) is None
    assert slim_pick([vo_only], film) is None                        # défaut : prudence
    vo_file = [dict(film[0], customFormats=[{"name": n} for n in ("HDR", "2160p")])]
    assert slim_pick([rel("MULTi légère", 8, 4300, full, rej=[same])], vo_file,
                     content=vo)["title"] == "MULTi légère"          # MULTi contient la VO
    assert slim_pick([rel("VO sans HDR", 6, 4000, ["2160p"], rej=[same])], vo_file,
                     content=vo) is None                             # HDR toujours exigé
    assert "VF, 2160p, HDR" in slim_why_not([], film), slim_why_not([], film)
    assert "VF" not in slim_why_not([], film, content=vo)
    # versions : jamais plus courte, jamais une autre version
    se = full + ["Special Edition"]
    def cut_file(edition="", cfs=full, runtime=""):
        return [dict(film[0], edition=edition, customFormats=[{"name": n} for n in cfs],
                     mediaInfo={"runTime": runtime})]
    def cut_rel(title, edition, cfs, size=8):
        return dict(rel(title, size, 4300, cfs, rej=[same]),   # même score : seule la version tranche
                    edition=edition)
    dc = cut_file("Director's Cut", se)
    assert _cut_key("Director's Cut") == {"directors"} == _cut_key("Directors.Cut")
    assert _cut_key("Remastered") == set() == _cut_key("Theatrical") == _cut_key("IMAX")
    assert slim_pick([cut_rel("normale", "", full)], dc, runtime=150) is None
    assert slim_pick([cut_rel("cinéma", "Theatrical", full)], dc, runtime=150) is None
    assert slim_pick([cut_rel("extended", "Extended", se)], dc, runtime=150) is None
    assert slim_pick([cut_rel("DC", "Directors Cut", se)], dc, runtime=150)["title"] == "DC"
    assert slim_pick([cut_rel("ext DC", "Extended Directors Cut", se)], dc,
                     runtime=150)["title"] == "ext DC"
    ext = cut_file("Extended", se)
    assert slim_pick([cut_rel("normale", "", full)], ext, runtime=150) is None
    assert slim_pick([cut_rel("DC", "Directors Cut", se)], ext, runtime=150) is None
    # même sans « Special Edition » (profil qui ne la note pas) : version gardée
    assert slim_pick([cut_rel("normale", "", full)], dc, content=vo, runtime=150) is None
    # fichier dont le nom ne dit rien mais qui dure 3 h pour 2 h 30 au cinéma
    long_file = cut_file(runtime="3:01:10")
    assert _runtime_minutes("3:01:10") > 181 and _runtime_minutes("43:30") == 43.5
    assert slim_pick([cut_rel("normale", "", full)], long_file, runtime=150) is None
    assert slim_pick([cut_rel("longue", "Extended", se)], long_file,
                     runtime=150)["title"] == "longue"
    # durée normale (générique en plus ou en moins) : pas de fausse alerte
    assert slim_pick([cut_rel("normale", "", full)], cut_file(runtime="2:33:00"),
                     runtime=150)["title"] == "normale"
    assert slim_pick([cut_rel("normale", "", full)], cut_file(runtime="2:33:00"))["title"] == "normale"
    assert "même version (directors)" in slim_why_not([cut_rel("normale", "", full)], dc, runtime=150)
    assert "version longue (181 min)" in slim_why_not([], long_file, runtime=150)
    # raison donnée quand rien n'est pris
    assert "aucune release" in slim_why_not([rel("VO", 6, 450, ["HDR", "2160p"], rej=[same])], film)
    why = slim_why_not([rel("trop gros", 16, 4300, full, rej=[same]),
                        rel("encore plus gros", 18, 4300, full, rej=[same])], film)
    assert "16.0 Go" in why and "80%" in why, why
    # une autre release acceptable la dépasserait de 500 : l'*arr la reprendrait
    assert slim_pick([rel("leger", 8, 4150, full, rej=[same]),
                      rel("SE", 18, 4800, full + ["Special Edition"], approved=True)], film) is None
    assert slim_pick([rel("a", 8, 4150, full, rej=[same]), rel("b", 6, 4150, full, rej=[same])],
                     film)["title"] == "b"                                              # plus léger
    eps = [dict(film[0], size=4 * G, customFormatScore=4300) for _ in range(6)]
    assert slim_pick([rel("pack", 9, 4550, full + ["Season Pack"], rej=[same], full=True, season=3)],
                     eps, season=3)["title"] == "pack"
    assert slim_pick([rel("pack S2", 9, 4550, full, rej=[same], full=True, season=2)], eps, season=3) is None
    assert slim_pick([rel("episode", 1, 4300, full, rej=[same], season=3)], eps, season=3) is None
    assert slim_rate(6e9, 120) == 50.0
    assert slim_floors([{"quality": {"resolution": 2160}, "minSize": 34.5},
                        {"quality": {"resolution": 2160}, "minSize": 40},
                        {"quality": {"resolution": 1080}, "minSize": 12.5}]) == {2160: 34.5, 1080: 12.5}
    # BR-DISK et Raw-HD (1080p, minimum 0 dans Radarr) ne font pas un plancher de 0
    radarr_qdefs = [{"quality": {"name": "Bluray-1080p", "resolution": 1080}, "minSize": 12.5},
                    {"quality": {"name": "BR-DISK", "resolution": 1080}, "minSize": 0},
                    {"quality": {"name": "Raw-HD", "resolution": 1080}, "minSize": 0},
                    {"quality": {"name": "Bluray-2160p", "resolution": 2160}, "minSize": 34.5},
                    {"quality": {"name": "Unknown", "resolution": 0}, "minSize": None}]
    assert slim_floors(radarr_qdefs) == {1080: 12.5, 2160: 34.5}
    assert slim_floors([{"quality": {"resolution": 1080}, "minSize": 0}]) == {}
    film_1917 = {"id": 9, "title": "1917", "monitored": True, "hasFile": True, "runtime": 119,
                 "movieFile": {"size": 7336449505, "quality": {"quality": {"resolution": 1080}}}}
    empty_st = {"checked": {}, "pending": {}, "next": "movie"}
    assert slim_movie_status(film_1917, empty_st, slim_floors(radarr_qdefs), 0)[0] == "candidate"
    assert slim_movie_status(film_1917, empty_st, {}, 0)[1].startswith("plancher inconnu")
    assert slim_movie_status(dict(film_1917, runtime=0), empty_st,
                             slim_floors(radarr_qdefs), 0)[1] == "durée inconnue (Radarr)"
    st = {"checked": {"movie:2": 1000}, "pending": {}, "next": "movie"}
    movies = [{"id": 1, "title": "Lourd", "monitored": True, "hasFile": True, "runtime": 120,
               "movieFile": {"size": 20e9, "quality": {"quality": {"resolution": 2160}}}},
              {"id": 2, "title": "Vu", "monitored": True, "hasFile": True, "runtime": 120,
               "movieFile": {"size": 30e9, "quality": {"quality": {"resolution": 2160}}}},
              {"id": 3, "title": "Leger", "monitored": True, "hasFile": True, "runtime": 120,
               "movieFile": {"size": 5e9, "quality": {"quality": {"resolution": 2160}}}}]
    c = slim_movie_candidates(movies, st, {2160: 34.5, 1080: 12.5}, now=2000)
    assert [k for k, _ in c] == ["movie:1"]       # 2 vérifié récemment, 3 déjà léger
    # remis en tête à la main : avant les plus lourds, le plus ancien d'abord
    movies4 = movies[:1] + [dict(movies[0], id=4, movieFile={**movies[0]["movieFile"], "size": 15e9}),
                            dict(movies[0], id=5, movieFile={**movies[0]["movieFile"], "size": 12e9})]
    c = slim_movie_candidates(movies4, {**st, "soon": {"movie:5": 30, "movie:4": 40}},
                              {2160: 34.5}, now=2000)
    assert [k for k, _ in c] == ["movie:5", "movie:4", "movie:1"]
    assert [k for k, _ in slim_movie_candidates(movies4, st, {2160: 34.5}, now=2000)] == \
        ["movie:1", "movie:4", "movie:5"]
    series = [{"id": 7, "title": "S", "monitored": True, "runtime": 50, "seasons": [
        {"seasonNumber": 1, "monitored": True, "statistics": {"episodeFileCount": 6, "episodeCount": 6,
         "totalEpisodeCount": 6, "sizeOnDisk": 50e9, "previousAiring": "2020-01-01T00:00:00Z"}},
        {"seasonNumber": 2, "monitored": True, "statistics": {"episodeFileCount": 3, "episodeCount": 6,
         "totalEpisodeCount": 6, "sizeOnDisk": 30e9, "previousAiring": "2020-01-01T00:00:00Z"}},
        {"seasonNumber": 3, "monitored": True, "statistics": {"episodeFileCount": 6, "episodeCount": 6,
         "totalEpisodeCount": 6, "sizeOnDisk": 50e9, "nextAiring": "2030-01-01T00:00:00Z"}},
        # un épisode non surveillé et absent (comme Firefly) : complète pour Sonarr
        {"seasonNumber": 4, "monitored": True, "statistics": {"episodeFileCount": 11, "episodeCount": 11,
         "totalEpisodeCount": 14, "sizeOnDisk": 90e9, "previousAiring": "2020-01-01T00:00:00Z"}},
        # annoncée, rien de diffusé (Sonarr : 0/0)
        {"seasonNumber": 5, "monitored": True, "statistics": {"episodeFileCount": 0, "episodeCount": 0,
         "totalEpisodeCount": 8, "sizeOnDisk": 0}}]}]
    c = slim_season_candidates(series, st, {2160: 25, 1080: 15}, now=2e9)
    assert sorted(k for k, _, _ in c) == ["season:7:1", "season:7:4"]  # incomplète et en cours exclues
    assert slim_season_status(series[0], series[0]["seasons"][4], st, {1080: 15}, 2e9)[1] \
        == "aucun épisode diffusé"
    anime = [dict(series[0], seriesType="anime")]
    assert slim_season_candidates(anime, st, {2160: 25, 1080: 15}, now=2e9) == []
    c = slim_season_candidates(anime, st, {2160: 25, 1080: 15}, now=2e9, anime_ok=True)
    assert sorted(k for k, _, _ in c) == ["season:7:1", "season:7:4"]  # Sonarr v5 : une seule requête
    assert slim_movie_status(movies[2], st, {2160: 34.5}, 2000)[1].startswith("déjà léger")
    assert slim_movie_status(movies[1], st, {2160: 34.5}, 2000)[0] == "checked"
    assert slim_season_status(series[0], series[0]["seasons"][1], st, {1080: 15}, 2e9)[1] \
        == "saison incomplète (3/6)"
    assert slim_season_status(anime[0], anime[0]["seasons"][0], st, {1080: 15}, 2e9)[1] \
        .startswith("anime")
    # détail pour l'interface : chaque release dit où elle s'est arrêtée
    seen = [rel("leger", 8, 4150, full, rej=[same]), rel("trop gros", 14, 4300, full, rej=[same]),
            rel("1080p", 4, 3300, full[:1], res=1080, rej=[same]),
            rel("VO", 6, 450, ["HDR", "2160p"], rej=[same]), rel("petit", 2, 4150, full, rej=["Size too small"]),
            rel("faible", 8, 3800, full, rej=[same])]
    e = slim_explain(seen, film)
    steps = {r["title"]: (r["step"], r["why"]) for r in e["closest"]}
    assert steps["leger"] == ("retenue", "") and e["closest"][0]["title"] == "leger"
    assert steps["faible"][0] == "score trop bas" and "4300" in steps["faible"][1]
    assert steps["trop gros"][0] == "pas assez légère" and "70%" in steps["trop gros"][1].replace(" ", "")
    assert steps["VO"] == ("contenu perdu", "sans VF")
    assert steps["1080p"][0] == "résolution plus basse"
    assert steps["petit"] == ("refusée par Radarr/Sonarr", "Size too small")
    assert e["seen"] == 6 and e["stages"]["retenue"] == 1 and e["keep"] == ["2160p", "HDR", "VF"]
    for case in (seen, seen[1:], []):          # même verdict que le choix réel
        assert slim_explain(case, film)["stages"].get("retenue", 0) == \
            len(_slim_matches(case, film, None, SLIM_RATIO))
    assert slim_explain(seen, [])["closest"] == []
    assert slim_explain([rel("episode", 1, 4300, full, rej=[same], season=3)], eps,
                        season=3)["closest"][0]["step"] == "pas un pack de la saison"
    assert _slim_rejection_ok([same, "Existing file meets cutoff"])
    assert not _slim_rejection_ok(["Release in queue already meets cutoff"])
    assert not _slim_rejection_ok([same, "Not French"])
    # garde-fou : jamais un fichier de la bibliothèque ni hors des téléchargements
    from .importer import slim_unsafe_paths
    lib = ["/media/MOVIES", "/media/TV", "/media/MOVIES/Lourd (2020)"]
    assert slim_unsafe_paths(["/downloads/x/f.mkv"], lib) == []
    assert slim_unsafe_paths(["/media/MOVIES/Autre/a.mkv", "/media/MOVIES/Lourd (2020)/l.mkv",
                              "/downloads/f.mkv", "rel/f.mkv", "", "/downloads/../media/TV/e.mkv"],
                             lib) == ["/media/MOVIES/Autre/a.mkv", "/media/MOVIES/Lourd (2020)/l.mkv",
                                      "rel/f.mkv", "", "/downloads/../media/TV/e.mkv"]
    assert slim_unsafe_paths(["/srv/f.mkv", "/downloads/a/f.mkv"], lib, "/downloads") == ["/srv/f.mkv"]
    # téléchargements sous une racine (/data) : cette racine ne compte pas, le titre si
    lib2 = ["/data", "/data/media/Lourd"]
    assert slim_unsafe_paths(["/data/torrents/f.mkv", "/data/media/Lourd/f.mkv"], lib2,
                             "/data/torrents") == ["/data/media/Lourd/f.mkv"]
    assert slim_unsafe_paths(["/data/torrents/f.mkv"], lib2) == ["/data/torrents/f.mkv"]
    # cycle complet avec un faux Radarr : recherche, grab, import forcé
    saved_slim = (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api, state._slim_last, state.SLIM_INTERVAL)
    calls = []
    def fake_arr(target, method, path, **kw):
        calls.append((method, path, kw.get("params"), kw.get("json")))
        if path == "/api/v3/qualitydefinition":
            return [{"quality": {"resolution": 2160}, "minSize": 34.5}]
        if path == "/api/v3/movie":
            return movies[:1]
        if path == "/api/v3/moviefile":
            return film
        if path == "/api/v3/release" and method == "get":
            return [dict(rel("leger", 8, 4150, full, rej=[same]), infoHash="abc123")]
        if path == "/api/v3/rootfolder":
            return [{"path": "/media/MOVIES"}, {"path": "/data"}]
        if path == "/api/v3/movie/1":
            return {"path": "/media/MOVIES/Lourd (2020)"}
        if path == "/api/v3/manualimport":
            return manual_files
        return None
    manual_files = [{"path": "/downloads/leger/f.mkv", "movie": {"id": 1}, "size": 8 * G}]
    with tempfile.TemporaryDirectory() as tmp:
        try:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE = True, Path(tmp) / "slim.json"
            common.RADARR = ("Radarr", "http://r", "k")
            common.SONARR = ("Sonarr", "", "")
            common.arr_api, state._slim_last = fake_arr, 0.0
            slim_tick(now=2e9)
            assert ("post", "/api/v3/release", None, {"guid": "leger", "indexerId": 1}) in calls
            st = load_slim_state()
            assert "ABC123" in st["pending"] and st["checked"] == {"movie:1": 2e9}
            t = load_slim_history()["titles"]["movie:1"]
            assert t["result"] == "grabbed" and t["release"] == "leger" and t["label"] == "Lourd (None)"
            assert t["explain"]["closest"][0]["step"] == "retenue" and t["before"] == 20 * G
            slim_tick(now=2e9 + 60)                  # intervalle pas écoulé : rien
            assert sum(1 for c in calls if c[1] == "/api/v3/release") == 2
            state.SLIM_MAX_PENDING = 1               # plein (réglé depuis la page) : rien cherché
            slim_tick(now=2e9 + 7200)
            assert sum(1 for c in calls if c[1] == "/api/v3/release") == 2
            assert slim_overview(now=2e9 + 7200, refresh=True)["status"]["full"]
            state.SLIM_MAX_PENDING, state._slim_last = state.SLIM_MAX_PENDING_ENV, 2e9
            assert slim_import("zzz", "/downloads/leger") is False   # pas un allègement
            # garde-fou : l'*arr renvoie le fichier de la bibliothèque (le bug du
            # premier allègement, qui l'importait sur lui-même) -> jamais importé
            manual_files[:] = [{"path": "/media/MOVIES/Lourd (2020)/Lourd.mkv", "movie": {"id": 1},
                                "size": 20 * G}]
            assert slim_import("abc123") is False
            assert not any(c[1] == "/api/v3/command" for c in calls)
            assert "ABC123" in load_slim_state()["pending"]           # toujours attendu
            # *arr injoignable pour le garde-fou : rien d'envoyé, l'erreur remonte
            manual_files[:] = [{"path": "/downloads/leger/f.mkv", "movie": {"id": 1}, "size": 8 * G}]
            arr_ok = common.arr_api
            common.arr_api = lambda t, m, path, **kw: (_ for _ in ()).throw(OSError("down")) \
                if path == "/api/v3/rootfolder" else arr_ok(t, m, path, **kw)
            try:
                slim_import("abc123", "/downloads/leger")
                raise AssertionError("l'erreur doit remonter")
            except OSError:
                pass
            common.arr_api = arr_ok
            assert not any(c[1] == "/api/v3/command" for c in calls)
            assert slim_import("abc123", "/downloads/leger") is True
            cmd = [c for c in calls if c[1] == "/api/v3/command"][-1][3]
            assert cmd["name"] == "ManualImport" and cmd["files"][0]["movieId"] == 1
            assert load_slim_state()["pending"] == {}
            h = load_slim_history()
            assert h["titles"]["movie:1"]["result"] == "imported"
            assert h["titles"]["movie:1"]["explain"]          # le détail du grab est gardé
            assert [e["result"] for e in h["events"][:2]] == ["imported", "grabbed"]
            # interface : vue d'ensemble et serveur HTTP (lecture seule)
            o = slim_overview(now=2e9 + 120, refresh=True)
            row = next(r for r in o["rows"] if r["key"] == "movie:1")
            assert row["status"] == "checked" and o["titles"]["movie:1"]["result"] == "imported"
            assert o["settings"]["ratio"] == SLIM_RATIO and o["status"]["errors"] == {}
            import urllib.request
            server = slim_ui_server(0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            with urllib.request.urlopen(base + "/") as r:
                page = r.read().decode()
                assert "<title>Délest</title>" in page and "frame-ancestors" in r.headers["Content-Security-Policy"]
            with urllib.request.urlopen(base + "/api/slim?refresh=1") as r:
                assert json.loads(r.read())["titles"]["movie:1"]["result"] == "imported"
            # polices servies ici, d'une liste fixe (rien d'autre du dossier)
            for font in re.findall(r"url\((fonts/[^)]+)\)", page):
                with urllib.request.urlopen(f"{base}/{font}") as r:
                    assert r.headers["Content-Type"] == "font/woff2" and r.read(4) == b"wOF2"
            images = set(re.findall(r"img/[a-z]+\.webp", page))
            assert images
            for image in images:
                with urllib.request.urlopen(f"{base}/{image}") as r:
                    assert r.headers["Content-Type"] == "image/webp" and r.read(4) == b"RIFF"
            pngs = set(re.findall(r"img/[a-z]+\.png", page))
            assert pngs
            for image in pngs:
                with urllib.request.urlopen(f"{base}/{image}") as r:
                    assert r.headers["Content-Type"] == "image/png" and r.read(4) == b"\x89PNG"
            try:
                urllib.request.urlopen(base + "/fonts/OFL.txt")
                raise AssertionError("OFL.txt servi")
            except urllib.error.HTTPError as exc:
                assert exc.code == 404
            import gzip as _gz
            req = urllib.request.Request(base + "/", headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req) as r:
                assert r.headers["Content-Encoding"] == "gzip" and b"<title>" in _gz.decompress(r.read())
            # rythme réglable depuis Délest : validé, persistant, protégé (CSRF)
            def post(body, ctype="application/json", origin=None, site=None):
                hdrs = {"Content-Type": ctype}
                hdrs.update({"Origin": origin} if origin else {})
                hdrs.update({"Sec-Fetch-Site": site} if site else {})
                req = urllib.request.Request(base + "/api/settings", data=body.encode(),
                                             headers=hdrs, method="POST")
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read() or b"{}")
            host = base.split("//")[1]
            assert post('{"interval_min": 15}', origin=f"http://{host}", site="same-origin") \
                == (200, {"interval_min": 15.0})
            assert state.SLIM_INTERVAL == 900 and slim_overview(refresh=True)["settings"]["interval_overridden"]
            assert post('{"interval_min": 10}', origin="http://evil.example")[0] == 403
            assert post('{"interval_min": 10}', site="cross-site")[0] == 403
            assert post('{"interval_min": 10}', ctype="text/plain")[0] == 415
            for bad in ('{"interval_min": 2}', '{"interval_min": 721}', '{"interval_min": "15"}',
                        '{"interval_min": true}', '{"interval_min": NaN}', '{}', '[15]', 'x'):
                assert post(bad)[0] == 400, bad
            assert state.SLIM_INTERVAL == 900                        # rien changé par les refus
            state.SLIM_INTERVAL = SLIM_INTERVAL_ENV
            slim_settings_load()                               # redémarrage : la valeur reste
            assert state.SLIM_INTERVAL == 900
            assert post('{"interval_min": null}')[0] == 200     # rétablir : valeur du .env
            assert state.SLIM_INTERVAL == SLIM_INTERVAL_ENV and not _slim_settings_file().exists()
            slim_settings_load()
            assert state.SLIM_INTERVAL == SLIM_INTERVAL_ENV
            assert not slim_overview(refresh=True)["settings"]["interval_overridden"]
            assert load_slim_history()["events"][0]["result"] == "settings"
            _slim_settings_file().write_text("{oops")          # fichier abîmé : le .env
            slim_settings_load()
            assert state.SLIM_INTERVAL == SLIM_INTERVAL_ENV
            _slim_settings_file().unlink()
            # exclure / rétablir un film ou une série depuis Délest
            def excl(body, origin=None, site=None):
                hdrs = {"Content-Type": "application/json"}
                hdrs.update({"Origin": origin} if origin else {})
                hdrs.update({"Sec-Fetch-Site": site} if site else {})
                req = urllib.request.Request(base + "/api/exclude", data=body.encode(),
                                             headers=hdrs, method="POST")
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read() or b"{}")
            ok = excl('{"key": "movie:1", "excluded": true, "label": "Lourd"}',
                      origin=f"http://{host}", site="same-origin")
            assert ok == (200, {"key": "movie:1", "excluded": True, "changed": True})
            assert excl('{"key": "movie:1", "excluded": true}')[1]["changed"] is False
            row = next(r for r in slim_overview(refresh=True)["rows"] if r["key"] == "movie:1")
            assert row["hand_excluded"] and row["status"] == "excluded"
            assert row["reason"] == "exclu à la main" and row["exclude_key"] == "movie:1"
            assert slim_excluded()["movie:1"]["label"] == "Lourd"
            st = load_slim_state()
            assert "movie:1" in st["excluded"]
            save_slim_state(st)                       # l'état ne réécrit jamais les exclus
            assert "excluded" not in json.loads(state.SLIM_STATE_FILE.read_text())
            assert excl('{"key": "series:7", "excluded": true}', origin="http://evil.example")[0] == 403
            assert excl('{"key": "series:7", "excluded": true}', site="cross-site")[0] == 403
            for bad in ('{"key": "season:7:1", "excluded": true}', '{"key": "movie:x", "excluded": true}',
                        '{"key": "../movie:1", "excluded": true}', '{"key": 7, "excluded": true}',
                        '{"key": "movie:2"}', '{"key": "movie:2", "excluded": "yes"}', '[1]'):
                assert excl(bad)[0] == 400, bad
            assert set(slim_excluded()) == {"movie:1"}          # rien changé par les refus
            assert excl('{"key": "movie:1", "excluded": false}')[1]["changed"] is True
            row = next(r for r in slim_overview(refresh=True)["rows"] if r["key"] == "movie:1")
            assert not row["hand_excluded"] and row["reason"] != "exclu à la main"
            assert load_slim_history()["events"][0]["text"] == "rétabli à la main (film)"
            # une série exclue : toutes ses saisons, quelle que soit leur raison
            show = {"id": 7, "title": "Série", "monitored": True, "runtime": 45, "seasons": []}
            season = {"seasonNumber": 1, "monitored": True,
                      "statistics": {"episodeFileCount": 8, "episodeCount": 8, "totalEpisodeCount": 8,
                                     "sizeOnDisk": 80e9}}
            excl_st = {"checked": {}, "pending": {}, "next": "season", "excluded": {"series:7": {}}}
            assert slim_season_status(show, season, excl_st, {1080: 12.5}, 2e9)[:2] == \
                ("excluded", "exclu à la main (série entière)")
            _slim_excluded_file().write_text("{oops")       # fichier abîmé : personne d'exclu
            assert slim_excluded() == {}
            _slim_excluded_file().unlink()
            try:
                urllib.request.urlopen(base + "/../config/slim_state.json")
                raise AssertionError("404 attendu")
            except urllib.error.HTTPError as exc:
                assert exc.code == 404
            server.shutdown()
            server.server_close()
            # rien de plus léger : la raison et le détail sont gardés
            state.SLIM_STATE_FILE = Path(tmp) / "slim_n.json"
            def big_arr(target, method, path, **kw):
                if path == "/api/v3/release" and method == "get":
                    return [rel("trop gros", 14, 4300, full, rej=[same])]
                return fake_arr(target, method, path, **kw)
            common.arr_api, state._slim_last = big_arr, 0.0
            slim_tick(now=2e9 + 600)
            t = load_slim_history()["titles"]["movie:1"]
            assert t["result"] == "nothing" and "il faut <= 60%" in t["reason"], t
            assert t["explain"]["stages"] == {"pas assez légère": 1} and t["after"] is None
            # une recherche lente ne bloque plus la boucle principale
            def slow_arr(target, method, path, **kw):
                time.sleep(1.5)
                return fake_arr(target, method, path, **kw)
            common.arr_api, state._slim_last = slow_arr, 0.0
            t0 = time.time()
            slim_start()
            assert time.time() - t0 < 0.5 and state._slim_thread.is_alive()
            slim_start()                             # déjà en cours : pas de 2e fil
            state._slim_thread.join(30)
            assert not state._slim_thread.is_alive()
            for status, v5 in (({"version": "5.0.0.3119"}, True),
                               ({"version": "4.0.20.3014"}, False), (None, False)):
                common.arr_api = lambda *a, _r=status, **k: _r
                assert slim_sonarr_v5(common.SONARR) is v5, status
            # indexeur en panne : pas de recherche, rien marqué, une seule alerte
            sent = []
            saved_ntfy = (common.NTFY_TOPIC, common.NTFY_EVENTS, common._ntfy_post)
            common.NTFY_TOPIC, common.NTFY_EVENTS, common._ntfy_post = "t", {"slim"}, sent.append
            state.SLIM_STATE_FILE = Path(tmp) / "slim2.json"
            down = [{"source": "IndexerStatusCheck", "type": "warning",
                     "message": "Indexers unavailable due to failures: C411 (Prowlarr)"}]
            assert slim_indexer_trouble(down).startswith("Indexers unavailable")
            assert slim_indexer_trouble([{"source": "UpdateCheck", "message": "x"}]) == ""
            assert slim_indexer_trouble([{"source": "IndexerLongTermStatusCheck",
                                          "message": "mort depuis 6 h"}]) == ""
            def sick_arr(target, method, path, **kw):
                calls.append((method, path, kw.get("params"), kw.get("json")))
                return down if path == "/api/v3/health" else fake_arr(target, method, path, **kw)
            common.arr_api, n = sick_arr, len(calls)
            for i in range(3):
                state._slim_last = 0.0
                slim_tick(now=3e9 + i * 3600)
            assert not any(c[1] == "/api/v3/release" for c in calls[n:])
            assert load_slim_state()["checked"] == {} and len(sent) == 1, sent
            assert sent[0]["title"] == "Allègement en pause"
            healthy, common.arr_api, state._slim_last = common.arr_api, fake_arr, 0.0
            save_slim_state({**load_slim_state(), "checked": {"movie:1": 3e9}})
            slim_tick(now=3e9 + 4 * 3600)            # indexeurs revenus, rien à vérifier
            assert _slim_alerts == {}, _slim_alerts
            save_slim_state({**load_slim_state(), "checked": {}})
            common.arr_api, state._slim_last = healthy, 0.0
            slim_tick(now=3e9 + 5 * 3600)            # nouvelle panne : nouvelle alerte
            assert len(sent) == 2 and sent[1]["title"] == "Allègement en pause"
            n = len(calls)
            state._slim_last = 0.0
            slim_tick(now=3e9 + 30 * 3600)           # en panne depuis plus de 24 h : on vérifie
            assert any(c[1] == "/api/v3/release" for c in calls[n:])
            _slim_paused_since.clear()
            state.SLIM_STATE_FILE = Path(tmp) / "slim3.json"
            _slim_alerts.clear()
            sent.clear()
            # recherche trop lente : titre mis de côté 24 h, une seule alerte
            import requests as _rq
            def timeout_arr(target, method, path, **kw):
                if path == "/api/v3/release" and method == "get":
                    raise _rq.exceptions.ReadTimeout("Read timed out. (read timeout=300)")
                return fake_arr(target, method, path, **kw)
            common.arr_api = timeout_arr
            state._slim_last = 0.0
            slim_tick(now=3e9 + 4 * 3600)
            st = load_slim_state()
            assert st["failed"] == {"movie:1": 3e9 + 4 * 3600} and st["checked"] == {}
            t = load_slim_history()["titles"]["movie:1"]
            assert t["result"] == "failed" and "timed out" in t["reason"] and "explain" not in t
            assert len(sent) == 1 and "impossible" in sent[0]["title"]
            n = len(calls)
            state._slim_last = 0.0
            slim_tick(now=3e9 + 5 * 3600)            # mis de côté : pas de 2e recherche
            assert not any(c[1] == "/api/v3/release" for c in calls[n:]) and len(sent) == 1
            common.arr_api, state._slim_last = fake_arr, 0.0
            slim_tick(now=3e9 + 29 * 3600)           # 24 h après : revérifié, ça passe
            st = load_slim_state()
            assert "movie:1" in st["checked"] and st["failed"] == {} and _slim_alerts == {}
            common.NTFY_TOPIC, common.NTFY_EVENTS, common._ntfy_post = saved_ntfy
        finally:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api, state._slim_last, state.SLIM_INTERVAL = saved_slim

    # --- imports : par le hook (flood-sync) et par la file d'attente de l'*arr
    hook_saved = (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api, importer._slim_queue_last)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE = True, Path(tmp) / "slim_state.json"
            common.RADARR, common.SONARR = ("Radarr", "http://r", "k"), ("Sonarr", "http://s", "k")
            entry_m = {"key": "movie:1", "kind": "movie", "label": "Lourd (2020)", "id": 1,
                       "since": 1, "before": 20 * G, "after": 8 * G, "title": "leger"}
            entry_s = {"key": "season:7:1", "kind": "season", "label": "S S01", "id": 7,
                       "season": 1, "since": 1, "before": 50 * G, "after": 20 * G, "title": "pack"}
            save_slim_state({"checked": {}, "pending": {"AAAA1111": dict(entry_m),
                                                        "BBBB2222": dict(entry_s)},
                             "next": "movie", "failed": {}})
            q = []
            radarr_queue = {"records": [
                {"downloadId": "aaaa1111", "trackedDownloadState": "importBlocked"},
                {"downloadId": "CCCC3333", "trackedDownloadState": "importBlocked"}]}
            sonarr_queue = {"records": [
                {"downloadId": "BBBB2222", "trackedDownloadState": "downloading"}]}

            def queue_arr(target, method, path, **kw):
                q.append((target[0], method, path, kw.get("params"), kw.get("json")))
                if path == "/api/v3/queue":
                    return radarr_queue if target[0] == "Radarr" else sonarr_queue
                if path == "/api/v3/rootfolder":
                    return [{"path": "/media/MOVIES" if target[0] == "Radarr" else "/media/TV"}]
                if path in ("/api/v3/movie/1", "/api/v3/series/7"):
                    return {"path": "/media/MOVIES/Lourd (2020)" if path.endswith("/1") else "/media/TV/S"}
                if path == "/api/v3/manualimport":
                    p = kw.get("params") or {}
                    if (p.get("movieId") or p.get("seriesId")) and not p.get("downloadId"):
                        # comme Radarr/Sonarr : le dossier ignoré, la bibliothèque
                        return [{"path": "/media/old.mkv", "movie": {"id": 1}, "size": 20 * G,
                                 "series": {"id": 7}, "episodes": [{"id": 71}], "seasonNumber": 1}]
                    base = p.get("folder") or ("/d" if target[0] == "Radarr" else "/d/S")
                if path == "/api/v3/manualimport" and target[0] == "Radarr":
                    return [{"path": f"{base}/f.mkv", "movie": {"id": 1}, "size": 8 * G},
                            {"path": f"{base}/sample.mkv", "movie": {"id": 1}, "size": 1}]
                if path == "/api/v3/manualimport":
                    return [{"path": f"{base}/e1.mkv", "series": {"id": 7}, "episodes": [{"id": 71}],
                             "seasonNumber": 1},
                            {"path": f"{base}/e2.mkv", "series": {"id": 7}, "episodes": [{"id": 72}]},
                            {"path": f"{base}/x.mkv", "series": {"id": 8}, "episodes": [{"id": 9}]},
                            {"path": f"{base}/s2e1.mkv", "series": {"id": 7}, "episodes": [{"id": 81}],
                             "seasonNumber": 2},                       # une autre saison
                            {"path": "/ailleurs/e3.mkv", "series": {"id": 7}, "episodes": [{"id": 73}]}]
                return None
            common.arr_api, importer._slim_queue_last = queue_arr, 0.0
            assert slim_queue_waiting(radarr_queue, {"AAAA1111", "BBBB2222"}) == {"AAAA1111"}
            assert slim_queue_waiting({"records": [{"downloadId": "A", "trackedDownloadState":
                                                    "importPending"}]}, {"A"}) == {"A"}
            assert slim_queue_waiting(None, {"A"}) == set() == slim_queue_waiting({}, set())
            assert slim_queue_imports(now=10_000) == 1
            mi = [c for c in q if c[2] == "/api/v3/manualimport"]
            assert mi == [("Radarr", "get", "/api/v3/manualimport",
                           {"downloadId": "AAAA1111", "filterExistingFiles": "false",
                            "movieId": 1}, None)]                 # par le hash, pas de dossier
            cmd = [c for c in q if c[2] == "/api/v3/command"][-1][4]
            assert cmd["name"] == "ManualImport" and cmd["importMode"] == "Move"
            assert [f["path"] for f in cmd["files"]] == ["/d/f.mkv"]   # le plus gros seul
            assert cmd["files"][0]["downloadId"] == "AAAA1111"
            assert set(slim_pending_hashes()) == {"BBBB2222"}   # la saison télécharge encore
            assert load_slim_history()["titles"]["movie:1"]["result"] == "imported"
            n = len(q)
            assert slim_queue_imports(now=10_060) == 0 and len(q) == n   # 2 min entre deux
            # file illisible : rien de cassé, réessayé ensuite
            common.arr_api = lambda *a, **k: (_ for _ in ()).throw(OSError("refused"))
            assert slim_queue_imports(now=10_200) == 0
            common.arr_api = queue_arr
            # le hook : un dossier, jamais de downloadId (l'*arr prendrait celui de la seedbox)
            assert slim_import("bbbb2222", folder="/downloads/S") is True
            mi = [c for c in q if c[2] == "/api/v3/manualimport"][-1]
            # le dossier seul : avec seriesId sans downloadId, Sonarr renverrait
            # les fichiers de la bibliothèque à la place
            assert mi[3] == {"folder": "/downloads/S", "filterExistingFiles": "false"}
            cmd = [c for c in q if c[2] == "/api/v3/command"][-1][4]
            assert [f["path"] for f in cmd["files"]] == ["/downloads/S/e1.mkv", "/downloads/S/e2.mkv"]
            assert [f["episodeIds"] for f in cmd["files"]] == [[71], [72]]
            assert {f["releaseType"] for f in cmd["files"]} == {"seasonPack"}
            assert slim_pending_hashes() == []
            assert slim_import("bbbb2222", folder="/downloads/S") is False   # déjà importé
            assert slim_import(None) is False and slim_import("dddd4444") is False
            # import refusé par l'*arr : toujours attendu, l'erreur remonte
            save_slim_state({**load_slim_state(), "pending": {"AAAA1111": dict(entry_m)}})

            def failing_arr(target, method, path, **kw):
                if path == "/api/v3/command":
                    raise OSError("Radarr down")
                return queue_arr(target, method, path, **kw)
            common.arr_api = failing_arr
            try:
                slim_import("aaaa1111", folder="/downloads/Lourd")
                raise AssertionError("l'erreur doit remonter")
            except OSError:
                pass
            assert slim_pending_hashes() == ["AAAA1111"]
            # aucun fichier reconnu : rien de réservé, import normal
            common.arr_api = lambda target, method, path, **kw: [] if path == "/api/v3/manualimport" else None
            assert slim_import("aaaa1111", folder="/downloads/Autre") is False
            assert slim_pending_hashes() == ["AAAA1111"]
            # serveur du hook
            common.arr_api = queue_arr
            import urllib.request
            hook = hook_server(0)
            threading.Thread(target=hook.serve_forever, daemon=True).start()
            hbase = f"http://127.0.0.1:{hook.server_address[1]}"

            def hpost(route, body, ctype="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                req = urllib.request.Request(hbase + route, data=data, method="POST",
                                             headers={"Content-Type": ctype})
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read() or b"{}")
            guard = {"enabled": True, "state": "ok", "detail": "", "margin_gb": 15,
                     "disks": [{"free_gb": 120.5}], "waiting": ["Dune"]}
            assert guard_feed_snapshot() is None                     # pas encore de flood-sync
            assert hpost("/hook/sync", {"seedbox_guard": guard}) == \
                (200, {"pending": ["AAAA1111"], "pending_since": {"AAAA1111": 1}})
            snap = guard_feed_snapshot()
            assert snap["waiting"] == ["Dune"] and snap["stale"] is False
            assert guard_feed_snapshot(now=time.time() + 16 * 60)["stale"] is True
            assert hpost("/hook/sync", {})[1]["pending"] == ["AAAA1111"]   # sans garde-fou
            assert guard_feed_snapshot()["waiting"] == ["Dune"]
            # gardé sur disque : un redémarrage de Délest montre le dernier état connu
            _guard_feed.update(snapshot=None, at=None, loaded=False)
            snap = guard_feed_snapshot()
            assert snap["disks"] == [{"free_gb": 120.5}] and snap["stale"] is False
            assert guard_feed_snapshot(now=time.time() + 16 * 60)["stale"] is True
            assert hpost("/hook/import", {"hash": "aaaa1111", "path": "/downloads/Lourd"}) == \
                (200, {"imported": True, "rejected": False, "pending": [], "pending_since": {}})
            assert hpost("/hook/import", {"hash": "eeee5555", "path": "/downloads/X"}) == \
                (200, {"imported": False, "rejected": False, "pending": [], "pending_since": {}})
            for route, bad in (("/hook/import", {"hash": "a/b", "path": "/x"}),
                               ("/hook/import", {"hash": "aaaa1111", "path": "relative"}),
                               ("/hook/import", {"hash": "aaaa1111"}),
                               ("/hook/sync", {"seedbox_guard": [1]}),
                               ("/hook/sync", b"[1]"), ("/hook/sync", b"{oops")):
                assert hpost(route, bad)[0] == 400, (route, bad)
            assert hpost("/hook/sync", {}, ctype="text/plain")[0] == 415
            assert hpost("/hook/sync", b"x" * (HOOK_MAX_BYTES + 1))[0] == 400
            assert hpost("/hook/other", {})[0] == 404
            try:
                urllib.request.urlopen(hbase + "/hook/sync")
                raise AssertionError("404 attendu")
            except urllib.error.HTTPError as exc:
                assert exc.code == 404
            save_slim_state({**load_slim_state(), "pending": {"AAAA1111": dict(entry_m)}})
            common.arr_api = failing_arr
            assert hpost("/hook/import", {"hash": "aaaa1111", "path": "/downloads/Lourd"})[0] == 502
            common.arr_api = queue_arr
            # la page montre l'état reçu
            ui = slim_ui_server(0)
            threading.Thread(target=ui.serve_forever, daemon=True).start()
            with urllib.request.urlopen(f"http://127.0.0.1:{ui.server_address[1]}/api/slim") as r:
                assert json.loads(r.read())["seedbox_guard"]["disks"] == [{"free_gb": 120.5}]
            for srv in (hook, ui):
                srv.shutdown()
                srv.server_close()
            _guard_feed.update(snapshot=None, at=None, loaded=True)
        finally:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api, importer._slim_queue_last = hook_saved
            _slim_queue_tried.clear()

    # --- reprise de l'état de flood-sync, une seule fois
    with tempfile.TemporaryDirectory() as tmp:
        legacy, dest = Path(tmp) / "flood-sync", Path(tmp) / "delest"
        assert migrate_legacy(None, dest) == [] and migrate_legacy(legacy, dest) == []
        legacy.mkdir()
        (legacy / "slim_history.json").write_text('{"titles": {}, "events": []}')
        assert migrate_legacy(legacy, dest) == []                  # pas d'état : rien
        (legacy / "slim_state.json").write_text('{"checked": {"movie:1": 5}}')
        (legacy / "state.json").write_text("[]")                     # pas à Délest
        assert migrate_legacy(legacy, dest) == ["slim_history.json", "slim_state.json"]
        assert sorted(p.name for p in dest.iterdir()) == ["slim_history.json", "slim_state.json"]
        (dest / "slim_state.json").write_text('{"checked": {}}')
        (legacy / "slim_settings.json").write_text('{"interval_min": 15}')
        assert migrate_legacy(legacy, dest) == []                  # déjà repris : jamais écrasé
        assert json.loads((dest / "slim_state.json").read_text()) == {"checked": {}}

    # --- langues : pistes lues sans ffmpeg, vérifiées avant l'import
    from . import media
    from .media import (lang_code, lang_set, langs_text, media_tracks, slim_langs_missing,
                        slim_langs_needed, UnreadableMedia)
    from .importer import SlimUnverifiable, slim_import_result
    from .rules import slim_mark_rejected, SLIM_REJECTED_REASON
    assert [lang_code(x) for x in ("fre", "fra", "fr-CA", "French", "Français", "und", "", None,
                                   "xyz", "Klingonese")] == ["fr", "fr", "fr", "fr", "fr", None,
                                                             None, None, "xyz", None]
    assert lang_set("eng/fre/fre") == {"en", "fr"} == lang_set("English / French")
    assert lang_set(["ger", "deu", "und"]) == {"de"}
    mi = lambda a, s: {"mediaInfo": {"audioLanguages": a, "subtitles": s}}
    # sous-titres exigés : par défaut les français seulement, « * » tous, vide aucun
    from .media import subtitle_rule, subtitle_spec
    assert subtitle_rule("fr") == {"fr"} and subtitle_rule("*") is None and subtitle_rule("") == set()
    assert subtitle_rule("aucune") == set() and subtitle_rule("toutes") is None
    assert subtitle_spec("French, eng") == "en,fr" and subtitle_spec(" * ") == "*" and subtitle_spec(None) == ""
    for bad in ("klingonish", "fr,123"):
        try:
            subtitle_rule(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    saved_subs = media.SLIM_SUBTITLES
    media.SLIM_SUBTITLES = "fr"
    assert slim_langs_needed([mi("fre/eng", "fre/eng/spa")]) == {"audio": {"en", "fr"}, "subs": {"fr"}}
    assert slim_langs_needed([mi("fre/eng", "eng/spa")]) == {"audio": {"en", "fr"}, "subs": set()}
    media.SLIM_SUBTITLES = ""
    assert slim_langs_needed([mi("fre", "fre/eng")])["subs"] == set()
    media.SLIM_SUBTITLES = "bad lang"                       # illisible : tous, par prudence
    assert slim_langs_needed([mi("fre", "fre/eng")])["subs"] == {"en", "fr"}
    media.SLIM_SUBTITLES = "*"                              # tous : la suite des tests
    need = slim_langs_needed([mi("fre/eng", "fre/eng/spa"), mi("fre", "eng/fre"), {"size": 1}])
    assert need == {"audio": {"fr"}, "subs": {"en", "fr"}}       # ce que TOUS les fichiers ont
    assert slim_langs_needed([{"size": 1}]) == {"audio": set(), "subs": set()}
    assert slim_langs_missing(need, {"audio": {"fr", "en"}, "subs": {"fr"}}) == ["sous-titres en"]
    assert slim_langs_missing(need, {"audio": {"en"}, "subs": set()}) == ["audio fr", "sous-titres en, fr"]
    assert slim_langs_missing(need, {"audio": {"fr"}, "subs": {"fr", "en", "de"}}) == []
    from .media import slim_audio_kept
    fr_ja_ko = {"fr", "ja", "ko"}                           # Mother (2009) : ko + doublages
    assert slim_audio_kept(fr_ja_ko, True, "ko") == fr_ja_ko      # MULTi : tout
    assert slim_audio_kept(fr_ja_ko, None, "ko") == fr_ja_ko      # inconnu : tout
    assert slim_audio_kept(fr_ja_ko, False, "ko") == {"ko"}       # VO : la VO seule
    assert slim_audio_kept({"fr"}, False, "fr") == {"fr"}         # film français en VO
    assert slim_audio_kept(fr_ja_ko, False, None) == {"ja", "ko"}  # VO inconnue : sauf fr
    assert slim_audio_kept({"fr", "en"}, False, "ko") == {"en"}   # VO absente de l'actuel
    assert langs_text(need) == "audio fr · sous-titres en, fr"
    saved_langs = media.SLIM_LANGUAGES
    try:
        media.SLIM_LANGUAGES = {"fr"}                               # DELEST_LANGUAGES=fr
        assert slim_langs_needed([mi("fre/eng", "eng/fre")]) == {"audio": {"fr"}, "subs": {"fr"}}
    finally:
        media.SLIM_LANGUAGES = saved_langs

    def ebml(eid: int, payload: bytes, unknown=False) -> bytes:
        idb = eid.to_bytes((eid.bit_length() + 7) // 8, "big")
        size = b"\x01\xff\xff\xff\xff\xff\xff\xff" if unknown else \
            (0x01 << 56 | len(payload)).to_bytes(8, "big")
        return idb + size + payload

    def track(kind, lang=None, ietf=None):
        body = ebml(0x83, bytes([kind]))
        body += ebml(0x22B59C, lang.encode()) if lang else b""
        body += ebml(0x22B59D, ietf.encode()) if ietf else b""
        return ebml(0xAE, body)
    head = ebml(0x1A45DFA3, ebml(0x4282, b"matroska"))
    tracks = ebml(0x1654AE6B, track(1, "und") + track(2, "fre") + track(2) + track(17, "fre")
                  + track(17, "eng", "fr-CA"))
    cluster = ebml(0x1F43B675, b"\0" * 64)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "a.mkv").write_bytes(head + ebml(0x18538067, ebml(0x1549A966, b"") + tracks + cluster))
        want = {"audio": {"fr", "en"}, "subs": {"fr"}}              # sans langue : « eng »
        assert media_tracks(str(t / "a.mkv")) == want
        # index d'abord, pistes après les données : retrouvées par l'index
        def seekhead(pos):
            return ebml(0x114D9B74, ebml(0x4DBB, ebml(0x53AB, bytes.fromhex("1654AE6B"))
                                         + ebml(0x53AC, pos.to_bytes(4, "big"))))
        seek = seekhead(len(seekhead(0)) + len(cluster))
        (t / "b.mkv").write_bytes(head + ebml(0x18538067, seek + cluster + tracks, unknown=True))
        assert media_tracks(str(t / "b.mkv")) == want
        # index en chaîne (l'index de tête renvoie à un second, à la fin), pistes à la
        # fin sans index, ou index faux : trouvées quand même
        def index(*entries):
            return ebml(0x114D9B74, b"".join(ebml(0x4DBB, ebml(0x53AB, bytes.fromhex(i))
                                                  + ebml(0x53AC, p.to_bytes(4, "big"))) for i, p in entries))
        n = len(index(("114D9B74", 0)))
        chain = index(("114D9B74", n + len(cluster) + len(tracks))) + cluster + tracks \
            + index(("1654AE6B", n + len(cluster)), ("114D9B74", 0))         # et une boucle
        for name, body in (("chaine", chain), ("sans", cluster * 3 + tracks),
                           ("faux", index(("1654AE6B", 5)) + cluster + tracks)):
            (t / f"{name}.mkv").write_bytes(head + ebml(0x18538067, body))
            assert media_tracks(str(t / f"{name}.mkv")) == want, name
        (t / "chaine2.mkv").write_bytes(head + ebml(0x18538067, chain, unknown=True))
        assert media_tracks(str(t / "chaine2.mkv")) == want
        # incomplet, ou fini par des zéros (place réservée, jamais remplie) : dit comme tel
        whole = head + ebml(0x18538067, index(("1654AE6B", n + len(cluster) * 9)) + cluster * 9 + tracks)
        for name, data, why in (("coupe", whole[:400], "fichier incomplet : 400 o sur"),
                                ("zeros", whole[:400] + b"\0" * (len(whole) - 400), "abîmé ou incomplet")):
            (t / f"{name}.mkv").write_bytes(data)
            try:
                media_tracks(str(t / f"{name}.mkv"))
                raise AssertionError(name)
            except UnreadableMedia as exc:
                assert why in str(exc), exc

        def box(kind: bytes, payload: bytes) -> bytes:
            return (8 + len(payload)).to_bytes(4, "big") + kind + payload

        def mtrak(lang: str, handler: bytes) -> bytes:
            packed = sum((ord(c) - 0x60) << s for c, s in zip(lang, (10, 5, 0)))
            mdhd = b"\0" * 20 + packed.to_bytes(2, "big") + b"\0\0"
            hdlr = b"\0" * 8 + handler + b"\0" * 12
            return box(b"trak", box(b"mdia", box(b"mdhd", mdhd) + box(b"hdlr", hdlr)))
        moov = box(b"moov", mtrak("und", b"vide") + mtrak("fre", b"soun") + mtrak("eng", b"sbtl"))
        (t / "c.mp4").write_bytes(box(b"ftyp", b"isom" + b"\0" * 4) + box(b"mdat", b"\0" * 99) + moov)
        assert media_tracks(str(t / "c.mp4")) == {"audio": {"fr"}, "subs": {"en"}}
        # durée, dans l'en-tête ; inconnue : 0
        from .media import media_minutes
        import struct
        info = ebml(0x1549A966, ebml(0x2AD7B1, (1_000_000).to_bytes(3, "big")) + ebml(0x4489, struct.pack(">d", 164.5 * 60e3)))
        (t / "f.mkv").write_bytes(head + ebml(0x18538067, info + tracks + cluster, unknown=True))
        mvhd = box(b"mvhd", b"\0" * 12 + struct.pack(">II", 1000, 90 * 60_000) + b"\0" * 80)
        (t / "g.mp4").write_bytes(box(b"ftyp", b"isom" + b"\0" * 4) + box(b"moov", mvhd))
        assert media_minutes(str(t / "f.mkv")) == 164.5 and media_minutes(str(t / "g.mp4")) == 90
        assert [media_minutes(str(t / x)) for x in ("a.mkv", "b.mkv", "c.mp4", "absent.mkv")] == [0, 0, 0, 0]
        # version longue choisie, plus courte que l'actuelle : écartée ; égale, plus longue ou inconnue : non
        from .importer import slim_shorter
        arr_saved, runtime = common.arr_api, ["3:09:20"]
        common.arr_api = lambda *a, **k: [{"mediaInfo": {"runTime": runtime[0]}}]
        try:
            e, new = {"kind": "movie", "id": 1, "long": ["director's cut"]}, [{"path": str(t / "f.mkv")}]
            assert slim_shorter(common.RADARR, e, new) == "plus courte que l'actuelle (2 h 44 au lieu de 3 h 09)"
            assert slim_shorter(common.RADARR, {**e, "long": []}, new) == ""         # allègement : comme avant
            assert slim_shorter(common.RADARR, e, [{"path": str(t / "a.mkv")}]) == ""
            for runtime[0] in ("2:45:00", "2:24:00", ""):
                assert slim_shorter(common.RADARR, e, new) == ""
        finally:
            common.arr_api = arr_saved
        (t / "d.avi").write_bytes(b"RIFF" + b"\0" * 40)
        (t / "e.mkv").write_bytes(head[:6])
        for bad in ("d.avi", "e.mkv"):
            try:
                media_tracks(str(t / bad))
                raise AssertionError(bad)
            except UnreadableMedia:
                pass
        try:
            media_tracks(str(t / "absent.mkv"))
            raise AssertionError("absent")
        except OSError:
            pass

        # import : sans les sous-titres anglais de l'ancien fichier -> écarté
        lang_saved = (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR,
                      common.arr_api)
        sent = []
        new_file = {"path": str(t / "a.mkv")}

        def lang_arr(target, method, path, **kw):
            sent.append((method, path))
            if path == "/api/v3/moviefile":
                return [mi("fre/eng", "fre/eng")]
            if path == "/api/v3/rootfolder":
                return [{"path": "/media/MOVIES"}]
            if path == "/api/v3/movie/1":
                return {"path": "/media/MOVIES/Lourd (2020)"}
            if path == "/api/v3/manualimport":
                if kw["params"].get("movieId") and not kw["params"].get("downloadId"):
                    # comme Radarr : le fichier déjà dans la bibliothèque (non monté)
                    return [{"path": "/media/MOVIES/Lourd (2020)/Lourd (2020).mkv",
                             "movie": {"id": 1}, "size": 20 * G}]
                return [{**new_file, "movie": {"id": 1}, "size": 8 * G},
                        {"path": str(t / "sample.mkv"), "movie": None, "size": 1}]
            return None
        entry = {"key": "movie:1", "kind": "movie", "label": "Lourd (2020)", "id": 1, "since": 1,
                 "before": 20 * G, "after": 8 * G, "title": "Lourd.2020.MULTi.2160p-LITE"}
        try:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE = True, t / "slim.json"
            common.RADARR, common.SONARR, common.arr_api = ("Radarr", "http://r", "k"), ("Sonarr", "", ""), lang_arr
            save_slim_state({"checked": {}, "pending": {"ABCD1234": dict(entry)}, "next": "movie", "failed": {}})
            assert slim_import_result("abcd1234", str(t)) == "rejected"
            assert ("post", "/api/v3/command") not in sent               # rien d'importé
            st = load_slim_state()
            assert st["pending"] == {} and "movie:1" in st["failed"]
            assert st["rejected"] == {"movie:1": ["Lourd.2020.MULTi.2160p-LITE"]}
            assert "sous-titres en" in st["rejected_why"]["movie:1"]["Lourd.2020.MULTi.2160p-LITE"]["why"]
            ttl = load_slim_history()["titles"]["movie:1"]
            assert ttl["result"] == "rejected" and "sous-titres en" in ttl["reason"]
            assert slim_import_result("abcd1234", str(t)) == ""    # plus attendu
            # la release n'est plus reprise : refusée d'office à la recherche suivante
            rels = slim_mark_rejected([{"title": "Lourd.2020.MULTi.2160p-LITE", "approved": True},
                                       {"title": "autre", "approved": True}], st["rejected"]["movie:1"])
            assert rels[0]["rejections"] == [SLIM_REJECTED_REASON] and not rels[0]["approved"]
            assert rels[1] == {"title": "autre", "approved": True}
            # seuls les sous-titres français exigés (réglage par défaut) : le même fichier passe
            media.SLIM_SUBTITLES = "fr"
            sent.clear()
            save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
            assert slim_import_result("abcd1234", str(t)) == "imported"
            assert ("post", "/api/v3/command") in sent
            # VO seule (audio en, sous-titres fr) : écartée en profil MULTi,
            # importée en profil VO (la VF n'y est pas du contenu)
            (t / "vo.mkv").write_bytes(head + ebml(0x18538067, ebml(0x1654AE6B, track(2, "eng")
                                       + track(17, "fre"))))
            new_file["path"] = str(t / "vo.mkv")
            for keep_vf, want in ((True, "rejected"), (None, "rejected"), (False, "imported")):
                save_slim_state({**load_slim_state(), "pending": {
                    "ABCD1234": {**entry, "keep_vf": keep_vf, "original": "en"}}})
                assert slim_import_result("abcd1234", str(t)) == want, keep_vf
            # profil VO mais sans les sous-titres français : écartée quand même
            (t / "vo2.mkv").write_bytes(head + ebml(0x18538067, ebml(0x1654AE6B, track(2, "eng"))))
            new_file["path"] = str(t / "vo2.mkv")
            save_slim_state({**load_slim_state(), "pending": {
                "ABCD1234": {**entry, "keep_vf": False, "original": "en"}}})
            assert slim_import_result("abcd1234", str(t)) == "rejected"
            assert "sans sous-titres fr" in load_slim_history()["titles"]["movie:1"]["reason"]
            new_file["path"] = str(t / "a.mkv")
            media.SLIM_SUBTITLES = "*"
            # fichier qui a tout : importé
            sent.clear()
            new_file["path"] = str(t / "ok.mkv")
            (t / "ok.mkv").write_bytes(head + ebml(0x18538067, ebml(0x1654AE6B, track(2, "fre")
                                       + track(2, "eng") + track(17, "fre") + track(17, "eng"))))
            save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
            assert slim_import_result("abcd1234", str(t)) == "imported"
            assert ("post", "/api/v3/command") in sent
            # fichier introuvable (téléchargements non montés) : attend, rien de perdu
            new_file["path"] = str(t / "absent.mkv")
            save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
            try:
                slim_import_result("abcd1234", str(t))
                raise AssertionError("invérifiable")
            except SlimUnverifiable:
                pass
            assert slim_pending_hashes() == ["ABCD1234"]
            # ancien fichier pas encore analysé : rien d'exigé, rien à lire
            common.arr_api = lambda target, method, path, **kw: (
                [{"size": 20 * G}] if path == "/api/v3/moviefile" else lang_arr(target, method, path, **kw))
            assert slim_import_result("abcd1234", str(t)) == "imported"
            # le hook : écarté -> « rejected » (flood-sync le supprime), invérifiable -> 503
            import urllib.request
            hook = hook_server(0)
            threading.Thread(target=hook.serve_forever, daemon=True).start()

            def hook_post(body):
                req = urllib.request.Request(f"http://127.0.0.1:{hook.server_address[1]}/hook/import",
                                             data=json.dumps(body).encode(), method="POST",
                                             headers={"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read() or b"{}")
            common.arr_api = lang_arr
            new_file["path"] = str(t / "a.mkv")
            save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
            got = hook_post({"hash": "abcd1234", "path": str(t)})
            assert got == (200, {"imported": True, "rejected": True, "pending": [], "pending_since": {}}), got
            new_file["path"] = str(t / "absent.mkv")
            save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
            code, body = hook_post({"hash": "abcd1234", "path": str(t)})
            assert code == 503 and "monté" in body["error"] and slim_pending_hashes() == ["ABCD1234"]
            # torrent disparu : plus attendu, sauf grab trop récent ou refait depuis
            from .importer import slim_gone
            save_slim_state({**load_slim_state(), "pending": {"ABCD1234": {**entry, "since": 5000.7}}})
            assert not slim_gone({"abcd1234": 5000}, now=5600) and not slim_gone({"abcd1234": 4000}, now=9000)
            assert not slim_gone({}, now=9000) and slim_pending_hashes() == ["ABCD1234"]

            def sync_post(body):
                req = urllib.request.Request(f"http://127.0.0.1:{hook.server_address[1]}/hook/sync",
                                             data=json.dumps(body).encode(), method="POST",
                                             headers={"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, None
            for bad in (["abcd1234"], {"abcd1234": "5000"}, {"abcd1234": True}, {"../x": 5000}):
                assert sync_post({"gone": bad})[0] == 400
            assert sync_post({})[1]["pending_since"] == {"ABCD1234": 5000}
            assert sync_post({"gone": {"abcd1234": 5000}}) == (200, {"pending": [], "pending_since": {}})
            hook.shutdown()
            hook.server_close()

            # sous-titres absents du fichier : Bazarr d'abord, écarté seulement s'il n'en a pas
            from . import bazarr
            from .importer import slim_bazarr_subtitles
            assert bazarr.usable_langs([
                {"language": "en", "forced": "False", "score": 80.0},
                {"language": "fr", "forced": "True", "score": 99.0},      # forcés : non
                {"language": "de", "forced": "False", "score": 40.0},     # sous le minimum : non
                {"language": "pt-BR", "forced": "False", "score": "75"},
                {"language": None, "score": 99}], 70) == {"en", "pt"}
            bz_saved = (bazarr.BAZARR_URL, bazarr.BAZARR_API_KEY, bazarr._get, bazarr._spawn)
            bz_min = bazarr.min_score
            asked, later = [], []

            def bz_get(path, params=None, timeout=30):
                asked.append((path, params))
                if path == "system/settings":
                    return {"general": {"minimum_score_movie": 60, "minimum_score": 90}}
                langs = bz_langs.get((params or {}).get("radarrid") or (params or {}).get("episodeid"))
                if langs is None:
                    raise RuntimeError("Bazarr : HTTP 500 Movie file not found")
                score = 65.0 if "radarrid" in (params or {}) else 95.0   # minimums : 60 / 90
                return {"data": [{"language": x, "forced": "False", "score": score} for x in langs]}
            try:
                bazarr.BAZARR_URL, bazarr.BAZARR_API_KEY = "http://bazarr:6767", "k"
                bazarr._get, bazarr._spawn = bz_get, later.append
                common.arr_api = lang_arr
                new_file["path"] = str(t / "a.mkv")           # audio fr, en ; sous-titres fr seuls
                # 1) Bazarr a des sous-titres anglais : attend la recherche, puis importé
                bz_langs = {1: ["en", "fr"]}
                sent.clear()
                save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
                try:
                    slim_import_result("abcd1234", str(t))
                    raise AssertionError("Bazarr cherche")
                except SlimUnverifiable as exc:
                    assert "Bazarr cherche" in str(exc)
                assert len(later) == 1 and not asked and slim_pending_hashes() == ["ABCD1234"]
                try:                                          # toujours en cours : pas relancée
                    slim_import_result("abcd1234", str(t))
                    raise AssertionError("en cours")
                except SlimUnverifiable:
                    pass
                assert len(later) == 1
                later.pop()()                                 # la recherche tourne
                assert asked == [("system/settings", None), ("providers/movies", {"radarrid": 1})]
                assert slim_import_result("abcd1234", str(t)) == "imported"
                assert ("post", "/api/v3/command") in sent and bazarr._jobs == {}
                hist = load_slim_history()
                assert hist["titles"]["movie:1"]["result"] == "imported"
                assert hist["titles"]["movie:1"]["bazarr_subs"] == ["en"]
                assert slim_overview(refresh=True)["gains"][-1]["key"] == "movie:1"
                assert "sous-titres en à venir par Bazarr" in hist["events"][0]["text"]
                # 2) Bazarr n'en a pas (sous le score, ou aucun) : écarté comme avant
                bz_langs = {1: ["fr"]}
                bazarr._spawn = lambda fn: fn()               # recherche immédiate
                sent.clear()
                save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
                assert slim_import_result("abcd1234", str(t)) == "rejected"
                assert ("post", "/api/v3/command") not in sent
                ttl = load_slim_history()["titles"]["movie:1"]
                assert "Bazarr n'a pas de sous-titres en" in ttl["reason"], ttl
                # 3) Bazarr en erreur : réessayé (attend), écarté au 3e échec
                bz_langs = {}
                save_slim_state({**load_slim_state(), "pending": {"ABCD1234": dict(entry)}})
                clock = [1000.0]
                for i in range(bazarr.TRIES - 1):
                    try:
                        bazarr.lookup("X", True, [1], now=clock[0])
                        raise AssertionError("réessai")
                    except bazarr.BazarrFailed:
                        raise
                    except AssertionError:
                        pass
                    assert bazarr.lookup("X", True, [1], now=clock[0] + 60) is None   # trop tôt
                    clock[0] += bazarr.RETRY_MINUTES * 60 + 1
                try:
                    bazarr.lookup("X", True, [1], now=clock[0])
                    raise AssertionError("abandon")
                except bazarr.BazarrFailed as exc:
                    assert "Movie file not found" in str(exc)
                bazarr._jobs["ABCD1234"] = dict(bazarr._jobs.pop("X"))
                assert slim_import_result("abcd1234", str(t)) == "rejected"
                assert "Bazarr injoignable" in load_slim_history()["titles"]["movie:1"]["reason"]
                assert bazarr._jobs == {}
                # 4) audio perdu : Bazarr n'y peut rien, pas interrogé
                asked.clear()
                lost_audio = [{"file": {}, "name": "a.mkv", "audio": {"de"}, "subs": {"en"},
                               "unreadable": ""}]
                assert slim_bazarr_subtitles("H", entry, lost_audio) == "a.mkv : sans audio de ni sous-titres en"
                assert not asked
                # 5) saison : chaque épisode doit en avoir
                season = {"key": "season:7:1", "kind": "season", "label": "Série S01", "id": 7,
                          "season": 1}
                ep = [{"file": {"episodeIds": [11, 12]}, "name": "e1-2.mkv", "audio": set(),
                       "subs": {"fr"}, "unreadable": ""},
                      {"file": {"episodeIds": [13]}, "name": "e3.mkv", "audio": set(),
                       "subs": {"fr"}, "unreadable": ""}]
                asked.clear()
                bz_langs = {11: ["fr"], 12: ["fr", "en"], 13: ["fr"]}
                assert slim_bazarr_subtitles("S1", season, ep) == ""
                assert [a for a in asked if a[0] == "providers/episodes"] == [
                    ("providers/episodes", {"episodeid": i}) for i in (11, 12, 13)]
                bazarr.forget("S1")
                bz_langs = {11: ["fr"], 12: ["en"], 13: ["fr"]}
                got = slim_bazarr_subtitles("S1", season, ep)
                assert got.endswith("Bazarr n'a pas de sous-titres fr pour 1 épisode(s)"), got
                bazarr.forget("S1")
                bazarr.min_score = lambda movie: 99.0                # trop faibles pour Bazarr
                bz_langs = {11: ["fr"], 12: ["fr"], 13: ["fr"]}
                got = slim_bazarr_subtitles("S1", season, ep)
                bazarr.min_score = bz_min
                assert got.endswith("Bazarr n'a pas de sous-titres fr pour 3 épisode(s)"), got
                bazarr.forget("S1")
                bz_langs = {11: ["fr"], 12: ["en"], 13: ["fr"]}
                got = slim_bazarr_subtitles("S1", season, ep)
                assert got.endswith("Bazarr n'a pas de sous-titres fr pour 1 épisode(s)"), got
                bazarr.forget("S1")
                # 6) sans Bazarr configuré : rien ne change
                bazarr.BAZARR_URL = ""
                assert slim_bazarr_subtitles("S1", season, ep) == "e1-2.mkv : sans sous-titres fr (et 1 autre(s) fichier(s))"
            finally:
                bazarr.BAZARR_URL, bazarr.BAZARR_API_KEY, bazarr._get, bazarr._spawn = bz_saved
                bazarr.min_score = bz_min
                bazarr._jobs.clear()
        finally:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api = lang_saved
            media.SLIM_SUBTITLES = saved_subs

    # --- dossiers non suivis : listés, rattachés un par un sur demande
    from . import unmanaged as um
    assert um.clean_folder_name("[YTS] Inception (2010) [1080p]") == ("Inception", 2010)
    assert um.clean_folder_name("1917.2019.2160p") == ("1917", 2019)
    assert um.clean_folder_name("Severance.S02.MULTi.2160p") == ("Severance", None)
    assert um.clean_folder_name("Harry Potter Integrale 8 Films") == ("Harry Potter", None)
    um_saved = (state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api)
    posted = []

    class Refused(Exception):
        def __init__(self):
            super().__init__("400 Client Error")
            self.response = type("R", (), {"status_code": 400,
                                           "json": lambda self: [{"errorMessage": "Path is already configured"}]})()

    def um_arr(target, method, path, **kw):
        p = kw.get("params") or {}
        if path == "/api/v3/rootfolder" and target[0] == "Radarr":
            return [{"path": "/media/MOVIES", "unmappedFolders": [
                {"name": "Inception (2010)", "path": "/media/MOVIES/Inception (2010)"},
                {"name": "Harry Potter Integrale 8 Films", "path": "/media/MOVIES/Harry Potter Integrale 8 Films"},
                {"name": ".@__thumb", "path": "/media/MOVIES/.@__thumb"}]}]
        if path == "/api/v3/rootfolder":
            return [{"path": "/media/SHOWS", "unmappedFolders": [
                {"name": "Severance", "path": "/media/SHOWS/Severance"}]}]
        if path == "/api/v3/manualimport":
            n = 8 if "Potter" in p["folder"] else 1
            return [{"path": f"{p['folder']}/f{i}.mkv", "relativePath": f"f{i}.mkv", "size": 9 * G}
                    for i in range(n)] + [{"path": f"{p['folder']}/sample.mkv", "size": 1}]
        if path == "/api/v3/movie/lookup":
            return [{"tmdbId": 27205, "title": "Inception", "year": 2010, "remotePoster": "https://p/i.jpg"},
                    {"tmdbId": 99, "title": "Inception 2", "year": 2030, "id": 4, "path": "/media/MOVIES/I2"}]
        if path == "/api/v3/movie/lookup/tmdb":
            return {"tmdbId": p["tmdbId"], "title": "Inception", "year": 2010,
                    **({"id": 4, "path": "/x"} if p["tmdbId"] == 99 else {})}
        if path in ("/api/v3/movie", "/api/v3/series") and method == "get":
            return [{"qualityProfileId": 7}, {"qualityProfileId": 7}, {"qualityProfileId": 1}]
        if path == "/api/v3/qualityprofile":
            return [{"id": 1, "name": "HD"}, {"id": 7, "name": "UHD MULTi"}]
        if path == "/api/v3/series/lookup":
            return [{"tvdbId": 371980, "title": "Severance", "year": 2022}]
        if path == "/api/v3/languageprofile":
            raise OSError("404")                        # Sonarr v4
        if method == "post":
            if kw["json"].get("path") == "/media/SHOWS/Severance" and posted and posted[-1][0] == "again":
                raise Refused()
            posted.append((path, kw["json"]))
            return {"id": 42, "title": kw["json"]["title"], "year": kw["json"].get("year")}
        return None
    with tempfile.TemporaryDirectory() as tmp:
        try:
            state.SLIM_STATE_FILE = Path(tmp) / "slim.json"
            common.RADARR, common.SONARR = ("Radarr", "http://r", "k"), ("Sonarr", "http://s", "k")
            common.arr_api = um_arr
            o = um.unmanaged_overview()
            assert [(i["kind"], i["name"], i["hidden"]) for i in o["items"]] == [
                ("movie", "Harry Potter Integrale 8 Films", False), ("movie", "Inception (2010)", False),
                ("series", "Severance", False)] and o["errors"] == {}        # pas les restes de NAS
            assert um.unmanaged_hide("/media/MOVIES/Inception (2010)", True) is True
            assert um.unmanaged_hide("/media/MOVIES/Inception (2010)", True) is False
            assert [i["hidden"] for i in um.unmanaged_overview()["items"]] == [False, True, False]
            assert um.unmanaged_hide("/media/MOVIES/Inception (2010)", False) is True
            for bad in (lambda: um.unmanaged_lookup("movie", "/etc"),               # pas un dossier listé
                        lambda: um.unmanaged_lookup("music", "/media/MOVIES/Inception (2010)"),
                        lambda: um.unmanaged_hide("relatif", True),
                        lambda: um.unmanaged_adopt("movie", "/media/MOVIES/Inception (2010)", "27205", 7),
                        lambda: um.unmanaged_adopt("movie", "/media/MOVIES/Inception (2010)", 27205, 3),
                        lambda: um.unmanaged_adopt("movie", "/media/MOVIES/Inception (2010)", 99, 7),
                        lambda: um.unmanaged_adopt("movie", "/media/MOVIES/Harry Potter Integrale 8 Films", 1, 7)):
                try:
                    bad()
                    raise AssertionError("refus attendu")
                except ValueError:
                    pass
            assert posted == []                                       # aucun refus n'a rien ajouté
            look = um.unmanaged_lookup("movie", "/media/MOVIES/Inception (2010)")
            assert look["adoptable"] and look["query"] == "Inception 2010" and look["profile"] == 7
            assert [f["name"] for f in look["files"]] == ["f0.mkv"]           # pas l'échantillon
            assert [(m["id"], m["in_library"]) for m in look["matches"]] == [(27205, False), (99, True)]
            hp = um.unmanaged_lookup("movie", "/media/MOVIES/Harry Potter Integrale 8 Films")
            assert not hp["adoptable"] and "8 fichiers" in hp["why"]
            assert um.unmanaged_lookup("series", "/media/SHOWS/Severance", "tvdb:371980")["query"] == "tvdb:371980"
            res = um.unmanaged_adopt("movie", "/media/MOVIES/Inception (2010)", 27205, 7)
            path, body = posted[-1]
            assert path == "/api/v3/movie" and res["label"] == "Inception (2010)"
            assert body["path"] == "/media/MOVIES/Inception (2010)" and body["rootFolderPath"] == "/media/MOVIES"
            assert body["monitored"] and body["qualityProfileId"] == 7 and "id" not in body
            assert body["addOptions"] == {"searchForMovie": False, "monitor": "movieOnly"}
            um.unmanaged_adopt("series", "/media/SHOWS/Severance", 371980, 1)
            path, body = posted[-1]
            assert path == "/api/v3/series" and body["path"] == "/media/SHOWS/Severance"
            assert body["addOptions"]["monitor"] == "existing" and not body["addOptions"]["searchForMissingEpisodes"]
            assert "languageProfileId" not in body
            ev = load_slim_history()["events"]
            assert [e["result"] for e in ev[:2]] == ["adopted", "adopted"] and ev[0]["label"] == "Severance"
            posted.append(("again", {}))
            try:
                um.unmanaged_adopt("series", "/media/SHOWS/Severance", 371980, 1)
                raise AssertionError("refus de Sonarr attendu")
            except ValueError as exc:
                assert "Sonarr refuse : Path is already configured" in str(exc)
            # par la page : mêmes protections que les autres réglages
            import urllib.request
            ui = slim_ui_server(0)
            threading.Thread(target=ui.serve_forever, daemon=True).start()

            def upost(route, body, origin=None):
                hdrs = {"Content-Type": "application/json", **({"Origin": origin} if origin else {})}
                req = urllib.request.Request(f"http://127.0.0.1:{ui.server_address[1]}{route}",
                                             data=json.dumps(body).encode(), method="POST", headers=hdrs)
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read() or b"{}")
            code, look = upost("/api/unmanaged/lookup", {"kind": "movie", "path": "/media/MOVIES/Inception (2010)"})
            assert code == 200 and look["matches"][0]["title"] == "Inception"
            assert upost("/api/unmanaged/lookup", {"kind": "movie", "path": "/etc"})[0] == 400
            assert upost("/api/unmanaged/hide", {"path": "/media/SHOWS/Severance", "hidden": True}) == \
                (200, {"changed": True})
            assert upost("/api/unmanaged/adopt", {"kind": "movie", "path": "/media/MOVIES/Inception (2010)",
                                                  "id": 27205, "profile": 7},
                         origin="http://evil.example")[0] == 403
            ui.shutdown()
            ui.server_close()
        finally:
            state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api = um_saved

    # doublons : un dossier non suivi dont l'id est déjà dans Radarr/Sonarr
    assert um.folder_id("movie", "Astérix - Le Domaine des dieux (2014) [tmdbid-170522]") == 170522
    assert um.folder_id("movie", "Dune {tmdb-438631}") == 438631 and um.folder_id("movie", "Dune (2021)") is None
    assert um.folder_id("series", "Severance [tvdbid-371980]") == 371980
    dup_calls = []
    lib = {170522: {"id": 9, "tmdbId": 170522, "title": "Astérix : Le Domaine des dieux", "year": 2014,
                    "path": "/media/MOVIES/Asterix Le Domaine des dieux (2014) [tmdbid-170522]",
                    "hasFile": True, "sizeOnDisk": 8 * G, "qualityProfileId": 7},
           550: {"id": 11, "tmdbId": 550, "title": "Fight Club", "year": 1999,
                 "path": "/media/MOVIES/Fight Club (1999)", "hasFile": False, "qualityProfileId": 7}}

    def dup_arr(target, method, path, **kw):
        p = kw.get("params") or {}
        dup_calls.append((method, path, p, kw.get("json")))
        if path == "/api/v3/rootfolder" and target[0] == "Radarr":
            return [{"path": "/media/MOVIES", "unmappedFolders": [
                {"name": n, "path": "/media/MOVIES/" + n} for n in (
                    "Astérix - Le Domaine des dieux (2014) [tmdbid-170522]",
                    "Fight Club (1999) [tmdbid-550]", "Inconnu (2001)")]}]
        if path == "/api/v3/rootfolder":
            return [{"path": "/media/SHOWS", "unmappedFolders": [
                {"name": "Severance [tvdbid-371980]", "path": "/media/SHOWS/Severance [tvdbid-371980]"}]}]
        if path == "/api/v3/movie" and method == "get":
            return list(lib.values())
        if path == "/api/v3/series":
            return [{"id": 3, "tvdbId": 371980, "title": "Severance", "path": "/media/SHOWS/Severance",
                     "statistics": {"episodeFileCount": 19, "sizeOnDisk": 90 * G}}]
        if path.startswith("/api/v3/movie/") and method == "get" and path[14:].isdigit():
            return next((dict(m) for m in lib.values() if m["id"] == int(path[14:])), None)
        if path == "/api/v3/manualimport":
            return [{"path": p["folder"] + "/f.mkv", "relativePath": "f.mkv", "size": 4 * G}]
        if path == "/api/v3/movie/lookup":
            return [{k: v for k, v in lib[int(p["term"][5:])].items() if k != "id"}] \
                if p["term"].startswith("tmdb:") else []
        if path == "/api/v3/movie/lookup/tmdb":
            return dict(lib[p["tmdbId"]])
        if path == "/api/v3/qualityprofile":
            return [{"id": 7, "name": "UHD"}]
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        try:
            state.SLIM_STATE_FILE = Path(tmp) / "slim.json"
            common.RADARR, common.SONARR = ("Radarr", "http://r", "k"), ("Sonarr", "http://s", "k")
            common.arr_api = dup_arr
            items = {i["name"]: i for i in um.unmanaged_overview()["items"]}
            d = items["Astérix - Le Domaine des dieux (2014) [tmdbid-170522]"]["duplicate"]
            assert d["has_file"] and d["size"] == 8 * G and d["path"].endswith("Asterix Le Domaine des dieux (2014) [tmdbid-170522]")
            assert items["Fight Club (1999) [tmdbid-550]"]["duplicate"]["has_file"] is False
            assert items["Inconnu (2001)"]["duplicate"] is None
            assert items["Severance [tvdbid-371980]"]["duplicate"]["has_file"]
            look = um.unmanaged_lookup("movie", "/media/MOVIES/Astérix - Le Domaine des dieux (2014) [tmdbid-170522]")
            assert look["query"] == "tmdb:170522" and look["duplicate"]["has_file"]
            m = look["matches"][0]          # dans la bibliothèque : par l'id, même sans « id » dans la réponse
            assert m["in_library"] and m["has_file"] and not m["relink"]
            try:
                um.unmanaged_adopt("movie", "/media/MOVIES/Astérix - Le Domaine des dieux (2014) [tmdbid-170522]",
                                   170522, 7)
                raise AssertionError("doublon refusé attendu")
            except ValueError as exc:
                assert "doublon" in str(exc)
            assert not [c for c in dup_calls if c[0] in ("put", "post")]
            fc = um.unmanaged_lookup("movie", "/media/MOVIES/Fight Club (1999) [tmdbid-550]")["matches"][0]
            assert fc["in_library"] and fc["relink"]
            res = um.unmanaged_adopt("movie", "/media/MOVIES/Fight Club (1999) [tmdbid-550]", 550, 7)
            writes = [c for c in dup_calls if c[0] in ("put", "post")]
            assert writes[0][:3] == ("put", "/api/v3/movie/11", {"moveFiles": "false"})
            assert writes[0][3]["path"] == "/media/MOVIES/Fight Club (1999) [tmdbid-550]"
            assert writes[0][3]["id"] == 11 and writes[0][3]["rootFolderPath"] == "/media/MOVIES"
            assert writes[1][3] == {"name": "RescanMovie", "movieId": 11} and len(writes) == 2
            assert res == {"label": "Fight Club (1999)", "app": "Radarr", "id": 11}
            assert load_slim_history()["events"][0]["result"] == "adopted"
        finally:
            state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api = um_saved

    # --- recherche à la main : les releases trouvées, l'une prise sur demande
    from . import manual
    from .rules import slim_search_rows
    from .engine import slim_set_subtitles
    assert manual.parse_key("movie:12") == ("movie", 12, None)
    assert manual.parse_key("season:3:1") == ("season", 3, 1)
    for bad in ("movie:", "series:3", "season:3", "movie:1/../x", None, 5):
        try:
            manual.parse_key(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    big = rel("plus gros", 25, 4400, full, rej=[same])
    rows = slim_search_rows(seen + [big], film, rejected=["faible"])
    by = {r["title"]: r for r in rows}
    assert rows[0]["title"] == "leger" and by["leger"]["auto"] and by["leger"]["pickable"]
    assert by["trop gros"]["pickable"] and by["trop gros"]["step"] == "pas assez légère"
    assert by["trop gros"]["match"] and not by["1080p"]["match"]
    assert not by["1080p"]["pickable"] and by["1080p"]["step"] == "résolution plus basse"
    assert not by["VO"]["pickable"] and by["VO"]["step"] == "contenu perdu"  # pas au même contenu
    assert not by["petit"]["pickable"] and by["petit"]["why"] == "Size too small"
    assert not by["plus gros"]["pickable"] and by["plus gros"]["why"]
    assert by["faible"]["rejected_before"] and by["faible"]["pickable"]  # reproposée
    assert [r["pickable"] for r in rows] == sorted((r["pickable"] for r in rows), reverse=True)
    assert slim_search_rows(seen, []) == []
    ep_rows = slim_search_rows([rel("episode", 1, 4300, full, rej=[same], season=3)], eps, season=3)
    assert not ep_rows[0]["pickable"]                               # pas un pack de la saison
    man_saved = (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR,
                 common.arr_api, media.SLIM_SUBTITLES)
    man_calls = []
    releases = [dict(r, infoHash="hash" + r["title"].replace(" ", "")) for r in seen]

    def man_arr(target, method, path, **kw):
        man_calls.append((method, path, kw.get("params"), kw.get("json")))
        if path == "/api/v3/movie/1":
            return {"id": 1, "title": "Lourd", "year": 2020, "titleSlug": "lourd",
                    "originalLanguage": {"id": 1, "name": "English"}}
        if path == "/api/v3/movie/2":
            return {"id": 2, "title": "Vide", "year": 2021}
        if path == "/api/v3/movie/3":
            return {"id": 3, "title": "Remis", "year": 2019, "monitored": True, "hasFile": True,
                    "runtime": 120, "movieFile": {"size": 20 * G, "quality": {"quality": {"resolution": 2160}}}}
        if path == "/api/v3/movie/4":
            return {"id": 4, "title": "Ignoré", "year": 2018, "monitored": False}
        if path == "/api/v3/qualitydefinition":
            return [{"quality": {"resolution": 2160}, "minSize": 15}]
        if path == "/api/v3/moviefile":
            return film if kw["params"]["movieId"] == 1 else []
        if path == "/api/v3/release" and method == "get":
            return releases
        return None
    with tempfile.TemporaryDirectory() as tmp:
        try:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE = True, Path(tmp) / "slim.json"
            common.RADARR, common.SONARR, common.arr_api = ("Radarr", "http://r", "k"), ("Sonarr", "", ""), man_arr
            save_slim_state({"checked": {}, "pending": {}, "next": "movie", "failed": {},
                             "rejected": {"movie:1": ["faible"]}})
            import urllib.request
            server = slim_ui_server(0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_address[1]}"

            def call(route, body=None, origin=None):
                hdrs = {"Content-Type": "application/json"}
                hdrs.update({"Origin": origin} if origin else {})
                req = urllib.request.Request(base + route, headers=hdrs,
                                             data=None if body is None else json.dumps(body).encode(),
                                             method="GET" if body is None else "POST")
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read() or b"{}")

            def searched(key):
                for _ in range(200):
                    code, got = call("/api/search?key=" + key)
                    if got.get("state") not in ("running",):
                        return code, got
                    time.sleep(0.02)
                raise AssertionError("recherche sans fin")
            assert call("/api/search?key=movie:1") == (200, {"key": "movie:1", "state": "none"})
            assert call("/api/search?key=x")[0] == 400
            code, got = call("/api/details?key=movie:1")
            assert code == 200 and got["label"] == "Lourd (2020)" and got["app"] == "Radarr"
            assert got["facts"][0] and got["episodes"] == []
            assert call("/api/details?key=movie:2:1")[0] == 400
            assert "configuré" in call("/api/details?key=season:1:1")[1]["error"]    # pas de Sonarr ici
            assert call("/api/grab", {"key": "movie:1", "guid": "leger"})[0] == 400   # pas cherché
            code, got = call("/api/search", {"key": "movie:1"})
            assert code == 200 and got["state"] in ("running", "done")
            code, got = searched("movie:1")
            assert got["state"] == "done" and got["label"] == "Lourd (2020)" and got["seen"] == 6
            assert got["before"] == 20 * G and got["rows"][0]["title"] == "leger"
            assert not any(k.startswith("_") for k in got)                # rien d'interne
            assert call("/api/grab", {"key": "movie:1", "guid": "petit"})[0] == 400   # pas proposable
            assert call("/api/grab", {"key": "movie:1", "guid": "absente"})[0] == 400
            assert call("/api/grab", {"key": "movie:1", "guid": "faible"},
                        origin="http://evil.example")[0] == 403              # CSRF
            code, got = call("/api/grab", {"key": "movie:1", "guid": "faible"})
            assert code == 200 and got["title"] == "faible" and got["tracked"], got
            assert ("post", "/api/v3/release", None, {"guid": "faible", "indexerId": 1}) in man_calls
            st = load_slim_state()
            assert st["pending"]["HASHFAIBLE"]["key"] == "movie:1" and st["pending"]["HASHFAIBLE"]["title"] == "faible"
            # profil illisible : VF gardée ; la VO vient de Radarr
            assert st["pending"]["HASHFAIBLE"]["keep_vf"] is True
            assert st["pending"]["HASHFAIBLE"]["original"] == "en"
            from .engine import _slim_title_releases
            common.arr_api = lambda target, method, path, **kw: (
                {"formatItems": [{"name": "Language: Original + French", "score": 50}]}
                if path == "/api/v3/qualityprofile/5" else [])
            vo_item = {"id": 9, "qualityProfileId": 5, "originalLanguage": {"id": 21, "name": "Korean"}}
            assert _slim_title_releases(common.RADARR, "movie", vo_item, None)[4] == {
                "id": 9, "had": [], "keep_vf": False, "original": "ko"}                 # profil VO
            assert _slim_title_releases(common.RADARR, "season", vo_item, 2)[4] == {
                "id": 9, "season": 2, "had": [], "keep_vf": False, "original": "ko"}
            common.arr_api = man_arr
            assert st["rejected"]["movie:1"] == [] and "movie:1" in st["checked"]
            t1 = load_slim_history()["titles"]["movie:1"]
            assert t1["result"] == "grabbed" and t1["by_hand"] and t1["release"] == "faible"
            assert call("/api/grab", {"key": "movie:1", "guid": "leger"})[0] == 400  # déjà pris
            call("/api/search", {"key": "movie:1"})
            searched("movie:1")
            code, got = call("/api/grab", {"key": "movie:1", "guid": "leger"})
            assert code == 400 and "attente" in got["error"]                 # un à la fois
            call("/api/search", {"key": "movie:2"})
            code, got = searched("movie:2")
            assert got["state"] == "error" and "aucun fichier" in got["error"]
            # remis en tête de file à la main, avec ou sans ses releases écartées
            with state._SLIM_LOCK:
                st = load_slim_state()
                st["checked"]["movie:3"], st["failed"]["movie:3"] = time.time(), time.time()
                st["rejected"]["movie:3"] = ["dodo", "autre"]
                save_slim_state(st)
            assert call("/api/requeue", {"key": "movie:3"}, origin="http://evil.example")[0] == 403
            code, got = call("/api/requeue", {"key": "movie:1"})
            assert code == 400 and "attente" in got["error"]                 # en cours de remplacement
            # abandonné à la main : la place se libère
            waiting = load_slim_state()["pending"]
            assert call("/api/abandon", {"key": "movie:1"}, origin="http://evil.example")[0] == 403
            assert call("/api/abandon", {"key": "movie:3"})[0] == 400 and call("/api/abandon", {"key": 3})[0] == 400
            assert load_slim_state()["pending"] == waiting
            code, got = call("/api/abandon", {"key": "movie:1"})
            assert code == 200 and got["key"] == "movie:1", got
            assert not any(p["key"] == "movie:1" for p in load_slim_state()["pending"].values())
            assert load_slim_history()["titles"]["movie:1"]["result"] == "lost"
            assert call("/api/abandon", {"key": "movie:1"})[0] == 400
            code, got = call("/api/requeue", {"key": "movie:4"})
            assert code == 400 and "non surveillé" in got["error"]           # ne serait pas vérifié
            assert call("/api/requeue", {"key": "movie:3", "retry_rejected": "oui"})[0] == 400
            assert call("/api/requeue", {"key": "series:3"})[0] == 400
            st = load_slim_state()
            assert "movie:3" in st["checked"] and "soon" not in st          # refusé : rien changé
            code, got = call("/api/requeue", {"key": "movie:3"})
            assert code == 200 and got == {"key": "movie:3", "label": "Remis (2019)", "forgot": 0}, got
            st = load_slim_state()
            assert "movie:3" not in st["checked"] and "movie:3" not in st["failed"]
            assert "movie:3" in st["soon"] and st["rejected"]["movie:3"] == ["dodo", "autre"]
            first = st["soon"]["movie:3"]
            code, got = call("/api/requeue", {"key": "movie:3", "retry_rejected": True})
            assert code == 200 and got["forgot"] == 2
            st = load_slim_state()
            assert "movie:3" not in st["rejected"] and st["soon"]["movie:3"] == first  # place gardée
            assert "remis en tête" in load_slim_history()["events"][0]["text"]
            # sous-titres exigés réglables depuis la page, avec le rythme dans le même fichier
            assert call("/api/settings", {"interval_min": 20})[0] == 200
            code, got = call("/api/settings", {"subtitle_languages": "French"})
            assert code == 200 and got["subtitle_languages"] == "fr" and media.SLIM_SUBTITLES == "fr"
            assert json.loads(_slim_settings_file().read_text()) == {"interval_min": 20, "subtitle_languages": "fr"}
            o = slim_overview(refresh=True)["settings"]
            assert o["subtitles"] == "fr" and o["subtitles_overridden"] and o["interval_overridden"]
            for bad in ({"subtitle_languages": "klingonish"}, {"subtitle_languages": 3},
                        {"interval_min": 20, "subtitle_languages": "klingonish"},
                        {"interval_min": 2, "subtitle_languages": "*"}):
                assert call("/api/settings", bad)[0] == 400, bad
            assert media.SLIM_SUBTITLES == "fr" and state.SLIM_INTERVAL == 1200   # rien changé
            assert call("/api/settings", {"subtitle_languages": ""})[1]["subtitle_languages"] == ""
            media.SLIM_SUBTITLES = "*"
            slim_settings_load()                                        # redémarrage : gardé
            assert media.SLIM_SUBTITLES == "" and state.SLIM_INTERVAL == 1200
            assert "sous-titres jamais exigés" in load_slim_history()["events"][0]["text"]
            assert call("/api/settings", {"subtitle_languages": None})[0] == 200   # .env
            assert media.SLIM_SUBTITLES == media.SLIM_SUBTITLES_ENV
            assert json.loads(_slim_settings_file().read_text()) == {"interval_min": 20}
            slim_set_subtitles("*")
            assert media.SLIM_SUBTITLES == "*"
            assert call("/api/settings", {"interval_min": None, "subtitle_languages": None})[0] == 200
            assert not _slim_settings_file().exists() and state.SLIM_INTERVAL == SLIM_INTERVAL_ENV
            # taille maximale (en % de l'actuelle) réglable depuis la page et l'appli
            for bad in (10, 95, 55.5, "50", True, None):
                code, _ = call("/api/settings", {"ratio_pct": bad})
                assert code == (200 if bad is None else 400), bad
            assert state.SLIM_RATIO == state.SLIM_RATIO_ENV and not _slim_settings_file().exists()
            code, got = call("/api/settings", {"ratio_pct": 50})
            assert code == 200 and got["ratio"] == 0.5 and state.SLIM_RATIO == 0.5
            o = slim_overview(refresh=True)["settings"]
            assert o["ratio"] == 0.5 and o["ratio_overridden"] and o["ratio_env"] == state.SLIM_RATIO_ENV
            assert o["ratio_bounds"] == [20, 90]
            assert slim_search_rows([rel("moitie", 11, 4300, full, rej=[same])], film)[0]["step"] \
                == "pas assez légère"                                     # 55 % > 50 %
            state.SLIM_RATIO = 0.6
            slim_settings_load()                                        # redémarrage : gardé
            assert state.SLIM_RATIO == 0.5
            assert "taille maximale : 50 %" in load_slim_history()["events"][0]["text"]
            assert call("/api/settings", {"ratio_pct": None})[0] == 200
            assert state.SLIM_RATIO == state.SLIM_RATIO_ENV and not _slim_settings_file().exists()
            # remplacements en parallèle au plus, réglables depuis la page et l'appli
            for bad in (0, 11, 2.5, "4", True, {"x": 1}):
                code, _ = call("/api/settings", {"max_pending": bad})
                assert code == 400, bad
            code, _ = call("/api/settings", {"max_pending": 5, "ratio_pct": 10})
            assert code == 400 and state.SLIM_MAX_PENDING == state.SLIM_MAX_PENDING_ENV   # tout ou rien
            assert not _slim_settings_file().exists()
            code, got = call("/api/settings", {"max_pending": 6})
            assert code == 200 and got["max_pending"] == 6 and state.SLIM_MAX_PENDING == 6
            o = slim_overview(refresh=True)["settings"]
            assert o["max_pending"] == 6 and o["max_pending_overridden"]
            assert o["max_pending_env"] == state.SLIM_MAX_PENDING_ENV and o["max_pending_bounds"] == [1, 10]
            assert json.loads(_slim_settings_file().read_text()) == {"max_pending": 6}
            state.SLIM_MAX_PENDING = 3
            slim_settings_load()                                        # redémarrage : gardé
            assert state.SLIM_MAX_PENDING == 6
            assert "remplacements en parallèle : 6 au plus" in load_slim_history()["events"][0]["text"]
            _slim_settings_file().write_text('{"max_pending": 99}')     # fichier abîmé : le .env
            slim_settings_load()
            assert state.SLIM_MAX_PENDING == state.SLIM_MAX_PENDING_ENV
            _slim_settings_file().write_text('{"max_pending": 6}')
            slim_settings_load()
            assert call("/api/settings", {"max_pending": None})[0] == 200
            assert state.SLIM_MAX_PENDING == state.SLIM_MAX_PENDING_ENV and not _slim_settings_file().exists()
            assert not slim_overview(refresh=True)["settings"]["max_pending_overridden"]
            server.shutdown()
            server.server_close()
        finally:
            (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR,
             common.arr_api, media.SLIM_SUBTITLES) = man_saved
            state.SLIM_RATIO = state.SLIM_RATIO_ENV
            state.SLIM_MAX_PENDING = state.SLIM_MAX_PENDING_ENV
            state._slim_ui_cache.clear()

    _test_long_cuts(rel, film, full, same, G)
    _test_details(G)
    _test_public_url()
    _test_pause_and_tick()
    _test_space(G)
    _test_ignore_tag(G)
    _test_gains(G)
    _test_title_history(G)
    _test_overtaken(G)
    print("selftest OK")


def _test_ignore_tag(G) -> None:
    """Étiquette Radarr/Sonarr : ni vérifié, ni remis en file, ni version longue signalée."""
    import tempfile
    from . import engine, longcuts, manual

    saved = (state.SLIM_STATE_FILE, state.SLIM_IGNORE_TAGS, common.RADARR, common.SONARR, common.arr_api,
             state.SLIM_ENABLED, state._slim_last, state.SLIM_STOPPED, state.SLIM_LOW_SPACE, state._slim_thread)

    def movie(i, tags):
        return {"id": i, "title": f"Film {i}", "year": 2020, "monitored": True, "hasFile": True, "runtime": 100, "tags": tags,
                "movieFile": {"id": i, "size": 60 * G, "customFormats": [], "mediaInfo": {"runTime": "1:40:00"},
                              "quality": {"quality": {"resolution": 2160}}}}
    movies, down, asked = [movie(1, [7]), movie(2, [3])], [], []

    def arr(target, method, path, **k):
        asked.append((method, path))
        if path == "/api/v3/tag":
            if down:
                raise RuntimeError("étiquettes illisibles")
            return [{"id": 3, "label": "autre"}, {"id": 7, "label": "delest-ignore"}]
        if path == "/api/v3/qualitydefinition":
            return [{"minSize": 20, "quality": {"resolution": 2160}}]
        if path == "/api/v3/movie":
            return movies
        if path.startswith("/api/v3/movie/"):
            return movies[int(path.rsplit("/", 1)[1]) - 1]
        return []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            state.SLIM_STATE_FILE = Path(tmp) / "slim_state.json"
            state.SLIM_IGNORE_TAGS, state.SLIM_LOW_SPACE = ["delest-ignore"], 0
            common.RADARR, common.SONARR, common.arr_api = ("Radarr", "http://r", "k"), ("Sonarr", "", ""), arr
            state.SLIM_ENABLED, state.SLIM_STOPPED, state._slim_thread = True, None, None
            o = slim_overview(refresh=True)
            rows = {r["key"]: r for r in o["rows"]}
            assert rows["movie:1"]["reason"] == "exclu par étiquette (delest-ignore)" and not rows["movie:1"]["hand_excluded"]
            assert rows["movie:1"]["status"] == "excluded" and rows["movie:2"]["status"] == "candidate"
            assert o["long"]["total"] == 1
            tags = engine.slim_ignored_tags(common.RADARR)
            assert tags == {7: "delest-ignore"}
            assert not longcuts.long_wanted(movies[0], {"ignored_tags": tags}, {}) and longcuts.long_wanted(movies[1], {"ignored_tags": tags}, {})
            season = {"seasonNumber": 1, "monitored": True}
            assert slim_season_status({"id": 1, "tags": [7]}, season, {"pending": {}, "checked": {}, "ignored_tags": tags},
                                      {2160: 1}, 0)[1] == "exclu par étiquette (delest-ignore)"
            try:
                manual.requeue("movie:1")
                raise AssertionError("étiqueté")
            except ValueError as exc:
                assert "étiquette" in str(exc)
            # étiquettes illisibles : rien n'est cherché, la page le dit
            down.append(1)
            asked.clear()
            state._slim_last = 0
            try:
                slim_tick()
                raise AssertionError("sans étiquettes")
            except RuntimeError:
                pass
            assert ("get", "/api/v3/release") not in asked and load_slim_state()["checked"] == {}
            assert "illisibles" in slim_overview(refresh=True)["status"]["errors"]["Radarr"]
            state.SLIM_IGNORE_TAGS = []                                 # désactivé : pas même demandées
            asked.clear()
            assert slim_overview(refresh=True)["rows"][0]["status"] == "candidate" and ("get", "/api/v3/tag") not in asked
    finally:
        (state.SLIM_STATE_FILE, state.SLIM_IGNORE_TAGS, common.RADARR, common.SONARR, common.arr_api, state.SLIM_ENABLED,
         state._slim_last, state.SLIM_STOPPED, state.SLIM_LOW_SPACE, state._slim_thread) = saved
        state._slim_ui_cache.clear()


def _test_space(G) -> None:
    """Disques, place encore à gagner, effet d'une autre taille maximale, file par taille."""
    from . import space
    from .rules import SLIM_STAGES, slim_queue_order

    assert "légère" in SLIM_STAGES[space.TOO_HEAVY]
    found = [{"path": "/films", "free": 400 * G}, {"path": "/autre", "free": 900 * G},
             {"path": "/series", "free": 400 * G + 5e6}]
    assert space.merge_disks(found) == [{"free": 400 * G, "paths": ["/films", "/series"]},
                                        {"free": 900 * G, "paths": ["/autre"]}]
    saved = (state.SLIM_LOW_SPACE, common.arr_api, state.SLIM_RATIO)
    try:
        radarr = ("Radarr", "http://r", "k")
        state.SLIM_LOW_SPACE = 100 * G
        assert not space.is_low(found) and space.is_low([{"free": 99 * G}]) and not space.is_low([])
        common.arr_api = lambda *a, **k: [{"path": "/films", "freeSpace": 50 * G, "accessible": True},
                                          {"path": "/mort", "freeSpace": 0, "accessible": False}, {"path": "/?"}]
        assert space.roots(radarr) == [{"path": "/films", "free": 50 * G}] and space.low_space(radarr)
        assert space.roots(("Sonarr", "", "")) == []

        def down(*a, **k):
            raise RuntimeError("injoignable")
        common.arr_api = down
        assert not space.low_space(radarr)                    # illisible : ordre habituel
        state.SLIM_LOW_SPACE = 0
        assert not space.is_low([{"free": 0}])
        assert slim_queue_order("a", 2, {}, 5) > slim_queue_order("b", 3, {}, 1)
        assert slim_queue_order("a", 2, {"by_size": True}, 5) < slim_queue_order("b", 3, {"by_size": True}, 1)
        # 4 titres allégés de moitié sur 16 vérifiés : un huitième de la taille des titres jamais vus
        gains = [{"key": f"movie:{i}", "before": 40 * G, "after": 20 * G} for i in range(4)]
        gains.append({"key": "movie:99", "before": 20 * G, "after": 40 * G, "long": ["extended"]})
        checked = {f"movie:{i}": 1 for i in range(16)}
        rows = [{"key": "movie:50", "status": "candidate", "size": 80 * G, "weight": 2.0},
                {"key": "movie:3", "status": "candidate", "size": 500 * G, "weight": 1.7},      # déjà vu
                {"key": "movie:51", "status": "excluded", "size": 900 * G, "weight": 1.45},     # déjà léger
                {"key": "movie:52", "status": "excluded", "size": 9 * G, "weight": 9.0, "hand_excluded": True}]
        assert space.potential(rows, {}, gains, checked) == {"bytes": 10 * G, "titles": 1, "lightened": 4, "tried": 16}
        assert space.potential(rows, {}, gains[:2], checked) is None      # trop peu pour estimer
        state.SLIM_RATIO = 0.6

        def seen(*closest):
            return {"result": "nothing", "explain": {"size": 100 * G, "score": 2000, "closest": [
                {"stage": s, "size": z * G, "score": sc} for s, z, sc in closest]}}
        near = {"a": seen((6, 68, 2000), (6, 64, 1900)), "b": seen((6, 75, 100)), "c": seen((4, 30, 2000)),
                "d": {"result": "failed"}, "e": seen()}
        by = {p["pct"]: p for p in space.ratio_preview(rows, near)}
        assert (by[60]["queue"], by[60]["near"]) == (2, 0) and by[50]["queue"] == 1 and by[70]["queue"] == 3
        assert (by[65]["near"], by[65]["near_bytes"]) == (1, 36 * G) and by[90]["near"] == 1    # b : score trop bas
        state.SLIM_RATIO = 0.63
        assert 63 in {p["pct"] for p in space.ratio_preview([], {})}
    finally:
        state.SLIM_LOW_SPACE, common.arr_api, state.SLIM_RATIO = saved


def _test_pause_and_tick() -> None:
    """Pause, vérification sur demande, numéro de version de la page."""
    import tempfile
    import urllib.error
    import urllib.request
    from . import engine

    saved = (state.SLIM_STATE_FILE, state.SLIM_ENABLED, state._slim_last, state._slim_thread, state.SLIM_STOPPED,
             engine.slim_tick, common.RADARR, common.SONARR, state.SLIM_LONG_SCAN)
    ran, go = [], threading.Event()

    def refused(call, word):
        try:
            call()
        except ValueError as exc:
            assert word in str(exc), exc
            return
        raise AssertionError(word)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            state.SLIM_STATE_FILE = Path(tmp) / "slim_state.json"
            common.RADARR, common.SONARR = ("Radarr", "", ""), ("Sonarr", "", "")
            state.SLIM_ENABLED, state._slim_thread, state.SLIM_STOPPED = True, None, None

            def tick():
                state._slim_last = time.time()
                ran.append(1)
                go.wait(5)
            engine.slim_tick = tick
            now = time.time()
            state._slim_last = now - 30
            refused(engine.slim_tick_now, "réessaie dans")               # les indexeurs viennent de servir
            state._slim_last = now - 200
            before = state.slim_version()
            assert engine.slim_tick_now() == {"started": True}
            refused(engine.slim_tick_now, "déjà en cours")
            slim_start()                                                 # la boucle, au même moment
            assert before != state.slim_version()                        # la page le voit
            go.set()
            state._slim_thread.join(5)
            assert len(ran) == 1
            state._slim_last = now - 1e6
            save_slim_state({**load_slim_state(), "pending": {str(i): {"key": f"movie:{i}"} for i in range(state.SLIM_MAX_PENDING)}})
            refused(engine.slim_tick_now, "maximum")
            save_slim_state({**load_slim_state(), "pending": {}})
            # en pause : ni la boucle ni la demande ; gardée au redémarrage, notée au journal
            engine.slim_set_stopped(True)
            slim_start()
            refused(engine.slim_tick_now, "pause")
            assert len(ran) == 1 and slim_overview()["status"]["stopped_at"]
            state.SLIM_STOPPED = None
            slim_settings_load()
            assert state.SLIM_STOPPED and "pause" in load_slim_history()["events"][0]["text"]
            engine.slim_set_stopped(True)                                # déjà en pause : rien de plus
            assert len(load_slim_history()["events"]) == 1
            # la même chose par la page
            server = slim_ui_server(0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_address[1]}"

            def call(path, body=None):
                req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=5) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read())
            assert call("/api/tick", {"now": True}) == (400, {"error": "Délest est en pause"})
            assert call("/api/pause", {"paused": "oui"})[0] == 400
            v = call("/api/version")[1]["version"]
            assert v == call("/api/slim")[1]["version"] == call("/api/version")[1]["version"]
            assert call("/api/pause", {"paused": False}) == (200, {"paused": False})
            assert call("/api/slim")[1]["status"]["stopped_at"] is None and call("/api/version")[1]["version"] != v
            assert not _slim_settings_file().exists()
            assert call("/api/tick", {"now": True}) == (200, {"started": True})
            state._slim_thread.join(5)
            assert len(ran) == 2
            server.shutdown()
            server.server_close()
            state.SLIM_ENABLED = False
            refused(engine.slim_tick_now, "coupé")
    finally:
        (state.SLIM_STATE_FILE, state.SLIM_ENABLED, state._slim_last, state._slim_thread, state.SLIM_STOPPED,
         engine.slim_tick, common.RADARR, common.SONARR, state.SLIM_LONG_SCAN) = saved
        state._slim_ui_cache.clear()


def _test_public_url() -> None:
    """L'adresse publique d'une app : http(s) seulement, sans barre finale."""
    import os

    try:
        for value, want in (("https://radarr.exemple/ ", "https://radarr.exemple"), ("", ""),
                            ("javascript:alert(1)", ""), ("radarr.exemple", "")):
            os.environ["DELEST_TEST_URL"] = value
            assert common.public_url("DELEST_TEST_URL") == want, value
    finally:
        os.environ.pop("DELEST_TEST_URL", None)
    assert set(slim_overview(refresh=True)["links"]) == {"movie", "season"}


def _test_gains(G) -> None:
    """Le registre des gains : rien n'y disparaît, l'ancien historique est repris."""
    import tempfile

    saved = state.SLIM_STATE_FILE
    try:
        with tempfile.TemporaryDirectory() as tmp:
            state.SLIM_STATE_FILE = Path(tmp) / "slim_state.json"
            rec = state.slim_record
            # avant le registre : m1 revu depuis (journal seul), m2 encore « importé », m3 en version longue
            old = {"titles": {"movie:1": {"result": "nothing", "before": 30 * G, "label": "Un"},
                              "movie:2": {"result": "imported", "at": 200.0, "before": 50 * G, "after": 20 * G, "label": "Deux"}},
                   "events": [{"at": 300, "key": "movie:3", "label": "Trois", "result": "imported",
                               "text": "importé, remplace l'ancien fichier (20.0 Go -> 30.0 Go)"},
                              {"at": 200.2, "key": "movie:2", "label": "Deux", "result": "imported",
                               "text": "importé, remplace l'ancien fichier (50.0 Go -> 20.0 Go)"},
                              {"at": 100, "key": "movie:1", "label": "Un", "result": "imported",
                               "text": "importé, remplace l'ancien fichier (1.5 To -> 30.0 Go) ; sous-titres"},
                              {"at": 90, "key": "movie:4", "label": "Quatre", "result": "imported", "text": "importé"}]}
            state._slim_history_file().write_text(json.dumps(old))
            g = state.slim_gains()
            assert [x["key"] for x in g] == ["movie:1", "movie:2", "movie:3"]
            assert g[0]["before"] == 1.5 * 1024 * G and g[0]["after"] == 30 * G and g[2]["long"]
            assert not state._slim_gains_file().exists()                # la lecture n'écrit rien
            state.slim_gains_init()
            assert len(json.loads(state._slim_gains_file().read_text())) == 3
            # importé, puis revu « rien de plus léger » : le gain reste ; ré-allégé : deux lignes
            rec("movie:5", {"at": 400, "result": "grabbed", "label": "Cinq", "before": 80 * G, "after": 30 * G})
            assert len(state.slim_gains()) == 3
            rec("movie:5", {"at": 500, "result": "imported", "label": "Cinq"})
            rec("movie:5", {"at": 900, "result": "nothing", "label": "Cinq", "before": 30 * G, "after": None})
            assert state.slim_gains()[-1] == {"key": "movie:5", "label": "Cinq", "at": 500, "before": 80 * G, "after": 30 * G}
            rec("movie:5", {"at": 950, "result": "imported", "label": "Cinq", "before": 30 * G, "after": 10 * G})
            assert [x["at"] for x in state.slim_gains()][-2:] == [500, 950]
            # illisible : jamais écrasé, l'historique répond
            state._slim_gains_file().write_text("{abîmé")
            assert state.slim_gains()
            rec("movie:6", {"at": 999, "result": "imported", "label": "Six", "before": 9 * G, "after": 3 * G})
            assert state._slim_gains_file().read_text() == "{abîmé"
            assert "movie:6" in load_slim_history()["titles"]            # l'historique, lui, est noté
            state._slim_gains_file().unlink()
            # premier import sans registre : l'ancien est repris avec
            rec("movie:7", {"at": 1000, "result": "imported", "label": "Sept", "before": 9 * G, "after": 3 * G})
            assert [x["key"] for x in state.slim_gains()].count("movie:7") == 1
            assert "movie:1" in [x["key"] for x in state.slim_gains()]
    finally:
        state.SLIM_STATE_FILE = saved


def _test_title_history(G) -> None:
    """L'historique d'un titre dans sa fiche : ses évènements, ses gains anciens, ses releases écartées."""
    import tempfile
    from . import details as dt

    saved = state.SLIM_STATE_FILE
    try:
        with tempfile.TemporaryDirectory() as tmp:
            state.SLIM_STATE_FILE = Path(tmp) / "slim_state.json"
            state._slim_gains_write([{"key": "movie:1", "at": 50, "before": 90 * G, "after": 40 * G},
                                     {"key": "movie:2", "at": 60, "before": 9 * G, "after": 4 * G}])
            state.slim_record("movie:1", {"at": 100, "result": "imported", "before": 40 * G, "after": 10 * G}, "importé")
            state.slim_record("movie:1", {"at": 200, "result": "nothing", "before": 10 * G}, "rien")
            state.slim_record("movie:2", {"at": 210, "result": "nothing", "before": 4 * G}, "rien")
            save_slim_state({**load_slim_state(), "rejected": {"movie:1": ["ancienne", "sans VF"]},
                             "rejected_why": {"movie:1": {"sans VF": {"why": "audio fr manquant", "at": 150}}}})
            h = dt.title_history("movie:1")
            assert [(e["at"], e["result"]) for e in h["history"]] == [(200, "nothing"), (100, "imported"), (50, "imported")]
            assert h["history"][-1]["text"] == "90.0 Go -> 40.0 Go"
            assert h["rejected"] == [{"title": "sans VF", "why": "audio fr manquant", "at": 150},
                                     {"title": "ancienne", "why": "", "at": None}]
            assert dt.title_history("season:1:1") == {"history": [], "rejected": []}
    finally:
        state.SLIM_STATE_FILE = saved


def _test_details(G) -> None:
    """La fiche d'un titre : version présente, pistes, épisodes qui diffèrent."""
    from . import details as dt

    def facts(rows):
        return {r["label"]: r["values"] for r in rows}
    # Radarr récent : une ligne par piste
    f = {"size": 78.4 * G, "relativePath": "Film (2020)/Film.2020.MULTi.2160p.mkv", "releaseGroup": "GRP",
         "edition": "Director's Cut", "dateAdded": "2026-03-04T10:00:00Z",
         "quality": {"quality": {"name": "Remux-2160p", "resolution": 2160}},
         "customFormats": [{"name": "HDR"}, {"name": "VF"}],
         "mediaInfo": {"videoCodec": "HEVC", "videoBitDepth": 10, "videoDynamicRangeType": "DV HDR10Plus",
                       "resolution": "3840x1600", "videoFps": 23.976,
                       "audioStreams": [{"language": "fre", "codec": "TrueHD Atmos", "channels": 7.1, "title": "VFF"},
                                        {"language": "eng", "codec": "EAC3", "channels": 5.1}, {"language": "und"}],
                       "subtitleStreams": [{"language": "fre", "forced": True}, {"language": "fre"},
                                           {"language": "eng", "hearingImpaired": True}, {"language": "fre"}]}}
    got = facts(dt.movie_facts(f))
    assert got["Qualité"] == ["Remux-2160p"] and got["Taille"] == ["78,4 Go"] and got["Ajouté le"] == ["04/03/2026"]
    assert got["Vidéo"] == ["HEVC 10 bits · Dolby Vision, HDR10+ · 3840x1600 · 23,976\u00a0i/s"], got["Vidéo"]
    assert got["Audio"] == ["Français · TrueHD Atmos 7.1 · VFF", "Anglais · EAC3 5.1", "Langue non précisée"], got["Audio"]
    assert got["Sous-titres"] == ["Français (forcés), Français, Anglais (malentendants)"]
    assert got["Fichier"] == ["Film.2020.MULTi.2160p.mkv"] and got["Version"] == ["Director's Cut"]
    # plus ancien : les langues, et le format de la piste principale
    old = {"audioLanguages": "fre/eng/fre", "audioCodec": "DTS-HD MA", "audioChannels": 5.1, "subtitles": "fre/eng"}
    assert dt.audio_tracks(old) == ["Français", "Anglais", "Piste principale : DTS-HD MA 5.1"]
    assert dt.audio_tracks({**old, "audioLanguages": "jpn"}) == ["Japonais · DTS-HD MA 5.1"]
    assert dt.subtitle_tracks(old) == ["Français", "Anglais"]
    # pas encore analysé : dit, pas inventé
    assert facts(dt.movie_facts({"size": G}))["Audio"] == ["pas encore analysé"]
    assert facts(dt.movie_facts({"mediaInfo": {"videoCodec": "x264"}}))["Sous-titres"] == ["aucun intégré"]

    def ep(n, langs, q="WEBDL-1080p", season=1):
        return {"seasonNumber": season, "size": 2 * G, "relativePath": f"Saison 1/Série.S01E{n:02d}.mkv",
                "quality": {"quality": {"name": q}}, "mediaInfo": {"audioLanguages": langs, "videoCodec": "h265"}}
    eps = [ep(1, "fre/eng"), ep(2, "fre/eng"), ep(3, "eng", "HDTV-720p")]
    got = facts(dt.season_facts(eps))
    assert got["Qualité"] == ["WEBDL-1080p (2 sur 3)", "HDTV-720p (1 sur 3)"] and got["Vidéo"] == ["h265"]
    assert got["Audio"] == ["Anglais, Français (2 sur 3)"] and got["Taille"] == ["6,0 Go, 2,0 Go par épisode"], got
    assert dt.episode_row(eps[2])["label"] == "E03" and "audio anglais" in dt.episode_row(eps[2])["text"]
    assert dt.episode_row({"relativePath": "X.S02E01E02.mkv"})["label"] == "E01-E02"

    saved = common.RADARR, common.SONARR, common.arr_api

    def arr(target, method, path, **kw):
        assert method == "get"
        if path == "/api/v3/series/3":
            return {"id": 3, "title": "Série", "titleSlug": "serie", "genres": ["Drame"], "overview": "Résumé",
                    "images": [{"coverType": "poster", "remoteUrl": "https://x/p.jpg"}]}
        if path == "/api/v3/episodefile":
            return [eps[1], eps[0], ep(1, "fre", season=2)]
        if path == "/api/v3/movie/9":
            exc = RuntimeError("404")
            exc.response = type("R", (), {"status_code": 404})()
            raise exc
        return None
    try:
        common.RADARR, common.SONARR, common.arr_api = ("Radarr", "http://r", "k"), ("Sonarr", "http://s", "k"), arr
        got = dt.details("season:3:1")
        assert [e["label"] for e in got["episodes"]] == ["E01", "E02"] and got["label"] == "Série S01"
        assert got["poster"] == "https://x/p.jpg" and got["slug"] == "serie" and got["app"] == "Sonarr"
        assert dt.details("season:3:4")["facts"] == []            # saison sans fichier
        for bad in ("movie:9", "x", None):
            try:
                dt.details(bad)
                raise AssertionError(bad)
            except ValueError:
                pass
    finally:
        common.RADARR, common.SONARR, common.arr_api = saved


def _test_long_cuts(rel, film, full, same, G) -> None:
    """Versions longues : repérées, signalées une fois, prises sur un choix seulement."""
    import tempfile
    from . import longcuts, manual
    from .engine import slim_set_long_scan
    from .rules import (_slim_cut, slim_current_cut, slim_long_have, slim_long_kinds, slim_long_rows,
                        slim_search_rows)
    from .web import slim_overview

    def cut(title, size, score=4300, edition="Extended Cut", cfs=None, **kw):
        cfs = full + ["Special Edition"] if cfs is None else cfs
        return dict(rel(title, size, score, cfs, **kw), edition=edition, infoHash="h" + title.replace(" ", ""))

    # ce que nomme une release
    for edition, title, want in (
            ("Extended Edition", "Film 2003 Extended Edition", ["version longue"]),
            ("Director's Cut", "x", ["director's cut"]), ("Final Cut", "x", ["final cut"]),
            ("Unrated", "x", ["unrated"]), ("Theatrical", "x", []), ("IMAX", "x", []),
            ("Special Edition", "x", []), ("Remastered", "x", []), ("Despecialized", "x", []),
            ("", "Film.2003.VERSION.LONGUE.MULTi.2160p", ["version longue"]),
            ("", "Film.2003.Version.non.censuree.MULTi", ["non censurée"]),
            # le titre seul, là où Radarr n'extrait rien
            ("", "Film.2003.Director.Cut.MULTi.2160p", ["director's cut"]), ("", "Film (2003) Director\u2019s Cut", ["director's cut"]),
            ("", "Film.2003.DC.MULTi.1080p", ["director's cut"]), ("", "Film_2003_EXTENDED_MULTi", ["version longue"]),
            ("", "Film.2003.EXTENDED.DIRECTORS.CUT.x265", ["version longue", "director's cut"]),
            ("", "Film 2003 Version Intégrale VFF", ["version longue"]), ("", "Film.2003.Montage.du.Realisateur", ["director's cut"]),
            ("", "Film.2003.The.Final.Cut.2160p", ["final cut"]), ("", "Film.2003.Ultimate.Edition", ["ultimate cut"]),
            ("", "Film.2003.Theatrical.Cut", []), ("", "Film.2003.Version.Cinema.MULTi", []),
            ("", "DC.League.of.Super.Pets.2022.MULTi", []), ("", "Uncut.Gems.2019.MULTi.2160p", []),
            ("", "Film.2003.MULTi.x265-dc", []), ("", "Film.2003.MULTi.x265-DC", []), ("", "Film.2003.2160p.MULTi.HDR.DV", []), ("", "Film.2003.Extendedx", []),
            ("", "Film Extended sans annee", []), ("", "2012.2009.Extended.MULTi", ["version longue"]),
            ("", "Version.Longue.2003.MULTi.1080p", []),       # le titre du film, pas sa version
            ("Theatrical Extended", "x", []), (None, None, [])):
        assert slim_long_kinds({"edition": edition, "title": title}) == want, (edition, title)

    big = ["32.0 GB is larger than maximum allowed 24.0 GB (for 2h 0m)"]
    rels = [cut("longue", 26, 4800, rej=[same]), cut("director", 24, 4700, "Director's Cut", approved=True),
            cut("enorme", 32, 4800, rej=big + [same]), cut("VO", 20, 2300, cfs=["HDR", "2160p", "Special Edition"], rej=[same]),
            cut("sans HDR", 20, 4300, cfs=[full[0], "2160p", "Special Edition"], rej=[same]),
            cut("1080p", 9, 3300, cfs=[full[0]], res=1080, rej=[same]),
            cut("bloquee", 26, 4800, rej=["Release in blocklist"]), cut("sans raison", 26, 4800),
            cut("faible", 25, 3000, rej=[same]), rel("cinema", 26, 4800, full, rej=[same])]
    rows = slim_long_rows(rels, film, runtime=120)
    assert [r["title"] for r in rows] == ["longue", "director", "faible", "enorme"], rows   # > 150 % : après
    why = {r["title"]: r["why"] for r in rows}
    assert why["longue"] == "" and "taille maximale" in why["enorme"] and "remplacer ensuite" in why["faible"]
    assert [r["title"] for r in slim_long_rows(rels, film, rejected=["longue"])][0] == "director"
    assert slim_long_rows(rels, []) == [] and slim_long_rows([], film) == []
    # actuel déjà en version longue : les autres montages seulement
    se = [{"name": n} for n in full + ["Special Edition"]]
    ext = dict(film[0], edition="Extended", customFormats=se, mediaInfo={"runTime": "2:41:20"})
    assert [r["title"] for r in slim_long_rows(rels, [ext], runtime=120)] == ["director"]
    assert slim_current_cut([ext], 120) == "version longue, 2 h 41 au lieu de 2 h 00 sur TMDb"
    assert slim_current_cut(film, 120) == "version cinéma"
    assert [r["title"] for r in slim_search_rows(rels, [ext], runtime=120) if r["pickable"]] == ["director"]
    dc = dict(ext, edition="Director's Cut")
    assert [r["title"] for r in slim_long_rows(rels, [dc], runtime=120)] == ["longue", "faible", "enorme"]
    both = cut("les deux", 27, 4900, "Extended Director's Cut", rej=[same])
    assert slim_long_rows([both], [dc], runtime=120) and slim_long_rows([rels[1]], [dict(ext, edition=both["edition"])]) == []
    fr = dict(film[0], sceneName="Film.2003.VERSION.LONGUE.MULTi.2160p", customFormats=se)
    assert slim_long_have([fr], 120) == {"version longue"}
    # renommé par Radarr : le nom d'origine dit encore la version
    renamed = dict(film[0], relativePath="Film (2003) [2160p].mkv", mediaInfo={"runTime": "2:41:00"},
                   originalFilePath="Film.2003.DC.MULTi.2160p-GRP/film.mkv")
    assert slim_long_have([renamed], 120) == {"director's cut"}
    assert [r["title"] for r in slim_long_rows(rels, [renamed], runtime=120)] == ["longue", "faible", "enorme"]
    assert slim_long_rows([cut("u", 24, 4800, "Unrated", rej=[same])], [dict(ext, edition="Uncut")]) == []
    # plus longue sans dire laquelle, ou durée illisible : rien ; édition spéciale pas plus longue : comme la version cinéma
    assert slim_long_rows(rels, [dict(film[0], mediaInfo={"runTime": "2:20:00"})], runtime=120) == []
    assert slim_long_rows(rels, [dict(film[0], customFormats=se)], runtime=120) == []
    assert slim_long_have([dict(film[0], customFormats=se, mediaInfo={"runTime": "2:01:00"})], 120) == set()
    # recherche à la main : proposée même plus lourde ; Délest seul, jamais
    by = {r["title"]: r for r in slim_search_rows(rels, film, runtime=120)}
    assert by["longue"]["pickable"] and by["longue"]["match"] and by["longue"]["long"] == ["version longue"]
    assert by["longue"]["step"] == "version longue" and "plus lourde" in by["longue"]["why"]
    assert not by["cinema"]["pickable"] and by["cinema"]["long"] == []
    assert not by["VO"]["pickable"] and not by["bloquee"]["pickable"] and not by["1080p"]["pickable"]
    # une plus légère reste un allègement (jamais plus courte) : Délest la prend seul, comme avant
    assert slim_pick([cut("longue legere", 8, 4300, rej=[same])], film)["title"] == "longue legere"
    assert slim_pick(rels, film, runtime=120) is None
    eps = [dict(film[0], seasonNumber=1)]
    assert not any(r["long"] for r in slim_search_rows([dict(r, fullSeason=True, seasonNumber=1) for r in rels], eps, season=1))

    now = time.time()
    f1 = dict(film[0], id=11)

    def movie(id_, title, votes=0, **kw):
        return {"id": id_, "title": title, "year": 2003, "titleSlug": title.lower(), "monitored": True,
                "hasFile": True, "runtime": 120, "ratings": {"imdb": {"votes": votes}},
                "movieFile": dict(f1, id=id_ * 11), **kw}
    movies = [movie(1, "Lourd", 5), movie(2, "Leger", 10, movieFile=dict(f1, id=22, size=2 * G)),
              movie(3, "Connu", 900, movieFile=dict(f1, id=33, size=2 * G)),
              movie(4, "DejaLong", 999, movieFile=dict(f1, id=44, mediaInfo={"runTime": "2:41:00"})),
              movie(7, "Extended", 999, monitored=False, movieFile=dict(f1, id=77, edition="Extended")),
              movie(5, "NonSuivi", 999, monitored=False), movie(6, "SansFichier", 999, hasFile=False)]
    saved = (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api,
             longcuts.notify, state.SLIM_LONG_SCAN)
    calls, told, health, slow = [], [], [], []

    def arr(target, method, path, **kw):
        calls.append((method, path, kw.get("params"), kw.get("json")))
        if path == "/api/v3/health":
            return health
        if path == "/api/v3/movie":
            return movies
        if path.startswith("/api/v3/movie/"):
            return next(m for m in movies if m["id"] == int(path[14:]))
        if path == "/api/v3/qualitydefinition":
            return [{"quality": {"resolution": 2160}, "minSize": 15}]
        if path == "/api/v3/moviefile":
            return [m["movieFile"] for m in movies if m["id"] == kw["params"]["movieId"]]
        if path == "/api/v3/release" and method == "get":
            if slow:
                raise OSError("trop lent")
            return rels if kw["params"]["movieId"] in (1, 3) else []
        return None
    with tempfile.TemporaryDirectory() as tmp:
        try:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE = True, Path(tmp) / "slim.json"
            common.RADARR, common.SONARR, common.arr_api = ("Radarr", "http://r", "k"), ("Sonarr", "", ""), arr
            longcuts.notify = lambda *a, **k: told.append(a)
            st = load_slim_state()
            floors = {2160: 15.0}
            # d'abord ceux que le tour ne visite pas, les plus connus en tête
            order = [k for k, _ in longcuts.long_candidates(movies, st, longcuts.long_load(), slim_floors(
                arr(None, "get", "/api/v3/qualitydefinition")), now)]
            assert order == ["movie:3", "movie:2", "movie:1"], (order, floors)
            assert longcuts.long_due(now)
            health.append({"source": "IndexerStatusCheck", "message": "en panne"})
            assert longcuts.long_tick(now) is None and not longcuts.long_due(now + 60)
            assert not any(c[1] == "/api/v3/release" for c in calls)    # indexeur en panne : rien
            health.clear()
            slow.append(1)
            assert longcuts.long_tick(now) == "movie:3"                 # échec : au suivant, revu demain
            slow.clear()
            assert longcuts.long_tick(now) == "movie:2" and not told
            assert longcuts.long_tick(now) == "movie:1" and len(told) == 1
            assert longcuts.long_tick(now) is None
            assert longcuts.long_tick(now + 25 * 3600) == "movie:3" and len(told) == 2
            assert "Connu (2003)" in told[1][2] and told[1][1] == "Version longue disponible"
            assert not any(c[0] == "post" for c in calls)               # jamais rien de pris seul
            o = slim_overview(refresh=True)
            assert [e["key"] for e in o["long"]["items"]] == ["movie:3", "movie:1"]
            assert o["long"]["total"] == 3 and o["long"]["seen"] == 3 and o["long"]["items"][0]["count"] == 4
            assert o["events"][0]["result"] == "long" and "movie:3" not in o["titles"]
            # revu : signalé une seule fois ; masqué : plus dans la liste ni notifié
            longcuts.long_note("movie:1", movies[0], [movies[0]["movieFile"]], rels, None, 120, now=now + 9)
            assert len(told) == 2 and len(told[0]) == 4                 # priorité normale : elle sonne
            # disparue puis revenue : pas redite ; un autre montage qui sort : si
            f3 = [movies[2]["movieFile"]]
            longcuts.long_note("movie:3", movies[2], f3, [], None, 120, now=now + 10)
            longcuts.long_note("movie:3", movies[2], f3, rels, None, 120, now=now + 11)
            assert len(told) == 2
            redux = rels + [cut("nouvelle", 27, 4800, "Redux", rej=[same])]
            for _ in range(2):
                longcuts.long_note("movie:3", movies[2], f3, redux, None, 120, now=now + 12)
            assert len(told) == 3 and "redux : 27.0 Go" in told[2][2] and "nouvelle" in told[2][2]
            assert longcuts.long_hide("movie:3", True) and not longcuts.long_hide("movie:3", True)
            o = slim_overview(refresh=True)["long"]
            assert [e["key"] for e in o["items"]] == ["movie:1"] and o["hidden"][0]["label"] == "Connu (2003)"
            longcuts.long_note("movie:3", movies[2], f3, [cut("dc", 27, 4800, "Final Cut", rej=[same])], None, 120)
            assert len(told) == 3                                       # masqué : rien
            assert longcuts.long_hide("movie:3", False)
            for bad in (("series:1", True), ("movie:x", True), (None, True), ("movie:1", "oui")):
                try:
                    longcuts.long_hide(*bad)
                    raise AssertionError(bad)
                except ValueError:
                    pass
            # la vérification habituelle d'un film note aussi ses versions longues, sans requête de plus
            longcuts._long_save({})
            before = len([c for c in calls if c[1] == "/api/v3/release"])
            slim_tick()
            assert len([c for c in calls if c[1] == "/api/v3/release"]) == before + 1
            assert list(longcuts.long_load()["found"]) == ["movie:1"]
            # choisie : prise même plus lourde, attendue comme les autres, hors de la liste
            manual._searches.clear()
            manual.search_start("movie:1")
            for _ in range(200):
                if manual._searches["movie:1"]["state"] != "running":
                    break
                time.sleep(0.02)
            assert manual.grab("movie:1", "longue")["tracked"]
            p = list(load_slim_state()["pending"].values())[0]
            assert p["long"] == ["version longue"] and p["keep_vf"] and p["after"] > p["before"]
            assert p["had"] == [[movies[0]["movieFile"].get("id"), movies[0]["movieFile"]["size"]]]
            o = slim_overview(refresh=True)
            assert o["long"]["items"] == [] and o["titles"]["movie:1"]["long"] == ["version longue"]
            # fichier remplacé : oublié au tour suivant
            movies[0]["movieFile"] = dict(f1, id=99, edition="Extended")
            longcuts.long_tick(now + 26 * 3600)
            assert "movie:1" not in longcuts.long_load()["found"]
            # choisi l'extended : le director's cut laissé de côté ne revient pas, un nouveau montage si
            n = len(told)
            longcuts.long_note("movie:1", movies[0], [movies[0]["movieFile"]], rels, None, 120, now=now + 26 * 3601)
            assert "movie:1" not in longcuts.long_load()["found"] and len(told) == n
            longcuts.long_note("movie:1", movies[0], [movies[0]["movieFile"]], redux, None, 120, now=now + 26 * 3602)
            assert longcuts.long_load()["found"]["movie:1"]["kinds"] == ["redux"] and len(told) == n + 1
            # déjà en extended, jamais choisi ici : un autre montage est signalé
            slot = next(m for m in movies if m["id"] == 7)
            slot["monitored"] = True
            assert longcuts.long_note("movie:7", slot, [slot["movieFile"]], rels, None, 120) == 1
            assert told[-1][1] == "Autre version longue disponible" and "version longue" in told[-1][2] \
                and "director's cut : 24.0 Go" in told[-1][2] and "Durée vérifiée" in told[-1][2]
            o = {e["key"]: e for e in slim_overview(refresh=True)["long"]["items"]}
            assert o["movie:7"]["current"] == "version longue"
            slot["monitored"] = False
            assert _slim_cut([movies[0]["movieFile"]], 120)[0]           # plus jamais la version cinéma
            # réglage : 0 = arrêtée, bornes, gardé au redémarrage, .env
            for bad in (5, 9999, "60", True):
                try:
                    slim_set_long_scan(bad)
                    raise AssertionError(bad)
                except ValueError:
                    pass
            slim_set_long_scan(0)
            assert not longcuts.long_due(now + 9e6)
            state.SLIM_LONG_SCAN = 60
            slim_settings_load()
            assert state.SLIM_LONG_SCAN == 0
            slim_set_long_scan(None)
            assert state.SLIM_LONG_SCAN == state.SLIM_LONG_SCAN_ENV
        finally:
            (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR, common.arr_api,
             longcuts.notify, state.SLIM_LONG_SCAN) = saved
            manual._searches.clear()
            state._slim_ui_cache.clear()


def _test_overtaken(G) -> None:
    """L'*arr a changé le fichier pendant le téléchargement : le nouveau reste."""
    import tempfile

    from . import importer, media
    from .importer import slim_import_result
    from .rules import slim_files_new, slim_files_seen
    from .state import load_slim_history

    def f(id_, size, res=1080, season=1):
        return {"id": id_, "size": size, "seasonNumber": season,
                "quality": {"quality": {"resolution": res}}}
    had = {"had": slim_files_seen([f(1, 20 * G), f(2, 21 * G)]), "before": 41 * G}
    assert slim_files_new([f(1, 20 * G), f(2, 21 * G)], had) == []
    assert slim_files_new([f(1, 20 * G)], had) == [] == slim_files_new([], had)      # supprimé
    assert slim_files_new([f(8, 20 * G), f(9, 21 * G)], had) == []                   # relu, autres ids
    assert slim_files_new([f(1, 19 * G), f(2, 21 * G)], had) == []                   # retouché sur place
    assert [x["id"] for x in slim_files_new([f(1, 20 * G), f(5, 30 * G)], had)] == [5]
    # attendu depuis avant cette version : la taille totale
    old = {"before": 20 * G}
    assert slim_files_new([f(1, 20 * G)], old) == [] == slim_files_new([], old)
    assert len(slim_files_new([f(3, 40 * G)], old)) == 1 and slim_files_new([f(3, 40 * G)], {}) == []

    current, sent, told = {}, [], []

    def arr(target, method, path, **kw):
        if method == "post":
            sent.append((target[0], kw["json"]))
        if path in ("/api/v3/moviefile", "/api/v3/episodefile"):
            if current["files"] is None:
                raise OSError("arr down")
            return current["files"]
        if path == "/api/v3/rootfolder":
            return [{"path": "/media"}]
        if path in ("/api/v3/movie/1", "/api/v3/series/7"):
            return {"path": "/media/Titre"}
        if path == "/api/v3/manualimport":
            return [{"path": "/downloads/x/new.mkv", "size": 8 * G, "movie": {"id": 1},
                     "series": {"id": 7}, "episodes": [{"id": 71}], "seasonNumber": 1}]
        return None
    saved = (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR,
             common.arr_api, importer.notify, media.SLIM_CHECK_LANGUAGES)
    movie = {"key": "movie:1", "kind": "movie", "label": "Film (2020)", "id": 1, "since": 1,
             "before": 20 * G, "after": 8 * G, "title": "Film.1080p-LITE",
             "had": slim_files_seen([f(1, 20 * G)])}
    season = {**movie, "key": "season:7:1", "kind": "season", "label": "Serie S01", "id": 7, "season": 1}

    def run(entry, files):
        current["files"] = files
        sent.clear()
        save_slim_state({"checked": {entry["key"]: 5}, "pending": {"AB": dict(entry)},
                         "next": "movie", "failed": {}})
        return slim_import_result("ab", "/downloads/x")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            state.SLIM_ENABLED, state.SLIM_STATE_FILE = True, Path(tmp) / "slim.json"
            common.RADARR, common.SONARR = ("Radarr", "http://r", "k"), ("Sonarr", "http://s", "k")
            common.arr_api, media.SLIM_CHECK_LANGUAGES = arr, False
            importer.notify = lambda *a, **k: told.append(a)
            # inchangé, ou supprimé : importé comme avant
            for entry, files in ((movie, [f(1, 20 * G)]), (movie, []), (season, [f(1, 20 * G)]),
                                 (season, [f(1, 20 * G), f(4, 9 * G, season=2)])):   # une autre saison
                assert run(entry, files) == "imported" and len(sent) == 1 and not told
            # une 2160p arrivée entre-temps : elle reste
            for entry, who in ((movie, "Radarr"), (season, "Sonarr")):
                told.clear()
                assert run(entry, [f(9, 45 * G, 2160)]) == "rejected" and not sent
                st = load_slim_state()
                assert st["pending"] == {} and st["checked"] == {entry["key"]: 5}
                assert not st["failed"] and not st.get("rejected")      # la release n'y est pour rien
                assert len(told) == 1 and who in told[0][2] and "45.0 Go en 2160p" in told[0][2]
                assert load_slim_history()["titles"][entry["key"]]["result"] == "lost"
                assert slim_import_result("ab", "/downloads/x") == ""
            # *arr injoignable : rien d'importé, toujours attendu
            try:
                run(movie, None)
                raise AssertionError("l'erreur doit remonter")
            except OSError:
                pass
            assert not sent and "AB" in load_slim_state()["pending"]
        finally:
            (state.SLIM_ENABLED, state.SLIM_STATE_FILE, common.RADARR, common.SONARR,
             common.arr_api, importer.notify, media.SLIM_CHECK_LANGUAGES) = saved
            state._slim_ui_cache.clear()
