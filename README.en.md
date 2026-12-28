# Délest

*[Français](README.md) · English*

Replaces a movie or a complete season with a **lighter release that has the
same content**, through Radarr and Sonarr. They never replace a file to save
space: Délest searches, picks, grabs and imports the lighter release over the
old file.

- **One title at a time**, heaviest per minute of runtime first (movies and
  seasons in turn), every `DELEST_INTERVAL_MINUTES`. A title checked without a
  result is checked again after `DELEST_RECHECK_DAYS`.
- **Same content**: French audio in a MULTi profile (in an original-language
  profile, an original-only release may replace a MULTi one and the other way
  round), 2160p, HDR, the same cut (director's cut, extended… read from the
  name, and the real runtime compared with TMDb for a file whose name says
  nothing), never shorter. Custom format score within 400 of the current one,
  otherwise Radarr/Sonarr would grab the old release back.
- **Complete season** as Sonarr counts it: every aired, monitored episode has
  a file (a missing unmonitored episode does not count).
- **At most `DELEST_RATIO`** of the current size (60 % by default, also set
  from the page and the app, 20 to 90 %), and never below the quality's
  minimum size.
- **Gentle with indexers**: paused while an indexer is failing (Radarr/Sonarr
  health), a title whose search fails is set aside for 24 h, one alert per
  problem. Anime is skipped with Sonarr v4 (it searches an anime season
  episode by episode: hundreds of requests).
- At most `DELEST_MAX_PENDING` replacements in flight at once (3 by default,
  also set from the page and the app, 1 to 10); when full, Délest waits for
  one to be imported before checking the next title. A replacement that has
  not arrived after 7 days is given up; sooner if the downloader says its
  torrent is gone (`gone` in `/hook/sync`), or by hand ("abandonner", page and
  app). The old file stays.
- **Longer cuts pointed out**: movies that exist in a longer cut, or in
  another cut than the long one already there, are listed on the page, to take
  or not (see below).

## Imports

Radarr/Sonarr reject the lighter file ("not an upgrade"); Délest forces the
import (`ManualImport` command), in one of two ways:

- **Queue** (`DELEST_QUEUE_IMPORT=true`, the default): downloaded by the
  Radarr/Sonarr download client, the replacement stays blocked in their queue;
  Délest finds it there (every 2 min) and imports it by its hash.
- **Hook** (`DELEST_HOOK_PORT`, 8090 in the image): a tool that fetches
  downloads itself (flood-sync, from a seedbox) hands over each finished
  download:

  | Request | Response |
  |---|---|
  | `POST /hook/import` `{"hash": "...", "path": "/downloads/..."}` | `{"imported": true/false, "rejected": true/false, "pending": [hashes], "pending_since": {hash: grab}}` |
  | `POST /hook/sync` `{"seedbox_guard": {...}}` (optional) | `{"pending": [hashes], "pending_since": {hash: grab}}` |

  `imported: false`: not an expected replacement, the normal import follows.
  `rejected: true` (with `imported: true`): the replacement would lose a
  language (see below), nothing is imported, the download can be deleted. A
  503 error: languages cannot be checked yet, the replacement is still
  expected (hand it over again later).
  `pending`: the expected replacements, so the caller can hold them back
  while Délest does not answer. `pending_since`: when each was grabbed
  (epoch); a torrent fetched before is to be fetched again once per grab
  (the same release retried later is a new grab). `seedbox_guard`: the state of the seedbox's
  disk-space guard, shown on the page (after 15 min without news, the page
  says so).

Both ways can run together: a replacement is imported only once.

**Safeguard**: Délest never imports a file that sits in the library (under a
Radarr/Sonarr root folder or in the title's folder), nor, with
`DELEST_DOWNLOADS_DIR`, a file outside the downloads. Such a file is dropped
(log, one alert a day); when Radarr/Sonarr cannot be reached to check,
nothing is imported and the replacement stays expected. Importing a library
file over itself makes the *arr delete it.

**File changed meanwhile**: when Radarr/Sonarr replaced the file while the
replacement was downloading (a 2160p release that came out, for instance), the
new file stays; the replacement is given up (log, notification) and the hook
answers `rejected: true`. For a season, one changed episode is enough.

## Languages

A release name does not tell everything: before importing, Délest **reads the
tracks of the downloaded file** (Matroska and MP4, no external tool). It must
keep every audio language of the current file and its **French** embedded
subtitles (as read by Radarr/Sonarr; for a season, those all its episodes
have).
Otherwise it is **rejected**: the old file stays, the release is never taken
again, the title is set aside for 24 h, and the log says what was missing
("audio fr", "sous-titres en"…).

- **VO profile** (French audio scores only 50 there: not content): only the
  original language (the title's, in Radarr/Sonarr) is required in audio,
  as when the release was picked; a VO-only file can replace a MULTi. The
  required subtitles still are.
- Délest must see the download **at the same path** as Radarr/Sonarr (mount
  `/downloads` read-only). File not found: nothing is imported, one alert a
  day, the replacement stays expected.
- An unreadable format (AVI…) is rejected: nothing proves it keeps the
  languages.
- Subtitles required: `DELEST_SUBTITLE_LANGUAGES` (`fr` by default; `*` all
  of the current file's; empty none; or a list, `fr,en`), also set from the
  page ("Sous-titres exigés" card).
- `DELEST_LANGUAGES=fr,en` keeps those languages only (a Japanese subtitle in
  the old file is then no longer required). External subtitles (`.srt`) are
  left to Bazarr.
- With the queue, a rejected replacement stays there: remove it in
  Radarr/Sonarr.

### Subtitles: embedded first, then Bazarr

With `DELEST_BAZARR_URL` and `DELEST_BAZARR_API_KEY`, a file that **only**
lacks embedded subtitles is not rejected outright: Délest asks Bazarr
(manual search, all its providers) whether it has subtitles in every missing
language, for the movie or for **every episode** of the season. Yes: the
replacement is imported and Bazarr adds the subtitles to the new file (as
soon as Radarr/Sonarr report the file change, live by default; otherwise on
its search for missing subtitles, every 6 h by default). No: rejected, as
before.

- Lost audio or unreadable tracks: rejected without asking Bazarr.
- Only subtitles Bazarr would take on its own count: not forced ones, and at
  least its minimum score (Settings > Subtitles; 70 % movies, 90 % episodes
  by default). The language must be in the title's Bazarr language profile.
- Bazarr searches for the file **still in the library** (it cannot see the
  download): the language exists for this title; syncing to the new release
  is left to Bazarr.
- The search can take minutes (one per episode): it runs on the side and the
  import waits (flood-sync retries). Bazarr unreachable: retried every
  30 min, rejected on the 3rd failure.

## The page

On `DELEST_PORT` (8098): titles checked and why nothing was taken, release by
release, the queue, replacements in flight, excluded titles, the log, and the
seedbox state (with the hook; the last reading is kept across restarts).
Settings: the pace, the largest size, the subtitles required, and titles
excluded by hand (a movie, or a whole series from one of its seasons,
restorable from "Exclus"). The page is in French.

**Space saved**: every imported replacement is kept for good in
`slim_gains.json`; the total, the curve and the largest savings come from it.

**Check again**: a checked title's "revérifier" button ("en premier" in the
queue) puts it first in line: Délest checks it at the next turn of its kind,
with its usual rules. It can also retry the releases already rejected for
their languages (after relaxing the subtitles required, say), checked again
on import.

**Space on the server**: the free space Radarr and Sonarr see (a shared disk
counts once) and an estimate of what is left to gain, from the share of checked
titles Délest could lighten and their average saving. In the settings, each
size limit says what it would change: titles already checked that would have a
light enough release, or those that would leave the queue.

**Exclude from Radarr or Sonarr**: a movie or series tagged `delest-ignore` is
never checked nor replaced, and its longer cuts are not pointed out. It shows
under "Exclus"; remove the tag to restore it. Searching by hand still works.

**Sort and filter**: the lists of checked, queued and excluded titles can be
sorted (size, weight, last check, space saved) and filtered (movies' resolution,
size, releases already rejected). The queue's own order does not change.

**Pause and check now**: "Pause" stops the automatic checks, across
restarts too; replacements in flight still arrive and searching by hand still
works. "Vérifier maintenant" checks the next title at once (at least two
minutes apart: each one asks every indexer). The page and the app refresh
within ten seconds when something happens.

**A title's sheet**: its poster, name or bag under the balloon opens the version on the server, read
from Radarr/Sonarr: quality, size, video (codec, HDR), every audio track,
subtitles, cut, group, file; for a season, what differs between episodes.
It also gives the size Délest would accept, what it already did with the title,
the releases rejected and why; and can exclude it or put it first in line.

**Search by hand**: a title's "rechercher" button (checked titles, queue) asks
the indexers and lists the releases that keep what the current file has
(season pack, same resolution or better, same content, same version), each
with the step where Délest would stop and why, the one it would take itself,
and those already rejected for their languages; the others are folded away,
never offered. "Prendre" downloads the chosen one, even one Délest would not
have taken (score, exact size), as long as it is lighter than the current
file; it arrives and replaces the old file like the others, languages checked
on import. One at a time per title.

**Longer cuts**: the "Versions longues" tab lists movies for which the
indexers have a long cut that the file is not (extended, director's cut,
uncut, final cut…, or "version longue" in the name), at the same resolution or
better and with the same content (French audio, HDR…). One notification per
cut found (once). "Choisir…" searches the movie again and offers those cuts,
even heavier ones; the one taken replaces the old file once its languages are
checked, and Délest never goes back to the theatrical cut. Without a choice,
it only takes a longer cut when it is much lighter, like any other lightening.
"masquer": stop pointing out this movie. For a movie already in a long cut,
these are the other cuts (a director's cut when you have the extended one): no
indexer gives their runtime, so Délest reads it from the downloaded file and
rejects a cut shorter than the current one; nothing is pointed out when the
file's name does not say which cut it is. Once a cut is chosen and imported,
those left aside are not offered again. Longer cuts are spotted during the
usual checks, with no extra request, and by a separate search for the movies
Délest does not check (already light): one movie every
`DELEST_LONG_SCAN_MINUTES`, best known first, each looked at again after 60
days; the pace is set in the tab, down to stopped. Movies only. The cut is
read from the release title, and from every name the file has had
("Director.Cut", "DC", "Version intégrale"… included); Radarr does not pass on
a torrent's description.

**Unmanaged folders**: the "Non suivis" tab lists the folders in the
Radarr/Sonarr root folders that neither of them tracks (dropped there by hand,
for instance). Nothing happens without a choice, one folder at a time:
"Surveiller…" looks the title up (folder name, or `tmdb:…`/`tvdb:…`), then
adds it to Radarr or Sonarr **at that very folder**, with the chosen quality
profile, without searching, downloading or moving anything. The *arr picks up
the file already there, and Délest then checks it like any other title. A
folder holding several movies must be split first; "masquer" hides it from
the list (restorable). A folder whose name carries the id (`[tmdbid-N]`,
`[tvdbid-N]`) of a title already tracked elsewhere is a **duplicate**: listed
apart when that title has its file (hide it, or delete it by hand); when it is
a movie tracked without a file, "Rattacher…" makes its Radarr entry take this
folder, without moving anything. Files lying directly in a root folder, outside a
folder, are not listed.

**No login**: keep the page on the local network, never exposed to the
Internet without authentication in front of it (Cloudflare Access or
similar). Its settings reject requests sent by another site (origin checked,
JSON required). Never publish the hook port: only containers on the same
Docker network use it.

## Android app

A native app (Kotlin, Jetpack Compose, Material You: its colours follow the
wallpaper on Android 12+), with what the page shows: overview, checked titles
and their release-by-release detail, the queue, excluded titles, the log, the
pace and exclusions, longer cuts and unmanaged folders (⋮ menu). Android 8 or later. The app is in French.

1. Download `delest-x.y.z.apk` from the
   [Releases](https://github.com/lguerard/delest/releases) (tags `app-v…`)
   and install it (allow unknown sources).
2. Enter the page's address, e.g. `192.168.1.10:8098`.
3. For the widget: long press on the home screen, "Widgets", "Délest". It shows
   the space saved, the replacements in flight and the progress, updated about
   every 30 minutes and each time the app opens. Away from the server's
   network, it keeps the last figures and their date.

It talks to the page's API: same local network, or Tailscale. No address is
built into the app, and the page must still never be exposed to the
Internet. APKs are signed with a fixed key from the repository
(`android/app/stable.keystore`), so a new version installs over the old one.

Built by GitHub Actions (`.github/workflows/android.yml`); a release comes
from an `app-v1.2.3` tag or from "Run workflow" with a version. Locally:
`cd android && ./gradlew assembleRelease` (JDK 17, Android SDK).

## Running

Image `ghcr.io/lguerard/delest:latest` (and `:X.Y.Z`, `:sha-<commit>`),
published after the self test on every server change to `main`: a new
version `vX.Y.Z` (GitHub release, notes = the commit message), written in the
image (`DELEST_VERSION`, OCI label) for update tools such as updock. The
`app-v…` tags are the Android app's.

```yaml
services:
  delest:
    image: ghcr.io/lguerard/delest:latest
    environment:
      - DELEST_ENABLED=true
      - RADARR_URL=http://radarr:7878
      - RADARR_API_KEY=${RADARR_API_KEY}
      - SONARR_URL=http://sonarr:8989
      - SONARR_API_KEY=${SONARR_API_KEY}
      - TZ=Europe/Paris
    volumes:
      - ./config/delest:/config
      - /srv/downloads:/downloads:ro   # same path as in Radarr/Sonarr
    ports:
      - "8098:8098"          # the page, LAN only; 8090 (hook) never published
    restart: unless-stopped
```

| Variable | Default | Role |
|---|---|---|
| `DELEST_ENABLED` | `false` | `false`: the page only, no search |
| `RADARR_URL`, `RADARR_API_KEY` | | Radarr (movies); empty = no movies |
| `SONARR_URL`, `SONARR_API_KEY` | | Sonarr (seasons); empty = no series |
| `RADARR_PUBLIC_URL`, `SONARR_PUBLIC_URL` | | their address in a browser (`https://radarr.example.com`), for the links of the page and the app; empty = Délest's host, ports 7878 and 8989 |
| `DELEST_INTERVAL_MINUTES` | `30` | one title checked per interval (settable on the page, 5 to 720) |
| `DELEST_RATIO` | `0.6` | largest replacement, as a share of the current size |
| `DELEST_RECHECK_DAYS` | `14` | delay before checking a title without a result again |
| `DELEST_SEASON_MIN_AGE_DAYS` | `14` | a season that ended more recently waits |
| `DELEST_MAX_PENDING` | `3` | replacements in flight, at most (set from the page too, 1 to 10) |
| `DELEST_IGNORE_TAG` | `delest-ignore` | Radarr/Sonarr tag of the titles to leave alone (several: comma separated); empty = none |
| `DELEST_LOW_SPACE_GB` | `100` | below this free space, the largest titles go first; `0` = never |
| `DELEST_LONG_SCAN_MINUTES` | `120` | separate search for longer cuts: one movie per interval; `0` = never (settable on the page, 30 to 1440) |
| `DELEST_QUEUE_IMPORT` | `true` | import from the Radarr/Sonarr queue |
| `DELEST_PORT` | `8098` | the page; `0` = no page |
| `DELEST_HOOK_PORT` | `8090` (image) | the hook; `0` = no hook |
| `DELEST_DOWNLOADS_DIR` | | downloads folder as Radarr/Sonarr see it (`/downloads`): nothing outside it is imported; empty = not checked |
| `DELEST_CHECK_LANGUAGES` | `true` | read the tracks before importing; `false` = no language check |
| `DELEST_LANGUAGES` | | languages to keep (`fr,en`); empty = all those of the current file |
| `DELEST_SUBTITLE_LANGUAGES` | `fr` | subtitles required, among the current file's: `fr,en`, `*` all, empty none (the page can change it) |
| `DELEST_BAZARR_URL` | | Bazarr (`http://bazarr:6767`), for subtitles the file lacks; empty = no Bazarr |
| `DELEST_BAZARR_API_KEY` | | its API key (Bazarr > Settings > General) |
| `DELEST_CONFIG_DIR` | `/config` | state, history, settings, exclusions |
| `DELEST_LEGACY_DIR` | | state taken over once (flood-sync's former "allègement") |
| `NTFY_TOPIC`, `NTFY_URL`, `NTFY_TOKEN` | | ntfy notifications; empty topic = none |
| `NTFY_EVENTS` | `slim` | `slim`: replacements, nothing lighter, alerts |

## Code

| Module | Role |
|---|---|
| `common` | environment variables, log, Radarr/Sonarr API, ntfy |
| `state` | settings, state, exclusions, history |
| `rules` | which titles to check, which release keeps the same content |
| `engine` | checking one title: search, grab, alerts, pace |
| `longcuts` | longer cuts to point out, their separate search |
| `details` | a title's sheet: the version on the server, its history |
| `manual` | a search started by hand, the release picked |
| `importer` | imports (hook, queue), taking over an older state |
| `hooks` | hook server, seedbox-guard state received |
| `space` | free space, what is left to gain, effect of another size limit |
| `web` | the page and its API (`ui.html`) |
| `cli` | main loop, command line |
| `tests` | self test |

```bash
pip install .
python -m delest --selftest     # checks without network
```

## Origin

Extracted from `lguerard/flood-sync` (its "allègement"), which keeps a hook
client.

## License

[MIT](LICENSE).
