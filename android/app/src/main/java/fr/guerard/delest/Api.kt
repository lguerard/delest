package fr.guerard.delest

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.zip.GZIPInputStream

/** An error the server explained ({"error": ...}) or an HTTP status. */
class ApiError(message: String) : IOException(message)

/**
 * The page's own API, on the LAN. POSTs send JSON and no Origin header, which
 * web.py accepts (its CSRF check only refuses a foreign Origin).
 */
class Api(private val base: String) {

    suspend fun overview(refresh: Boolean): Overview = withContext(Dispatchers.IO) {
        Overview.parse(call("GET", "/api/slim" + if (refresh) "?refresh=1" else "", null))
    }

    /** Cheap to ask (neither Radarr nor Sonarr): another value than [Overview.version] means news. */
    suspend fun version(): String = withContext(Dispatchers.IO) { JSONObject(call("GET", "/api/version", null)).optString("version") }

    /** Stops or resumes the automatic checks. */
    suspend fun pause(on: Boolean) = withContext(Dispatchers.IO) {
        call("POST", "/api/pause", JSONObject().put("paused", on))
        Unit
    }

    /** Checks the next title now; refused with the reason (paused, running, too soon...). */
    suspend fun tick() = withContext(Dispatchers.IO) {
        call("POST", "/api/tick", JSONObject().put("now", true))
        Unit
    }

    suspend fun exclude(key: String, excluded: Boolean, label: String) = withContext(Dispatchers.IO) {
        call("POST", "/api/exclude", JSONObject().put("key", key).put("excluded", excluded).put("label", label))
        Unit
    }

    /** null puts back the .env value. */
    suspend fun setInterval(minutes: Double?) = withContext(Dispatchers.IO) {
        call("POST", "/api/settings", JSONObject().put("interval_min", minutes ?: JSONObject.NULL))
        Unit
    }

    /** Largest release kept, in % of the current size; null puts back the .env value. */
    suspend fun setRatio(pct: Int?) = withContext(Dispatchers.IO) {
        call("POST", "/api/settings", JSONObject().put("ratio_pct", pct ?: JSONObject.NULL))
        Unit
    }

    /** Replacements in flight at most; null puts back the .env value. */
    suspend fun setMaxPending(n: Int?) = withContext(Dispatchers.IO) {
        call("POST", "/api/settings", JSONObject().put("max_pending", n ?: JSONObject.NULL))
        Unit
    }

    /** Subtitles required on import ("fr", "*", ""); null puts back the .env value. */
    suspend fun setSubtitles(spec: String?) = withContext(Dispatchers.IO) {
        call("POST", "/api/settings", JSONObject().put("subtitle_languages", spec ?: JSONObject.NULL))
        Unit
    }

    /** Minutes between two searches for longer cuts, 0 = never; null puts back the .env value. */
    suspend fun setLongScan(minutes: Int?) = withContext(Dispatchers.IO) {
        call("POST", "/api/settings", JSONObject().put("long_scan_min", minutes ?: JSONObject.NULL))
        Unit
    }

    /** Stops (or resumes) pointing out a movie's longer cuts. */
    suspend fun longHide(key: String, label: String, hidden: Boolean) = withContext(Dispatchers.IO) {
        call("POST", "/api/long/hide", JSONObject().put("key", key).put("label", label).put("hidden", hidden))
        Unit
    }

    /** Starts a search of a title by hand (it runs on the server, up to 5 min). */
    suspend fun searchStart(key: String): SearchState = withContext(Dispatchers.IO) {
        SearchState.parse(call("POST", "/api/search", JSONObject().put("key", key)))
    }

    suspend fun searchGet(key: String): SearchState = withContext(Dispatchers.IO) {
        SearchState.parse(call("GET", "/api/search?key=" + URLEncoder.encode(key, "UTF-8"), null))
    }

    /** The version of a title on the server (quality, tracks...), read from Radarr/Sonarr. */
    suspend fun details(key: String): Details = withContext(Dispatchers.IO) {
        Details.parse(call("GET", "/api/details?key=" + URLEncoder.encode(key, "UTF-8"), null))
    }

    /** Puts a title first in line; returns its label and how many rejected releases were forgotten. */
    suspend fun requeue(key: String, retryRejected: Boolean): Pair<String, Int> = withContext(Dispatchers.IO) {
        val r = JSONObject(call("POST", "/api/requeue", JSONObject().put("key", key).put("retry_rejected", retryRejected)))
        r.optString("label") to r.optInt("forgot")
    }

    /** Stops waiting for a title's replacement (its torrent was deleted...). */
    suspend fun abandon(key: String) = withContext(Dispatchers.IO) {
        call("POST", "/api/abandon", JSONObject().put("key", key))
        Unit
    }

    /** Takes a release of that search; returns its title and whether Délest tracks it. */
    suspend fun grab(key: String, guid: String): Pair<String, Boolean> = withContext(Dispatchers.IO) {
        val r = JSONObject(call("POST", "/api/grab", JSONObject().put("key", key).put("guid", guid)))
        r.optString("title") to r.optBoolean("tracked")
    }

    suspend fun unmanagedLookup(kind: String, path: String, term: String?): UmLookup = withContext(Dispatchers.IO) {
        val body = JSONObject().put("kind", kind).put("path", path)
        if (!term.isNullOrBlank()) body.put("term", term.trim())
        UmLookup.parse(call("POST", "/api/unmanaged/lookup", body))
    }

    /** Adds the title to Radarr/Sonarr at that very folder; returns « Titre (année) » and the app. */
    suspend fun unmanagedAdopt(kind: String, path: String, id: Int, profile: Int): Pair<String, String> =
        withContext(Dispatchers.IO) {
            val r = JSONObject(call("POST", "/api/unmanaged/adopt",
                JSONObject().put("kind", kind).put("path", path).put("id", id).put("profile", profile)))
            r.optString("label") to r.optString("app")
        }

    suspend fun unmanagedHide(path: String, hidden: Boolean) = withContext(Dispatchers.IO) {
        call("POST", "/api/unmanaged/hide", JSONObject().put("path", path).put("hidden", hidden))
        Unit
    }

    private fun call(method: String, path: String, body: JSONObject?): String {
        val conn = URL(base + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 8_000
            conn.readTimeout = 60_000            // ?refresh=1 asks Radarr and Sonarr
            conn.useCaches = false
            conn.instanceFollowRedirects = false
            conn.setRequestProperty("Accept", "application/json")
            conn.setRequestProperty("Accept-Encoding", "gzip")
            if (body != null) {
                val bytes = body.toString().toByteArray()
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setFixedLengthStreamingMode(bytes.size)
                conn.outputStream.use { it.write(bytes) }
            }
            val code = conn.responseCode
            val raw = (if (code >= 400) conn.errorStream else conn.inputStream)
            val stream = if (raw != null && conn.contentEncoding == "gzip") GZIPInputStream(raw) else raw
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            if (code !in 200..299) {
                val msg = runCatching { JSONObject(text).optString("error") }.getOrNull()
                throw ApiError(if (msg.isNullOrEmpty()) "HTTP $code" else msg)
            }
            return text
        } finally {
            conn.disconnect()
        }
    }
}
