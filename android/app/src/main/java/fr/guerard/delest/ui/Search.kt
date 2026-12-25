package fr.guerard.delest.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import fr.guerard.delest.DelestViewModel
import fr.guerard.delest.Item
import fr.guerard.delest.R
import fr.guerard.delest.SearchRel
import fr.guerard.delest.SearchState
import fr.guerard.delest.bytes
import fr.guerard.delest.formats
import fr.guerard.delest.pct
import fr.guerard.delest.subsLabel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

// Recherche à la main : les releases d'un titre, l'une prise sur demande.
// La recherche tourne sur le serveur (jusqu'à 5 min) ; l'écran la suit.

@Composable
fun SearchDialog(item: Item, vm: DelestViewModel, subtitles: String, longOnly: Boolean = false, onClose: () -> Unit) {
    var st by remember(item.key) { mutableStateOf<SearchState?>(null) }
    var error by remember(item.key) { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var ask by remember { mutableStateOf<SearchRel?>(null) }
    var run by remember { mutableIntStateOf(0) }        // « Relancer » : une nouvelle recherche
    var showAll by remember(item.key) { mutableStateOf(false) }
    var askRequeue by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(item.key, run) {
        error = null
        st = null
        try {
            var s = if (run == 0) vm.searchOpen(item.key) else vm.searchStart(item.key)
            st = s
            while (s.state == "running") {
                delay(2_500)
                s = vm.searchGet(item.key)
                st = s
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            error = DelestViewModel.friendly(e)
        }
    }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surface) {
            Column(Modifier.fillMaxSize().safeDrawingPadding()) {
                Row(
                    Modifier.fillMaxWidth().padding(start = 4.dp, end = 8.dp, top = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    IconButton(onClick = onClose) {
                        Icon(painterResource(R.drawable.ic_close), contentDescription = "Fermer", Modifier.size(22.dp))
                    }
                    Column(Modifier.weight(1f)) {
                        Text(
                            item.label, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                            maxLines = 2, overflow = TextOverflow.Ellipsis,
                        )
                        Meta(if (longOnly) "Choisir une version longue" else "Choisir une release")
                    }
                    val s = st
                    if (error != null || (s != null && s.state != "running")) {
                        TextButton(onClick = { run++ }) { Text("Relancer") }
                    }
                }
                val s = st
                val status = LocalStatus.current
                when {
                    error != null -> Box(Modifier.padding(16.dp)) { Banner("Recherche impossible : $error", status.bad) }
                    s == null || s.state == "running" -> Column(
                        Modifier.fillMaxSize().padding(32.dp),
                        verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        CircularProgressIndicator()
                        Text(
                            "Recherche auprès des indexeurs…", style = MaterialTheme.typography.titleSmall,
                            modifier = Modifier.padding(top = 16.dp), textAlign = TextAlign.Center,
                        )
                        Meta("jusqu'à 5 minutes")
                    }
                    s.state != "done" -> Box(Modifier.padding(16.dp)) {
                        Banner(s.error ?: "Recherche introuvable : relance-la.", status.bad)
                    }
                    else -> {
                        // Celles qui gardent la résolution, le contenu et la version de l'actuel ;
                        // les autres, jamais proposables, repliées.
                        // Depuis « Versions longues » : elles seules, le reste replié.
                        val (good, other) = s.rows.partition { if (longOnly) it.long.isNotEmpty() else it.match }
                        LazyColumn(
                            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 24.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            item {
                                Meta(
                                    "${s.seen} release(s) trouvée(s) · actuel ${bytes(s.before)} · langues vérifiées " +
                                        "à l'import (audio de l'ancien fichier, sous-titres : " +
                                        subsLabel(subtitles).lowercase() + ")",
                                )
                            }
                            if (good.isEmpty()) item {
                                Empty(
                                    R.drawable.ic_inbox,
                                    if (longOnly) "Plus aucune version longue proposée par les indexeurs."
                                    else if (s.rows.isEmpty()) "Aucune release trouvée." else "Aucune release au même contenu que l'actuel.",
                                )
                            }
                            items(if (showAll) good + other else good) { r -> SearchRow(r, s, busy) { ask = r } }
                            if (other.isNotEmpty()) item {
                                TextButton(onClick = { showAll = !showAll }) {
                                    Text(
                                        if (showAll) "Masquer les ${other.size} autres"
                                        else if (longOnly) "Voir les ${other.size} autres releases"
                                        else "Voir les ${other.size} autres (résolution plus basse, contenu perdu ou autre version)",
                                    )
                                }
                            }
                            if (!longOnly && item.requeueable()) item {
                                Column(Modifier.padding(top = 4.dp)) {
                                    Meta("Plutôt laisser Délest choisir ?")
                                    TextButton(onClick = { askRequeue = true }) { Text("Remettre en tête de file") }
                                }
                            }
                    }
                    }
                }
            }
        }
        if (askRequeue) RequeueDialog(item, onClose = { askRequeue = false }, onDone = onClose)
        ask?.let { r ->
            val before = st?.before ?: 0.0
            AlertDialog(
                onDismissRequest = { ask = null },
                title = { Text("Prendre cette release ?") },
                text = {
                    Text(
                        "« ${r.title} » (${bytes(r.size)}" + (if (before > 0) ", ${pct(r.size / before)} de l'actuel" else "") +
                            ") remplacera « ${item.label} ».\n\n" +
                            (if (r.long.isNotEmpty()) "Version : ${r.long.joinToString(", ")}. Ton fichier actuel " +
                                "sera remplacé, sauf si elle s'avère plus courte que lui.\n\n" else "") + "Ses langues seront vérifiées à son arrivée : " +
                            "s'il en manque, elle sera écartée et l'ancien fichier restera.",
                    )
                },
                confirmButton = {
                    TextButton(onClick = {
                        ask = null
                        scope.launch {
                            busy = true
                            if (vm.grab(item.key, r)) st = st?.copy(grabbed = r.guid)
                            busy = false
                        }
                    }) { Text("Prendre") }
                },
                dismissButton = { TextButton(onClick = { ask = null }) { Text("Annuler") } },
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SearchRow(r: SearchRel, s: SearchState, busy: Boolean, onPick: () -> Unit) {
    val status = LocalStatus.current
    Surface(
        shape = RoundedCornerShape(16.dp), color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = if (r.auto) BorderStroke(1.5.dp, status.ok) else null,
        modifier = Modifier.fillMaxWidth().alpha(if (r.pickable || s.grabbed == r.guid) 1f else 0.6f),
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(Modifier.weight(1f)) { ReleaseText(r.title) }
                Column(horizontalAlignment = Alignment.End) {
                    Text(bytes(r.size), style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                    Meta((if (s.before > 0) pct(r.size / s.before) + " · " else "") + "score " + r.score.toInt())
                }
            }
            val meta = listOfNotNull(
                r.indexer, r.resolution?.let { "${it}p" }, formats(r.formats).joinToString(" · ").ifEmpty { null },
                r.languages.joinToString(", ").ifEmpty { null }, r.seeders?.let { "$it source(s)" },
            ).joinToString(" — ")
            if (meta.isNotEmpty()) Meta(meta)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Pill(r.step, if (r.stage == 9) status.ok else if (r.long.isNotEmpty()) MaterialTheme.colorScheme.primary
                    else MaterialTheme.colorScheme.onSurfaceVariant)
                if (r.auto) Pill("le choix de Délest", status.ok)
                if (r.rejectedBefore) Pill("déjà écartée", status.warn)
                if (s.grabbed == r.guid) Pill("prise", status.ok)
            }
            if (r.why.isNotEmpty()) Text(r.why, style = MaterialTheme.typography.bodySmall)
            if (r.pickable && s.grabbed == null) {
                FilledTonalButton(onClick = onPick, enabled = !busy, modifier = Modifier.align(Alignment.End)) {
                    Text("Prendre")
                }
            }
        }
    }
}
