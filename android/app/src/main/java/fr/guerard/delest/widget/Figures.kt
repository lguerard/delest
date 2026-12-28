package fr.guerard.delest.widget

import android.content.Context
import fr.guerard.delest.Api
import fr.guerard.delest.Overview
import fr.guerard.delest.nowSec
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** What the widget shows: read once from the server, kept for when it is out of reach. */
data class Figures(
    val saved: Double, val lightened: Int, val pending: Int, val done: Int, val total: Int,
    /** « En pause » by hand, or a disk full. */
    val stopped: String = "", val at: Double = 0.0, val version: String = "",
) {
    val progress: Float get() = if (total > 0) done.toFloat() / total else 0f

    val pendingText get() = when (pending) {
        0 -> "Aucun remplacement en cours"
        1 -> "1 remplacement en cours"
        else -> "$pending remplacements en cours"
    }

    val progressText get() = "$done titre${if (done > 1) "s" else ""} sur $total"

    /** « à 14:32 » today, « le 27/12 » before: a widget is not redrawn as time goes by. */
    fun seen(now: Double = nowSec()): String {
        val day = SimpleDateFormat("yyyyMMdd", Locale.FRANCE)
        val then = Date((at * 1000).toLong())
        val today = day.format(then) == day.format(Date((now * 1000).toLong()))
        return SimpleDateFormat(if (today) "'à' HH:mm" else "'le' dd/MM", Locale.FRANCE).format(then)
    }

    fun json(): String = JSONObject().put("saved", saved).put("lightened", lightened).put("pending", pending)
        .put("done", done).put("total", total).put("stopped", stopped).put("at", at).put("version", version).toString()

    companion object {
        fun of(d: Overview, now: Double = nowSec()): Figures {
            // Those Délest handles: excluded titles are neither done nor to do.
            val done = d.rows.count { it.status in listOf("checked", "failed", "pending") }
            return Figures(
                saved = d.saved, lightened = d.lightened.size, pending = d.pending.size,
                done = done, total = done + d.queue.size,
                stopped = if (d.status.stoppedAt != null) "En pause" else "",
                at = now, version = d.version.orEmpty(),
            )
        }

        fun parse(text: String?): Figures? = runCatching {
            val j = JSONObject(text!!)
            Figures(
                j.getDouble("saved"), j.getInt("lightened"), j.getInt("pending"), j.getInt("done"), j.getInt("total"),
                j.optString("stopped"), j.optDouble("at", 0.0), j.optString("version"),
            )
        }.getOrNull()
    }
}

/** The last figures, shared by the app (each load) and the widget (every 30 min). */
object FiguresStore {
    val figures = MutableStateFlow<Figures?>(null)

    private fun prefs(context: Context) = context.getSharedPreferences("delest", Context.MODE_PRIVATE)

    fun server(context: Context): String? = prefs(context).getString("server", null)

    fun read(context: Context): Figures? =
        Figures.parse(prefs(context).getString("widget", null)).also { figures.value = it }

    fun write(context: Context, f: Figures) {
        prefs(context).edit().putString("widget", f.json()).apply()
        figures.value = f
    }

    fun clear(context: Context) {
        prefs(context).edit().remove("widget").apply()
        figures.value = null
    }

    /** Asks the server; out of reach (not at home), the last figures stay. */
    suspend fun refresh(context: Context) {
        val server = server(context) ?: return
        runCatching {
            val api = Api(server)
            val old = figures.value
            // Nothing new on the server: the figures hold, without the whole overview.
            if (old != null && old.version.isNotEmpty() && nowSec() - old.at < 6 * 3600 && api.version() == old.version) return
            val fresh = Figures.of(api.overview(false))
            if (server(context) == server) write(context, fresh)
        }
    }
}
