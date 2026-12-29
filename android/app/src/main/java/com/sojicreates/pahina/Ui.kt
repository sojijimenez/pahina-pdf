package com.sojicreates.pahina

import android.app.Activity
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.LayerDrawable
import android.graphics.drawable.GradientDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat

fun Context.dp(value: Int) = (value * resources.displayMetrics.density).toInt()

fun Context.label(text: CharSequence, size: Float, color: Int = R.color.text) = TextView(this).apply {
    this.text = text
    setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
    setTextColor(getColor(color))
}

/** A title or main button, in the website's heading font. */
fun TextView.heading(weight: Int = 700) = apply {
    typeface = Typeface.create(resources.getFont(R.font.head), weight, false)
}

fun Context.rounded(color: Int, radius: Int = 12) = GradientDrawable().apply {
    setColor(getColor(color))
    cornerRadius = dp(radius).toFloat()
}

fun Context.iconButton(icon: Int, description: String, onClick: () -> Unit) = ImageButton(this).apply {
    setImageResource(icon)
    contentDescription = description
    tooltipText = description
    val ripple = TypedValue()
    context.theme.resolveAttribute(android.R.attr.selectableItemBackgroundBorderless, ripple, true)
    setBackgroundResource(ripple.resourceId)
    layoutParams = LinearLayout.LayoutParams(dp(48), dp(48))
    setOnClickListener { onClick() }
}

/** The sojicreates logo as drawn, in its own proportions. */
fun Context.wordmark(height: Int) = ImageView(this).apply {
    setImageResource(R.drawable.wordmark)
    contentDescription = "sojicreates"
    adjustViewBounds = true
    layoutParams = LinearLayout.LayoutParams(dp(height) * 1603 / 326, dp(height))
}

/** "Pahina PDF by" and the logo, on white so the navy letters also show in dark mode. */
fun Context.byline() = LinearLayout(this).apply {
    gravity = Gravity.CENTER_VERTICAL
    background = rounded(R.color.bar, 8)
    setPadding(dp(12), dp(8), dp(12), dp(8))
    addView(label("Pahina PDF by", 14f, R.color.navy).apply { setPadding(0, 0, dp(8), 0) })
    addView(wordmark(18))
}

/** The sojicreates header, as on the website: white, navy, a gold line under it. */
private fun Activity.brandBar(top: View) {
    val line = dp(3)
    top.background = LayerDrawable(arrayOf(ColorDrawable(getColor(R.color.gold)), ColorDrawable(getColor(R.color.bar)))).apply {
        setLayerInset(1, 0, 0, 0, line)
    }
    top.setPadding(top.paddingLeft, top.paddingTop, top.paddingRight, line)
    fun paint(view: View) {
        if (view is ImageButton) view.imageTintList = ColorStateList.valueOf(getColor(R.color.navy))
        if (view is ViewGroup) for (i in 0 until view.childCount) paint(view.getChildAt(i))
    }
    paint(top)
}

/** Keeps the content clear of the status bar, the navigation bar and the keyboard. */
fun Activity.showEdgeToEdge(root: View, top: View) {
    setContentView(root)
    brandBar(top)
    ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
        val bars = insets.getInsets(
            WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime(),
        )
        view.setPadding(bars.left, 0, bars.right, bars.bottom)
        top.setPadding(top.paddingLeft, bars.top, top.paddingRight, top.paddingBottom)
        insets
    }
}
