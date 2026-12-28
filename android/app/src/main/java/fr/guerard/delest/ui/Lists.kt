@file:OptIn(ExperimentalMaterial3Api::class)

package fr.guerard.delest.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import fr.guerard.delest.Event
import fr.guerard.delest.Item
import fr.guerard.delest.Overview
import fr.guerard.delest.R
import fr.guerard.delest.RESULT
import fr.guerard.delest.ago
import fr.guerard.delest.bytes
import fr.guerard.delest.whenText

private val LIST_PADDING = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 24.dp)

// ---------------------------------------------------------------- Vérifiés

@Composable
fun CheckedTab(d: Overview, filter: Filter, now: Double, onExclude: (Item, Boolean) -> Unit) {
    val list = filter.apply(d.checked, d).take(400)
    LazyColumn(contentPadding = LIST_PADDING, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (list.isEmpty()) item { Empty(R.drawable.ic_inbox, if (filter.narrow) NO_MATCH else "Aucun titre vérifié pour l'instant.") }
        items(list, key = { "c:" + it.key }) { CheckedCard(it, d, now, onExclude) }
    }
}

@Composable
fun CheckedCard(t: Item, d: Overview, now: Double, onExclude: (Item, Boolean) -> Unit) {
    var why = t.reason ?: ""
    var gauge: (@Composable () -> Unit)? = null
    var release: String? = null
    val ratio = d.settings.ratio
    if (t.result == "grabbed" || t.result == "imported") {
        val label = if (t.result == "imported") "Remplacé par" else "Arrive :"
        if (t.before != null && t.after != null) gauge = {
            if (t.long.isEmpty()) Gauge(t.before, t.after, label, ratio) else LongSizes(t.before, t.after, label)
        }
        why = ""
        release = t.release
    } else if (t.result == "nothing" && t.explain != null) {
        val c = t.explain.closest.filter { it.size > 0 }.maxByOrNull { it.stage }
        val before = if (t.explain.size > 0) t.explain.size else t.before
        if (c != null && before != null) gauge = { Gauge(before, c.size, "La plus proche :", ratio) }
    }
    if (t.result == "old") {
        why = "Vérifié avant l'interface : détail non enregistré. Il le sera à la prochaine " +
            "vérification de ce titre, " + ago((t.at ?: 0.0) + d.settings.recheckDays * 86400, now) + "."
    }
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Poster(t)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.Top) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        TitleText(t)
                        KindTag(t.kind)
                    }
                    RequeueButton(t)
                    SearchButton(t)
                    ExcludeButton(t, onExclude, compact = true)
                }
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Pill(RESULT[t.result] ?: (t.result ?: ""), resultColor(t.result))
                    Meta(
                        ago(t.at, now) + " · " + whenText(t.at) +
                            if (t.before != null && gauge == null) " · actuel " + bytes(t.before) else "",
                        maxLines = 2,
                    )
                }
                if (why.isNotEmpty()) Text(why, style = MaterialTheme.typography.bodyMedium)
                gauge?.invoke()
                release?.let { ReleaseText(it) }
                t.explain?.let { ExplainPanel("x:" + t.key, it) }
            }
        }
    }
}

// ---------------------------------------------------------------- En cours

@Composable
fun PendingCard(p: Item, d: Overview, now: Double) {
    val t = d.titles[p.key]
    val r = if (t == null) p else p.copy(poster = p.poster ?: t.poster, slug = p.slug ?: t.slug)
    Card(
        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.55f)),
    ) {
        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Poster(r)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TitleText(r, Modifier.weight(1f, fill = false))
                    KindTag(r.kind)
                }
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Pill("En cours", LocalStatus.current.warn)
                    Meta("lancé " + ago(p.since, now) + " · " + whenText(p.since), Modifier.weight(1f), maxLines = 1)
                    AbandonButton(p)
                }
                if (p.long.isEmpty()) Gauge(p.before, p.after, "Arrive :", d.settings.ratio)
                else LongSizes(p.before, p.after, "Arrive :")
                p.title?.let { ReleaseText(it) }
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth().clip(CircleShape),
                    color = LocalStatus.current.warn,
                    trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                )
            }
        }
    }
}

// ---------------------------------------------------------------- File d'attente

@Composable
fun QueueTab(d: Overview, filter: Filter, now: Double, onExclude: (Item, Boolean) -> Unit) {
    val all = d.queue
    val maxW = maxOf(1.0, all.maxOfOrNull { it.weight } ?: 1.0)
    LazyColumn(contentPadding = LIST_PADDING, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((k, name) in listOf("movie" to "Films", "season" to "Saisons")) {
            if (filter.kind.isNotEmpty() && filter.kind != k) continue
            val q = filter.apply(all.filter { it.kind == k }.sortedBy { it.rank ?: Int.MAX_VALUE }, d).take(300)
            item(key = "h:$k") {
                Row(
                    Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 4.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Ico(kindIcon(k), Modifier.size(20.dp), MaterialTheme.colorScheme.primary)
                    Text(name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    Meta("${q.size} titre(s)")
                    Spacer(Modifier.weight(1f))
                    if (d.status.nextKind == k) Pill("prochaine", MaterialTheme.colorScheme.primary)
                }
            }
            if (q.isEmpty()) item(key = "e:$k") {
                Card(shape = RoundedCornerShape(20.dp), modifier = Modifier.fillMaxWidth()) { Empty(R.drawable.ic_check, if (filter.narrow) NO_MATCH else "Rien à vérifier.") }
            }
            items(q, key = { "q:" + it.key }) { r -> QueueRow(r, maxW, now, onExclude) }
        }
    }
}

@Composable
private fun QueueRow(r: Item, maxW: Double, now: Double, onExclude: (Item, Boolean) -> Unit) {
    // On a phone the three buttons go below: beside, they left three letters to the title.
    val wide = LocalConfiguration.current.screenWidthDp >= 600
    Surface(
        shape = RoundedCornerShape(16.dp), color = MaterialTheme.colorScheme.surfaceContainerLow,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            Modifier.padding(start = 10.dp, top = 8.dp, bottom = if (wide) 8.dp else 0.dp, end = 2.dp),
            verticalAlignment = if (wide) Alignment.CenterVertically else Alignment.Top, horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(
                (r.rank ?: 0).toString(), style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.End,
                modifier = Modifier.widthIn(min = 22.dp),
            )
            Poster(r, small = true)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                TitleText(r, maxLines = if (wide) 1 else 2)
                Meta(
                    (if (r.soon) "en tête (remis à la main) · " else "") +
                        if (r.checkedAt != null) "vérifié " + ago(r.checkedAt, now) else "jamais vérifié",
                    maxLines = 1,
                )
                // Lourdeur : Mo par minute rapportés au minimum de la qualité.
                val frac = (r.weight / maxW).coerceIn(0.0, 1.0).toFloat()
                val bar = MaterialTheme.colorScheme.primary
                val track = MaterialTheme.colorScheme.surfaceContainerHighest
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Canvas(Modifier.weight(1f).height(6.dp)) {
                        val rad = CornerRadius(size.height / 2, size.height / 2)
                        drawRoundRect(track, cornerRadius = rad)
                        drawRoundRect(bar, size = Size(size.width * frac, size.height), cornerRadius = rad)
                    }
                    Text(
                        "×" + String.format(java.util.Locale.FRANCE, "%.1f", r.weight),
                        style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (!wide) Spacer(Modifier.width(2.dp))
                }
                if (!wide) Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        bytes(r.size), style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.weight(1f),
                    )
                    RequeueButton(r)
                    SearchButton(r)
                    ExcludeButton(r, onExclude, compact = true)
                }
            }
            if (wide) {
                Text(bytes(r.size), style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                RequeueButton(r)
                SearchButton(r)
                ExcludeButton(r, onExclude, compact = true)
            }
        }
    }
}

// ---------------------------------------------------------------- Exclus

private const val NO_MATCH = "Aucun titre avec ces filtres."
private val GROUPS = mapOf(
    "checked" to "Vérifiés récemment (revus après le délai)",
    "failed" to "Mis de côté 24 h (échec ou release écartée)",
    "pending" to "Remplacement en cours",
)
private val PAREN_TAIL = Regex("""\s*\(.*\)$""")
private val PAREN_DETAIL = Regex("""\(([^)]*)\)$""")

@Composable
fun ExcludedTab(d: Overview, filter: Filter, now: Double, onExclude: (Item, Boolean) -> Unit) {
    val groups = filter.apply(d.rows.filter { it.status in listOf("excluded", "checked", "failed", "pending") }.sortedBy { it.label.lowercase() }, d)
        .groupBy { if (it.status == "excluded") (it.reason ?: "").replace(PAREN_TAIL, "") else GROUPS[it.status] ?: "" }
        .entries.sortedByDescending { it.value.size }
    LazyColumn(contentPadding = LIST_PADDING, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (groups.isEmpty()) item { Empty(R.drawable.ic_check, if (filter.narrow) NO_MATCH else "Rien d'exclu.") }
        items(groups, key = { "g:" + it.key }) { (name, rows) -> ExcludedGroup(name, rows, d, now, onExclude) }
    }
}

@Composable
private fun ExcludedGroup(name: String, rows: List<Item>, d: Overview, now: Double, onExclude: (Item, Boolean) -> Unit) {
    var open by rememberSaveable(name) { mutableStateOf(false) }
    Card(
        shape = RoundedCornerShape(20.dp), modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Row(
            Modifier.fillMaxWidth().clickable { open = !open }.padding(16.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(name.ifEmpty { "Autre" }, style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            Surface(shape = CircleShape, color = MaterialTheme.colorScheme.secondaryContainer) {
                Text(
                    rows.size.toString(), style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSecondaryContainer,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 2.dp),
                )
            }
            Ico(if (open) R.drawable.ic_chev_up else R.drawable.ic_chev, Modifier.size(20.dp))
        }
        AnimatedVisibility(open) {
            Column(Modifier.padding(bottom = 8.dp)) {
                rows.take(500).forEachIndexed { i, r ->
                    if (i > 0) HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
                    val detail = when {
                        r.status == "excluded" -> PAREN_DETAIL.find(r.reason ?: "")?.groupValues?.get(1) ?: ""
                        r.status == "checked" && r.checkedAt != null ->
                            "revu " + ago(r.checkedAt + d.settings.recheckDays * 86400, now)
                        else -> ""
                    }
                    Row(
                        Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 2.dp, bottom = 2.dp),
                        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Poster(r, small = true)
                        Column(Modifier.weight(1f).padding(vertical = 8.dp)) {
                            TitleText(r, maxLines = 1)
                            if (detail.isNotEmpty()) Meta(detail, maxLines = 2)
                        }
                        RequeueButton(r)
                        ExcludeButton(r, onExclude, compact = true)
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------- Journal

@Composable
fun JournalTab(d: Overview, filter: Filter, now: Double) {
    val list = d.events.filter { filter.matches(it.label ?: "", it.key ?: "", fr.guerard.delest.kindOf(it.key ?: "")) }
        .sortedByDescending { it.at ?: 0.0 }
    LazyColumn(contentPadding = LIST_PADDING) {
        if (list.isEmpty()) item { Empty(R.drawable.ic_pulse, "Aucun évènement.") }
        items(list.size) { i -> EventRow(list[i], now, last = i == list.size - 1) }
    }
}

@Composable
private fun EventRow(e: Event, now: Double, last: Boolean) {
    val c = resultColor(if (e.result == "nothing") null else e.result)
    val line = MaterialTheme.colorScheme.outlineVariant
    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        Box(Modifier.width(14.dp).fillMaxHeight(), contentAlignment = Alignment.TopCenter) {
            if (!last) Box(Modifier.padding(top = 14.dp).width(2.dp).fillMaxHeight().background(line))
            Box(Modifier.padding(top = 6.dp).size(12.dp).clip(CircleShape).background(c))
        }
        Column(Modifier.weight(1f).padding(bottom = 18.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Pill(RESULT[e.result] ?: e.result, c)
                Meta(ago(e.at, now) + " · " + whenText(e.at), maxLines = 1)
            }
            e.label?.let { Text(it, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold) }
            e.text?.let { Meta(it) }
        }
    }
}
