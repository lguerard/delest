@file:OptIn(ExperimentalLayoutApi::class)

package fr.guerard.delest.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import fr.guerard.delest.DelestViewModel
import fr.guerard.delest.Overview
import fr.guerard.delest.R
import fr.guerard.delest.UmDup
import fr.guerard.delest.UmItem
import fr.guerard.delest.UmLookup
import fr.guerard.delest.UmMatch
import fr.guerard.delest.bytes
import kotlinx.coroutines.launch

// « Non suivis » : folders that neither Radarr nor Sonarr tracks. Nothing
// happens unless a folder is picked, one at a time: the title is looked up,
// then added at that very folder (no search, no download, no move).

private val PADDING = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 24.dp)

private fun UmItem.uiKind() = if (kind == "movie") "movie" else "season"

@Composable
fun UnmanagedScreen(d: Overview, filter: Filter, vm: DelestViewModel) {
    val all = d.unmanaged.items.filter { filter.matches(it.name, "", it.uiKind()) }
    val shown = all.filter { !it.hidden && !it.isDup }
    val dups = all.filter { !it.hidden && it.isDup }
    val hidden = all.filter { it.hidden }
    LazyColumn(contentPadding = PADDING, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item(key = "intro") {
            Meta(
                "Dossiers que ni Radarr ni Sonarr ne suivent. Rien ne change sans ton choix : « Surveiller » " +
                    "ajoute le titre à son dossier même, un dossier à la fois.",
                Modifier.padding(horizontal = 4.dp),
            )
        }
        d.unmanaged.errors.forEach { (app, err) ->
            item(key = "err:$app") { Banner("$app : dossiers illisibles ($err)", LocalStatus.current.bad) }
        }
        if (shown.isEmpty()) item(key = "empty") {
            Empty(
                R.drawable.ic_check,
                if (hidden.isNotEmpty() || dups.isNotEmpty()) "Rien d'autre que les doublons et les dossiers masqués."
                else "Tout est suivi par Radarr ou Sonarr.",
            )
        }
        items(shown.take(300), key = { u -> "um:" + u.path }) { u -> UmCard(u, vm) }
        if (dups.isNotEmpty()) item(key = "dups") { DupGroup(dups, vm) }
        if (hidden.isNotEmpty()) item(key = "hidden") { HiddenGroup(hidden.map { it.name }) { i -> vm.unmanagedHide(hidden[i], false) } }
    }
}

@Composable
private fun UmCard(um: UmItem, vm: DelestViewModel) {
    var open by rememberSaveable(um.path) { mutableStateOf(false) }
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.Top) {
                Box(
                    Modifier.size(36.dp, 54.dp).clip(RoundedCornerShape(6.dp))
                        .background(MaterialTheme.colorScheme.surfaceContainerHighest),
                    contentAlignment = Alignment.Center,
                ) { Ico(kindIcon(um.uiKind()), Modifier.size(16.dp), MaterialTheme.colorScheme.onSurfaceVariant) }
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(um.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        KindTag(um.uiKind())
                        if (um.duplicate != null) Pill("Doublon", LocalStatus.current.warn)
                    }
                    Meta(um.app + " · " + um.path)
                    um.duplicate?.let { d -> Meta(dupText(um.app, d)) }
                }
                IconButton(onClick = { vm.unmanagedHide(um, true) }) {
                    Icon(
                        painterResource(R.drawable.ic_ban), contentDescription = "masquer", Modifier.size(20.dp),
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
            // un doublon avec fichier n'a rien à surveiller ; sans fichier (film), sa fiche peut reprendre ce dossier
            val dup = um.duplicate
            val can = dup == null || (!dup.hasFile && um.kind == "movie")
            if (!open && can) {
                FilledTonalButton(onClick = { open = true }) { Text(if (dup != null) "Rattacher…" else "Surveiller…") }
            }
            AnimatedVisibility(open) { if (open) AdoptPanel(um, vm) { open = false } }
        }
    }
}

@Composable
private fun AdoptPanel(um: UmItem, vm: DelestViewModel, onClose: () -> Unit) {
    val scope = rememberCoroutineScope()
    var look by remember(um.path) { mutableStateOf<UmLookup?>(null) }
    var loading by remember(um.path) { mutableStateOf(false) }
    var error by remember(um.path) { mutableStateOf<String?>(null) }
    var term by rememberSaveable(um.path) { mutableStateOf("") }
    var sel by rememberSaveable(um.path) { mutableStateOf<Int?>(null) }
    var profile by rememberSaveable(um.path) { mutableStateOf<Int?>(null) }
    var busy by remember(um.path) { mutableStateOf(false) }

    fun lookup(t: String?) {
        loading = true
        error = null
        scope.launch {
            try {
                val r = vm.unmanagedLookup(um, t)
                look = r
                term = r.query
                sel = r.matches.firstOrNull { m -> !m.inLibrary || m.relink }?.id
                if (profile == null || r.profiles.none { p -> p.first == profile }) profile = r.profile
            } catch (e: Exception) {
                error = "Recherche impossible : " + DelestViewModel.friendly(e)
            }
            loading = false
        }
    }
    LaunchedEffect(um.path) { if (look == null) lookup(term.ifBlank { null }) }

    Surface(shape = RoundedCornerShape(14.dp), color = MaterialTheme.colorScheme.surfaceContainerHigh) {
        Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            error?.let { e -> Text(e, color = LocalStatus.current.bad, style = MaterialTheme.typography.bodyMedium) }
            val l = look
            if (loading && l == null) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                    Meta("Recherche du titre…")
                }
            }
            if (l != null) {
                Meta(
                    "${l.files.size} fichier(s) : " + l.files.take(3).joinToString(", ") { f -> "${f.name} (${bytes(f.size)})" } +
                        if (l.files.size > 3) "…" else "",
                )
                if (!l.adoptable) {
                    Text(l.why, style = MaterialTheme.typography.bodyMedium)
                } else {
                    OutlinedTextField(
                        value = term, onValueChange = { v -> term = v }, singleLine = true,
                        modifier = Modifier.fillMaxWidth(), label = { Text("Titre") },
                        supportingText = { Text(if (um.kind == "movie") "ou tmdb:27205" else "ou tvdb:371980") },
                        trailingIcon = {
                            if (loading) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                            else IconButton(onClick = { if (term.isNotBlank()) lookup(term) }) { Ico(R.drawable.ic_search) }
                        },
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                        keyboardActions = KeyboardActions(onSearch = { if (term.isNotBlank()) lookup(term) }),
                    )
                    if (l.matches.isEmpty()) Meta("Aucun titre trouvé : essaie une autre recherche.")
                    l.matches.forEach { m -> MatchRow(m, l.app, m.id == sel) { sel = m.id } }
                    val relink = l.matches.firstOrNull { m -> m.id == sel }?.relink == true
                    if (l.profiles.isNotEmpty() && !relink) {
                        Text("Profil de qualité", style = MaterialTheme.typography.labelLarge)
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            l.profiles.forEach { (id, name) ->
                                FilterChip(selected = profile == id, onClick = { profile = id }, label = { Text(name) })
                            }
                        }
                    }
                    Button(
                        onClick = {
                            val id = sel
                            val p = profile
                            if (id != null && p != null) {
                                busy = true
                                scope.launch {
                                    if (!vm.unmanagedAdopt(um, id, p)) busy = false
                                }
                            }
                        },
                        enabled = sel != null && profile != null && !busy, modifier = Modifier.fillMaxWidth(),
                    ) { Text(if (busy) "Ajout…" else (if (relink) "Rattacher à la fiche " else "Surveiller avec ") + l.app) }
                    Meta(
                        if (relink) "Seul le dossier de la fiche change : elle garde son profil, rien n'est téléchargé ni " +
                            "déplacé. ${l.app} reconnaît le fichier, puis Délest le vérifie comme les autres."
                        else "Rien n'est téléchargé ni déplacé : ${l.app} reconnaît le fichier déjà là, puis Délest le " +
                            "vérifie comme les autres (mêmes langues, même qualité, plus léger).",
                    )
                }
            }
            Row {
                if (error != null && look == null) TextButton(onClick = { lookup(term.ifBlank { null }) }) { Text("Réessayer") }
                Spacer(Modifier.weight(1f))
                TextButton(onClick = onClose) { Text("Fermer") }
            }
        }
    }
}

@Composable
private fun MatchRow(m: UmMatch, app: String, selected: Boolean, onPick: () -> Unit) {
    val c = MaterialTheme.colorScheme
    Surface(
        shape = RoundedCornerShape(12.dp),
        color = if (selected) c.secondaryContainer else c.surface,
        border = BorderStroke(if (selected) 2.dp else 1.dp, if (selected) c.primary else c.outlineVariant),
        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
            .clickable(enabled = !m.inLibrary || m.relink, onClick = onPick),
    ) {
        Row(Modifier.padding(8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            val mod = Modifier.size(36.dp, 54.dp).clip(RoundedCornerShape(6.dp)).background(c.surfaceContainerHighest)
            val url = m.poster
            if (url != null && url.startsWith("https://")) {
                AsyncImage(model = url, contentDescription = null, contentScale = ContentScale.Crop, modifier = mod)
            } else Box(mod)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(
                    m.title + (m.year?.let { " ($it)" } ?: ""), style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = if (m.inLibrary && !m.relink) c.onSurfaceVariant else c.onSurface,
                )
                Text(
                    when {
                        m.relink -> "dans $app, sans fichier : la fiche reprendra ce dossier"
                        m.inLibrary -> "déjà dans $app" + (if (m.hasFile == false) "" else ", avec son fichier") +
                            (m.libraryPath?.let { " ($it)" } ?: "") + " : ce dossier en est un doublon"
                        else -> m.overview
                    },
                    style = MaterialTheme.typography.bodySmall, color = c.onSurfaceVariant,
                    maxLines = 2, overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

private fun dupText(app: String, d: UmDup): String =
    "déjà dans $app : ${d.path} · " + if (d.hasFile) "avec son fichier" + (if (d.size > 0) " (${bytes(d.size)})" else "")
    else "sans fichier"

/** Folders whose title the *arr already tracks, with its file, at another folder. */
@Composable
private fun DupGroup(dups: List<UmItem>, vm: DelestViewModel) {
    var open by rememberSaveable { mutableStateOf(false) }
    Card(
        shape = RoundedCornerShape(20.dp), modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Row(
            Modifier.fillMaxWidth().clickable { open = !open }.padding(16.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Doublons : déjà suivis ailleurs", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            Surface(shape = CircleShape, color = MaterialTheme.colorScheme.secondaryContainer) {
                Text(
                    dups.size.toString(), style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSecondaryContainer,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 2.dp),
                )
            }
            Ico(if (open) R.drawable.ic_chev_up else R.drawable.ic_chev, Modifier.size(20.dp))
        }
        AnimatedVisibility(open) {
            Column(
                Modifier.padding(start = 12.dp, end = 12.dp, bottom = 12.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Meta(
                    "Radarr/Sonarr ont déjà ces titres (même id TMDb/TVDB dans le nom), avec leur fichier, ailleurs. " +
                        "Ces dossiers font double emploi : à masquer, ou à supprimer à la main une fois la bonne copie choisie.",
                )
                dups.take(300).forEach { UmCard(it, vm) }
            }
        }
    }
}

@Composable
fun HiddenGroup(names: List<String>, onShow: (Int) -> Unit) {
    var open by rememberSaveable { mutableStateOf(false) }
    Card(
        shape = RoundedCornerShape(20.dp), modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Row(
            Modifier.fillMaxWidth().clickable { open = !open }.padding(16.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Masqués", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            Surface(shape = CircleShape, color = MaterialTheme.colorScheme.secondaryContainer) {
                Text(
                    names.size.toString(), style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSecondaryContainer,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 2.dp),
                )
            }
            Ico(if (open) R.drawable.ic_chev_up else R.drawable.ic_chev, Modifier.size(20.dp))
        }
        AnimatedVisibility(open) {
            Column(Modifier.padding(bottom = 8.dp)) {
                names.forEachIndexed { i, name ->
                    if (i > 0) HorizontalDivider(
                        Modifier.padding(horizontal = 16.dp),
                        color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f),
                    )
                    Row(
                        Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 2.dp, bottom = 2.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            name, style = MaterialTheme.typography.titleSmall, maxLines = 1,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(vertical = 8.dp),
                        )
                        TextButton(onClick = { onShow(i) }) {
                            Ico(R.drawable.ic_undo, Modifier.size(16.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("afficher")
                        }
                    }
                }
            }
        }
    }
    Spacer(Modifier.height(4.dp))
}
