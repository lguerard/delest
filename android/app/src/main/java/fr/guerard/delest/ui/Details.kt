package fr.guerard.delest.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import fr.guerard.delest.DelestViewModel
import fr.guerard.delest.Details
import fr.guerard.delest.Item
import fr.guerard.delest.Overview
import fr.guerard.delest.R
import fr.guerard.delest.RESULT
import fr.guerard.delest.ago
import kotlinx.coroutines.CancellationException

/** A title's sheet: the version present on the server (quality, tracks, languages), read from Radarr/Sonarr. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DetailsDialog(item: Item, d: Overview, vm: DelestViewModel, now: Double, onSearch: (Item) -> Unit, onClose: () -> Unit) {
    var sheet by remember(item.key) { mutableStateOf<Details?>(null) }
    var error by remember(item.key) { mutableStateOf<String?>(null) }
    var episodes by remember(item.key) { mutableStateOf(false) }
    LaunchedEffect(item.key) {
        try {
            sheet = vm.details(item.key)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            error = DelestViewModel.friendly(e)
        }
    }
    val row = d.rows.firstOrNull { it.key == item.key }
    val last = d.titles[item.key]
    val s = sheet
    val movie = item.kind == "movie"
    val shown = item.copy(
        poster = s?.poster ?: item.poster?.ifEmpty { null } ?: row?.poster ?: last?.poster,
        slug = s?.slug ?: item.slug ?: row?.slug,
    )
    val link = arrLink(LocalServer.current, shown)
    val uri = LocalUriHandler.current

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surface) {
            Column(Modifier.fillMaxSize().safeDrawingPadding()) {
                Row(Modifier.fillMaxWidth().padding(start = 4.dp, end = 16.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = onClose) {
                        Icon(painterResource(R.drawable.ic_close), contentDescription = "Fermer", Modifier.size(22.dp))
                    }
                    Text(
                        item.label, Modifier.weight(1f), fontFamily = Condensed, fontWeight = FontWeight.ExtraBold,
                        style = MaterialTheme.typography.headlineSmall, maxLines = 3, overflow = TextOverflow.Ellipsis,
                    )
                }
                Column(Modifier.verticalScroll(rememberScrollState()).padding(16.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                        PosterImage(shown, 120.dp, 16.dp)
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            val time = s?.runtime?.takeIf { it > 0 }?.let {
                                (if (it >= 60) "${it / 60} h ${(it % 60).toString().padStart(2, '0')}" else "$it min") +
                                    if (movie) "" else " par épisode"
                            }
                            Meta(listOfNotNull(if (movie) "Film" else "Saison", time, s?.genres?.joinToString(", ")?.ifEmpty { null }).joinToString(" · "))
                            if (s != null && s.overview.isNotEmpty()) Text(
                                s.overview, style = MaterialTheme.typography.bodyMedium, maxLines = 7, overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                    SheetTitle("Sur ton serveur")
                    when {
                        error != null -> Banner("Fiche impossible à lire : $error", LocalStatus.current.bad)
                        s == null -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Meta("Lecture dans ${if (movie) "Radarr" else "Sonarr"}…")
                            LinearProgressIndicator(Modifier.fillMaxWidth())
                        }
                        s.facts.isEmpty() -> Meta("Aucun fichier pour l'instant.")
                        else -> s.facts.forEach { (label, values) -> Fact(label, values) }
                    }
                    if (s != null && s.episodes.isNotEmpty()) {
                        TextButton(onClick = { episodes = !episodes }) {
                            Text(if (episodes) "Masquer les épisodes" else "Voir les ${s.episodes.size} fichiers, épisode par épisode")
                        }
                        if (episodes) s.episodes.forEach { (label, text) -> Fact(label, listOf(text)) }
                    }
                    val state = when (row?.status) {
                        "candidate" -> "À vérifier" + (row.rank?.let { ", ${it}ᵉ de la file" } ?: "")
                        "pending" -> "Remplacement en cours"
                        "excluded" -> row.reason
                        else -> null
                    }
                    val tried = last?.at?.let { at ->
                        (RESULT[last.result] ?: last.result ?: "") + " " + ago(at, now) + (last.reason?.ifEmpty { null }?.let { " : $it" } ?: "")
                    }
                    if (state != null || tried != null) {
                        SheetTitle("Dans Délest")
                        state?.let { Fact("État", listOf(it)) }
                        tried?.let { Fact("Dernier essai", listOf(it)) }
                    }
                    FlowRow(Modifier.padding(top = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (s != null && s.facts.isNotEmpty()) Button(onClick = { onSearch(item) }) { Text("Chercher plus léger") }
                        if (link != null) OutlinedButton(onClick = { runCatching { uri.openUri(link) } }) {
                            Text("Ouvrir dans ${if (movie) "Radarr" else "Sonarr"}")
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SheetTitle(text: String) = Text(
    text, Modifier.padding(top = 24.dp, bottom = 8.dp), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold,
)

@Composable
private fun Fact(label: String, values: List<String>) {
    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
    Row(Modifier.padding(vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
        Text(label, Modifier.width(104.dp), style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            values.forEach { Text(it, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.SemiBold) }
        }
    }
}
