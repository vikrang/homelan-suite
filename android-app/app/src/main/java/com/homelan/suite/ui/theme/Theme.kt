package com.homelan.suite.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

object HomeLanColors {
    val Bg = Color(0xFF14181F)
    val Surface = Color(0xFF1B202A)
    val Card = Color(0xFF222834)
    val CardElevated = Color(0xFF283040)
    val Border = Color(0xFF333D4F)

    val TextPrimary = Color(0xFFE6ECF5)
    val TextSecondary = Color(0xFF9BA7B8)
    val TextMuted = Color(0xFF6E7B8F)

    val Primary = Color(0xFF5B82A6)
    val PrimarySoft = Color(0x295B82A6)
    val Accent = Color(0xFF5694A2)
    val AccentSoft = Color(0x265694A2)

    val Success = Color(0xFF4CA87F)
    val SuccessSoft = Color(0x264CA87F)
    val Warn = Color(0xFFD69E4E)
    val WarnSoft = Color(0x26D69E4E)
    val Danger = Color(0xFFD16666)
    val DangerSoft = Color(0x26D16666)
}

private val HomeLanDarkScheme = darkColorScheme(
    primary = HomeLanColors.Primary,
    onPrimary = Color.White,
    primaryContainer = HomeLanColors.CardElevated,
    onPrimaryContainer = HomeLanColors.TextPrimary,
    secondary = HomeLanColors.Accent,
    onSecondary = Color.White,
    background = HomeLanColors.Bg,
    onBackground = HomeLanColors.TextPrimary,
    surface = HomeLanColors.Surface,
    onSurface = HomeLanColors.TextPrimary,
    surfaceVariant = HomeLanColors.Card,
    onSurfaceVariant = HomeLanColors.TextSecondary,
    outline = HomeLanColors.Border,
    error = HomeLanColors.Danger,
    onError = Color.White,
)

private val PocketTypography = Typography(
    titleLarge = TextStyle(fontSize = 19.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp),
    titleMedium = TextStyle(fontSize = 15.sp, fontWeight = FontWeight.SemiBold),
    titleSmall = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.Normal),
    bodyMedium = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.Normal),
    bodySmall = TextStyle(fontSize = 11.5.sp, fontWeight = FontWeight.Normal),
    labelLarge = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.Medium),
    labelMedium = TextStyle(fontSize = 11.5.sp, fontWeight = FontWeight.Medium),
    labelSmall = TextStyle(fontSize = 10.5.sp, fontWeight = FontWeight.Medium),
)

@Composable
fun HomeLanTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = HomeLanDarkScheme,
        typography = PocketTypography,
        content = content,
    )
}
