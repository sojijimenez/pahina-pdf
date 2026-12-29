package com.sojicreates.pahina

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.graphics.RectF
import android.net.Uri
import android.os.Bundle
import android.text.Editable
import android.text.InputType
import android.text.TextUtils
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File
import kotlin.concurrent.thread

/** Reading a PDF: zoom, find, copy text, print, share. */
class ViewerActivity : Activity() {
    private val pdf = Pdf()
    private lateinit var store: Store
    private lateinit var pages: PagesView
    private lateinit var strip: Strip
    private lateinit var title: TextView
    private lateinit var tools: LinearLayout
    private lateinit var findBar: LinearLayout
    private lateinit var findBox: EditText
    private lateinit var findCount: TextView
    private lateinit var counter: TextView
    private lateinit var busy: TextView
    private lateinit var copyButton: TextView

    private var file: File? = null
    private var name = ""
    /** Names this viewer's own working folder; kept when the screen is rebuilt. */
    private var session = ""
    private var password: String? = null
    private var startPage = 0
    private var copied = ""

    private lateinit var editing: Editing
    private lateinit var saveButton: TextView
    private lateinit var restored: LinearLayout
    /** Set once this viewer has saved: the copy it is now showing. */
    private var saved: Uri? = null
    private var keptTarget: String? = null
    private var leaveAfterSave = false
    private var pendingSave: Uri? = null

    private var searchNumber = 0
    private val hits = sortedMapOf<Int, List<List<RectF>>>()
    private var chosen = -1
    private val search = Runnable { startSearch() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = Store(this)
        session = savedInstanceState?.getString("session") ?: java.util.UUID.randomUUID().toString()
        Folders.inUse += session
        startPage = savedInstanceState?.getInt("page") ?: 0
        password = savedInstanceState?.getString("password")
        saved = savedInstanceState?.getString("saved")?.let(Uri::parse)
        keptTarget = savedInstanceState?.getString("target")
        build()
        savedInstanceState?.getStringArrayList("originals")?.let { editing.originals += it }
        load()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        startPage = 0
        password = null
        saved = null
        keptTarget = null
        editing.flush()
        load()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putInt("page", if (pdf.sizes.isEmpty()) startPage else pages.currentPage())
        outState.putString("password", password)
        outState.putString("session", session)
        outState.putStringArrayList("originals", ArrayList(editing.originals))
        outState.putString("saved", saved?.toString())
        outState.putString("target", editing.target)
    }

    override fun onDestroy() {
        pdf.close()
        Folders.inUse -= session
        super.onDestroy()
    }

    override fun onResume() {
        super.onResume()
        // A folder in recent use is not cleared, even after Android has stopped the app.
        file?.parentFile?.setLastModified(System.currentTimeMillis())
    }

    override fun onPause() {
        editing.flush()
        super.onPause()
    }

    private fun build() {
        title = label("", 16f, R.color.navy).heading().apply {
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.MIDDLE
        }
        tools = LinearLayout(this).apply {
            addView(iconButton(R.drawable.ic_search, "Find") { openFind() })
            addView(iconButton(R.drawable.ic_print, "Print") { printIt() })
            addView(iconButton(R.drawable.ic_share, "Share") { share() })
        }
        saveButton = label("Save copy", 14f, R.color.navy).heading().apply {
            background = rounded(R.color.gold, 20)
            gravity = Gravity.CENTER
            minHeight = dp(40)
            setPadding(dp(14), 0, dp(14), 0)
            visibility = View.GONE
            setOnClickListener { save() }
        }
        val mainBar = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(iconButton(R.drawable.ic_back, "Back") { leave() })
            addView(title, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(saveButton, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
            addView(tools)
        }
        findBox = EditText(this).apply {
            hint = "Find in this file"
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT
            imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH or android.view.inputmethod.EditorInfo.IME_FLAG_NO_EXTRACT_UI
            setTextColor(getColor(R.color.navy))
            setHintTextColor(0x99002060.toInt())
            background = null
            addTextChangedListener(object : TextWatcher {
                override fun afterTextChanged(s: Editable?) {
                    removeCallbacks(search)
                    postDelayed(search, 350)
                }
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            })
            setOnEditorActionListener { _, _, _ -> step(1); true }
        }
        findCount = label("", 13f, R.color.navy)
        findBar = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            visibility = View.GONE
            addView(iconButton(R.drawable.ic_close, "Close find") { closeFind() })
            addView(findBox, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(findCount)
            addView(iconButton(R.drawable.ic_up, "Previous") { step(-1) })
            addView(iconButton(R.drawable.ic_down, "Next") { step(1) })
        }
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.navy))
            addView(mainBar, LinearLayout.LayoutParams(MATCH_PARENT, dp(56)))
            addView(findBar, LinearLayout.LayoutParams(MATCH_PARENT, dp(56)))
        }

        pages = PagesView(this, pdf).apply {
            isFocusableInTouchMode = true
            onPageChanged = { showCounter(); strip.show(it) }
            onRedraw = { strip.changed(it) }
            onSelection = { words ->
                copied = words ?: ""
                copyButton.visibility = if (words == null) View.GONE else View.VISIBLE
            }
        }
        counter = label("", 13f, R.color.gold).apply {
            background = rounded(R.color.navy, 16)
            setPadding(dp(14), dp(8), dp(14), dp(8))
            visibility = View.GONE
            setOnClickListener { askPage() }
        }
        copyButton = label("Copy text", 16f, R.color.navy).heading().apply {
            background = rounded(R.color.gold, 24)
            setPadding(dp(24), dp(12), dp(24), dp(12))
            visibility = View.GONE
            setOnClickListener { copy() }
        }
        busy = label("Opening…", 16f, R.color.muted)
        val stage = FrameLayout(this).apply {
            addView(pages)
            addView(busy, FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.CENTER))
            addView(counter, FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.BOTTOM or Gravity.START)
                .apply { setMargins(dp(12), 0, 0, dp(12)) })
            addView(copyButton, FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.BOTTOM or Gravity.END)
                .apply { setMargins(0, 0, dp(12), dp(12)) })
        }
        strip = Strip(this, pdf) { pages.showPage(it) }.apply { visibility = View.GONE }
        val middle = LinearLayout(this).apply {
            addView(strip, LinearLayout.LayoutParams(dp(Strip.WIDTH), MATCH_PARENT))
            addView(stage, LinearLayout.LayoutParams(0, MATCH_PARENT, 1f))
        }
        restored = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(getColor(R.color.card))
            setPadding(dp(16), 0, dp(4), 0)
            visibility = View.GONE
            addView(label("Unsaved marks restored.", 14f), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(label("Discard", 14f).apply {
                setPadding(dp(16), dp(12), dp(16), dp(12))
                setOnClickListener { askDiscard() }
            })
        }
        val bar = MarkBar(this).apply { visibility = View.GONE }
        editing = Editing(this, pdf, pages, store, bar) { showSaveState() }
        bar.onPages = { arrange() }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(top)
            addView(restored)
            addView(middle, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            addView(bar)
        }
        showEdgeToEdge(root, top)
    }

    private fun placeStrip() {
        strip.visibility = if (pdf.sizes.size > 1 && Strip.fits(this)) View.VISIBLE else View.GONE
    }

    override fun onConfigurationChanged(newConfig: android.content.res.Configuration) {
        super.onConfigurationChanged(newConfig)
        placeStrip()
        if (pdf.sizes.isNotEmpty()) strip.show(pages.currentPage())
    }

    /** Hands the document as it stands, marks included, to the Pages screen. */
    private fun arrange() {
        val folder = file?.parentFile ?: return
        val target = File(folder, "forpages/$name")
        pdf.run({
            target.parentFile?.mkdirs()
            pdf.saveTo(target)
        }) { result ->
            result.onSuccess {
                startActivity(
                    Intent(this, PagesActivity::class.java)
                        .putExtra(PagesActivity.FILE, target.path)
                        .putExtra(PagesActivity.PASSWORD, password)
                        .putExtra(PagesActivity.NAME, name)
                        .putStringArrayListExtra(PagesActivity.ORIGINALS, ArrayList(editing.originals)),
                )
            }.onFailure { Toast.makeText(this, "The pages could not be prepared.", Toast.LENGTH_LONG).show() }
        }
    }

    private fun showSaveState() {
        saveButton.visibility = if (editing.dirty) View.VISIBLE else View.GONE
        if (!editing.dirty) restored.visibility = View.GONE
    }

    private fun incoming(): Uri? {
        saved?.let { return it }
        if (intent.action == Intent.ACTION_SEND) {
            @Suppress("DEPRECATION")
            return intent.getParcelableExtra(Intent.EXTRA_STREAM)
        }
        return intent.data
    }

    private fun load() {
        val uri = incoming() ?: return fail("No file was given.")
        busy.visibility = View.VISIBLE
        tools.visibility = View.INVISIBLE
        counter.visibility = View.GONE
        saveButton.visibility = View.GONE
        restored.visibility = View.GONE
        editing.bar.visibility = View.GONE
        closeFind()
        thread {
            val result = runCatching {
                // Another app may only hand us files it is allowed to see itself, never our own.
                require(uri.scheme != "file" || uri.path?.let { File(it).canonicalPath.startsWith(filesDir.canonicalPath + "/recent/") || !File(it).canonicalPath.startsWith(applicationInfo.dataDir) } == true)
                val shown = store.displayName(uri)
                shown to store.workingCopy(uri, shown, session)
            }
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                result.onSuccess { (shown, copy) ->
                    name = shown
                    file = copy
                    title.text = shown
                    openCopy(uri)
                }.onFailure {
                    store.forget(uri.toString())
                    fail("This file could not be read. It may have been moved or deleted.")
                }
            }
        }
    }

    private fun openCopy(uri: Uri) {
        val copy = file ?: return
        thread {
            val draft = runCatching {
                editing.prepare(copy, keptTarget)?.let {
                    Drafts.Draft(it.base.copyTo(File(copy.parentFile, "draft/draft.pdf"), overwrite = true), it.edits)
                }
            }.getOrNull()
            runOnUiThread { if (!isDestroyed) openPages(uri, copy, draft) }
        }
    }

    private fun openPages(uri: Uri, copy: File, draft: Drafts.Draft?) {
        pdf.open(draft?.base ?: copy, password, draft?.edits.orEmpty()) { result ->
            result.onSuccess {
                busy.visibility = View.GONE
                tools.visibility = View.VISIBLE
                strip.reset()
                placeStrip()
                pages.documentChanged()
                pages.showPage(startPage)
                showCounter()
                runCatching { store.remember(uri, name, copy) }
                editing.bar.visibility = View.VISIBLE
                editing.opened()
                restored.visibility = if (draft != null) View.VISIBLE else View.GONE
                pendingSave?.let { to -> pendingSave = null; saveTo(to) }
            }.onFailure {
                if (it is Pdf.NeedsPassword) askPassword(uri, password != null)
                else if (draft != null) {
                    editing.discardDraft()
                    openCopy(uri)
                }
                else fail((it as? IllegalStateException)?.message ?: "This file could not be opened. It may be damaged or not a PDF.")
            }
        }
    }

    private fun fail(message: String) {
        AlertDialog.Builder(this)
            .setTitle("Cannot open")
            .setMessage(message)
            .setPositiveButton("OK") { _, _ -> finish() }
            .setOnCancelListener { finish() }
            .show()
    }

    private fun askPassword(uri: Uri, wrong: Boolean) {
        val box = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            hint = "Password"
        }
        val dialog = AlertDialog.Builder(this)
            .setTitle(if (wrong) "Wrong password" else "This file needs a password")
            .setView(FrameLayout(this).apply { setPadding(dp(20), 0, dp(20), 0); addView(box) })
            .setPositiveButton("Open") { _, _ -> password = box.text.toString(); openCopy(uri) }
            .setNegativeButton("Cancel") { _, _ -> finish() }
            .setOnCancelListener { finish() }
            .create()
        dialog.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE)
        dialog.show()
        box.requestFocus()
    }

    // ---- saving -------------------------------------------------------------

    private fun askDiscard() {
        AlertDialog.Builder(this)
            .setTitle("Discard the unsaved marks?")
            .setMessage("The file goes back to how it was opened.")
            .setPositiveButton("Discard") { _, _ ->
                editing.discardDraft()
                startPage = pages.currentPage()
                load()
            }
            .setNegativeButton("Keep", null)
            .show()
    }

    private fun save() {
        val to = editing.target
        if (to != null) saveTo(Uri.parse(to)) else choosePlace()
    }

    private fun choosePlace() {
        val suggested = name.removeSuffix(".pdf").removeSuffix(".PDF") + " (marked).pdf"
        val ask = Intent(Intent.ACTION_CREATE_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/pdf")
            .putExtra(Intent.EXTRA_TITLE, suggested)
        startActivityForResult(ask, SAVE)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != SAVE) return
        val uri = data?.data
        if (resultCode != RESULT_OK || uri == null) {
            leaveAfterSave = false
            return
        }
        if (pdf.sizes.isEmpty()) pendingSave = uri else saveTo(uri)
    }

    private fun saveTo(uri: Uri) {
        val folder = file?.parentFile ?: return
        val known = editing.target == uri.toString()
        val shown = store.displayName(uri)
        editing.save(uri, folder, shown) { result ->
            result.onSuccess { copy ->
                saved = uri
                keptTarget = uri.toString()
                name = shown
                title.text = shown
                runCatching { store.remember(uri, shown, copy) }
                Toast.makeText(this, "Saved $shown", Toast.LENGTH_SHORT).show()
                if (leaveAfterSave) finish()
            }.onFailure {
                leaveAfterSave = false
                if (known) {
                    // The earlier copy was moved or deleted: ask for a new place.
                    editing.target = null
                    Toast.makeText(this, "The saved copy could not be written. Choose where to save it.", Toast.LENGTH_LONG).show()
                    choosePlace()
                } else {
                    Toast.makeText(this, (it as? IllegalStateException)?.message ?: "The copy could not be saved.", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun leave() {
        if (!editing.dirty) return finish()
        AlertDialog.Builder(this)
            .setTitle("Save your marks?")
            .setPositiveButton("Save copy") { _, _ -> leaveAfterSave = true; save() }
            .setNegativeButton("Discard") { _, _ -> editing.discardDraft(); finish() }
            .setNeutralButton("Cancel", null)
            .show()
    }

    private fun showCounter() {
        if (pdf.sizes.isEmpty()) return
        counter.visibility = View.VISIBLE
        counter.text = "${pages.currentPage() + 1} / ${pdf.sizes.size}"
    }

    private fun askPage() {
        val box = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            hint = "1 to ${pdf.sizes.size}"
        }
        AlertDialog.Builder(this)
            .setTitle("Go to page")
            .setView(FrameLayout(this).apply { setPadding(dp(20), 0, dp(20), 0); addView(box) })
            .setPositiveButton("Go") { _, _ ->
                box.text.toString().toIntOrNull()?.let { pages.showPage(it.coerceIn(1, pdf.sizes.size) - 1) }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ---- find ---------------------------------------------------------------

    private fun keyboard(show: Boolean) {
        val input = getSystemService(InputMethodManager::class.java)
        if (show) input.showSoftInput(findBox, 0) else input.hideSoftInputFromWindow(findBox.windowToken, 0)
    }

    private fun openFind() {
        pages.clearSelection()
        findBar.visibility = View.VISIBLE
        findBox.requestFocus()
        findBox.post { keyboard(true) }
    }

    private fun closeFind() {
        searchNumber++
        keyboard(false)
        // Take the typing cursor away, or the hidden box keeps the keyboard.
        pages.requestFocus()
        findBar.visibility = View.GONE
        findBox.setText("")
        hits.clear()
        chosen = -1
        pages.showHits(emptyMap(), null, false)
    }

    private fun startSearch() {
        val needle = findBox.text.toString()
        searchNumber++
        hits.clear()
        chosen = -1
        pages.showHits(emptyMap(), null, false)
        findCount.text = ""
        if (needle.isBlank() || pdf.sizes.isEmpty()) return
        findCount.text = "…"
        // Page by page, so drawing gets a turn in between and a newer search can take over.
        val first = pages.currentPage()
        val order = (first until pdf.sizes.size) + (0 until first)
        searchPage(needle, order, 0, searchNumber)
    }

    private fun searchPage(needle: String, order: List<Int>, at: Int, number: Int) {
        if (number != searchNumber) return
        if (at == order.size) {
            if (hits.isEmpty()) findCount.text = "Not found"
            return
        }
        val page = order[at]
        pdf.run({ pdf.search(page, needle) }) { result ->
            if (number != searchNumber) return@run
            val found = result.getOrDefault(emptyList())
            if (found.isNotEmpty()) {
                val before = current()
                hits[page] = found
                if (chosen < 0) {
                    chosen = hits.headMap(page).values.sumOf { it.size }
                    showHits(true)
                } else {
                    // Keep the same match chosen while more are found.
                    chosen = all().indexOfFirst { it.second === before?.second }
                    showHits(false)
                }
            }
            searchPage(needle, order, at + 1, number)
        }
    }

    private fun all() = hits.flatMap { (page, list) -> list.map { page to it } }

    private fun current() = all().getOrNull(chosen)

    private fun showHits(scroll: Boolean) {
        val every = all()
        findCount.text = if (every.isEmpty()) "Not found" else "${chosen + 1} / ${every.size}"
        pages.showHits(hits.mapValues { it.value.flatten() }, current(), scroll)
    }

    private fun step(by: Int) {
        val count = all().size
        if (count == 0) {
            removeCallbacks(search)
            startSearch()
            return
        }
        chosen = Math.floorMod(chosen + by, count)
        showHits(true)
    }

    private fun removeCallbacks(job: Runnable) = window.decorView.removeCallbacks(job)

    private fun postDelayed(job: Runnable, delay: Long) = window.decorView.postDelayed(job, delay)

    // ---- copy, share, print -------------------------------------------------

    private fun copy() {
        getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("Pahina PDF", copied))
        pages.clearSelection()
        if (android.os.Build.VERSION.SDK_INT < 33) Toast.makeText(this, "Copied", Toast.LENGTH_SHORT).show()
    }

    /** Hands [done] a file that matches what is on screen. */
    private fun current(done: (File) -> Unit) {
        val copy = file ?: return
        if (!editing.changed) return done(copy)
        val fresh = File(copy.parentFile, "out/$name")
        pdf.run({ fresh.parentFile?.mkdirs(); pdf.saveTo(fresh) }) { result ->
            result.onSuccess { done(fresh) }
                .onFailure { Toast.makeText(this, "This file could not be prepared.", Toast.LENGTH_LONG).show() }
        }
    }

    private fun share() = current { copy ->
        val uri = FileProvider.getUriForFile(this, "$packageName.files", copy)
        val send = Intent(Intent.ACTION_SEND)
            .setType("application/pdf")
            .putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        send.clipData = ClipData.newUri(contentResolver, name, uri)
        startActivity(Intent.createChooser(send, "Share $name"))
    }

    private fun printIt() = current { copy ->
        val count = pdf.sizes.size
        if (password == null) return@current print(this, copy, name, count)
        val unlocked = File(copy.parentFile, "print/print.pdf")
        unlocked.parentFile?.mkdirs()
        pdf.run({ pdf.writeUnlocked(unlocked) }) { result ->
            result.onSuccess { print(this, unlocked, name, count) }
                .onFailure { Toast.makeText(this, "This file could not be printed.", Toast.LENGTH_LONG).show() }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        when {
            findBar.visibility == View.VISIBLE -> closeFind()
            pages.tool != PagesView.Tool.READ -> editing.pick(PagesView.Tool.READ)
            copyButton.visibility == View.VISIBLE -> pages.clearSelection()
            else -> leave()
        }
    }

    private companion object {
        const val SAVE = 1
    }
}
