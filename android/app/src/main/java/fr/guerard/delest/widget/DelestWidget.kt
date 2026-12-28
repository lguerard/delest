package fr.guerard.delest.widget

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.ImageProvider
import androidx.glance.LocalSize
import androidx.glance.action.actionStartActivity
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.LinearProgressIndicator
import androidx.glance.appwidget.SizeMode
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.layout.Alignment
import androidx.glance.layout.Column
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import fr.guerard.delest.MainActivity
import fr.guerard.delest.R
import fr.guerard.delest.bytes

private val CREAM = ColorProvider(Color(0xFFFFE8C7))
private val INK = ColorProvider(Color(0xFFF1FBF8))
private val SOFT = ColorProvider(Color(0xFFB9D6D2))
private val TRACK = ColorProvider(Color(0x33FFFFFF))

private val SMALL = DpSize(110.dp, 40.dp)
private val MEDIUM = DpSize(110.dp, 100.dp)
private val LARGE = DpSize(180.dp, 130.dp)

/** The space saved, the replacements in flight and how far Délest is; a tap opens the app. */
class DelestWidget : GlanceAppWidget() {
    override val sizeMode = SizeMode.Responsive(setOf(SMALL, MEDIUM, LARGE))

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        FiguresStore.read(context)
        provideContent {
            val figures by FiguresStore.figures.collectAsState()
            LaunchedEffect(Unit) { FiguresStore.refresh(context) }
            WidgetContent(figures, FiguresStore.server(context) != null)
        }
    }
}

class DelestWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = DelestWidget()
}

@Composable
fun WidgetContent(f: Figures?, configured: Boolean) {
    val size = LocalSize.current
    val small = size.height < MEDIUM.height
    val large = size.height >= LARGE.height && size.width >= LARGE.width
    Column(
        GlanceModifier.fillMaxSize().background(ImageProvider(R.drawable.widget_bg))
            .clickable(actionStartActivity<MainActivity>())
            .padding(horizontal = 16.dp, vertical = if (small) 0.dp else 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (f == null) {
            Line(if (configured) "Délest : en attente du serveur" else "Ouvre Délest pour le relier au serveur", INK, 14, 3)
            return@Column
        }
        Text(
            if (f.saved > 0) bytes(f.saved) else "0 Go", maxLines = 1,
            style = TextStyle(color = CREAM, fontSize = (if (small) 20 else if (large) 32 else 26).sp, fontWeight = FontWeight.Bold),
        )
        Line(if (small) "gagnés" else "de place gagnée", INK, if (small) 12 else 14)
        if (small) return@Column
        Spacer(GlanceModifier.height(if (large) 8.dp else 4.dp))
        Line(f.stopped.ifEmpty { if (large) f.pendingText else "${f.pending} en cours" }, if (f.stopped.isEmpty()) INK else CREAM, 12)
        if (!large) return@Column
        Spacer(GlanceModifier.height(8.dp))
        LinearProgressIndicator(f.progress, GlanceModifier.fillMaxWidth().height(6.dp), CREAM, TRACK)
        Spacer(GlanceModifier.height(4.dp))
        Line("${f.progressText} · ${f.seen()}", SOFT, 12)
    }
}

@Composable
private fun Line(text: String, color: ColorProvider, sp: Int, lines: Int = 1) =
    Text(text, maxLines = lines, style = TextStyle(color = color, fontSize = sp.sp))
