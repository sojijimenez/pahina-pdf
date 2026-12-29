package com.sojicreates.pahina

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView

/** Settings, what the app is, and the licences of what is inside it. */
class AboutActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val top = LinearLayout(this).apply {
            setBackgroundColor(getColor(R.color.navy))
            gravity = Gravity.CENTER_VERTICAL
            addView(iconButton(R.drawable.ic_back, "Back") { finish() })
            addView(label("Settings and about", 18f, R.color.navy).heading(), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            minimumHeight = dp(56)
        }
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(32))
            addView(byline(), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { bottomMargin = dp(8) })
            addView(label("Version ${Updates.own(this@AboutActivity)}", 14f, R.color.muted))
            addView(Switch(this@AboutActivity).apply {
                text = "Check for a new version when the app opens"
                textSize = 16f
                setTextColor(getColor(R.color.text))
                isChecked = Updates.on(this@AboutActivity)
                minHeight = dp(56)
                setOnCheckedChangeListener { _, on -> Updates.set(this@AboutActivity, on) }
            }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(16) })
            addView(label(
                "This check is the only time the app goes online. It asks GitHub for the list of releases and " +
                    "sends nothing about you or your files. Nothing installs by itself.",
                13f, R.color.muted,
            ))
            addView(link("Releases and downloads", Updates.PAGE))
            addView(link("Source code (AGPL-3.0)", Updates.SOURCE))
            addView(label("Licences", 14f, R.color.muted).apply { setPadding(0, dp(24), 0, dp(8)) })
            for ((title, file) in LICENCES) addView(row(title) { show(this, file) })
        }
        val scroll = ScrollView(this).apply {
            val width = if (resources.configuration.screenWidthDp > 640) dp(600) else MATCH_PARENT
            addView(column, FrameLayout.LayoutParams(width, WRAP_CONTENT, Gravity.CENTER_HORIZONTAL))
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(top)
            addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        }
        showEdgeToEdge(root, top)
    }

    private fun link(title: String, address: String) = row(title) {
        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(address))) }
    }

    private fun row(title: String, click: TextView.() -> Unit) = label(title, 16f).apply {
        background = rounded(R.color.card)
        setPadding(dp(16), dp(14), dp(16), dp(14))
        isClickable = true
        isFocusable = true
        setOnClickListener { click() }
        layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) }
    }

    /** Opens the licence under its title, or closes it again. The page stays where it is. */
    private fun show(title: TextView, file: String) {
        val column = title.parent as LinearLayout
        val at = column.indexOfChild(title) + 1
        val open = column.getChildAt(at)
        if (open?.tag == file) {
            column.removeViewAt(at)
            return
        }
        val text = label(assets.open("licences/$file").bufferedReader().use { it.readText() }, 12f).apply {
            tag = file
            setPadding(dp(4), dp(8), dp(4), 0)
        }
        column.addView(text, at)
    }

    private companion object {
        val LICENCES = listOf(
            "What is inside this app" to "inside.txt",
            "GNU Affero GPL 3.0 (Pahina and MuPDF)" to "agpl-3.0.txt",
            "office2pdf notice (LibreOffice, fonts)" to "office2pdf-notice.txt",
            "SIL Open Font License 1.1 (app fonts)" to "ofl-1.1.txt",
            "Mozilla Public License 2.0" to "mpl-2.0.txt",
            "Apache License 2.0" to "apache-2.0.txt",
        )
    }
}
