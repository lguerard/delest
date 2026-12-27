package fr.guerard.delest.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import fr.guerard.delest.R

// The page's colours and fonts (delest/ui.html): night teal, cream actions.

private val Ink = Color(0xFFF1FBF8)
private val CreamInk = Color(0xFF0B2F36)

private val Colors = darkColorScheme(
    primary = Color(0xFFFFE9C9), onPrimary = CreamInk,
    primaryContainer = Color(0xFF1D4F58), onPrimaryContainer = Ink,
    inversePrimary = Color(0xFF17616B),
    secondary = Color(0xFFB9DCD8), onSecondary = CreamInk,
    secondaryContainer = Color(0xFF2A555D), onSecondaryContainer = Ink,
    tertiary = Color(0xFFC9C2FF), onTertiary = Color(0xFF1F1A4A),
    tertiaryContainer = Color(0xFF38406B), onTertiaryContainer = Color(0xFFE6E2FF),
    error = Color(0xFFFFA99B), onError = Color(0xFF4A0F06),
    background = Color(0xFF062A33), onBackground = Ink, surface = Color(0xFF062A33), onSurface = Ink,
    surfaceVariant = Color(0xFF214A53), onSurfaceVariant = Color(0xFFB9DCD8),
    outline = Color(0xFF7FA5A6), outlineVariant = Color(0xFF2B535C),
    surfaceContainerLowest = Color(0xFF04202B), surfaceContainerLow = Color(0xFF153F49),
    surfaceContainer = Color(0xFF0F3741), surfaceContainerHigh = Color(0xFF214B54),
    surfaceContainerHighest = Color(0xFF2E5861),
)

/** Meaning colours (ok / to watch / wrong / information). */
data class StatusColors(val ok: Color, val warn: Color, val bad: Color, val info: Color)

private val Status = StatusColors(Color(0xFF8FE8C4), Color(0xFFFFD07F), Color(0xFFFFA99B), Color(0xFFC9C2FF))

val LocalStatus = staticCompositionLocalOf { Status }

private val Sofia = FontFamily(
    Font(R.font.sofia_sans_400, FontWeight.Normal),
    Font(R.font.sofia_sans_600, FontWeight.SemiBold),
    Font(R.font.sofia_sans_700, FontWeight.Bold),
)

/** The big numbers and titles. */
val Condensed = FontFamily(Font(R.font.sofia_sans_extra_condensed_800, FontWeight.ExtraBold))

private val Type = Typography().run {
    fun TextStyle.sofia() = copy(fontFamily = Sofia)
    copy(
        displayLarge.sofia(), displayMedium.sofia(), displaySmall.sofia(),
        headlineLarge.sofia(), headlineMedium.sofia(), headlineSmall.sofia(),
        titleLarge.sofia(), titleMedium.sofia(), titleSmall.sofia(),
        bodyLarge.sofia(), bodyMedium.sofia(), bodySmall.sofia(),
        labelLarge.sofia(), labelMedium.sofia(), labelSmall.sofia(),
    )
}

@Composable
fun DelestTheme(content: @Composable () -> Unit) {
    CompositionLocalProvider(LocalStatus provides Status) {
        MaterialTheme(colorScheme = Colors, typography = Type, content = content)
    }
}
