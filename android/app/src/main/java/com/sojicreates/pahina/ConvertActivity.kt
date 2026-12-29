package com.sojicreates.pahina

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.content.FileProvider
import java.io.File
import java.util.UUID
import kotlin.concurrent.thread

/** One file, one conversion: say what to expect, convert, then ask where to save. */
class ConvertActivity : Activity() {
    private lateinit var store: Store
    private lateinit var kind: Convert.Kind
    private lateinit var status: TextView
    private lateinit var action: TextView
    private lateinit var second: TextView
    private var session = UUID.randomUUID().toString()
    private var name = "file"
    private var source: File? = null
    private var made: File? = null
    private var saved: Uri? = null
    private var busy = false
    private var strong = false
    @Volatile private var stopped = false

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        store = Store(this)
        kind = Convert.Kind.valueOf(intent.getStringExtra(KIND) ?: Convert.Kind.WORD.name)
        build()
        if (state != null) {
            session = state.getString("session") ?: session
            name = state.getString("name") ?: name
            source = state.getString("source")?.let(::File)?.takeIf { it.exists() }
            made = state.getString("made")?.let(::File)?.takeIf { it.exists() }
            saved = state.getString("saved")?.let(Uri::parse)
        }
        if (source == null) read() else show()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("session", session)
        outState.putString("name", name)
        outState.putString("source", source?.path)
        outState.putString("made", made?.path)
        outState.putString("saved", saved?.toString())
    }

    override fun onDestroy() {
        if (isFinishing) stopped = true
        super.onDestroy()
    }

    private fun build() {
        val bar = label(kind.title, 18f, R.color.navy).heading().apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(8), 0, 0, 0)
        }
        val top = LinearLayout(this).apply {
            setBackgroundColor(getColor(R.color.navy))
            gravity = Gravity.CENTER_VERTICAL
            addView(iconButton(R.drawable.ic_back, "Back") { finish() })
            addView(bar, LinearLayout.LayoutParams(0, dp(56), 1f))
        }
        status = label("", 16f).apply { setPadding(dp(4), dp(16), dp(4), dp(24)) }
        action = button(R.color.gold)
        second = button(R.color.card)
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
            addView(label(kind.note, 14f, R.color.muted).apply { setPadding(dp(4), 0, dp(4), 0) })
            addView(status)
            addView(action, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(second, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) })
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

    private fun button(color: Int) = label("", 18f, R.color.text).heading().apply {
        if (color == R.color.gold) setTextColor(getColor(R.color.navy))
        gravity = Gravity.CENTER
        background = rounded(color)
        minHeight = dp(56)
        isClickable = true
        isFocusable = true
        visibility = View.GONE
    }

    private fun TextView.offer(words: String, click: () -> Unit) {
        text = words
        visibility = View.VISIBLE
        setOnClickListener { click() }
    }

    private fun waiting(words: String) {
        busy = true
        status.text = words
        action.visibility = View.GONE
        second.visibility = View.GONE
    }

    private fun failed(words: String) {
        busy = false
        status.text = words
        action.offer("Close") { finish() }
        second.visibility = View.GONE
    }

    /** The screen for wherever the job stands. */
    private fun show() {
        busy = false
        second.visibility = View.GONE
        val place = saved
        when {
            place != null -> {
                status.text = "Saved ${store.displayName(place)}" +
                    if (kind == Convert.Kind.SMALLER && made != null) "\n${sizes()}" else ""
                action.offer("Open") { open(place) }
                second.offer("Share") { share(place) }
            }
            made != null -> {
                val smaller = kind == Convert.Kind.SMALLER
                status.text = if (smaller) "${sizes()}. Choose where to save it." else "Done. Choose where to save it."
                action.offer("Save") { choosePlace() }
            }
            else -> {
                status.text = name
                when (kind) {
                    Convert.Kind.SCAN -> action.offer("Scan") { convert(null) }
                    Convert.Kind.SMALLER -> {
                        action.offer("Basic: keeps quality") { strong = false; convert(null) }
                        second.offer("Strong: smaller pictures") { strong = true; convert(null) }
                    }
                    else -> action.offer("Convert") { convert(null) }
                }
            }
        }
    }

    private fun sizes() = "${Pixels.size(source?.length() ?: 0)} → ${Pixels.size(made?.length() ?: 0)}"

    private fun read() {
        val uri = intent.data ?: return failed("No file was given.")
        waiting("Opening…")
        thread {
            val result = runCatching {
                name = store.displayName(uri)
                store.workingCopy(uri, "in." + if (kind == Convert.Kind.PDF) "docx" else "pdf", session)
            }
            runOnUiThread {
                result.onSuccess { source = it; show() }
                    .onFailure { failed("The file could not be read.") }
            }
        }
    }

    private fun convert(password: String?) {
        val from = source ?: return
        val to = File(from.parentFile, Convert.outputName(name, kind))
        waiting("Working…")
        val job = Runnable {
            val result = runCatching {
                to.delete()
                val pages = { page: Int, count: Int ->
                    val words = if (kind == Convert.Kind.SMALLER) "Making it smaller…" else "Reading page $page of $count…"
                    runOnUiThread { if (busy) status.text = words }
                    !stopped
                }
                when (kind) {
                    Convert.Kind.PDF -> Convert.wordToPdf(applicationContext, from, to)
                    Convert.Kind.SCAN -> ScanText.run(applicationContext, from, password, to, pages)
                    Convert.Kind.SMALLER -> {
                        Shrink.run(from, password, to, strong, pages)
                        check(to.length() < from.length()) { "This file is already about as small as Pahina can make it. Nothing was saved." }
                    }
                    else -> Convert.fromPdf(kind, from, password, to, pages)
                }
                to
            }
            if (stopped) return@Runnable
            runOnUiThread {
                result.onSuccess { made = it; show(); choosePlace() }
                    .onFailure { e ->
                        when (e) {
                            is Convert.NeedsPassword -> askPassword(password != null)
                            is com.office2pdf.api.PasswordRequiredException ->
                                failed("That Word file has a password. Remove it in Word first.")
                            is IllegalStateException -> failed(e.message ?: "It could not be done.")
                            else -> failed("It could not be done. The file may be damaged or too large.")
                        }
                        if (e !is Convert.NeedsPassword) android.util.Log.w("Pahina", "convert failed", e)
                    }
            }
        }
        // The PDF engine is only ever used from its one thread; the office program has its own.
        if (kind == Convert.Kind.PDF) thread { job.run() } else Pdf.worker.execute(job)
    }

    private fun askPassword(wrong: Boolean) {
        show()
        val field = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            hint = "Password"
        }
        AlertDialog.Builder(this)
            .setTitle(if (wrong) "That password did not work" else "This file has a password")
            .setView(field)
            .setPositiveButton("Open") { _, _ -> convert(field.text.toString()) }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun choosePlace() {
        val ask = Intent(Intent.ACTION_CREATE_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType(kind.output)
            .putExtra(Intent.EXTRA_TITLE, made?.name)
        @Suppress("DEPRECATION")
        startActivityForResult(ask, 1)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        val uri = data?.data ?: return
        if (resultCode != RESULT_OK) return
        val from = source
        val file = made ?: return failed("The converted file is gone. Convert it again.")
        waiting("Saving…")
        thread {
            val result = runCatching {
                val originals = setOfNotNull(from?.let(Drafts::key))
                contentResolver.refuseOriginal(uri, originals, "That is the original file. It is never changed.")
                (contentResolver.openOutputStream(uri, "wt") ?: error("The file could not be written."))
                    .use { out -> file.inputStream().use { it.copyTo(out) } }
                runCatching { contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            }
            runOnUiThread {
                result.onSuccess { saved = uri; show() }
                    .onFailure { e ->
                        show()
                        status.text = e.message ?: "The file could not be written."
                    }
            }
        }
    }

    private fun shareable() = made?.let { FileProvider.getUriForFile(this, "$packageName.files", it) }

    private fun open(place: Uri) {
        if (kind.output == "application/pdf") {
            startActivity(Intent(this, ViewerActivity::class.java).setData(place).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            return
        }
        val view = Intent(Intent.ACTION_VIEW).setDataAndType(place, kind.output).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        runCatching { startActivity(view) }
            .onFailure { status.text = "No app on this phone opens ${kind.suffix.uppercase()} files. The file is saved." }
    }

    private fun share(place: Uri) {
        val send = Intent(Intent.ACTION_SEND)
            .setType(kind.output)
            .putExtra(Intent.EXTRA_STREAM, shareable() ?: place)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        startActivity(Intent.createChooser(send, "Share"))
    }

    companion object {
        const val KIND = "kind"
    }
}
