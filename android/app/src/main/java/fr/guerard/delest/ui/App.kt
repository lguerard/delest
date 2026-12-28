@file:OptIn(ExperimentalMaterial3Api::class)

package fr.guerard.delest.ui

import androidx.activity.compose.BackHandler
import androidx.annotation.DrawableRes
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import fr.guerard.delest.DelestViewModel
import fr.guerard.delest.Item
import fr.guerard.delest.R
import fr.guerard.delest.UiState
import fr.guerard.delest.nowSec
import kotlinx.coroutines.delay

private enum class Tab(val label: String, @DrawableRes val icon: Int) {
    Overview("Aperçu", R.drawable.ic_grid),
    Checked("Vérifiés", R.drawable.ic_inbox),
    Queue("File", R.drawable.ic_list),
    Excluded("Exclus", R.drawable.ic_ban),
    Journal("Journal", R.drawable.ic_pulse),
}

@Composable
fun DelestApp(vm: DelestViewModel = viewModel()) {
    val state by vm.state.collectAsStateWithLifecycle()
    if (state.server == null) SetupScreen(state, vm::connect) else MainScreen(state, vm)
}

// ---------------------------------------------------------------- First launch

@Composable
private fun SetupScreen(state: UiState, onConnect: (String) -> Unit) {
    var address by rememberSaveable { mutableStateOf("") }
    Surface(color = MaterialTheme.colorScheme.surface, modifier = Modifier.fillMaxSize()) {
        Column(
            Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
        ) {
            Box(
                Modifier.size(88.dp).clip(RoundedCornerShape(28.dp)).background(MaterialTheme.colorScheme.primaryContainer),
                contentAlignment = Alignment.Center,
            ) { Ico(R.drawable.ic_logo, Modifier.size(44.dp), MaterialTheme.colorScheme.onPrimaryContainer) }
            Spacer(Modifier.height(20.dp))
            Text("Délest", style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(8.dp))
            Text(
                "Allège la médiathèque : chaque film ou saison est remplacé par une release plus légère, " +
                    "au contenu identique.",
                style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.widthIn(max = 420.dp),
            )
            Spacer(Modifier.height(32.dp))
            Column(Modifier.widthIn(max = 420.dp).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(
                    value = address, onValueChange = { address = it }, modifier = Modifier.fillMaxWidth(),
                    label = { Text("Adresse de la page Délest") },
                    placeholder = { Text("192.168.1.10:8098") },
                    leadingIcon = { Ico(R.drawable.ic_server) },
                    singleLine = true, isError = state.setupError != null,
                    supportingText = { Text(state.setupError ?: "Sur le réseau local ou via Tailscale (port DELEST_PORT, 8098 par défaut).") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Go),
                    keyboardActions = KeyboardActions(onGo = { if (!state.connecting) onConnect(address) }),
                )
                Button(
                    onClick = { onConnect(address) }, enabled = !state.connecting && address.isNotBlank(),
                    modifier = Modifier.fillMaxWidth().height(52.dp),
                ) {
                    if (state.connecting) {
                        CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = MaterialTheme.colorScheme.onPrimary)
                    } else Text("Se connecter")
                }
                Surface(shape = RoundedCornerShape(16.dp), color = MaterialTheme.colorScheme.surfaceContainerHigh) {
                    Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Ico(R.drawable.ic_alert, Modifier.size(20.dp), MaterialTheme.colorScheme.onSurfaceVariant)
                        Text(
                            "La page de Délest n'a pas de connexion : elle peut exclure des titres et changer le rythme. " +
                                "Gardez-la sur le réseau local ou Tailscale, jamais exposée sur Internet.",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------- Main screen

@Composable
private fun MainScreen(state: UiState, vm: DelestViewModel) {
    var tabIndex by rememberSaveable { mutableIntStateOf(0) }
    val tab = Tab.entries[tabIndex]
    var query by rememberSaveable { mutableStateOf("") }
    var kind by rememberSaveable { mutableStateOf("") }
    var sort by rememberSaveable { mutableStateOf(Sort.USUAL) }
    var resolution by rememberSaveable { mutableIntStateOf(0) }
    var minGb by rememberSaveable { mutableIntStateOf(0) }
    var rejected by rememberSaveable { mutableStateOf(false) }
    val filter = Filter(query, kind, sort, resolution, minGb, rejected)
    var now by remember { mutableDoubleStateOf(nowSec()) }
    var pulling by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var unmanaged by rememberSaveable { mutableStateOf(false) }
    var longCuts by rememberSaveable { mutableStateOf(false) }
    val extra = unmanaged || longCuts          // un écran du menu ⋮, par-dessus les onglets
    var searchFor by remember { mutableStateOf<Item?>(null) }
    var searchLong by remember { mutableStateOf(false) }
    var sheetFor by remember { mutableStateOf<Item?>(null) }
    val snackbar = remember { SnackbarHostState() }
    val uri = LocalUriHandler.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle

    // As on the page: data every minute while visible, times every 15 s.
    LaunchedEffect(state.server) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                vm.load(false)
                delay(60_000)
            }
        }
    }
    // In between, a version number tells whether anything changed.
    LaunchedEffect(state.server) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                delay(10_000)
                vm.peek()
            }
        }
    }
    LaunchedEffect(Unit) {
        while (true) {
            delay(15_000)
            now = nowSec()
        }
    }
    LaunchedEffect(state.data) { now = nowSec() }
    LaunchedEffect(state.loading) { if (!state.loading) pulling = false }
    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            vm.messageShown()
        }
    }
    BackHandler(enabled = tab != Tab.Overview && !extra) { tabIndex = 0 }
    BackHandler(enabled = extra) { unmanaged = false; longCuts = false }

    val scroll = TopAppBarDefaults.pinnedScrollBehavior()
    val d = state.data
    // The overview's scene goes up behind the top bar, which only fills in once scrolled.
    val scene = d != null && tab == Tab.Overview && !extra
    LaunchedEffect(tab, extra) { scroll.state.contentOffset = 0f }
    Scaffold(
        modifier = Modifier.nestedScroll(scroll.nestedScrollConnection),
        snackbarHost = { SnackbarHost(snackbar) },
        topBar = {
            TopAppBar(
                scrollBehavior = scroll,
                navigationIcon = {
                    if (extra) IconButton(onClick = { unmanaged = false; longCuts = false }) {
                        Icon(painterResource(R.drawable.ic_back), contentDescription = "Retour", Modifier.size(22.dp))
                    }
                },
                title = {
                    if (extra) Text(if (longCuts) "Versions longues" else "Non suivis", fontWeight = FontWeight.SemiBold) else
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Délest", fontFamily = Condensed, fontWeight = FontWeight.ExtraBold, fontSize = 28.sp)
                        if (d != null) {
                            val (text, color) = stateOf(d)
                            Surface(shape = CircleShape, color = MaterialTheme.colorScheme.surface.copy(alpha = 0.6f)) {
                                Row(
                                    Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    Box(Modifier.size(7.dp).clip(CircleShape).background(color))
                                    Text(text, style = MaterialTheme.typography.labelMedium, color = color)
                                }
                            }
                        }
                    }
                },
                actions = {
                    IconButton(onClick = { pulling = true; vm.load(true) }, enabled = !state.loading) {
                        if (state.loading) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                        else Icon(painterResource(R.drawable.ic_refresh), contentDescription = "Actualiser", Modifier.size(22.dp))
                    }
                    Box {
                        IconButton(onClick = { menu = true }) {
                            Icon(painterResource(R.drawable.ic_more), contentDescription = "Plus", Modifier.size(22.dp))
                        }
                        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                            d?.long?.let { l ->
                                DropdownMenuItem(
                                    text = { Text("Versions longues" + if (l.items.isNotEmpty()) " (${l.items.size})" else "") },
                                    leadingIcon = { Ico(R.drawable.ic_film) },
                                    onClick = { menu = false; unmanaged = false; longCuts = true },
                                )
                            }
                            val n = d?.unmanaged?.items?.count { !it.hidden && !it.isDup } ?: 0
                            DropdownMenuItem(
                                text = { Text("Dossiers non suivis" + if (n > 0) " ($n)" else "") },
                                leadingIcon = { Ico(R.drawable.ic_folder) },
                                onClick = { menu = false; longCuts = false; unmanaged = true },
                            )
                            DropdownMenuItem(
                                text = { Text("Ouvrir la page web") },
                                leadingIcon = { Ico(R.drawable.ic_external) },
                                onClick = { menu = false; state.server?.let { runCatching { uri.openUri(it) } } },
                            )
                            DropdownMenuItem(
                                text = { Text("Changer de serveur") },
                                leadingIcon = { Ico(R.drawable.ic_server) },
                                onClick = { menu = false; vm.forget() },
                            )
                        }
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = if (scene) Color.Transparent else MaterialTheme.colorScheme.surface,
                    scrolledContainerColor = MaterialTheme.colorScheme.surfaceContainer.compositeOver(MaterialTheme.colorScheme.surface),
                ),
            )
        },
        bottomBar = {
            NavigationBar {
                Tab.entries.forEachIndexed { i, t ->
                    NavigationBarItem(
                        selected = tab == t && !extra,
                        onClick = { tabIndex = i; unmanaged = false; longCuts = false },
                        label = { Text(t.label) },
                        icon = {
                            val n = when (t) {
                                Tab.Overview -> d?.pending?.size ?: 0
                                else -> 0
                            }
                            BadgedBox(badge = { if (n > 0) Badge { Text(n.toString()) } }) {
                                Icon(painterResource(t.icon), contentDescription = null, Modifier.size(22.dp))
                            }
                        },
                    )
                }
            }
        },
    ) { padding ->
        val top = padding.calculateTopPadding()
        Box(Modifier.padding(top = if (scene) 0.dp else top, bottom = padding.calculateBottomPadding()).fillMaxSize()) {
            if (d == null) {
                LoadingOrError(state, onRetry = { vm.load(true) }, onForget = vm::forget)
            } else CompositionLocalProvider(
                LocalServer provides state.server, LocalSearch provides { searchLong = false; searchFor = it },
                LocalRequeue provides vm::requeue, LocalAbandon provides vm::abandon, LocalDetails provides { sheetFor = it },
            ) {
                Column(Modifier.fillMaxSize()) {
                    if (tab != Tab.Overview || extra) FilterBar(filter, titles = !extra && tab != Tab.Journal) {
                        query = it.query; kind = it.kind; sort = it.sort; resolution = it.resolution; minGb = it.minGb; rejected = it.rejected
                    }
                    val pull = rememberPullToRefreshState()
                    val refreshing = pulling && state.loading
                    PullToRefreshBox(
                        isRefreshing = refreshing, state = pull,
                        onRefresh = { pulling = true; vm.load(true) },
                        modifier = Modifier.fillMaxSize(),
                        indicator = {
                            PullToRefreshDefaults.Indicator(
                                state = pull, isRefreshing = refreshing,
                                modifier = Modifier.align(Alignment.TopCenter).padding(top = if (scene) top else 0.dp),
                            )
                        },
                    ) {
                        if (longCuts) LongCutsScreen(d, filter, now, vm) { searchLong = true; searchFor = it }
                        else if (unmanaged) UnmanagedScreen(d, filter, vm) else when (tab) {
                            Tab.Overview -> OverviewTab(
                                d, now, state.error, top, onInterval = vm::setInterval, onExclude = vm::exclude,
                                onSeeChecked = { tabIndex = Tab.Checked.ordinal }, onSeeQueue = { tabIndex = Tab.Queue.ordinal }, onSubtitles = vm::setSubtitles,
                                onRatio = vm::setRatio, onMaxPending = vm::setMaxPending, onPause = vm::setPaused, onTick = vm::tickNow,
                            )
                            Tab.Checked -> CheckedTab(d, filter, now, vm::exclude)
                            Tab.Queue -> QueueTab(d, filter, now, vm::exclude)
                            Tab.Excluded -> ExcludedTab(d, filter, now, vm::exclude)
                            Tab.Journal -> JournalTab(d, filter, now)
                        }
                    }
                }
                sheetFor?.let { t ->
                    DetailsDialog(t, d, vm, now, vm::exclude, onSearch = { sheetFor = null; searchLong = false; searchFor = it }) { sheetFor = null }
                }
                searchFor?.let { SearchDialog(it, vm, d.settings.subtitles, searchLong) { searchFor = null } }
            }
        }
    }
}

@Composable
private fun LoadingOrError(state: UiState, onRetry: () -> Unit, onForget: () -> Unit) {
    Column(
        Modifier.fillMaxSize().padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
    ) {
        if (state.error == null) {
            CircularProgressIndicator()
            Spacer(Modifier.height(16.dp))
            Text("Chargement…", color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
            Ico(R.drawable.ic_alert, Modifier.size(40.dp), LocalStatus.current.bad)
            Spacer(Modifier.height(12.dp))
            Text("Chargement impossible", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(4.dp))
            Text(state.error, textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(
                state.server ?: "", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp),
            )
            Spacer(Modifier.height(20.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedButton(onClick = onForget) { Text("Changer de serveur") }
                Button(onClick = onRetry, enabled = !state.loading) { Text("Réessayer") }
            }
        }
    }
}
