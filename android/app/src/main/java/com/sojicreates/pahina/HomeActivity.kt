package com.sojicreates.pahina

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.text.format.DateFormat
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** Start screen: one gold Open button, then recent files, then tools. */
class HomeActivity : Activity() {
    private lateinit var store: Store
    private lateinit var list: LinearLayout
    private lateinit var notice: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = Store(this)

        val mark = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), 0, dp(16), 0)
            addView(android.widget.ImageView(context).apply { setImageResource(R.drawable.logo) }, LinearLayout.LayoutParams(dp(28), dp(28)))
            addView(label("Pahina PDF", 18f, R.color.navy).apply {
                setPadding(dp(12), 0, 0, 0)
                heading(800)
            })
        }
        val top = LinearLayout(this).apply { addView(mark, LinearLayout.LayoutParams(MATCH_PARENT, dp(56))) }

        val open = label("Open a PDF", 18f, R.color.navy).apply {
            gravity = Gravity.CENTER
            background = rounded(R.color.gold)
            minHeight = dp(64)
            isClickable = true
            isFocusable = true
            heading()
            setOnClickListener { pick() }
        }
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        notice = LinearLayout(this).apply { visibility = View.GONE }
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
            addView(notice, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(12) })
            addView(open, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(label("Recent files", 14f, R.color.muted).apply { setPadding(dp(4), dp(24), 0, dp(8)) })
            addView(list)
            addView(label("Tools", 14f, R.color.muted).apply { setPadding(dp(4), dp(24), 0, dp(8)) })
            addView(tool("Join PDF files", "Put several files into one, then arrange the pages.") {
                choose(arrayOf("application/pdf"), true)
            })
            addView(tool("Arrange or split a PDF", "Rotate, delete, reorder, or split into several files.") {
                choose(arrayOf("application/pdf"), false)
            })
            addView(tool("Pictures to PDF", "Each picture becomes one page.") {
                choose(arrayOf("image/*"), true)
            })
            for (kind in Convert.Kind.values()) {
                val words = when (kind) {
                    Convert.Kind.WORD -> "Make a Word file you can edit."
                    Convert.Kind.EXCEL -> "Take the tables into a spreadsheet."
                    Convert.Kind.SCAN -> "Make a scanned PDF searchable."
                    Convert.Kind.SMALLER -> "Shrink a PDF to send or keep."
                    Convert.Kind.PDF -> "Turn a .docx into a PDF."
                }
                addView(tool(kind.title, words) { convert(kind) })
            }
            addView(tool("Settings and about", "New-version check, source code, licences.") {
                startActivity(Intent(this@HomeActivity, AboutActivity::class.java))
            })
            addView(byline(), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                topMargin = dp(32)
            })
        }
        val scroll = ScrollView(this).apply {
            // On a tablet the column stays a comfortable width in the middle.
            val width = if (resources.configuration.screenWidthDp > 640) dp(600) else MATCH_PARENT
            addView(column, FrameLayout.LayoutParams(width, WRAP_CONTENT, Gravity.CENTER_HORIZONTAL))
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(top)
            addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        }
        showEdgeToEdge(root, top)
        Updates.check(this, { runOnUiThread(it) }, ::offer)
    }

    /** One small line at the top with a Download button. */
    private fun offer(version: String) {
        notice.removeAllViews()
        notice.background = rounded(R.color.card)
        notice.gravity = Gravity.CENTER_VERTICAL
        notice.setPadding(dp(16), dp(8), dp(8), dp(8))
        notice.addView(label("Version $version is available.", 15f), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        notice.addView(Button(this).apply {
            text = "Download"
            setOnClickListener { runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(Updates.PAGE))) } }
        })
        notice.visibility = View.VISIBLE
    }

    override fun onResume() {
        super.onResume()
        fill()
        if (!Updates.on(this)) notice.visibility = View.GONE
    }

    private fun fill() {
        list.removeAllViews()
        val recents = store.recents()
        if (recents.isEmpty()) {
            list.addView(label("Files you open are listed here.", 15f, R.color.muted).apply { setPadding(dp(4), 0, 0, 0) })
        }
        for (item in recents) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(R.color.card)
                setPadding(dp(16), dp(12), dp(16), dp(12))
                isClickable = true
                isFocusable = true
                addView(label(item.name, 16f).apply {
                    maxLines = 2
                    ellipsize = android.text.TextUtils.TruncateAt.MIDDLE
                } as TextView)
                addView(label(DateFormat.format("MM/dd/yyyy h:mm a", item.time), 12f, R.color.muted))
                setOnClickListener { view(Uri.parse(item.uri)) }
                setOnLongClickListener {
                    AlertDialog.Builder(this@HomeActivity)
                        .setTitle(item.name)
                        .setMessage("Remove from recent files? The file itself is not deleted.")
                        .setPositiveButton("Remove") { _, _ -> store.forget(item.uri); fill() }
                        .setNegativeButton("Cancel", null)
                        .show()
                    true
                }
            }
            list.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(8) })
        }
    }

    private fun pick() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/pdf")
        @Suppress("DEPRECATION")
        startActivityForResult(intent, 1)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == 2 && resultCode == RESULT_OK && data != null) {
            val clip = data.clipData
            val uris = if (clip != null) (0 until clip.itemCount).map { clip.getItemAt(it).uri } else listOfNotNull(data.data)
            if (uris.isNotEmpty()) {
                startActivity(Intent(this, PagesActivity::class.java).putParcelableArrayListExtra(PagesActivity.URIS, ArrayList(uris))
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    .apply {
                        clipData = android.content.ClipData.newRawUri("", uris[0]).also { c ->
                            uris.drop(1).forEach { c.addItem(android.content.ClipData.Item(it)) }
                        }
                    })
            }
            return
        }
        val uri = data?.data ?: return
        if (requestCode >= CONVERT && resultCode == RESULT_OK) {
            startActivity(Intent(this, ConvertActivity::class.java).setData(uri)
                .putExtra(ConvertActivity.KIND, Convert.Kind.values()[requestCode - CONVERT].name)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            return
        }
        if (requestCode == 1 && resultCode == RESULT_OK) {
            runCatching { contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            view(uri)
        }
    }

    private fun tool(title: String, words: String, click: () -> Unit) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(R.color.card)
        setPadding(dp(16), dp(12), dp(16), dp(12))
        isClickable = true
        isFocusable = true
        addView(label(title, 16f))
        addView(label(words, 12f, R.color.muted))
        setOnClickListener { click() }
        layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = dp(8) }
    }

    private fun choose(kinds: Array<String>, many: Boolean) {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType(if (kinds.size == 1) kinds[0] else "*/*")
            .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, many)
        @Suppress("DEPRECATION")
        startActivityForResult(intent, 2)
    }

    private fun convert(kind: Convert.Kind) {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType(kind.input)
        @Suppress("DEPRECATION")
        startActivityForResult(intent, CONVERT + kind.ordinal)
    }

    private fun view(uri: Uri) {
        startActivity(Intent(this, ViewerActivity::class.java).setData(uri))
    }

    private companion object {
        const val CONVERT = 10
    }
}
