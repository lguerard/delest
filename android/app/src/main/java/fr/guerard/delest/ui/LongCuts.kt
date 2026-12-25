@file:OptIn(ExperimentalLayoutApi::class)

package fr.guerard.delest.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import fr.guerard.delest.DelestViewModel
import fr.guerard.delest.Item
import fr.guerard.delest.LongCuts
import fr.guerard.delest.LongItem
import fr.guerard.delest.Overview
import fr.guerard.delest.R
import fr.guerard.delest.ago
import fr.guerard.delest.bytes
import fr.guerard.delest.every
import fr.guerard.delest.formats
import kotlin.math.abs

// « Versions longues » : movies that exist in a longer cut, or in another
// cut than the long one owned. « Choisir… » searches the movie again, then « Prendre ».

@Composable
fun LongCutsScreen(d: Overview, filter: Filter, now: Double, vm: DelestViewModel, onChoose: (Item) -> Unit) {
    val l = d.long ?: LongCuts()
    val items = l.items.filter { filter.matches(it.movie) }
    val hidden = l.hidden.filter(filter::matches)
    LazyColumn(
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "scan") { ScanCard(l, vm::setLongScan) }
        item(key = "intro") {
            Meta(
                "Films qui existent en version longue, ou dans un autre montage que la version longue que tu as déjà, " +
                    "avec la même résolution (ou mieux), la même VF et le même HDR que ton fichier. Les indexeurs ne " +
                    "donnent pas la durée : Délest la vérifie à l'arrivée et écarte une version plus courte. Il ne prend jamais seul une version " +
                    "plus lourde : c'est toi qui choisis.",
                Modifier.padding(horizontal = 4.dp),
            )
        }
        if (items.isEmpty()) item(key = "empty") {
            Empty(
                R.drawable.ic_film,
                if (l.items.isEmpty()) "Aucune version longue trouvée pour l'instant." else "Aucun film ne correspond.",
            )
        }
        items(items.take(300), key = { "l:" + it.movie.key }) { LongCard(it, now, vm, onChoose) }
        if (hidden.isNotEmpty()) item(key = "hidden") {
            HiddenGroup(hidden.map { it.label }) { i -> vm.longHide(hidden[i].key, hidden[i].label, false) }
        }
    }
}

private fun scanLabel(m: Int): String = if (m == 0) "arrêtée" else "un film toutes les " + every(m.toDouble())

/** The pace of the search made only for longer cuts, and how far it got. */
@Composable
private fun ScanCard(l: LongCuts, onScan: (Int?) -> Unit) {
    var open by remember { mutableStateOf(false) }
    val opts = (listOf(30, 60, 120, 240, 480, 720, 1440).filter { it in l.lo..l.hi } + 0 + l.scan).distinct().sorted()
    Surface(
        shape = RoundedCornerShape(20.dp), color = MaterialTheme.colorScheme.surfaceContainerLow,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Recherche des versions longues", style = MaterialTheme.typography.titleSmall)
            Box {
                Surface(
                    shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.secondaryContainer,
                    modifier = Modifier.clip(RoundedCornerShape(12.dp)).clickable { open = true },
                ) {
                    Row(
                        Modifier.padding(start = 12.dp, end = 6.dp, top = 6.dp, bottom = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            scanLabel(l.scan), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                            color = MaterialTheme.colorScheme.onSecondaryContainer,
                        )
                        Ico(R.drawable.ic_chev, Modifier.padding(start = 4.dp).size(18.dp), MaterialTheme.colorScheme.onSecondaryContainer)
                    }
                }
                DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                    opts.forEach { m ->
                        DropdownMenuItem(
                            text = { Text(scanLabel(m), fontWeight = if (m == l.scan) FontWeight.Bold else FontWeight.Normal) },
                            onClick = { open = false; if (m != l.scan) onScan(m) },
                            trailingIcon = { if (m == l.scan) Ico(R.drawable.ic_check, Modifier.size(18.dp)) },
                        )
                    }
                }
            }
            Meta("${l.done} film(s) regardé(s) sur ${l.total} · revus après ${l.recheckDays} j")
            Meta(
                if (l.scan > 0) "Une recherche de plus aux indexeurs à chaque film ; ceux que Délest vérifie déjà n'en demandent pas."
                else "Celles que Délest voit pendant ses vérifications habituelles restent signalées.",
            )
            if (l.overridden) TextButton(onClick = { onScan(null) }) { Text("Rétablir le .env (${scanLabel(l.scanEnv)})") }
        }
    }
}

@Composable
private fun LongCard(l: LongItem, now: Double, vm: DelestViewModel, onChoose: (Item) -> Unit) {
    val best = l.rows.first()
    val diff = best.size - l.before
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Poster(l.movie)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.Top) {
                    TitleText(l.movie, Modifier.weight(1f))
                    IconButton(onClick = { vm.longHide(l.movie.key, l.movie.label, true) }) {
                        Icon(
                            painterResource(R.drawable.ic_ban), contentDescription = "masquer", Modifier.size(20.dp),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    l.rows.flatMap { it.long }.distinct().forEach { Pill(it, MaterialTheme.colorScheme.primary) }
                }
                Meta("${l.count} release(s) · vue(s) " + ago(l.seen, now))
                Text(
                    "Proposée : ${bytes(best.size)} (l'actuel : ${bytes(l.before)}, " +
                        (if (diff >= 0) "+" else "−") + bytes(abs(diff)) + ")",
                    style = MaterialTheme.typography.bodyMedium,
                )
                l.current?.let { Meta("Tu as : $it") }
                ReleaseText(best.title)
                val meta = listOfNotNull(
                    best.indexer, best.resolution?.let { "${it}p" },
                    formats(best.formats).filter { it != "version longue" }.joinToString(" · ").ifEmpty { null },
                    best.languages.joinToString(", ").ifEmpty { null }, best.seeders?.let { "$it source(s)" },
                ).joinToString(" — ")
                if (meta.isNotEmpty()) Meta(meta)
                if (best.why.isNotEmpty()) {
                    Text(best.why, style = MaterialTheme.typography.bodySmall, color = LocalStatus.current.warn)
                }
                FilledTonalButton(onClick = { onChoose(l.movie) }, modifier = Modifier.align(Alignment.End)) { Text("Choisir…") }
            }
        }
    }
}
