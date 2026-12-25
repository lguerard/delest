package fr.guerard.delest

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.roundToInt
import kotlin.math.roundToLong

// Same wording and units as the web page (delest/ui.html).

fun nowSec(): Double = System.currentTimeMillis() / 1000.0

/** 1536 → « 2 Ko », 3.2e9 → « 3,0 Go » (binary units, like the notifications). */
fun bytes(value: Double?): String {
    var b = value ?: return "—"
    if (b <= 0.0) return "—"
    val units = listOf("o", "Ko", "Mo", "Go", "To")
    var i = 0
    while (b >= 1024 && i < units.size - 1) { b /= 1024; i++ }
    val n = if (i < 2) b.roundToLong().toString() else String.format(Locale.FRANCE, "%.1f", b)
    return "$n ${units[i]}"
}

private val dateFmt = SimpleDateFormat("dd/MM/yy HH:mm", Locale.FRANCE)

fun whenText(t: Double?): String = if (t == null || t == 0.0) "—" else dateFmt.format(Date((t * 1000).toLong()))

fun ago(t: Double?, now: Double = nowSec()): String {
    if (t == null || t == 0.0) return ""
    val s = now - t
    val a = abs(s)
    val f = if (s >= 0) "il y a " else "dans "
    return when {
        a < 90 -> if (s >= 0) "à l'instant" else "dans un instant"
        a < 5400 -> f + (a / 60).roundToInt() + " min"
        a < 129600 -> f + (a / 3600).roundToInt() + " h"
        else -> f + (a / 86400).roundToInt() + " j"
    }
}

fun pct(x: Double): String = "${(x * 100).roundToInt()} %"

fun num(x: Double): String =
    if (x == floor(x)) x.toLong().toString() else x.toString().replace('.', ',')

/** 15 → « 15 min », 90 → « 1 h 30 », 120 → « 2 h ». */
fun every(m: Double): String {
    if (m < 60) return num(m) + " min"
    val h = floor(m / 60).toInt()
    val mm = (m % 60).roundToInt()
    return "$h h" + if (mm != 0) " " + mm.toString().padStart(2, '0') else ""
}

val RESULT = mapOf(
    "grabbed" to "Remplacement lancé", "imported" to "Remplacé", "nothing" to "Rien de plus léger",
    "failed" to "Échec", "lost" to "Abandonné", "alert" to "Alerte", "old" to "Vérifié",
    "settings" to "Réglage", "pending" to "En cours", "rejected" to "Écarté à l'arrivée",
    "adopted" to "Rattaché", "long" to "Version longue",
)

private val CF_LABELS = mapOf("Language: Original + French" to "VF", "Special Edition" to "version longue")

fun formats(list: List<String>): List<String> =
    list.filter { it != "2160p" && it != "1080p" }.map { CF_LABELS[it] ?: it }

/** "fr" -> "Français", "*" -> "Tous", "" -> "Aucun" (subtitles required on import). */
fun subsLabel(spec: String): String = when (spec) {
    "fr" -> "Français"
    "*" -> "Tous"
    "" -> "Aucun"
    else -> spec
}
