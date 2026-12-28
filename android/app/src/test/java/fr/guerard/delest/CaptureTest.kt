package fr.guerard.delest

import android.content.Context
import android.os.Looper
import android.view.MotionEvent
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w393dp-h852dp-xhdpi")
abstract class CaptureTest {
    private fun swipe(v: android.view.View) {
        val t = android.os.SystemClock.uptimeMillis()
        fun ev(a: Int, y: Float, dt: Long) = v.dispatchTouchEvent(MotionEvent.obtain(t, t + dt, a, 300f, y, 0))
        ev(MotionEvent.ACTION_DOWN, 1400f, 0)
        for (k in 1..20) { ev(MotionEvent.ACTION_MOVE, 1400f - 60f * k, 30L * k); org.robolectric.Shadows.shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(30)) }
        ev(MotionEvent.ACTION_MOVE, 200f, 900); ev(MotionEvent.ACTION_UP, 200f, 1000)
        settle(900)
    }
    /** Tap the node that carries this text, found through accessibility. */
    protected fun tap(v: android.view.View, text: String) {
        fun compose(x: android.view.View): android.view.View? = if (x.accessibilityNodeProvider != null) x
            else (x as? android.view.ViewGroup)?.let { g -> (0 until g.childCount).firstNotNullOfOrNull { compose(g.getChildAt(it)) } }
        val p = compose(v)?.accessibilityNodeProvider ?: return println("CAPNOTE sans fournisseur $text")
        for (id in 1..3000) {
            val n = runCatching { p.createAccessibilityNodeInfo(id) }.getOrNull() ?: continue
            if (n.text?.toString()?.contains(text) != true && n.contentDescription?.toString()?.contains(text) != true) continue
            val r = android.graphics.Rect(); n.getBoundsInScreen(r)
            val t = android.os.SystemClock.uptimeMillis()
            v.dispatchTouchEvent(MotionEvent.obtain(t, t, MotionEvent.ACTION_DOWN, r.exactCenterX(), r.exactCenterY(), 0))
            v.dispatchTouchEvent(MotionEvent.obtain(t, t + 50, MotionEvent.ACTION_UP, r.exactCenterX(), r.exactCenterY(), 0))
            settle(1200); return
        }
        println("CAPNOTE introuvable $text")
    }
    protected fun run(file: String, name: String, scrolls: Int = 0, sheet: Boolean = false, taps: List<String> = emptyList()) {
        val body = javaClass.getResource("/cap/$file.json")!!.readText()
        val server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest) = MockResponse().setBody(
                if (request.path!!.startsWith("/api/details")) javaClass.getResource("/cap/fiche.json")!!.readText() else body)
        }
        server.start()
        RuntimeEnvironment.getApplication().getSharedPreferences("delest", Context.MODE_PRIVATE)
            .edit().putString("server", server.url("/").toString().trimEnd('/')).commit()
        still()
        val c = Robolectric.buildActivity(MainActivity::class.java).setup()
        settle(300); bars(c.get())
        settle(4000)
        val v = c.get().window.decorView
        shot(v, name)
        taps.forEachIndexed { i, t -> tap(v, t); shot(v, "$name-t$i") }
        if (sheet) {
            val t = android.os.SystemClock.uptimeMillis(); val k = c.get().resources.displayMetrics.density
            v.dispatchTouchEvent(MotionEvent.obtain(t, t, MotionEvent.ACTION_DOWN, 245f * k, 470f * k, 0))
            v.dispatchTouchEvent(MotionEvent.obtain(t, t + 50, MotionEvent.ACTION_UP, 245f * k, 470f * k, 0))
            settle(3000)
            val w = org.robolectric.shadows.ShadowDialog.getLatestDialog()?.window?.decorView ?: v
            shot(w, "$name-fiche")
            repeat(3) { i -> swipe(w); if (i == 1) tap(w, "Historique (3)"); shot(w, "$name-fiche-$i") }
        }
        repeat(scrolls) { i ->
            swipe(v)
            shot(v, "$name-${i + 1}")
        }
        c.pause().stop().destroy()
        server.shutdown()
    }
}

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w393dp-h852dp-xhdpi")
class CapPleinTest : CaptureTest() { @Test fun plein() = run("plein", "plein", 6) }

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w393dp-h852dp-xhdpi")
class CapFiltreTest : CaptureTest() { @Test fun filtre() = run("plein", "filtre", taps = listOf("File", "Déjà écartées", "Exclus")) }

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w393dp-h852dp-xhdpi")
class CapWidgetTest {
    @OptIn(androidx.glance.appwidget.ExperimentalGlanceRemoteViewsApi::class)
    @Test fun widget() {
        val app = RuntimeEnvironment.getApplication()
        val f = fr.guerard.delest.widget.Figures(1.23e12, 43, 2, 69, 167, at = nowSec())
        val k = app.resources.displayMetrics.density
        val cases = listOf(Triple("s", 150 to 50, f), Triple("m", 150 to 110, f), Triple("l", 270 to 150, f), Triple("p", 270 to 150, f.copy(stopped = "En pause", at = f.at - 2e5)), Triple("n", 150 to 110, null))
        for ((n, wh, x) in cases) {
            val rv = kotlinx.coroutines.runBlocking {
                androidx.glance.appwidget.GlanceRemoteViews().compose(app, androidx.compose.ui.unit.DpSize(androidx.compose.ui.unit.Dp(wh.first.toFloat()), androidx.compose.ui.unit.Dp(wh.second.toFloat()))) {
                    fr.guerard.delest.widget.WidgetContent(x, false)
                }.remoteViews
            }
            val v = rv.apply(app, android.widget.FrameLayout(app))
            val w = (wh.first * k).toInt(); val h = (wh.second * k).toInt()
            v.measure(android.view.View.MeasureSpec.makeMeasureSpec(w, android.view.View.MeasureSpec.EXACTLY), android.view.View.MeasureSpec.makeMeasureSpec(h, android.view.View.MeasureSpec.EXACTLY))
            v.layout(0, 0, w, h)
            shot(v, "widget-$n")
        }
    }
}
