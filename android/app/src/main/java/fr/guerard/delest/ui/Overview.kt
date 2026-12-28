@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package fr.guerard.delest.ui

import androidx.annotation.DrawableRes
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import fr.guerard.delest.Guard
import fr.guerard.delest.Item
import fr.guerard.delest.Overview
import fr.guerard.delest.R
import fr.guerard.delest.Settings
import fr.guerard.delest.ago
import fr.guerard.delest.bytes
import fr.guerard.delest.every
import fr.guerard.delest.num
import fr.guerard.delest.pct
import fr.guerard.delest.subsLabel
import java.util.Locale

/** The page's state, as in the app bar: text and colour. */
@Composable
fun stateOf(d: Overview): Pair<String, Color> {
    val s = LocalStatus.current
    val st = d.status
    return when {
        !d.settings.enabled -> "Désactivé" to MaterialTheme.colorScheme.onSurfaceVariant
        st.errors.isNotEmpty() -> "Erreur" to s.bad
        st.stoppedAt != null -> "En pause" to s.warn
        st.paused.isNotEmpty() -> "Indexeurs en panne" to s.warn
        st.running -> "Vérification…" to MaterialTheme.colorScheme.primary
        else -> "Actif" to s.ok
    }
}

@Composable
fun OverviewTab(
    d: Overview, now: Double, loadError: String?, top: Dp,
    onInterval: (Double?) -> Unit, onExclude: (Item, Boolean) -> Unit, onSeeChecked: () -> Unit, onSeeQueue: () -> Unit,
    onSubtitles: (String?) -> Unit, onRatio: (Int?) -> Unit, onMaxPending: (Int?) -> Unit,
    onPause: (Boolean) -> Unit, onTick: () -> Unit,
) {
    val st = d.status
    val s = d.settings
    val status = LocalStatus.current
    // As on the page: first those put back by hand, then the heaviest per minute.
    val todo = remember(d) { d.queue.sortedWith(compareByDescending<Item> { it.soon }.thenByDescending { if (d.lowSpace) it.size else it.weight }) }
    val progress = d.rows.count { it.status == "checked" }.let { it.toFloat() / maxOf(1, it + todo.size) }
    LazyColumn(
        modifier = Modifier.background(lightAt(progress).page),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "scene") { Hero(d, todo, progress, top) }
        // Bannières : alertes, *arr injoignables, seedbox sans garde-fou, file pleine.
        if (loadError != null) item { Banner("Chargement impossible : $loadError", status.bad) }
        if (s.enabled && st.stoppedAt != null) item(key = "stopped") {
            Banner(
                "En pause depuis " + ago(st.stoppedAt, now).removePrefix("il y a ") +
                    " : plus aucune vérification automatique. Les remplacements en cours arrivent quand même.",
                status.warn, R.drawable.ic_pause,
            )
        }
        st.alerts.forEach { (app, title) ->
            item {
                val since = st.paused[app]?.let { " (depuis " + ago(it, now).removePrefix("il y a ") + ")" } ?: ""
                Banner((if (app == "slim") "" else "$app : ") + title + since, status.warn)
            }
        }
        st.errors.forEach { (app, err) -> item { Banner("$app injoignable : $err", status.bad) } }
        val g = d.guard
        if (g != null && g.enabled && !g.stale && g.state != null && g.state != "ok" && g.state != "disabled") {
            item { Banner("seedbox-guard ne protège plus la seedbox : ${g.detail}.", status.bad) }
        }
        if (st.full) item {
            Banner(
                "Vérifications suspendues : ${d.pending.size} remplacements en cours (max ${s.maxPending}).",
                status.info, R.drawable.ic_hourglass,
            )
        }

        item(key = "next") { NextCard(todo, d, now, onSeeQueue, onPause, onTick) }
        if (d.pending.isNotEmpty()) {
            item(key = "pending:h") { SectionTitle("Remplacements en cours", R.drawable.ic_hourglass) }
            items(d.pending.size) { i -> PendingCard(d.pending[i], d, now) }
        }

        val recent = d.checked.take(3)
        if (recent.isNotEmpty()) {
            item(key = "recent:h") {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) { SectionTitle("Dernières vérifications", R.drawable.ic_inbox) }
                    TextButton(onClick = onSeeChecked) { Text("Tout voir") }
                }
            }
            items(recent, key = { "r:" + it.key }) { CheckedCard(it, d, now, onExclude) }
        }
        item { SavedCard(d, now) }
        if (d.best.isNotEmpty()) item(key = "best") { BestCard(d) }

        item(key = "rules:h") { SectionTitle("Réglages", R.drawable.ic_pulse) }
        item { Rules(s) }
        // Cartes deux par deux.
        val cards = buildList<@Composable (Modifier) -> Unit> {
            add { m -> NextCheckCard(d, now, m) }
            if (g != null && g.enabled) add { m -> GuardCard(g, now, m) }
            if (d.disks.isNotEmpty()) add { m -> SpaceCard(d, m) }
            d.potential?.takeIf { it.titles > 0 }?.let { p ->
                add { m ->
                    StatCard(
                        "Encore à gagner", R.drawable.ic_trend_down, "~" + bytes(p.bytes),
                        "estimation sur ${p.titles} titre(s) jamais vérifié(s) : ${p.lightened} allégés sur ${p.tried} jusqu'ici", m,
                    )
                }
            }
            add { m -> RhythmCard(s, onInterval, m) }
            add { m -> SubsCard(s, onSubtitles, m) }
            add { m -> RatioCard(d, onRatio, m) }
            add { m -> ToCheckCard(d, m) }
            add { m -> PendingCountCard(d, onMaxPending, m) }
            add { m ->
                StatCard(
                    "Rien de plus léger", R.drawable.ic_layers, d.titles.values.count { it.result == "nothing" }.toString(),
                    "vérifiés, détail disponible", m,
                )
            }
        }
        cards.chunked(2).forEachIndexed { i, pair ->
            item(key = "cards:$i") {
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    pair.forEach { it(Modifier.weight(1f).fillMaxHeight()) }
                    if (pair.size == 1) Spacer(Modifier.weight(1f))
                }
            }
        }
    }
}

/** The scene, edge to edge up to the status bar, with the space saved so far. */
@Composable
private fun Hero(d: Overview, todo: List<Item>, progress: Float, top: Dp) {
    val saved = d.saved
    val count = remember(d) { d.lightened.distinctBy { it.key }.size }
    val narrow = LocalConfiguration.current.screenWidthDp < 380
    Box(Modifier.bleed(16.dp, overlap = 40.dp).height(464.dp + top)) {
        BalloonScene(d.pending + todo, progress, { d.titles[it]?.result == "imported" }, Modifier.fillMaxSize())
        Row(Modifier.padding(start = 16.dp, end = 16.dp, top = top), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            if (saved > 0) Text(
                if (saved >= TB) String.format(Locale.FRANCE, "%.2f To", saved / TB) else bytes(saved).replace(Regex(",\\d"), ""),
                fontFamily = Condensed, fontWeight = FontWeight.ExtraBold, fontSize = if (narrow) 78.sp else 95.sp, lineHeight = if (narrow) 72.sp else 88.sp,
                letterSpacing = (-0.02).em, maxLines = 1,
            )
            Column(Modifier.padding(top = if (narrow) 8.dp else 16.dp)) {
                Text(
                    if (saved > 0) "gagnés" else "Prêt à alléger", style = MaterialTheme.typography.headlineSmall,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    if (saved > 0) "$count titre${if (count > 1) "s allégés" else " allégé"}" else "Rien n'a encore été remplacé.",
                    style = MaterialTheme.typography.bodyLarge,
                )
            }
        }
    }
}

private const val TB = 1024.0 * 1024 * 1024 * 1024

/** The next titles, each with its poster; the main action searches the first one. */
@Composable
private fun NextCard(
    todo: List<Item>, d: Overview, now: Double, onSeeQueue: () -> Unit, onPause: (Boolean) -> Unit, onTick: () -> Unit,
) {
    val search = LocalSearch.current
    val st = d.status
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val pace = when {
        !d.settings.enabled -> "vérifications arrêtées"
        st.stoppedAt != null -> "en pause"
        st.running -> "vérification en cours"
        st.full -> "en attente d'une place"
        st.nextTick == null || st.nextTick <= now + 60 -> "vérification imminente"
        else -> "prochaine vérification " + ago(st.nextTick, now)
    }
    Card(
        shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(Modifier.padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("À alléger", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                TextButton(onClick = onSeeQueue) { Text("Tout voir") }
            }
            Text(
                if (todo.isEmpty()) "Tout a été vérifié." else "${todo.size} titre${if (todo.size > 1) "s" else ""} à vérifier, $pace.",
                style = MaterialTheme.typography.bodyLarge, color = muted,
            )
            todo.take(5).forEachIndexed { i, item ->
                if (i > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                Row(
                    Modifier.heightIn(min = 64.dp).padding(vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    Poster(item, small = true)
                    Column(Modifier.weight(1f)) {
                        TitleText(item)
                        Text(
                            bytes(item.size) + if (item.soon) " · en tête, remis à la main" else "",
                            style = MaterialTheme.typography.bodyMedium, color = muted,
                        )
                    }
                    if (item.searchable()) FilledTonalIconButton(onClick = { search(item) }, modifier = Modifier.size(48.dp)) {
                        Icon(painterResource(R.drawable.ic_search), "Chercher plus léger : ${item.label}", Modifier.size(20.dp))
                    }
                }
            }
            todo.firstOrNull { it.searchable() }?.let { first ->
                Button(onClick = { search(first) }, modifier = Modifier.padding(top = 8.dp).fillMaxWidth().height(56.dp)) {
                    Text("Alléger ${first.label}", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            if (d.settings.enabled && st.canStop) FlowRow(
                Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                val stopped = st.stoppedAt != null
                if (todo.isNotEmpty() && !stopped && !st.full) OutlinedButton(onClick = onTick, enabled = !st.running) {
                    Text(if (st.running) "Vérification en cours" else "Vérifier maintenant")
                }
                OutlinedButton(onClick = { onPause(!stopped) }) {
                    Ico(if (stopped) R.drawable.ic_play else R.drawable.ic_pause, Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(if (stopped) "Reprendre" else "Pause")
                }
            }
        }
    }
}

@Composable
private fun SectionTitle(text: String, @DrawableRes icon: Int) {
    Row(
        Modifier.padding(top = 12.dp, bottom = 2.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Ico(icon, Modifier.size(20.dp), MaterialTheme.colorScheme.primary)
        Text(text, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun Rules(s: Settings) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (!s.enabled) {
            RuleChip(R.drawable.ic_ban, "Délest désactivé (DELEST_ENABLED=false) : lecture seule")
        } else {
            RuleChip(R.drawable.ic_logo, "au plus ${pct(s.ratio)} de la taille")
            RuleChip(R.drawable.ic_check, "contenu identique")
            RuleChip(R.drawable.ic_clock, "un titre toutes les ${every(s.intervalMin)}")
            RuleChip(R.drawable.ic_refresh, "revu après ${num(s.recheckDays)} j")
        }
    }
}

@Composable
private fun RuleChip(@DrawableRes icon: Int, text: String) {
    Surface(shape = RoundedCornerShape(10.dp), color = MaterialTheme.colorScheme.surfaceContainerHigh) {
        Row(
            Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Ico(icon, Modifier.size(14.dp), MaterialTheme.colorScheme.primary)
            Text(text, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
fun StatCard(
    title: String, @DrawableRes icon: Int, value: String, detail: String?, modifier: Modifier = Modifier,
    dot: Color? = null, extra: @Composable ColumnScope.() -> Unit = {},
) {
    Card(
        modifier = modifier, shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Ico(icon, Modifier.size(16.dp), MaterialTheme.colorScheme.onSurfaceVariant)
                Text(
                    title, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                )
                if (dot != null) Box(Modifier.size(8.dp).clip(CircleShape).background(dot))
            }
            if (value.isNotEmpty()) {
                Text(value, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold, maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
            }
            if (detail != null) Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            extra()
        }
    }
}

/** Space saved, replacement after replacement, with its curve. */
@Composable
private fun SavedCard(d: Overview, now: Double) {
    val imp = d.lightened
    val saved = d.saved
    val avg = if (imp.isEmpty()) 0.0 else 1 - imp.sumOf { it.after!! } / imp.sumOf { it.before!! }
    val pts = mutableListOf<Pair<Double, Double>>()
    var cum = 0.0
    if (imp.isNotEmpty()) {
        pts += ((imp[0].at ?: now) - 3600) to 0.0
        imp.forEach { cum += it.before!! - it.after!!; pts += (it.at ?: now) to cum }
    }
    pts += now to cum
    val on = MaterialTheme.colorScheme.onPrimaryContainer
    Card(
        shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer),
    ) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Ico(R.drawable.ic_trend_down, Modifier.size(16.dp), on)
                Text("Espace gagné", style = MaterialTheme.typography.labelLarge, color = on)
            }
            Text(
                if (saved > 0) bytes(saved) else "—", style = MaterialTheme.typography.displaySmall,
                fontWeight = FontWeight.SemiBold, color = on,
            )
            Text(
                if (imp.isNotEmpty()) "${imp.size} remplacement(s) · −${pct(avg)} en moyenne"
                else "aucun remplacement pour l'instant",
                style = MaterialTheme.typography.bodyMedium, color = on.copy(alpha = 0.8f),
            )
            if (pts.size >= 2) Sparkline(pts, on, Modifier.fillMaxWidth().height(64.dp).padding(top = 8.dp))
        }
    }
}

/** The replacements that freed the most space. */
@Composable
private fun BestCard(d: Overview) {
    Card(
        shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(Modifier.padding(16.dp)) {
            Text("Plus gros allègements", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            d.best.forEachIndexed { i, t ->
                if (i > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                Row(
                    Modifier.heightIn(min = 64.dp).padding(vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    val item = d.known(t)
                    Poster(item, small = true)
                    Column(Modifier.weight(1f)) {
                        TitleText(item)
                        Text(
                            bytes(t.before!!) + " → " + bytes(t.after!!), style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Text(
                        "−" + bytes(t.before!! - t.after!!), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                        color = LocalStatus.current.ok,
                    )
                }
            }
        }
    }
}

@Composable
private fun Sparkline(points: List<Pair<Double, Double>>, color: Color, modifier: Modifier) {
    Canvas(modifier) {
        val t0 = points.first().first
        val t1 = points.last().first
        val max = points.maxOf { it.second }.takeIf { it > 0 } ?: 1.0
        val span = maxOf(1.0, t1 - t0)
        val xy = points.map { (t, v) ->
            Offset(((t - t0) / span * size.width).toFloat(), (size.height - 4f - v / max * (size.height - 8f)).toFloat())
        }
        val line = Path().apply { xy.forEachIndexed { i, p -> if (i == 0) moveTo(p.x, p.y) else lineTo(p.x, p.y) } }
        val area = Path().apply {
            addPath(line)
            lineTo(size.width, size.height)
            lineTo(0f, size.height)
            close()
        }
        drawPath(area, Brush.verticalGradient(listOf(color.copy(alpha = 0.3f), Color.Transparent)))
        drawPath(line, color, style = Stroke(width = 2.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
    }
}

@Composable
private fun NextCheckCard(d: Overview, now: Double, modifier: Modifier) {
    val st = d.status
    val nt = st.nextTick
    val lt = st.lastTick
    val next: String
    val frac: Float
    if (st.stoppedAt != null) {
        next = "en pause"; frac = 0f
    } else if (st.running) {
        next = "en cours"; frac = 1f
    } else if (nt == null || nt <= now + 60) {
        next = "imminente"; frac = 1f
    } else {
        next = ago(nt, now)
        frac = if (lt != null && nt > lt) ((now - lt) / (nt - lt)).toFloat() else 0f
    }
    StatCard(
        "Prochaine vérification", R.drawable.ic_clock, next,
        (if (st.nextKind == "movie") "un film" else "une saison") + " en priorité" +
            (st.lastTick?.let { " · dernière " + ago(it, now) } ?: ""),
        modifier,
    ) {
        Spacer(Modifier.weight(1f))
        LinearProgressIndicator(
            progress = { frac.coerceIn(0f, 1f) }, modifier = Modifier.fillMaxWidth().padding(top = 4.dp),
            trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
        )
    }
}

/** Free space on the library's disks, as Radarr and Sonarr see it. */
@Composable
private fun SpaceCard(d: Overview, modifier: Modifier) {
    val tight = d.disks.first()
    StatCard(
        "Serveur", R.drawable.ic_server, bytes(tight.free) + " libres",
        if (d.lowSpace) "presque plein : les titres les plus gros passent d'abord" else tight.paths.joinToString(", "),
        modifier, if (d.lowSpace) LocalStatus.current.warn else LocalStatus.current.ok,
    ) {
        d.disks.drop(1).take(3).forEach { Meta(bytes(it.free) + " libres : " + it.paths.joinToString(", ")) }
    }
}

/** The seedbox's guard (seedbox-guard): space on the tightest disk, what waits for space. */
@Composable
private fun GuardCard(g: Guard, now: Double, modifier: Modifier) {
    val s = LocalStatus.current
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    // La place libre (dernier relevé) reste affichée quel que soit l'état.
    val free = g.minFreeGb?.let { num(it) + " Go libres" }
    when {
        g.stale -> StatCard("Seedbox", R.drawable.ic_disk, free ?: "?",
            "flood-sync muet depuis " + ago(g.received, now).removePrefix("il y a ") +
                (if (free != null) " : dernier relevé" else ""), modifier, s.warn)
        g.state == null -> StatCard("Seedbox", R.drawable.ic_disk, free ?: "…", "garde-fou pas encore vérifié", modifier, muted)
        g.state == "disabled" -> StatCard(
            "Seedbox", R.drawable.ic_disk, free ?: "garde-fou off",
            if (free != null) "garde-fou off · ${g.detail}" else g.detail, modifier, muted,
        )
        g.state != "ok" -> StatCard(
            "Seedbox", R.drawable.ic_disk, free ?: "non protégée",
            "non protégée : garde-fou arrêté, voir l'alerte", modifier, s.bad,
        )
        else -> StatCard(
            "Seedbox", R.drawable.ic_disk, free ?: "—",
            (if (g.waiting.isNotEmpty()) "${g.waiting.size} en attente de place" else "rien en attente") +
                (g.marginGb?.let { " · marge ${num(it)} Go" } ?: ""),
            modifier, s.ok,
        ) {
            if (g.waiting.isNotEmpty()) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    g.waiting.take(4).forEach { Pill(it.take(28), muted) }
                    if (g.waiting.size > 4) Pill("+${g.waiting.size - 4}", muted)
                }
            }
        }
    }
}

@Composable
private fun RhythmCard(s: Settings, onInterval: (Double?) -> Unit, modifier: Modifier) {
    var open by remember { mutableStateOf(false) }
    val cur = s.intervalMin
    val opts = (listOf(5.0, 10.0, 15.0, 20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 240.0)
        .filter { it >= s.lo && it <= s.hi } + cur).distinct().sorted()
    StatCard("Rythme", R.drawable.ic_pulse, "", null, modifier) {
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
                        every(cur), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                    )
                    Ico(R.drawable.ic_chev, Modifier.padding(start = 4.dp).size(18.dp), MaterialTheme.colorScheme.onSecondaryContainer)
                }
            }
            DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                opts.forEach { m ->
                    DropdownMenuItem(
                        text = { Text(every(m), fontWeight = if (m == cur) FontWeight.Bold else FontWeight.Normal) },
                        onClick = { open = false; if (m != cur) onInterval(m) },
                        trailingIcon = { if (m == cur) Ico(R.drawable.ic_check, Modifier.size(18.dp)) },
                    )
                }
            }
        }
        if (s.overridden) {
            Text(
                "choisi ici (.env : ${every(s.intervalEnvMin)})", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                "Rétablir", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable { onInterval(null) }.padding(vertical = 2.dp),
            )
        } else {
            Text("valeur du .env", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (cur < 15) {
            Text(
                "Plus de requêtes aux trackers : surveiller le journal.", style = MaterialTheme.typography.bodySmall,
                color = LocalStatus.current.warn,
            )
        }
    }
}

/** Largest release kept, in % of the current size (lower: fewer replacements, bigger gains). */
@Composable
private fun RatioCard(d: Overview, onRatio: (Int?) -> Unit, modifier: Modifier) {
    val s = d.settings
    var open by remember { mutableStateOf(false) }
    val cur = Math.round(s.ratio * 100).toInt()
    val opts = (listOf(30, 40, 50, 55, 60, 65, 70, 75, 80).filter { it in s.ratioLo..s.ratioHi } + cur).distinct().sorted()
    StatCard("Taille maximale", R.drawable.ic_trend_down, "", null, modifier) {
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
                        "$cur %", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                    )
                    Ico(R.drawable.ic_chev, Modifier.padding(start = 4.dp).size(18.dp), MaterialTheme.colorScheme.onSecondaryContainer)
                }
            }
            DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                opts.forEach { p ->
                    DropdownMenuItem(
                        text = { Text("$p %" + d.ratioEffect(p), fontWeight = if (p == cur) FontWeight.Bold else FontWeight.Normal) },
                        onClick = { open = false; if (p != cur) onRatio(p) },
                        trailingIcon = { if (p == cur) Ico(R.drawable.ic_check, Modifier.size(18.dp)) },
                    )
                }
            }
        }
        val note = MaterialTheme.colorScheme.onSurfaceVariant
        if (s.ratioOverridden) {
            Text(
                "choisi ici (.env : ${Math.round(s.ratioEnv * 100)} %)",
                style = MaterialTheme.typography.bodySmall, color = note,
            )
            Text(
                "Rétablir", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable { onRatio(null) }.padding(vertical = 2.dp),
            )
        } else {
            Text("de la taille actuelle, au plus · valeur du .env", style = MaterialTheme.typography.bodySmall, color = note)
        }
    }
}

/** Subtitles required on import, among the old file's ones (audio always is in full). */
@Composable
private fun SubsCard(s: Settings, onSubtitles: (String?) -> Unit, modifier: Modifier) {
    var open by remember { mutableStateOf(false) }
    val cur = s.subtitles
    val opts = (listOf("fr", "*", "") + cur).distinct()
    StatCard("Sous-titres exigés", R.drawable.ic_check, "", null, modifier) {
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
                        subsLabel(cur), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                    )
                    Ico(R.drawable.ic_chev, Modifier.padding(start = 4.dp).size(18.dp), MaterialTheme.colorScheme.onSecondaryContainer)
                }
            }
            DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                opts.forEach { o ->
                    DropdownMenuItem(
                        text = { Text(subsLabel(o), fontWeight = if (o == cur) FontWeight.Bold else FontWeight.Normal) },
                        onClick = { open = false; if (o != cur) onSubtitles(o) },
                        trailingIcon = { if (o == cur) Ico(R.drawable.ic_check, Modifier.size(18.dp)) },
                    )
                }
            }
        }
        val note = MaterialTheme.colorScheme.onSurfaceVariant
        when {
            !s.checkLanguages ->
                Text("langues non vérifiées (DELEST_CHECK_LANGUAGES=false)", style = MaterialTheme.typography.bodySmall, color = note)
            s.subtitlesOverridden -> {
                Text(
                    "choisi ici (.env : ${subsLabel(s.subtitlesEnv).lowercase()})",
                    style = MaterialTheme.typography.bodySmall, color = note,
                )
                Text(
                    "Rétablir", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable { onSubtitles(null) }.padding(vertical = 2.dp),
                )
            }
            else -> Text("parmi ceux de l'ancien fichier · valeur du .env", style = MaterialTheme.typography.bodySmall, color = note)
        }
    }
}

@Composable
private fun ToCheckCard(d: Overview, modifier: Modifier) {
    val qm = d.queue.count { it.kind == "movie" }
    val qs = d.queue.count { it.kind == "season" }
    val a = MaterialTheme.colorScheme.primary
    val b = MaterialTheme.colorScheme.tertiary
    StatCard("À vérifier", R.drawable.ic_list, (qm + qs).toString(), null, modifier) {
        Row(Modifier.fillMaxWidth().height(8.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surfaceContainerHighest)) {
            if (qm > 0) Box(Modifier.weight(qm.toFloat()).fillMaxHeight().background(a))
            if (qs > 0) Box(Modifier.weight(qs.toFloat()).fillMaxHeight().background(b))
        }
        Legend(a, "$qm film(s)")
        Legend(b, "$qs saison(s)")
    }
}

@Composable
private fun Legend(c: Color, text: String) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(c))
        Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** Replacements in flight (grabbed, not imported yet) and how many at most, chosen here. */
@Composable
private fun PendingCountCard(d: Overview, onMaxPending: (Int?) -> Unit, modifier: Modifier) {
    val s = d.settings
    val n = d.pending.size
    val max = maxOf(s.maxPending, n)
    if (s.maxPendingHi < 1) {        // older server: not settable from here
        StatCard("En cours", R.drawable.ic_hourglass, "$n / ${s.maxPending}", "remplacements attendus", modifier) {
            PendingDots(n, max)
        }
        return
    }
    var open by remember { mutableStateOf(false) }
    val cur = s.maxPending
    val opts = ((s.maxPendingLo..s.maxPendingHi).toList() + cur).distinct().sorted()
    StatCard("En parallèle", R.drawable.ic_hourglass, "", null, modifier) {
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
                        "au plus $cur", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                    )
                    Ico(R.drawable.ic_chev, Modifier.padding(start = 4.dp).size(18.dp), MaterialTheme.colorScheme.onSecondaryContainer)
                }
            }
            DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                opts.forEach { p ->
                    DropdownMenuItem(
                        text = { Text("au plus $p", fontWeight = if (p == cur) FontWeight.Bold else FontWeight.Normal) },
                        onClick = { open = false; if (p != cur) onMaxPending(p) },
                        trailingIcon = { if (p == cur) Ico(R.drawable.ic_check, Modifier.size(18.dp)) },
                    )
                }
            }
        }
        val note = MaterialTheme.colorScheme.onSurfaceVariant
        if (s.maxPendingOverridden) {
            Text("$n en cours · choisi ici (.env : ${s.maxPendingEnv})", style = MaterialTheme.typography.bodySmall, color = note)
            Text(
                "Rétablir", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable { onMaxPending(null) }.padding(vertical = 2.dp),
            )
        } else {
            Text("$n en cours · valeur du .env", style = MaterialTheme.typography.bodySmall, color = note)
        }
        PendingDots(n, max)
    }
}

@Composable
private fun PendingDots(n: Int, max: Int) {
    Row(horizontalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.fillMaxWidth()) {
        repeat(max) { i ->
            Box(
                Modifier.weight(1f).height(8.dp).clip(CircleShape).background(
                    if (i < n) LocalStatus.current.warn else MaterialTheme.colorScheme.surfaceContainerHighest,
                ),
            )
        }
    }
}
