package fr.guerard.delest

import android.app.Application
import android.content.Context
import androidx.lifecycle.AndroidViewModel
import androidx.glance.appwidget.updateAll
import androidx.lifecycle.viewModelScope
import fr.guerard.delest.widget.DelestWidget
import fr.guerard.delest.widget.Figures
import fr.guerard.delest.widget.FiguresStore
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.json.JSONException
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.URI
import java.net.UnknownHostException

data class UiState(
    val server: String? = null,
    val data: Overview? = null,
    val loading: Boolean = false,
    val error: String? = null,
    val connecting: Boolean = false,
    val setupError: String? = null,
    val message: String? = null,
)

class DelestViewModel(app: Application) : AndroidViewModel(app) {
    private val prefs = app.getSharedPreferences("delest", Context.MODE_PRIVATE)
    private val _state = MutableStateFlow(UiState(server = prefs.getString("server", null)))
    val state: StateFlow<UiState> = _state.asStateFlow()

    private fun api() = _state.value.server?.let(::Api)

    private var again = false

    /** Loads again only if something changed on the server. */
    suspend fun peek() {
        val api = api() ?: return
        val shown = _state.value.data?.version ?: return
        if (_state.value.loading) return
        val now = runCatching { api.version() }.getOrNull() ?: return
        if (now.isNotEmpty() && now != shown) load()
    }

    fun setPaused(on: Boolean) = ask(if (on) "Délest est en pause" else "Délest reprend ses vérifications") { it.pause(on) }

    fun tickNow() = ask("Vérification lancée : elle peut prendre quelques minutes") { it.tick() }

    private fun ask(done: String, action: suspend (Api) -> Unit) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                action(api)
                _state.update { it.copy(message = done) }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Refusé : " + friendly(e)) }
            }
        }
    }

    /** The home screen widget, if there is one, shows what the app just read. */
    private suspend fun showOnWidget(data: Overview) {
        val app = getApplication<Application>()
        runCatching {
            FiguresStore.write(app, Figures.of(data))
            DelestWidget().updateAll(app)
        }
    }

    fun load(refresh: Boolean = false) {
        val api = api() ?: return
        if (_state.value.loading) {
            again = again || refresh                 // asked after an action: not lost, just later
            return
        }
        _state.update { it.copy(loading = true) }
        viewModelScope.launch {
            try {
                val data = api.overview(refresh)
                _state.update { it.copy(data = data, error = null, loading = false) }
                showOnWidget(data)
            } catch (e: Exception) {
                _state.update { it.copy(error = friendly(e), loading = false) }
            }
            if (again) {
                again = false
                load(true)
            }
        }
    }

    /** Try the address first; it is only kept once the page answered. */
    fun connect(raw: String) {
        val base = normalize(raw) ?: run {
            _state.update { it.copy(setupError = "Adresse invalide : par exemple http://192.168.1.10:8098") }
            return
        }
        _state.update { it.copy(connecting = true, setupError = null) }
        viewModelScope.launch {
            try {
                val data = Api(base).overview(false)
                prefs.edit().putString("server", base).apply()
                _state.update { UiState(server = base, data = data) }
                showOnWidget(data)
            } catch (e: Exception) {
                _state.update { it.copy(connecting = false, setupError = friendly(e)) }
            }
        }
    }

    fun forget() {
        prefs.edit().remove("server").apply()
        _state.value = UiState()
        FiguresStore.clear(getApplication())
        viewModelScope.launch { runCatching { DelestWidget().updateAll(getApplication<Application>()) } }
    }

    fun exclude(item: Item, excluded: Boolean) {
        val api = api() ?: return
        val key = item.excludeKey ?: return
        viewModelScope.launch {
            try {
                api.exclude(key, excluded, item.excludeLabel ?: item.label)
                _state.update {
                    it.copy(message = if (excluded) "« ${item.excludeLabel ?: item.label} » exclu"
                    else "« ${item.excludeLabel ?: item.label} » rétabli")
                }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Exclusion refusée : " + friendly(e)) }
            }
        }
    }

    fun setInterval(minutes: Double?) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.setInterval(minutes)
                _state.update { it.copy(message = "Rythme : " + if (minutes == null) "valeur du .env" else every(minutes)) }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Réglage refusé : " + friendly(e)) }
            }
        }
    }

    /** Back in the queue, first in line: checked with the usual rules at its next turn. */
    fun requeue(item: Item, retryRejected: Boolean) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                val (label, forgot) = api.requeue(item.key, retryRejected)
                _state.update {
                    it.copy(message = "« ${label.ifEmpty { item.label }} » remis en tête de file" +
                        (if (forgot > 0) ", $forgot release(s) écartée(s) retentée(s)" else ""))
                }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Remise en file refusée : " + friendly(e)) }
            }
        }
    }

    /** Frees the place of a replacement that will not arrive; the current file stays. */
    fun abandon(item: Item) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.abandon(item.key)
                _state.update { it.copy(message = "« ${item.label} » : remplacement abandonné") }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Abandon refusé : " + friendly(e)) }
            }
        }
    }

    fun setRatio(pct: Int?) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.setRatio(pct)
                _state.update {
                    it.copy(message = "Taille maximale : " + if (pct == null) "valeur du .env" else "$pct % de l'actuelle")
                }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Réglage refusé : " + friendly(e)) }
            }
        }
    }

    fun setMaxPending(n: Int?) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.setMaxPending(n)
                _state.update {
                    it.copy(message = "En parallèle : " + if (n == null) "valeur du .env" else "$n remplacement(s) au plus")
                }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Réglage refusé : " + friendly(e)) }
            }
        }
    }

    fun setSubtitles(spec: String?) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.setSubtitles(spec)
                _state.update {
                    it.copy(message = "Sous-titres exigés : " + if (spec == null) "valeur du .env" else subsLabel(spec).lowercase())
                }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Réglage refusé : " + friendly(e)) }
            }
        }
    }

    fun setLongScan(minutes: Int?) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.setLongScan(minutes)
                _state.update {
                    it.copy(message = "Recherche des versions longues : " + when (minutes) {
                        null -> "valeur du .env"
                        0 -> "arrêtée"
                        else -> "un film toutes les " + every(minutes.toDouble())
                    })
                }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Réglage refusé : " + friendly(e)) }
            }
        }
    }

    fun longHide(key: String, label: String, hidden: Boolean) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.longHide(key, label, hidden)
                _state.update { it.copy(message = "« $label » " + if (hidden) "masqué" else "affiché") }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Masquage refusé : " + friendly(e)) }
            }
        }
    }

    private fun need(): Api = api() ?: throw ApiError("pas de serveur")

    /** A recent search of this title is shown as is; otherwise a new one starts. */
    suspend fun searchOpen(key: String): SearchState {
        val api = need()
        val cur = api.searchGet(key)
        val recent = cur.state == "done" && cur.grabbed == null && (cur.done ?: 0.0) > nowSec() - 600
        return if (cur.state == "running" || recent) cur else api.searchStart(key)
    }

    suspend fun details(key: String): Details = try {
        need().details(key)
    } catch (e: ApiError) {
        // A server from before the sheet answers "not found".
        throw if (e.message == "HTTP 404") ApiError("le serveur Délest est trop ancien, mets-le à jour") else e
    }

    suspend fun searchStart(key: String): SearchState = need().searchStart(key)

    suspend fun searchGet(key: String): SearchState = need().searchGet(key)

    /** true once grabbed: the replacement is then in flight. */
    suspend fun grab(key: String, rel: SearchRel): Boolean = try {
        val (title, tracked) = need().grab(key, rel.guid)
        _state.update {
            it.copy(message = "Téléchargement lancé : $title" + if (tracked) "" else " (import non suivi par Délest)")
        }
        load(true)
        true
    } catch (e: Exception) {
        _state.update { it.copy(message = "Refusé : " + friendly(e)) }
        false
    }

    /** Looks a folder up; the error, if any, goes back to the screen. */
    suspend fun unmanagedLookup(item: UmItem, term: String?): UmLookup =
        (api() ?: throw ApiError("pas de serveur")).unmanagedLookup(item.kind, item.path, term)

    /** true once added: the folder leaves the list on the reload. */
    suspend fun unmanagedAdopt(item: UmItem, id: Int, profile: Int): Boolean {
        val api = api() ?: return false
        return try {
            val (label, app) = api.unmanagedAdopt(item.kind, item.path, id, profile)
            _state.update { it.copy(message = "$label rattaché à $app : Délest le vérifiera comme les autres titres.") }
            load(true)
            true
        } catch (e: Exception) {
            _state.update { it.copy(message = friendly(e)) }
            false
        }
    }

    fun unmanagedHide(item: UmItem, hidden: Boolean) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                api.unmanagedHide(item.path, hidden)
                _state.update { it.copy(message = "« ${item.name} » " + if (hidden) "masqué" else "affiché") }
                load(true)
            } catch (e: Exception) {
                _state.update { it.copy(message = "Masquage refusé : " + friendly(e)) }
            }
        }
    }

    fun messageShown() = _state.update { it.copy(message = null) }

    companion object {
        /** « 192.168.1.10:8098/ » → « http://192.168.1.10:8098 ». */
        fun normalize(raw: String): String? {
            var s = raw.trim().trimEnd('/')
            if (s.isEmpty()) return null
            if (!s.startsWith("http://") && !s.startsWith("https://")) s = "http://$s"
            return try {
                val u = URI(s)
                if (u.host.isNullOrEmpty() || !(u.query.isNullOrEmpty() && u.fragment.isNullOrEmpty())) null
                else s
            } catch (e: Exception) {
                null
            }
        }

        fun friendly(e: Throwable): String = when (e) {
            is ApiError -> e.message ?: "erreur du serveur"
            is UnknownHostException -> "adresse inconnue (sur le bon réseau ?)"
            is ConnectException -> "connexion refusée : Délest est-il lancé, sur ce port ?"
            is SocketTimeoutException -> "pas de réponse (réseau local ou Tailscale ?)"
            is JSONException -> "réponse inattendue : est-ce bien la page de Délest ?"
            is IOException -> e.message ?: "erreur réseau"
            else -> e.message ?: e.javaClass.simpleName
        }
    }
}
