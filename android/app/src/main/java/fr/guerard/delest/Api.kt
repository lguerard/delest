package fr.guerard.delest

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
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

    suspend fun exclude(key: String, excluded: Boolean, label: String) = withContext(Dispatchers.IO) {
        call("POST", "/api/exclude", JSONObject().put("key", key).put("excluded", excluded).put("label", label))
        Unit
    }

    /** null puts back the .env value. */
    suspend fun setInterval(minutes: Double?) = withContext(Dispatchers.IO) {
        call("POST", "/api/settings", JSONObject().put("interval_min", minutes ?: JSONObject.NULL))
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
