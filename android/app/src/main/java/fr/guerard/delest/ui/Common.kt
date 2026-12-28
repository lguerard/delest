@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package fr.guerard.delest.ui

import androidx.annotation.DrawableRes
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import fr.guerard.delest.Explain
import fr.guerard.delest.Item
import fr.guerard.delest.Overview
import fr.guerard.delest.R
import fr.guerard.delest.bytes
import fr.guerard.delest.formats
import fr.guerard.delest.pct
import java.net.URI
import java.net.URLEncoder

/** The server's address, to link titles to Radarr (:7878) and Sonarr (:8989) on the same host. */
val LocalServer = staticCompositionLocalOf<String?> { null }

/** Opens the hand search of a title (App shows the dialog). */
val LocalSearch = staticCompositionLocalOf<(Item) -> Unit> { {} }

/** Opens a title's sheet (App shows the dialog). */
val LocalDetails = staticCompositionLocalOf<(Item) -> Unit> { {} }

/** Puts a title back in the queue, first in line (App calls the view model). */
val LocalRequeue = staticCompositionLocalOf<(Item, Boolean) -> Unit> { { _, _ -> } }

/** Stops waiting for a replacement (App calls the view model). */
val LocalAbandon = staticCompositionLocalOf<(Item) -> Unit> { {} }

/** « abandonner » : for a replacement whose torrent was deleted. Asks first. */
@Composable
fun AbandonButton(item: Item) {
    val abandon = LocalAbandon.current
    var ask by remember { mutableStateOf(false) }
    IconButton(onClick = { ask = true }) {
        Icon(painterResource(R.drawable.ic_close), contentDescription = "abandonner", modifier = Modifier.size(20.dp))
    }
    if (ask) AlertDialog(
        onDismissRequest = { ask = false },
        title = { Text("Abandonner ce remplacement ?") },
        text = {
            Text(
                "Délest n'attendra plus « ${item.label} ». Ton fichier actuel reste. " +
                    "Si le torrent est encore sur la seedbox, il n'est pas supprimé.",
            )
        },
        confirmButton = { TextButton(onClick = { ask = false; abandon(item) }) { Text("Abandonner") } },
        dismissButton = { TextButton(onClick = { ask = false }) { Text("Annuler") } },
    )
}

/** Checked or set aside: « revérifier » ; already in the queue: « en premier ». */
fun Item.requeueable(): Boolean = SEARCHABLE.matches(key) &&
    (status == "checked" || status == "failed" || (status == "candidate" && !soon))

/**
 * « revérifier » : back in the queue, first in line; Délest checks it at its
 * next turn with the usual rules. Asks first, and whether to retry the
 * releases already rejected for their languages.
 */
@Composable
fun RequeueButton(item: Item) {
    if (!item.requeueable()) return
    var ask by remember { mutableStateOf(false) }
    val first = item.status == "candidate"
    IconButton(onClick = { ask = true }) {
        Icon(painterResource(R.drawable.ic_refresh), contentDescription = if (first) "en premier" else "revérifier",
            modifier = Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
    }
    if (ask) RequeueDialog(item, onClose = { ask = false })
}

@Composable
fun RequeueDialog(item: Item, onClose: () -> Unit, onDone: () -> Unit = {}) {
    val requeue = LocalRequeue.current
    var retry by remember { mutableStateOf(false) }
    val what = if (item.kind == "movie") "films" else "saisons"
    AlertDialog(
        onDismissRequest = onClose,
        icon = { Ico(R.drawable.ic_refresh, Modifier.size(24.dp)) },
        title = { Text("Remettre en tête de file ?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    "« ${item.label} » sera revérifié au prochain tour des $what, avec les règles " +
                        "habituelles : seule une release au même contenu, plus légère, est prise.",
                )
                if (item.rejected > 0) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable { retry = !retry },
                    ) {
                        Checkbox(checked = retry, onCheckedChange = { retry = it })
                        Text(
                            "Retenter aussi ${item.rejected} release(s) déjà écartée(s) pour leurs langues " +
                                "(revérifiées à l'import)",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = { onClose(); onDone(); requeue(item, retry) }) { Text("Remettre") } },
        dismissButton = { TextButton(onClick = onClose) { Text("Annuler") } },
    )
}

private val SEARCHABLE = Regex("movie:\\d+|season:\\d+:\\d+")

fun Item.searchable(): Boolean = SEARCHABLE.matches(key)

/** « rechercher » : list a title's releases and pick one (films and seasons only). */
@Composable
fun SearchButton(item: Item) {
    if (!SEARCHABLE.matches(item.key)) return
    val open = LocalSearch.current
    IconButton(onClick = { open(item) }) {
        Icon(painterResource(R.drawable.ic_search), contentDescription = "rechercher", modifier = Modifier.size(20.dp),
            tint = MaterialTheme.colorScheme.primary)
    }
}

/** Search and Films/Séries filter, shared by the list tabs. */
/** How the lists of titles are sorted; [USUAL]: each list's own order. */
enum class Sort(val label: String) {
    USUAL("Tri habituel"), SIZE("Plus gros fichiers"), WEIGHT("Plus lourds par minute"),
    OLD("Vérifiés il y a longtemps"), RECENT("Vérifiés récemment"), GAIN("Plus gros gains"),
}

data class Filter(
    val query: String = "", val kind: String = "", val sort: Sort = Sort.USUAL,
    /** 2160, 1080 or 720 (and below); movies only. */
    val resolution: Int = 0, val minGb: Int = 0, val rejected: Boolean = false,
) {
    /** Narrowed by something else than the kind. */
    val narrow get() = query.isNotBlank() || resolution > 0 || minGb > 0 || rejected
    val active get() = sort != Sort.USUAL || resolution > 0 || minGb > 0 || rejected

    /** The titles kept, in the chosen order (or as they came). */
    fun apply(list: List<Item>, d: Overview): List<Item> {
        val out = list.filter { i ->
            val r = i.resolution
            matches(i) && (resolution == 0 || (r != null && if (resolution == 720) r <= 720 else r == resolution)) &&
                (minGb == 0 || i.weighs > minGb * 1024.0 * 1024 * 1024) && (!rejected || i.rejected > 0)
        }
        return when (sort) {
            Sort.USUAL -> out
            Sort.SIZE -> out.sortedByDescending { it.weighs }
            Sort.WEIGHT -> out.sortedByDescending { it.weight }
            Sort.OLD -> out.sortedBy { it.seen ?: Double.MAX_VALUE }
            Sort.RECENT -> out.sortedByDescending { it.seen ?: 0.0 }
            Sort.GAIN -> {
                val won = d.lightened.groupBy { it.key }.mapValues { (_, g) -> g.sumOf { it.before!! - it.after!! } }
                out.sortedByDescending { won[it.key] ?: 0.0 }
            }
        }
    }

    private val Item.weighs get() = if (size > 0) size else before ?: 0.0
    private val Item.seen get() = checkedAt ?: at

    fun matches(label: String, key: String, kind: String): Boolean {
        if (this.kind.isNotEmpty() && kind != this.kind && !key.startsWith(this.kind)) return false
        return query.isBlank() || label.contains(query.trim(), ignoreCase = true)
    }

    fun matches(i: Item) = matches(i.label, i.key, i.kind)
}

@Composable
fun Ico(@DrawableRes id: Int, modifier: Modifier = Modifier.size(20.dp), tint: Color = Color.Unspecified) {
    Icon(
        painterResource(id), contentDescription = null, modifier = modifier,
        tint = if (tint == Color.Unspecified) androidx.compose.material3.LocalContentColor.current else tint,
    )
}

fun kindIcon(kind: String) = if (kind == "movie") R.drawable.ic_film else R.drawable.ic_tv

@Composable
fun resultColor(result: String?): Color {
    val s = LocalStatus.current
    return when (result) {
        "imported", "ok" -> s.ok
        "grabbed", "candidate", "long" -> MaterialTheme.colorScheme.primary
        "failed", "lost", "rejected", "bad" -> s.bad
        "alert", "pending", "warn" -> s.warn
        "old", "settings", "adopted", "info" -> s.info
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
}

@Composable
fun Pill(text: String, color: Color, modifier: Modifier = Modifier) {
    Surface(shape = CircleShape, color = color.copy(alpha = 0.14f), modifier = modifier) {
        Text(
            text, color = color, style = MaterialTheme.typography.labelMedium, maxLines = 1,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp),
        )
    }
}

@Composable
fun Meta(text: String, modifier: Modifier = Modifier, maxLines: Int = Int.MAX_VALUE) {
    Text(
        text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = modifier, maxLines = maxLines, overflow = TextOverflow.Ellipsis,
    )
}

@Composable
fun KindTag(kind: String) {
    Surface(shape = RoundedCornerShape(6.dp), color = MaterialTheme.colorScheme.surfaceContainerHighest) {
        Text(
            if (kind == "movie") "Film" else "Saison", style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
        )
    }
}

/** Opens the title's sheet when tapped, like its name. */
@Composable
fun Poster(item: Item, small: Boolean = false) {
    val open = LocalDetails.current
    PosterImage(
        item, if (small) 36.dp else 56.dp, if (small) 6.dp else 10.dp,
        if (item.searchable()) Modifier.clickable(onClickLabel = "Voir la fiche") { open(item) } else Modifier,
    )
}

@Composable
fun PosterImage(item: Item, w: Dp, radius: Dp, onTop: Modifier = Modifier) {
    val small = w < 50.dp
    val mod = Modifier.width(w).height(w * 1.5f).clip(RoundedCornerShape(radius))
        .background(MaterialTheme.colorScheme.surfaceContainerHighest).then(onTop)
    // TMDB gives the original (several MB): a thumbnail is enough.
    val url = item.poster?.replace("/t/p/original/", if (w > 100.dp) "/t/p/w342/" else "/t/p/w185/")
    if (url != null && url.startsWith("https://")) {
        AsyncImage(model = url, contentDescription = null, contentScale = ContentScale.Crop, modifier = mod)
    } else {
        Box(mod, contentAlignment = Alignment.Center) {
            Ico(kindIcon(item.kind), Modifier.size(if (small) 16.dp else 22.dp), MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

fun arrLink(server: String?, item: Item, links: Map<String, String>): String? {
    val slug = item.slug ?: return null
    links[item.kind]?.let { return it + (if (item.kind == "movie") "/movie/" else "/series/") + URLEncoder.encode(slug, "UTF-8").replace("+", "%20") }
    val u = runCatching { URI(server ?: return null) }.getOrNull() ?: return null
    val host = u.host ?: return null
    val (port, path) = if (item.kind == "movie") 7878 to "/movie/" else 8989 to "/series/"
    val h = if (host.contains(':')) "[$host]" else host
    return "${u.scheme}://$h:$port$path" + URLEncoder.encode(slug, "UTF-8").replace("+", "%20")
}

@Composable
fun TitleText(item: Item, modifier: Modifier = Modifier, maxLines: Int = 2) {
    val open = LocalDetails.current
    Text(
        item.label, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
        maxLines = maxLines, overflow = TextOverflow.Ellipsis,
        color = MaterialTheme.colorScheme.onSurface,
        modifier = if (item.searchable()) modifier.clickable(onClickLabel = "Voir la fiche") { open(item) } else modifier,
    )
}

@Composable
fun Banner(text: String, color: Color, @DrawableRes icon: Int = R.drawable.ic_alert) {
    Surface(shape = RoundedCornerShape(16.dp), color = color.copy(alpha = 0.12f), modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Ico(icon, Modifier.size(20.dp), color)
            Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurface)
        }
    }
}

@Composable
fun Empty(@DrawableRes icon: Int, text: String) {
    Column(
        Modifier.fillMaxWidth().padding(vertical = 48.dp, horizontal = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Box(
            Modifier.size(64.dp).clip(CircleShape).background(MaterialTheme.colorScheme.secondaryContainer),
            contentAlignment = Alignment.Center,
        ) { Ico(icon, Modifier.size(28.dp), MaterialTheme.colorScheme.onSecondaryContainer) }
        Text(text, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** A longer cut picked by hand: no limit, only the difference matters. */
@Composable
fun LongSizes(before: Double?, after: Double?, label: String) {
    if (before == null || after == null || before <= 0.0 || after <= 0.0) return
    val diff = after - before
    Text(
        "$label ${bytes(after)} au lieu de ${bytes(before)} (" + (if (diff > 0) "+" else "−") +
            bytes(kotlin.math.abs(diff)) + ") · version longue",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
}

/** The release against the current size, with the limit (ratio) as a marker. */
@Composable
fun Gauge(before: Double?, after: Double?, label: String, ratio: Double, modifier: Modifier = Modifier) {
    if (before == null || after == null || before <= 0.0 || after <= 0.0) return
    val r = after / before
    val ok = r <= ratio
    val fill = if (ok) LocalStatus.current.ok else LocalStatus.current.warn
    val track = MaterialTheme.colorScheme.surfaceContainerHighest
    val mark = MaterialTheme.colorScheme.onSurface
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Canvas(Modifier.fillMaxWidth().height(10.dp)) {
            val rad = CornerRadius(size.height / 2, size.height / 2)
            drawRoundRect(track, cornerRadius = rad)
            drawRoundRect(fill, size = Size(size.width * r.coerceIn(0.0, 1.0).toFloat(), size.height), cornerRadius = rad)
            val x = size.width * ratio.coerceIn(0.0, 1.0).toFloat()
            drawLine(mark, Offset(x, -3.dp.toPx()), Offset(x, size.height + 3.dp.toPx()), strokeWidth = 2.dp.toPx())
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                buildAnnotatedString {
                    append("$label ")
                    withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(bytes(after)) }
                    append(" · ${pct(r)} de ${bytes(before)}")
                },
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            Text(
                if (ok) "−" + bytes(before - after) else "limite " + pct(ratio),
                style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold, color = fill,
            )
        }
    }
}

@Composable
fun ReleaseText(text: String) {
    Text(
        text, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 3, overflow = TextOverflow.Ellipsis,
    )
}

/** What a check looked at: the current file, where releases stopped, the closest ones. */
@Composable
fun ExplainPanel(key: String, e: Explain) {
    var open by rememberSaveable(key) { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable { open = !open }
                .padding(vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                "${e.seen} release(s) examinées", style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.primary, modifier = Modifier.weight(1f),
            )
            Ico(if (open) R.drawable.ic_chev_up else R.drawable.ic_chev, Modifier.size(18.dp), MaterialTheme.colorScheme.primary)
        }
        AnimatedVisibility(open) {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 4.dp)) {
                val keep = buildList {
                    if (e.keep.isNotEmpty()) add("à garder : " + e.keep.joinToString(", "))
                    if (e.cut.isNotEmpty()) add("version : " + e.cut.joinToString(", "))
                    else if (e.longCut) add("version longue")
                    val audio = e.langs["audio"].orEmpty()
                    val subs = e.langs["subs"].orEmpty()
                    if (audio.isNotEmpty() || subs.isNotEmpty()) add(
                        "langues à garder : " + listOfNotNull(
                            audio.takeIf { it.isNotEmpty() }?.let { "audio " + it.joinToString(", ") },
                            subs.takeIf { it.isNotEmpty() }?.let { "sous-titres " + it.joinToString(", ") },
                        ).joinToString(" · "),
                    )
                }
                Meta("Actuel : ${bytes(e.size)}, score ${fr.guerard.delest.num(e.score)}" +
                    if (keep.isNotEmpty()) " · " + keep.joinToString(" · ") else "")
                if (e.stages.isNotEmpty()) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        e.stages.forEach { (k, n) -> Pill("$k  $n", MaterialTheme.colorScheme.onSurfaceVariant) }
                    }
                }
                if (e.closest.isEmpty()) Meta("Aucune release trouvée.")
                else {
                    Meta("Les plus proches d'être prises :")
                    e.closest.forEach { r ->
                        val kept = r.stage == 9
                        Surface(
                            shape = RoundedCornerShape(12.dp),
                            color = if (kept) LocalStatus.current.ok.copy(alpha = 0.08f)
                            else MaterialTheme.colorScheme.surfaceContainerHigh,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(
                                    r.title, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurface,
                                )
                                val meta = listOfNotNull(
                                    r.indexer, r.resolution?.let { it + "p" }, formats(r.formats).joinToString(" · ").ifEmpty { null },
                                ).joinToString(" — ")
                                if (meta.isNotEmpty()) Meta(meta)
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Text(bytes(r.size), style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
                                    Meta(
                                        (if (e.size > 0) pct(r.size / e.size) + " · " else "") + "score " +
                                            fr.guerard.delest.num(r.score),
                                    )
                                    Spacer(Modifier.weight(1f))
                                    Pill(r.step, if (kept) LocalStatus.current.ok else MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                if (r.why.isNotEmpty()) Meta(r.why)
                            }
                        }
                    }
                }
            }
        }
    }
}

/**
 * Exclude a film, or a whole series (from one of its seasons); « rétablir »
 * for what was excluded by hand. Excluding asks first, as on the page.
 */
@Composable
fun ExcludeButton(item: Item, onExclude: (Item, Boolean) -> Unit, compact: Boolean = false) {
    val key = item.excludeKey ?: return
    val series = key.startsWith("series:")
    val back = item.handExcluded
    var ask by remember { mutableStateOf(false) }
    val label = if (back) "rétablir" else if (series) "exclure la série" else "exclure"
    val icon = if (back) R.drawable.ic_undo else R.drawable.ic_ban
    val click: () -> Unit = { if (back) onExclude(item, false) else { ask = true } }
    if (compact) {
        IconButton(onClick = click) {
            Icon(painterResource(icon), contentDescription = label, modifier = Modifier.size(20.dp),
                tint = if (back) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
        }
    } else {
        OutlinedButton(onClick = click) {
            Ico(icon, Modifier.size(16.dp))
            Spacer(Modifier.width(6.dp))
            Text(label.replaceFirstChar { it.uppercase() })
        }
    }
    if (ask) {
        val name = item.excludeLabel ?: item.label
        AlertDialog(
            onDismissRequest = { ask = false },
            icon = { Ico(R.drawable.ic_ban, Modifier.size(24.dp)) },
            title = { Text(if (series) "Exclure la série ?" else "Exclure ce film ?") },
            text = {
                Text(
                    "« $name » ne sera plus jamais vérifié" + (if (series) " (aucune de ses saisons)" else "") +
                        ". Rétablissable dans Exclus.",
                )
            },
            confirmButton = { TextButton(onClick = { ask = false; onExclude(item, true) }) { Text("Exclure") } },
            dismissButton = { TextButton(onClick = { ask = false }) { Text("Annuler") } },
        )
    }
}

@Composable
fun FilterBar(filter: Filter, titles: Boolean, onChange: (Filter) -> Unit) {
    Column(
        Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surface)
            .padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        OutlinedTextField(
            value = filter.query, onValueChange = { onChange(filter.copy(query = it)) },
            modifier = Modifier.fillMaxWidth(), singleLine = true, shape = CircleShape,
            placeholder = { Text("Rechercher un titre") },
            leadingIcon = { Ico(R.drawable.ic_search) },
            trailingIcon = {
                if (filter.query.isNotEmpty()) {
                    IconButton(onClick = { onChange(filter.copy(query = "")) }) { Ico(R.drawable.ic_close) }
                }
            },
        )
        val kinds = listOf("" to "Tout", "movie" to "Films", "season" to "Séries")
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            kinds.forEachIndexed { i, (k, name) ->
                SegmentedButton(
                    selected = filter.kind == k, onClick = { onChange(filter.copy(kind = k)) },
                    shape = SegmentedButtonDefaults.itemShape(index = i, count = kinds.size),
                ) { Text(name) }
            }
        }
        if (titles) Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            Pick(Sort.entries.map { it to it.label }, filter.sort, Sort.USUAL) { onChange(filter.copy(sort = it)) }
            Pick(
                listOf(0 to "Résolution", 2160 to "Films en 2160p", 1080 to "Films en 1080p", 720 to "Films en 720p ou moins"),
                filter.resolution, 0,
            ) { onChange(filter.copy(resolution = it)) }
            Pick(listOf(0, 10, 20, 40, 60, 100).map { it to if (it == 0) "Taille" else "Plus de $it Go" }, filter.minGb, 0) {
                onChange(filter.copy(minGb = it))
            }
            FilterChip(
                selected = filter.rejected, onClick = { onChange(filter.copy(rejected = !filter.rejected)) },
                label = { Text("Déjà écartées") },
            )
            if (filter.active) TextButton(onClick = { onChange(Filter(filter.query, filter.kind)) }) { Text("Effacer") }
        }
    }
}

/** A filter chip that opens a menu; highlighted once it is not [usual] any more. */
@Composable
private fun <T> Pick(options: List<Pair<T, String>>, value: T, usual: T, onPick: (T) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        FilterChip(
            selected = value != usual, onClick = { open = true },
            label = { Text(options.first { it.first == value }.second) },
            trailingIcon = { Ico(R.drawable.ic_chev, Modifier.size(18.dp)) },
        )
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { (v, name) ->
                DropdownMenuItem(
                    text = { Text(name, fontWeight = if (v == value) FontWeight.Bold else FontWeight.Normal) },
                    onClick = { open = false; onPick(v) },
                    trailingIcon = { if (v == value) Ico(R.drawable.ic_check, Modifier.size(18.dp)) },
                )
            }
        }
    }
}
