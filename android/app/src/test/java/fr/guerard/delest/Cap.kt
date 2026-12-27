package fr.guerard.delest

import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import org.robolectric.Shadows.shadowOf
import java.io.File
import java.time.Duration

fun settle(ms: Long = 2500) {
    val end = System.nanoTime() + ms * 1_000_000
    while (System.nanoTime() < end) { shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(80)); Thread.sleep(40) }
}
fun shot(v: View, name: String) {
    val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888)
    v.draw(Canvas(b))
    File("build/cap").mkdirs()
    File("build/cap/$name.jpg").outputStream().use { b.compress(Bitmap.CompressFormat.JPEG, 82, it) }
}
fun bars(a: android.app.Activity) {
    val d = a.resources.displayMetrics.density
    fun h(v: Int) = (v * d).toInt()
    val i = androidx.core.view.WindowInsetsCompat.Builder()
        .setInsets(androidx.core.view.WindowInsetsCompat.Type.statusBars(), androidx.core.graphics.Insets.of(0, h(32), 0, 0))
        .setInsets(androidx.core.view.WindowInsetsCompat.Type.navigationBars(), androidx.core.graphics.Insets.of(0, 0, 0, h(20))).build()
    a.window.decorView.dispatchApplyWindowInsets(i.toWindowInsets())
}
/** Sans animation : une vapeur sans fin occuperait l'horloge simulée pendant des minutes. */
fun still() = android.provider.Settings.Global.putFloat(org.robolectric.RuntimeEnvironment.getApplication().contentResolver,
    android.provider.Settings.Global.ANIMATOR_DURATION_SCALE, 0f)
