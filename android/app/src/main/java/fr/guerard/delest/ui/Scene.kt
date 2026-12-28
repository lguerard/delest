package fr.guerard.delest.ui

import android.provider.Settings
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.imageResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.core.content.res.ResourcesCompat
import fr.guerard.delest.Item
import fr.guerard.delest.R
import kotlin.math.max
import kotlin.math.roundToInt
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch

// The page's scene (delest/ui.html), drawn natively: the balloon carries the
// next four titles, the sky brightens and the hills sink as titles get
// checked, and a replaced title drops its bag. Same 1600 x 600 drawing space.

private const val W = 1600f
private const val H = 600f
private val BAG_X = listOf(696, 744, 856, 904)

/** Light of the scene: sky, horizon, sun, and the page under it. */
data class Light(val sky: Color, val mid: Color, val sun: Color, val page: Color)

private val LIGHTS = listOf(
    Light(Color(0xFF04202B), Color(0xFF17616B), Color(0xFFE9B98A), Color(0xFF062A33)),
    Light(Color(0xFF07303D), Color(0xFF1F7F86), Color(0xFFF2C795), Color(0xFF07323B)),
    Light(Color(0xFF0B4557), Color(0xFF36989C), Color(0xFFF8D7A6), Color(0xFF093C46)),
    Light(Color(0xFF0F6483), Color(0xFF5BB4B8), Color(0xFFFFEAC2), Color(0xFF0C4857)),
)

/** [progress]: share of the titles already checked, 0 to 1. */
fun lightAt(progress: Float): Light {
    val at = progress.coerceIn(0f, 1f) * (LIGHTS.size - 1)
    val i = at.toInt().coerceAtMost(LIGHTS.size - 2)
    val (a, b, f) = Triple(LIGHTS[i], LIGHTS[i + 1], at - i)
    return Light(lerp(a.sky, b.sky, f), lerp(a.mid, b.mid, f), lerp(a.sun, b.sun, f), lerp(a.page, b.page, f))
}

/** Goes [side] past the list's own margins on both sides, and lets what follows overlap it by [overlap]. */
fun Modifier.bleed(side: Dp, overlap: Dp): Modifier = layout { measurable, c ->
    val extra = side.roundToPx()
    val w = c.maxWidth + 2 * extra
    val p = measurable.measure(c.copy(minWidth = w, maxWidth = w))
    layout(c.maxWidth, p.height - overlap.roundToPx()) { p.place(-extra, 0) }
}

/** The drawing space over the whole canvas, cropped at the top and sides (as `xMidYMax slice`). */
private fun DrawScope.scene(block: DrawScope.() -> Unit) {
    val s = max(size.width / W, size.height / H)
    withTransform({
        translate((size.width - W * s) / 2, size.height - H * s)
        scale(s, s, Offset.Zero)
    }, block)
}

private fun DrawScope.picture(image: ImageBitmap, x: Int, y: Int, w: Int, h: Int, alpha: Float = 1f) =
    drawImage(image, dstOffset = IntOffset(x, y), dstSize = IntSize(w, h), alpha = alpha, filterQuality = FilterQuality.Medium)

private class Bag(val item: Item, val size: String) {
    val key get() = item.key
    val fall = Animatable(0f)
    var dropped = false
}

/**
 * [next]: titles in the order they will be checked, those being replaced first.
 * [imported]: was this title just replaced (its bag falls) or only passed over?
 */
@Composable
fun BalloonScene(next: List<Item>, progress: Float, imported: (String) -> Boolean, modifier: Modifier = Modifier) {
    val sky = ImageBitmap.imageResource(R.drawable.img_ciel)
    val balloon = ImageBitmap.imageResource(R.drawable.img_ballon)
    val sack = ImageBitmap.imageResource(R.drawable.img_sac)
    val at by animateFloatAsState(progress, tween(2000, easing = FastOutSlowInEasing), label = "sky")

    val bags = remember { mutableStateListOf<Bag?>(null, null, null, null) }
    LaunchedEffect(next.map { it.key }) {
        val keep = next.take(12).mapTo(mutableSetOf()) { it.key }
        coroutineScope {
            bags.forEachIndexed { i, bag ->
                if (bag != null && bag.key !in keep) launch {
                    bag.dropped = imported(bag.key)
                    bag.fall.animateTo(1f, tween(if (bag.dropped) 1300 else 400, easing = CubicBezierEasing(.5f, 0f, .9f, .6f)))
                    bags[i] = null
                }
            }
        }
        for (item in next) {
            val free = bags.indexOf(null)
            if (free < 0) break
            if (bags.any { it?.key == item.key }) continue
            val gb = (item.size.takeIf { it > 0 } ?: item.before ?: 0.0) / (1024.0 * 1024 * 1024)
            bags[free] = Bag(item, gb.roundToInt().toString())
        }
    }

    Box(modifier.clipToBounds()) {
        Canvas(Modifier.fillMaxSize()) {
            val light = lightAt(at)
            scene {
                drawRect(light.sky, Offset(-400f, -400f), Size(W + 800, H + 400))
                picture(sky, -700, -585 + (at * 200).roundToInt(), 2300, 1294)
                drawRect(light.sun, Offset(-400f, -400f), Size(W + 800, H + 400), alpha = at * .22f)
                drawRect(
                    Brush.verticalGradient(0f to light.sky.copy(alpha = .8f), 1f to light.sky.copy(alpha = 0f), startY = 0f, endY = 330f),
                    Offset(-400f, -400f), Size(W + 800, 730f),
                )
            }
            // The scene melts into the page.
            drawRect(Brush.verticalGradient(listOf(light.page.copy(alpha = 0f), light.page), startY = size.height * .86f, endY = size.height))
        }
        // The balloon never stops swaying: its own layer spares the sky a redraw.
        val context = LocalContext.current
        val still = remember { Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f }
        // Animations off in the system's settings: upright, not stopped at the end of a swing.
        val sway by if (still) remember { mutableFloatStateOf(0f) } else rememberInfiniteTransition(label = "sway").animateFloat(
            -.9f, .9f, infiniteRepeatable(tween(7000, easing = FastOutSlowInEasing), RepeatMode.Reverse), label = "sway",
        )
        val pen = remember {
            android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
                typeface = ResourcesCompat.getFont(context, R.font.sofia_sans_extra_condensed_800)
                textSize = 20f
                textAlign = android.graphics.Paint.Align.CENTER
                color = 0xFF2C1B08.toInt()
            }
        }
        Canvas(Modifier.fillMaxSize().graphicsLayer { rotationZ = sway }) {
            scene {
                picture(balloon, 665, 180, 270, 330)
                drawCircle(
                    Brush.radialGradient(
                        0f to Color(0xFFFFE9B0), .35f to Color(0xB3FFC65C), 1f to Color(0x00FF9D3C),
                        center = Offset(800f, 416f), radius = 20f,
                    ),
                    20f, Offset(800f, 416f),
                )
                bags.forEachIndexed { i, bag ->
                    if (bag == null) return@forEachIndexed
                    val x = BAG_X[i]
                    val f = bag.fall.value
                    val alpha = if (bag.dropped) 1f - ((f - .75f) / .25f).coerceIn(0f, 1f) else 1f - f
                    withTransform({
                        if (bag.dropped) {
                            translate(0f, 520f * f)
                            rotate(16f * f, Offset(x.toFloat(), 495f))
                        }
                    }) {
                        picture(sack, x - 21, 464, 42, 62, alpha)
                        pen.alpha = (alpha * 255).roundToInt()
                        drawContext.canvas.nativeCanvas.drawText(bag.size, x.toFloat(), 510f, pen)
                    }
                }
            }
        }
        // Each bag opens its title's sheet.
        val open = LocalDetails.current
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val k = max(maxWidth.value / W, maxHeight.value / H)
            bags.forEachIndexed { i, bag ->
                if (bag == null || !bag.item.searchable()) return@forEachIndexed
                Box(
                    Modifier
                        .offset(((maxWidth.value - W * k) / 2 + (BAG_X[i] - 24) * k).dp, (maxHeight.value - (H - 452) * k).dp)
                        .size((48 * k).dp, (84 * k).dp).clip(RoundedCornerShape(12.dp))
                        .clickable(onClickLabel = "Voir la fiche") { open(bag.item) }
                        .semantics { contentDescription = "${bag.item.label}, ${bag.size} Go" },
                )
            }
        }
    }
}
