package fr.guerard.delest

import org.json.JSONArray
import org.json.JSONObject

// What GET /api/slim returns (delest/web.py, slim_overview), read with org.json.
// Python's None comes back as JSON null: never read it with optString, which
// would give the text "null".

private fun JSONObject.str(k: String): String? =
    if (has(k) && !isNull(k)) optString(k).takeIf { it.isNotEmpty() } else null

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
)

data class Status(
    val lastTick: Double?, val nextTick: Double?, val running: Boolean, val nextKind: String?,
    val paused: Map<String, Double>, val alerts: Map<String, String>, val errors: Map<String, String>,
    val full: Boolean,
)

/** A release looked at during a check, among those closest to being taken. */
data class Rel(
    val title: String, val indexer: String?, val resolution: String?, val formats: List<String>,
    val size: Double, val score: Double, val step: String, val why: String, val stage: Int,
)

data class Explain(
    val seen: Int, val size: Double, val score: Double, val keep: List<String>, val cut: List<String>,
    val longCut: Boolean, val stages: List<Pair<String, Int>>, val closest: List<Rel>,
)

/** A row (a film or a season in Radarr/Sonarr), possibly merged with its check history. */
data class Item(
    val key: String, val kind: String, val label: String,
    val status: String? = null, val reason: String? = null, val weight: Double = 0.0,
    val size: Double = 0.0, val slug: String? = null, val poster: String? = null,
    val rank: Int? = null, val checkedAt: Double? = null, val handExcluded: Boolean = false,
    val excludeKey: String? = null, val excludeLabel: String? = null,
    // From the history (titles):
    val result: String? = null, val at: Double? = null, val before: Double? = null,
    val after: Double? = null, val release: String? = null, val explain: Explain? = null,
    // Pending replacements:
    val since: Double? = null, val title: String? = null,
)

data class Event(val at: Double?, val result: String, val label: String?, val key: String?, val text: String?)

data class Guard(
    val enabled: Boolean, val state: String?, val detail: String, val marginGb: Double?,
    val minFreeGb: Double?, val waiting: List<String>, val stale: Boolean, val received: Double?,
)

data class Overview(
    val generated: Double?, val settings: Settings, val status: Status,
    val pending: List<Item>, val rows: List<Item>, val titles: Map<String, Item>,
    val events: List<Event>, val guard: Guard?,
) {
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
            after = t.after, release = t.release, explain = t.explain,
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
            )
            val st = j.obj("status") ?: JSONObject()
            val status = Status(
                lastTick = st.dbl("last_tick"), nextTick = st.dbl("next_tick"),
                running = st.bool("running"), nextKind = st.str("next_kind"),
                paused = st.obj("paused").dblMap(), alerts = st.obj("alerts").strMap(),
                errors = st.obj("errors").strMap(), full = st.bool("full"),
            )
            val titles = j.obj("titles")?.let { o ->
                o.keys().asSequence().mapNotNull { k -> o.optJSONObject(k)?.let { item(it, k) } }
                    .associateBy { it.key }
            } ?: emptyMap()
            return Overview(
                generated = j.dbl("generated"), settings = settings, status = status,
                pending = j.arr("pending").objects().map { item(it, null) },
                rows = j.arr("rows").objects().map { item(it, null) },
                titles = titles,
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
            )
        }

        private fun item(o: JSONObject, fallbackKey: String?): Item {
            val key = o.str("key") ?: fallbackKey ?: ""
            return Item(
                key = key, kind = o.str("kind") ?: kindOf(key), label = o.str("label") ?: "",
                status = o.str("status"), reason = o.str("reason"), weight = o.dbl("weight") ?: 0.0,
                size = o.dbl("size") ?: 0.0, slug = o.str("slug"), poster = o.str("poster"),
                rank = o.dbl("rank")?.toInt(), checkedAt = o.dbl("checked_at"),
                handExcluded = o.bool("hand_excluded"), excludeKey = o.str("exclude_key"),
                excludeLabel = o.str("exclude_label"), result = o.str("result"), at = o.dbl("at"),
                before = o.dbl("before"), after = o.dbl("after"), release = o.str("release"),
                explain = o.obj("explain")?.let(::explain), since = o.dbl("since"), title = o.str("title"),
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
