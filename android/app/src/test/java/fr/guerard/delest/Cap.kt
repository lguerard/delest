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
    org.robolectric.shadows.ShadowChoreographer.setFrameDelay(Duration.ofMillis(40))
    val end = System.nanoTime() + ms * 1_000_000
    while (System.nanoTime() < end) { shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(160)); Thread.sleep(40) }
}
fun shot(v: View, name: String) {
    val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888)
    v.draw(Canvas(b))
    File("build/cap").mkdirs()
    File("build/cap/$name.jpg").outputStream().use { b.compress(Bitmap.CompressFormat.JPEG, 82, it) }
}
