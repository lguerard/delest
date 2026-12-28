package fr.guerard.delest

import org.json.JSONArray
import org.json.JSONObject

// What GET /api/slim returns (delest/web.py, slim_overview), read with org.json.
// Python's None comes back as JSON null: never read it with optString, which
// would give the text "null".

private fun JSONObject.str(k: String): String? =
    if (has(k) && !isNull(k)) optString(k).takeIf { it.isNotEmpty() } else null

private fun JSONObject.raw(k: String): String? = if (has(k) && !isNull(k)) optString(k) else null

private fun JSONObject.dbl(k: String): Double? =
    if (has(k) && !isNull(k)) optDouble(k).takeIf { !it.isNaN() } else null

private fun JSONObject.bool(k: String): Boolean = has(k) && !isNull(k) && optBoolean(k)

private fun JSONObject.obj(k: String): JSONObject? = if (has(k) && !isNull(k)) optJSONObject(k) else null

private fun JSONObject.arr(k: String): JSONArray? = if (has(k) && !isNull(k)) optJSONArray(k) else null

private fun JSONArray?.objects(): List<JSONObject> =
    if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }

private fun JSONArray?.strings(): List<String> =
    if (this == null) emptyList() else (0 until length()).mapNotNull { if (isNull(it)) null else optString(it) }

private fun JSONObject?.strMap(): Map<String, String> =
    if (this == null) emptyMap() else keys().asSequence().associateWith { optString(it) }

private fun JSONObject?.dblMap(): Map<String, Double> =
    if (this == null) emptyMap() else keys().asSequence().associateWith { optDouble(it) }

fun kindOf(key: String): String = if (key.startsWith("movie:")) "movie" else "season"

data class Settings(
    val enabled: Boolean, val ratio: Double, val intervalMin: Double, val intervalEnvMin: Double,
    val overridden: Boolean, val lo: Double, val hi: Double, val recheckDays: Double, val maxPending: Int,
    /** Subtitles required on import: "fr", "*" (all of the old file's), "" (none). */
    val subtitles: String = "fr", val subtitlesEnv: String = "fr", val subtitlesOverridden: Boolean = false,
    val checkLanguages: Boolean = true,
    /** Largest release kept, as a share of the current size; the .env value; bounds in %. */
    val ratioEnv: Double = 0.6, val ratioOverridden: Boolean = false, val ratioLo: Int = 20, val ratioHi: Int = 90,
    /** Replacements in flight at most: the .env value, whether chosen in Délest, bounds. */
    val maxPendingEnv: Int = 3, val maxPendingOverridden: Boolean = false,
    val maxPendingLo: Int = 1, val maxPendingHi: Int = 10,
)

data class Status(
    val lastTick: Double?, val nextTick: Double?, val running: Boolean, val nextKind: String?,
    val paused: Map<String, Double>, val alerts: Map<String, String>, val errors: Map<String, String>,
    val full: Boolean,
    /** Paused by hand since then; [canStop]: false with an older server, without pause nor check on demand. */
    val stoppedAt: Double? = null, val canStop: Boolean = false,
)

/** A release looked at during a check, among those closest to being taken. */
data class Rel(
    val title: String, val indexer: String?, val resolution: String?, val formats: List<String>,
    val size: Double, val score: Double, val step: String, val why: String, val stage: Int,
)

data class Explain(
    val seen: Int, val size: Double, val score: Double, val keep: List<String>, val cut: List<String>,
    val longCut: Boolean, val stages: List<Pair<String, Int>>, val closest: List<Rel>,
    /** Languages a replacement must keep: "audio" and "subs", ISO 639-1 codes. */
    val langs: Map<String, List<String>> = emptyMap(),
)

/** A row (a film or a season in Radarr/Sonarr), possibly merged with its check history. */
data class Item(
    val key: String, val kind: String, val label: String,
    val status: String? = null, val reason: String? = null, val weight: Double = 0.0,
    val size: Double = 0.0, /** Movies only: Sonarr does not say for a season. */ val resolution: Int? = null, val slug: String? = null, val poster: String? = null,
    val rank: Int? = null, val checkedAt: Double? = null, val handExcluded: Boolean = false,
    val excludeKey: String? = null, val excludeLabel: String? = null,
    /** Put first in line by hand; releases rejected after download (languages). */
    val soon: Boolean = false, val rejected: Int = 0,
    // From the history (titles):
    val result: String? = null, val at: Double? = null, val before: Double? = null,
    val after: Double? = null, val release: String? = null, val explain: Explain? = null,
    // Pending replacements:
    val since: Double? = null, val title: String? = null,
    /** Longer cuts named by the release picked by hand (it may be heavier): not a lightening. */
    val long: List<String> = emptyList(),
)

data class Event(val at: Double?, val result: String, val label: String?, val key: String?, val text: String?)

data class Guard(
    val enabled: Boolean, val state: String?, val detail: String, val marginGb: Double?,
    val minFreeGb: Double?, val waiting: List<String>, val stale: Boolean, val received: Double?,
)

/** The title an unmanaged folder duplicates: tracked by the *arr, at another folder. */
data class UmDup(val title: String, val path: String, val hasFile: Boolean, val size: Double)

/** A folder in a Radarr/Sonarr root folder that neither tracks; kind is "movie" or "series". */
data class UmItem(
    val kind: String, val app: String, val name: String, val path: String, val hidden: Boolean,
    val duplicate: UmDup? = null,
) {
    /** Already tracked elsewhere with its file: nothing to adopt. */
    val isDup: Boolean get() = duplicate?.hasFile == true
}

data class Unmanaged(val items: List<UmItem> = emptyList(), val errors: Map<String, String> = emptyMap())

data class UmFile(val name: String, val size: Double)

/** A TMDb (movie) or TVDB (series) title the folder may be. */
data class UmMatch(
    val id: Int, val title: String, val year: Int?, val poster: String?, val overview: String,
    val inLibrary: Boolean, val libraryPath: String?, val hasFile: Boolean?,
    /** A movie Radarr tracks without a file: its entry can take this folder. */
    val relink: Boolean,
)

/** What POST /api/unmanaged/lookup returns. */
data class UmLookup(
    val app: String, val query: String, val files: List<UmFile>, val adoptable: Boolean, val why: String,
    val matches: List<UmMatch>, val profiles: List<Pair<Int, String>>, val profile: Int?,
) {
    companion object {
        fun parse(text: String): UmLookup {
            val j = JSONObject(text)
            return UmLookup(
                app = j.str("app") ?: "", query = j.str("query") ?: "",
                files = j.arr("files").objects().map { UmFile(it.str("name") ?: "", it.dbl("size") ?: 0.0) },
                adoptable = j.bool("adoptable"), why = j.str("why") ?: "",
                matches = j.arr("matches").objects().mapNotNull { m ->
                    val id = m.dbl("id")?.toInt() ?: return@mapNotNull null
                    UmMatch(
                        id = id, title = m.str("title") ?: "", year = m.dbl("year")?.toInt(),
                        poster = m.str("poster"), overview = m.str("overview") ?: "",
                        inLibrary = m.bool("in_library"), libraryPath = m.str("library_path"),
                        hasFile = if (m.has("has_file") && !m.isNull("has_file")) m.optBoolean("has_file") else null,
                        relink = m.bool("relink"),
                    )
                },
                profiles = j.arr("profiles").objects().mapNotNull { p ->
                    p.dbl("id")?.toInt()?.let { it to (p.str("name") ?: it.toString()) }
                },
                profile = j.dbl("profile")?.toInt(),
            )
        }
    }
}

/** A movie that exists in a longer (or another long) cut; [rows]: best first, [current]: the cut owned. */
data class LongItem(
    val movie: Item, val before: Double, val seen: Double?, val count: Int, val rows: List<SearchRel>,
    val current: String? = null,
)

/** Longer cuts found (delest/longcuts.py, long_overview) and the pace of their own search. */
data class LongCuts(
    val items: List<LongItem> = emptyList(), val hidden: List<Item> = emptyList(),
    val total: Int = 0, val done: Int = 0, val recheckDays: Int = 60,
    /** Minutes between two searches, 0 = stopped; the .env value; whether chosen in Délest. */
    val scan: Int = 0, val scanEnv: Int = 0, val overridden: Boolean = false,
    val lo: Int = 30, val hi: Int = 1440,
)

data class Disk(val free: Double, val paths: List<String>)

/** What the titles never checked should still free, from the results so far. */
data class Potential(val bytes: Double, val titles: Int, val lightened: Int, val tried: Int)

/** [queue]: titles heavy enough to be checked; [near]: titles already checked with a release that would then fit. */
data class RatioEffect(val queue: Int, val near: Int, val nearBytes: Double)

data class Overview(
    val generated: Double?, val settings: Settings, val status: Status,
    val pending: List<Item>, val rows: List<Item>, val titles: Map<String, Item>,
    val events: List<Event>, val guard: Guard?, val unmanaged: Unmanaged = Unmanaged(),
    /** null: an older server, without this list. */
    val long: LongCuts? = null,
    /** Every replacement imported, oldest first ([titles] only keeps a title's last result); null: an older server. */
    val gains: List<Item>? = null,
    /** The addresses of Radarr (movie) and Sonarr (season) for a browser; empty: same host as Délest, usual ports. */
    val links: Map<String, String> = emptyMap(),
    /** Free space on each disk of the library, tightest first; [lowSpace]: the largest titles go first. */
    val disks: List<Disk> = emptyList(), val lowSpace: Boolean = false,
    /** null: too few results yet to estimate (or an older server). */
    val potential: Potential? = null,
    /** What another size limit would change, by percentage. */
    val ratioPreview: Map<Int, RatioEffect> = emptyMap(),
    /** Changes when there is something new to show; null: an older server. */
    val version: String? = null,
) {
    /** What was lightened for good: replaced, not a longer cut picked by hand. */
    val lightened: List<Item> by lazy {
        (gains ?: titles.values.filter { it.result == "imported" })
            .filter { it.before != null && it.after != null && it.long.isEmpty() }.sortedBy { it.at ?: 0.0 }
    }

    val saved: Double get() = lightened.sumOf { it.before!! - it.after!! }

    /** The three that freed the most; empty while « the last ones » already say it all. */
    val best: List<Item> by lazy {
        if (lightened.size < 4) emptyList() else lightened.sortedByDescending { it.before!! - it.after!! }.take(3)
    }

    /** « · +5 titres, ~84 Go », « · 12 titres de moins à vérifier », or empty. */
    fun ratioEffect(pct: Int): String {
        val cur = Math.round(settings.ratio * 100).toInt()
        val a = ratioPreview[pct] ?: return ""
        val b = ratioPreview[cur] ?: return ""
        val more = a.near - b.near
        val less = b.queue - a.queue
        return when {
            pct > cur && more > 0 -> " · +$more titre${if (more > 1) "s" else ""}, ~" + bytes(a.nearBytes - b.nearBytes)
            pct < cur && less > 0 -> " · $less titre${if (less > 1) "s" else ""} de moins à vérifier"
            else -> ""
        }
    }

    /** A line of history does not always have its poster: the library's row does. */
    fun known(t: Item): Item {
        val row = rows.firstOrNull { it.key == t.key }
        val old = titles[t.key]
        return t.copy(
            label = t.label.ifEmpty { row?.label ?: t.key }, poster = t.poster ?: old?.poster ?: row?.poster,
            slug = t.slug ?: old?.slug ?: row?.slug,
        )
    }

    /** The « Vérifiés » list: the history over each row, then rows checked before it existed. */
    val checked: List<Item> by lazy {
        val byKey = rows.associateBy { it.key }
        val out = titles.values.map { t -> merge(byKey[t.key], t) }.toMutableList()
        rows.filter { it.checkedAt != null && it.key !in titles }
            .forEach { out += it.copy(result = "old", at = it.checkedAt) }
        out.sortedByDescending { it.at ?: 0.0 }
    }

    val queue: List<Item> by lazy { rows.filter { it.status == "candidate" } }

    val notCandidate: Int get() = rows.count { it.status != "candidate" }

    companion object {
        fun merge(row: Item?, t: Item): Item = if (row == null) t else row.copy(
            kind = t.kind, label = t.label.ifEmpty { row.label },
            poster = t.poster ?: row.poster, slug = t.slug ?: row.slug,
            reason = t.reason ?: row.reason, result = t.result, at = t.at, before = t.before,
            after = t.after, release = t.release, explain = t.explain, long = t.long,
        )

        fun parse(text: String): Overview {
            val j = JSONObject(text)
            val s = j.obj("settings") ?: JSONObject()
            val bounds = s.arr("interval_bounds")
            val settings = Settings(
                enabled = s.bool("enabled"), ratio = s.dbl("ratio") ?: 0.5,
                intervalMin = s.dbl("interval_min") ?: 60.0,
                intervalEnvMin = s.dbl("interval_env_min") ?: 60.0,
                overridden = s.bool("interval_overridden"),
                lo = bounds?.optDouble(0)?.takeIf { !it.isNaN() } ?: 5.0,
                hi = bounds?.optDouble(1)?.takeIf { !it.isNaN() } ?: 720.0,
                recheckDays = s.dbl("recheck_days") ?: 30.0,
                maxPending = (s.dbl("max_pending") ?: 3.0).toInt(),
                // "" (none) is a value here: not read with str(), which drops it.
                subtitles = s.raw("subtitles") ?: "fr", subtitlesEnv = s.raw("subtitles_env") ?: "fr",
                subtitlesOverridden = s.bool("subtitles_overridden"),
                checkLanguages = !s.has("check_languages") || s.isNull("check_languages") || s.optBoolean("check_languages"),
                ratioEnv = s.dbl("ratio_env") ?: s.dbl("ratio") ?: 0.6, ratioOverridden = s.bool("ratio_overridden"),
                ratioLo = s.arr("ratio_bounds")?.optInt(0, 20) ?: 20, ratioHi = s.arr("ratio_bounds")?.optInt(1, 90) ?: 90,
                maxPendingEnv = (s.dbl("max_pending_env") ?: s.dbl("max_pending") ?: 3.0).toInt(),
                maxPendingOverridden = s.bool("max_pending_overridden"),
                // Older servers send no bounds: the card then shows the value without a menu.
                maxPendingLo = s.arr("max_pending_bounds")?.optInt(0, 0) ?: 0,
                maxPendingHi = s.arr("max_pending_bounds")?.optInt(1, 0) ?: 0,
            )
            val st = j.obj("status") ?: JSONObject()
            val status = Status(
                lastTick = st.dbl("last_tick"), nextTick = st.dbl("next_tick"),
                running = st.bool("running"), nextKind = st.str("next_kind"),
                paused = st.obj("paused").dblMap(), alerts = st.obj("alerts").strMap(),
                errors = st.obj("errors").strMap(), full = st.bool("full"),
                stoppedAt = st.dbl("stopped_at"), canStop = st.has("stopped_at"),
            )
            val titles = j.obj("titles")?.let { o ->
                o.keys().asSequence().mapNotNull { k -> o.optJSONObject(k)?.let { item(it, k) } }
                    .associateBy { it.key }
            } ?: emptyMap()
            return Overview(
                disks = j.arr("disks").objects().map { Disk(it.dbl("free") ?: 0.0, it.arr("paths").strings()) },
                lowSpace = j.bool("low_space"),
                potential = j.obj("potential")?.let {
                    Potential(it.dbl("bytes") ?: 0.0, it.optInt("titles"), it.optInt("lightened"), it.optInt("tried"))
                },
                ratioPreview = j.arr("ratio_preview").objects().associate {
                    it.optInt("pct") to RatioEffect(it.optInt("queue"), it.optInt("near"), it.dbl("near_bytes") ?: 0.0)
                },
                version = j.str("version"), generated = j.dbl("generated"), settings = settings, status = status,
                pending = j.arr("pending").objects().map { item(it, null) },
                rows = j.arr("rows").objects().map { item(it, null) },
                titles = titles,
                links = j.obj("links").strMap().filterValues { it.startsWith("http://") || it.startsWith("https://") },
                gains = j.arr("gains")?.objects()?.map { item(it, null) },
                events = j.arr("events").objects().map {
                    Event(it.dbl("at"), it.str("result") ?: "", it.str("label"), it.str("key"), it.str("text"))
                },
                guard = j.obj("seedbox_guard")?.let { g ->
                    Guard(
                        enabled = g.bool("enabled"), state = g.str("state"), detail = g.str("detail") ?: "",
                        marginGb = g.dbl("margin_gb"),
                        minFreeGb = g.arr("disks").objects().mapNotNull { it.dbl("free_gb") }.minOrNull(),
                        waiting = g.arr("waiting").strings(), stale = g.bool("stale"), received = g.dbl("received"),
                    )
                },
                unmanaged = j.obj("unmanaged")?.let { u ->
                    Unmanaged(
                        items = u.arr("items").objects().map {
                            UmItem(
                                kind = it.str("kind") ?: "movie", app = it.str("app") ?: "",
                                name = it.str("name") ?: "", path = it.str("path") ?: "", hidden = it.bool("hidden"),
                                duplicate = it.obj("duplicate")?.let { d ->
                                    UmDup(d.str("title") ?: "", d.str("path") ?: "", d.bool("has_file"), d.dbl("size") ?: 0.0)
                                },
                            )
                        },
                        errors = u.obj("errors").strMap(),
                    )
                } ?: Unmanaged(),
                long = j.obj("long")?.let { l ->
                    LongCuts(
                        items = l.arr("items").objects().map {
                            LongItem(
                                movie = item(it, null), before = it.dbl("before") ?: 0.0, seen = it.dbl("seen"),
                                count = (it.dbl("count") ?: 0.0).toInt(),
                                rows = it.arr("rows").objects().map(SearchRel::parse),
                                current = it.str("current"),
                            )
                        }.filter { it.rows.isNotEmpty() },
                        hidden = l.arr("hidden").objects().map { item(it, null) },
                        total = (l.dbl("total") ?: 0.0).toInt(), done = (l.dbl("seen") ?: 0.0).toInt(),
                        recheckDays = (l.dbl("recheck_days") ?: 60.0).toInt(),
                        scan = (l.dbl("scan_min") ?: 0.0).toInt(), scanEnv = (l.dbl("scan_env_min") ?: 0.0).toInt(),
                        overridden = l.bool("scan_overridden"),
                        lo = l.arr("scan_bounds")?.optInt(0, 30) ?: 30, hi = l.arr("scan_bounds")?.optInt(1, 1440) ?: 1440,
                    )
                },
            )
        }

        private fun item(o: JSONObject, fallbackKey: String?): Item {
            val key = o.str("key") ?: fallbackKey ?: ""
            return Item(
                key = key, kind = o.str("kind") ?: kindOf(key), label = o.str("label") ?: "",
                status = o.str("status"), reason = o.str("reason"), weight = o.dbl("weight") ?: 0.0,
                size = o.dbl("size") ?: 0.0, resolution = o.dbl("resolution")?.toInt()?.takeIf { it > 0 }, slug = o.str("slug"), poster = o.str("poster"),
                rank = o.dbl("rank")?.toInt(), checkedAt = o.dbl("checked_at"),
                handExcluded = o.bool("hand_excluded"), excludeKey = o.str("exclude_key"),
                excludeLabel = o.str("exclude_label"), soon = o.bool("soon"),
                rejected = (o.dbl("rejected") ?: 0.0).toInt(), result = o.str("result"), at = o.dbl("at"),
                before = o.dbl("before"), after = o.dbl("after"), release = o.str("release"),
                explain = o.obj("explain")?.let(::explain), since = o.dbl("since"), title = o.str("title"),
                long = o.arr("long").strings(),
            )
        }

        private fun explain(e: JSONObject): Explain {
            val stages = e.obj("stages")?.let { o ->
                o.keys().asSequence().map { it to o.optInt(it) }.filter { it.second > 0 }
                    .sortedByDescending { it.second }.toList()
            } ?: emptyList()
            return Explain(
                seen = (e.dbl("seen") ?: 0.0).toInt(), size = e.dbl("size") ?: 0.0,
                score = e.dbl("score") ?: 0.0, keep = e.arr("keep").strings(), cut = e.arr("cut").strings(),
                longCut = e.bool("long_cut"), stages = stages,
                langs = e.obj("langs")?.let { o -> o.keys().asSequence().associateWith { o.arr(it).strings() } }
                    ?: emptyMap(),
                closest = e.arr("closest").objects().map {
                    Rel(
                        title = it.str("title") ?: "", indexer = it.str("indexer"),
                        resolution = it.str("resolution"), formats = it.arr("formats").strings(),
                        size = it.dbl("size") ?: 0.0, score = it.dbl("score") ?: 0.0,
                        step = it.str("step") ?: "", why = it.str("why") ?: "",
                        stage = (it.dbl("stage") ?: 0.0).toInt(),
                    )
                },
            )
        }
    }
}

/** A release found by a search started by hand (GET /api/search, delest/rules.py slim_search_rows). */
data class SearchRel(
    val guid: String, val title: String, val indexer: String?, val size: Double, val score: Double,
    val resolution: Int?, val formats: List<String>, val languages: List<String>, val seeders: Int?,
    val stage: Int, val step: String, val why: String,
    /** Keeps what the current file has: resolution, content, version (and the right season pack). */
    val match: Boolean,
    /** Matches, and is lighter than the current file. */
    val pickable: Boolean,
    /** The one Délest would take on its own. */
    val auto: Boolean,
    /** Already rejected once for its languages (proposed again: they are checked on import). */
    val rejectedBefore: Boolean,
    /** Longer cuts it names, when the current file is another cut: pickable even if heavier. */
    val long: List<String> = emptyList(),
) {
    companion object {
        fun parse(it: JSONObject) = SearchRel(
            guid = it.str("guid") ?: "", title = it.str("title") ?: "", indexer = it.str("indexer"),
            size = it.dbl("size") ?: 0.0, score = it.dbl("score") ?: 0.0,
            resolution = it.dbl("resolution")?.toInt()?.takeIf { r -> r > 0 },
            formats = it.arr("formats").strings(), languages = it.arr("languages").strings(),
            seeders = it.dbl("seeders")?.toInt(), stage = (it.dbl("stage") ?: 0.0).toInt(),
            step = it.str("step") ?: "", why = it.str("why") ?: "",
            match = !it.has("match") || it.optBoolean("match", true),
            pickable = it.bool("pickable"), auto = it.bool("auto"),
            rejectedBefore = it.bool("rejected_before"), long = it.arr("long").strings(),
        )
    }
}

/** A search started by hand; state is none, running, done or error. */
data class SearchState(
    val key: String, val state: String, val label: String?, val before: Double, val seen: Int,
    val rows: List<SearchRel>, val error: String?, val done: Double?, val grabbed: String?,
) {
    companion object {
        fun parse(text: String): SearchState {
            val j = JSONObject(text)
            return SearchState(
                key = j.str("key") ?: "", state = j.str("state") ?: "none", label = j.str("label"),
                before = j.dbl("before") ?: 0.0, seen = (j.dbl("seen") ?: 0.0).toInt(),
                rows = j.arr("rows").objects().map(SearchRel::parse),
                error = j.str("error"), done = j.dbl("done"), grabbed = j.str("grabbed"),
            )
        }
    }
}

/** A title's sheet: what it is, and the file present on the server. */
data class Details(
    val app: String, val slug: String?, val poster: String?, val runtime: Int, val genres: List<String>,
    val overview: String, val facts: List<Pair<String, List<String>>>, val episodes: List<Pair<String, String>>,
    /** What Délest did with it, latest first; releases rejected after download ([Event.label]: the release). */
    val history: List<Event> = emptyList(), val rejected: List<Event> = emptyList(),
) {
    companion object {
        fun parse(text: String): Details {
            val o = JSONObject(text)
            fun rows(name: String) = o.arr(name)?.let { a -> List(a.length()) { a.getJSONObject(it) } }.orEmpty()
            return Details(
                app = o.str("app") ?: "", slug = o.str("slug"), poster = o.str("poster")?.ifEmpty { null },
                runtime = (o.dbl("runtime") ?: 0.0).toInt(), genres = o.arr("genres").strings(),
                overview = o.str("overview") ?: "",
                facts = rows("facts").map { (it.str("label") ?: "") to it.arr("values").strings() },
                episodes = rows("episodes").map { (it.str("label") ?: "") to (it.str("text") ?: "") },
                history = rows("history").map { Event(it.dbl("at"), it.str("result") ?: "", null, null, it.str("text")) },
                rejected = rows("rejected").map { Event(it.dbl("at"), "rejected", it.str("title"), null, it.str("why")) },
            )
        }
    }
}
