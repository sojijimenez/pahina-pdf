package com.sojicreates.pahina

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.DocumentsContract
import android.text.InputType
import android.util.LruCache
import android.view.DragEvent
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.AbsListView
import android.widget.BaseAdapter
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.GridView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.io.File
import java.util.UUID

/**
 * Arrange pages: rotate, delete, reorder, add other files or pictures, split, and save the
 * result as a new file. Works on private copies; no file that was brought in is ever changed.
 */
class PagesActivity : Activity() {
    private lateinit var session: String
    private lateinit var folder: File
    private var name = "Document.pdf"
    private var pages: List<PageRef> = emptyList()
    private var chosen: Set<Int> = emptySet()
    private var changed = false
    private var busy = false

    /** A save asked for while pages were still being read back. */
    private var waiting: (() -> Unit)? = null

    /** Contents of the files brought in; saving over any of them is refused. */
    private val originals: MutableSet<String> = java.util.concurrent.ConcurrentHashMap.newKeySet()

    private val tools = PageTools()
    private val screen = Handler(Looper.getMainLooper())
    private val pictures = object : LruCache<String, Bitmap>(24 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Bitmap) = value.byteCount
    }
    private val drawing = HashSet<String>()

    private lateinit var grid: GridView
    private lateinit var count: TextView
    private lateinit var save: TextView
    private lateinit var working: TextView
    private val needChoice = ArrayList<View>()

    /** What the save picker was opened for. */
    private var saveOnlyChosen = false
    private var splitEvery = 1

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        session = savedInstanceState?.getString("session") ?: UUID.randomUUID().toString()
        Folders.inUse += session
        val root = File(cacheDir, "open")
        Folders.sweep(root, System.currentTimeMillis())
        folder = File(root, session).apply { mkdirs() }
        build()
        if (savedInstanceState != null && restore(savedInstanceState)) return

        name = intent.getStringExtra(NAME) ?: name
        intent.getStringArrayListExtra(ORIGINALS)?.let { originals += it }
        val file = intent.getStringExtra(FILE)
        @Suppress("DEPRECATION")
        val uris = intent.getParcelableArrayListExtra<Uri>(URIS).orEmpty()
        if (file != null) {
            // The viewer's copy, with the marks on it: taken into this screen's own folder.
            work("Opening…", {
                val copy = File(folder, "0.pdf")
                File(file).copyTo(copy, overwrite = true)
                tools.add(copy, intent.getStringExtra(PASSWORD))
            }) { pages = it; refresh() }
        } else {
            take(uris, first = true)
        }
    }

    private fun restore(state: Bundle): Boolean {
        val paths = state.getStringArrayList("sources") ?: return false
        val words = state.getStringArrayList("passwords") ?: return false
        val refs = state.getIntArray("pages") ?: return false
        name = state.getString("name") ?: name
        originals += state.getStringArrayList("originals").orEmpty()
        chosen = state.getIntArray("chosen")?.toSet().orEmpty()
        changed = state.getBoolean("changed")
        saveOnlyChosen = state.getBoolean("saveOnlyChosen")
        splitEvery = state.getInt("splitEvery", 1)
        work("Opening…", {
            paths.forEachIndexed { i, path -> tools.add(File(path), words[i].ifEmpty { null }) }
            (refs.indices step 3).map { PageRef(refs[it], refs[it + 1], refs[it + 2]) }
        }) { pages = it; refresh() }
        return true
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("session", session)
        if (pages.isEmpty()) return
        val sources = tools.sources()
        outState.putStringArrayList("sources", ArrayList(sources.map { it.first.path }))
        outState.putStringArrayList("passwords", ArrayList(sources.map { it.second.orEmpty() }))
        outState.putIntArray("pages", pages.flatMap { listOf(it.source, it.page, it.turn) }.toIntArray())
        outState.putString("name", name)
        outState.putStringArrayList("originals", ArrayList(originals))
        outState.putIntArray("chosen", chosen.toIntArray())
        outState.putBoolean("changed", changed)
        outState.putBoolean("saveOnlyChosen", saveOnlyChosen)
        outState.putInt("splitEvery", splitEvery)
    }

    override fun onDestroy() {
        Pdf.worker.execute { tools.close() }
        Folders.inUse -= session
        if (isFinishing) folder.deleteRecursively()
        super.onDestroy()
    }

    private fun build() {
        count = label("Pages", 16f, R.color.navy).heading()
        save = label("Save new PDF", 14f, R.color.navy).heading().apply {
            background = rounded(R.color.gold, 20)
            gravity = Gravity.CENTER
            minHeight = dp(40)
            setPadding(dp(14), 0, dp(14), 0)
            setOnClickListener { askPlace(onlyChosen = false) }
        }
        val top = LinearLayout(this).apply {
            setBackgroundColor(getColor(R.color.navy))
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, dp(8), 0)
            addView(iconButton(R.drawable.ic_back, "Back") { leave() }.apply {
                layoutParams = LinearLayout.LayoutParams(dp(48), dp(56))
            })
            addView(count, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(save)
        }
        grid = GridView(this).apply {
            numColumns = GridView.AUTO_FIT
            columnWidth = dp(112)
            stretchMode = GridView.STRETCH_COLUMN_WIDTH
            horizontalSpacing = dp(8)
            verticalSpacing = dp(8)
            setPadding(dp(8), dp(8), dp(8), dp(8))
            clipToPadding = false
            setBackgroundColor(getColor(R.color.desk))
            adapter = cells
            setOnItemClickListener { _, _, at, _ ->
                chosen = if (at in chosen) chosen - at else chosen + at
                refresh()
            }
            setOnItemLongClickListener { _, view, at, _ ->
                view.startDragAndDrop(ClipData.newPlainText("", ""), View.DragShadowBuilder(view), at, 0)
                true
            }
            setOnDragListener { _, event -> drag(event) }
        }
        working = label("", 16f, R.color.text).apply {
            background = rounded(R.color.card)
            setPadding(dp(24), dp(16), dp(24), dp(16))
            visibility = View.GONE
        }
        val hint = label("Tap pages to choose them. Press and drag a page to move it.", 13f, R.color.muted).apply {
            setPadding(dp(16), dp(8), dp(16), 0)
        }
        // Two rows of four, so every button is in view without sideways scrolling.
        val rows = List(2) { LinearLayout(this).apply { setPadding(dp(4), 0, dp(4), 0) } }
        var made = 0
        fun action(words: String, needs: Boolean, click: () -> Unit) = label(words, 15f).apply {
            gravity = Gravity.CENTER
            minHeight = dp(48)
            setPadding(dp(4), dp(4), dp(4), dp(4))
            setOnClickListener { if (!busy) click() }
            rows[made++ / 4].addView(this, LinearLayout.LayoutParams(0, MATCH_PARENT, 1f))
            if (needs) needChoice += this
        }
        action("Select all", false) {
            chosen = if (chosen.size == pages.size) emptySet() else pages.indices.toSet()
            refresh()
        }
        action("Rotate", true) { edit(PageList.rotate(pages, chosen), chosen) }
        action("Move back", true) { PageList.nudge(pages, chosen, -1).let { edit(it.first, it.second) } }
        action("Move on", true) { PageList.nudge(pages, chosen, 1).let { edit(it.first, it.second) } }
        action("Delete", true) {
            if (chosen.size == pages.size) say("At least one page has to stay.")
            else edit(PageList.delete(pages, chosen), emptySet())
        }
        action("Add files", false) { addFiles() }
        action("Save chosen", true) { askPlace(onlyChosen = true) }
        action("Split", false) { askSplit() }

        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(getColor(R.color.surface))
            addView(hint)
            rows.forEach { addView(it, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT)) }
        }
        val stage = FrameLayout(this).apply {
            addView(grid)
            addView(working, FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.CENTER))
        }
        showEdgeToEdge(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(top, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(stage, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            addView(bottom)
        }, top)
        refresh()
    }

    private fun edit(list: List<PageRef>, keep: Set<Int>) {
        changed = changed || list != pages
        pages = list
        chosen = keep
        refresh()
    }

    private fun refresh() {
        count.text = when {
            pages.isEmpty() -> "Pages"
            chosen.isEmpty() -> if (pages.size == 1) "1 page" else "${pages.size} pages"
            else -> "${chosen.size} of ${pages.size} chosen"
        }
        for (view in needChoice) {
            view.isEnabled = chosen.isNotEmpty()
            view.alpha = if (chosen.isNotEmpty()) 1f else 0.35f
        }
        save.visibility = if (pages.isEmpty()) View.GONE else View.VISIBLE
        cells.notifyDataSetChanged() // the grid stays where it is scrolled to
    }

    private val cells = object : BaseAdapter() {
        override fun getCount() = pages.size
        override fun getItem(at: Int) = pages[at]
        override fun getItemId(at: Int) = at.toLong()

        override fun getView(at: Int, reuse: View?, parent: ViewGroup): View {
            val cell = reuse as? LinearLayout ?: LinearLayout(this@PagesActivity).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(6), dp(6), dp(6), dp(4))
                addView(ImageView(this@PagesActivity).apply { scaleType = ImageView.ScaleType.FIT_CENTER },
                    LinearLayout.LayoutParams(MATCH_PARENT, dp(140)))
                addView(label("", 12f).apply { gravity = Gravity.CENTER })
                layoutParams = AbsListView.LayoutParams(MATCH_PARENT, WRAP_CONTENT)
            }
            val ref = pages[at]
            val picked = at in chosen
            cell.background = GradientDrawable().apply {
                setColor(getColor(R.color.card))
                cornerRadius = dp(8).toFloat()
                if (picked) setStroke(dp(3), getColor(R.color.gold))
            }
            cell.contentDescription = "Page ${at + 1}" + if (picked) ", chosen" else ""
            val key = "${ref.source}:${ref.page}:${ref.turn}"
            (cell.getChildAt(0) as ImageView).setImageBitmap(pictures.get(key))
            (cell.getChildAt(1) as TextView).text = if (picked) "✓ ${at + 1}" else "${at + 1}"
            if (pictures.get(key) == null) draw(ref, key)
            return cell
        }
    }

    private fun draw(ref: PageRef, key: String) {
        if (!drawing.add(key)) return
        val width = dp(140)
        Pdf.worker.execute {
            val made = runCatching { tools.thumbnail(ref, width) }.getOrNull()
            screen.post {
                if (isDestroyed || made == null) return@post
                drawing.remove(key)
                pictures.put(key, made)
                cells.notifyDataSetChanged()
            }
        }
    }

    private fun drag(event: DragEvent): Boolean {
        val from = event.localState as? Int ?: return false
        when (event.action) {
            DragEvent.ACTION_DRAG_LOCATION -> {
                // Near the top or bottom edge the grid moves along.
                if (event.y < dp(64)) grid.smoothScrollBy(-dp(120), 200)
                else if (event.y > grid.height - dp(64)) grid.smoothScrollBy(dp(120), 200)
            }
            DragEvent.ACTION_DROP -> {
                val to = grid.pointToPosition(event.x.toInt(), event.y.toInt())
                if (to >= 0 && to != from) edit(PageList.move(pages, from, to), emptySet())
            }
        }
        return true
    }

    // ---- bringing files in --------------------------------------------------

    private fun addFiles() {
        val ask = Intent(Intent.ACTION_OPEN_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType("*/*")
            .putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("application/pdf", "image/*"))
            .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
        @Suppress("DEPRECATION")
        startActivityForResult(ask, ADD)
    }

    /** Adds PDFs and pictures at the end. One that cannot be read is named; the rest still come in. */
    private fun take(uris: List<Uri>, first: Boolean) {
        if (uris.isEmpty()) {
            if (first) finish()
            return
        }
        val store = Store(this)
        work("Adding…", {
            val added = ArrayList<PageRef>()
            val failed = ArrayList<String>()
            var firstName: String? = null
            for (uri in uris) {
                var shown = "A file"
                runCatching {
                    require(uri.scheme == "content")
                    shown = store.displayName(uri)
                    val number = tools.sources().size
                    val copy = File(folder, "$number.pdf")
                    val kind = contentResolver.getType(uri).orEmpty()
                    if (kind.startsWith("image/")) {
                        PageTools.picture(ImageDecoder.createSource(contentResolver, uri), copy)
                    } else {
                        val input = contentResolver.openInputStream(uri) ?: error("unreadable")
                        input.use { from -> copy.outputStream().use { from.copyTo(it) } }
                        originals += Drafts.key(copy)
                    }
                    added += tools.add(copy)
                    if (firstName == null) firstName = shown
                }.onFailure {
                    failed += if (it is PageTools.NeedsPassword) "$shown needs a password. Open it first, then tap Pages."
                    else "$shown could not be read. It may be damaged."
                }
            }
            Triple(added, failed, firstName)
        }) { (added, failed, firstName) ->
            if (first && firstName != null) name = if (firstName.endsWith(".pdf", true)) firstName else "${firstName.substringBeforeLast('.')}.pdf"
            // Files picked at the start are only a change once there is more than one.
            changed = changed || (added.isNotEmpty() && (!first || uris.size > 1 || firstName?.endsWith(".pdf", true) != true))
            pages = pages + added
            refresh()
            if (failed.isNotEmpty()) {
                AlertDialog.Builder(this).setTitle("Not added").setMessage(failed.joinToString("\n\n"))
                    .setPositiveButton("OK") { _, _ -> if (pages.isEmpty()) finish() }
                    .setOnCancelListener { if (pages.isEmpty()) finish() }
                    .show()
            }
        }
    }

    // ---- saving -------------------------------------------------------------

    private fun askPlace(onlyChosen: Boolean) {
        if (busy || pages.isEmpty()) return
        saveOnlyChosen = onlyChosen
        val ask = Intent(Intent.ACTION_CREATE_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/pdf")
            .putExtra(Intent.EXTRA_TITLE, PageList.newName(name, if (onlyChosen) "selected pages" else "new"))
        @Suppress("DEPRECATION")
        startActivityForResult(ask, SAVE)
    }

    private fun askSplit() {
        if (pages.size < 2) return say("A split needs two pages or more.")
        val box = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            setText("1")
            selectAll()
        }
        AlertDialog.Builder(this)
            .setTitle("Split: how many pages in each file?")
            .setView(FrameLayout(this).apply { setPadding(dp(20), 0, dp(20), 0); addView(box) })
            .setPositiveButton("Choose folder") { _, _ ->
                val every = box.text.toString().toIntOrNull() ?: 0
                if (every < 1 || every >= pages.size) return@setPositiveButton say("Type a number from 1 to ${pages.size - 1}.")
                splitEvery = every
                @Suppress("DEPRECATION")
                startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), SPLIT)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK || data == null) return
        when (requestCode) {
            ADD -> {
                val clip = data.clipData
                val uris = if (clip != null) (0 until clip.itemCount).map { clip.getItemAt(it).uri } else listOfNotNull(data.data)
                take(uris, first = false)
            }
            SAVE -> data.data?.let { uri -> whenReady { saveTo(uri) } }
            SPLIT -> data.data?.let { uri -> whenReady { splitInto(uri) } }
        }
    }

    private fun whenReady(job: () -> Unit) {
        if (busy) waiting = job else job()
    }

    private fun saveTo(uri: Uri) {
        work("Saving…", {
            // Restored after Android stopped the app: the pages are read back first, in order.
            val list = if (saveOnlyChosen) PageList.pick(pages, chosen) else pages
            val made = File(folder, "out.pdf")
            tools.write(list, made)
            contentResolver.refuseOriginal(uri, originals, "That is one of the original files. It is never changed.")
            (contentResolver.openOutputStream(uri, "wt") ?: error("The file could not be written."))
                .use { out -> made.inputStream().use { it.copyTo(out) } }
            list.size
        }) { saved ->
            if (!saveOnlyChosen) changed = false
            say("Saved ${Store(this).displayName(uri)}: $saved ${if (saved == 1) "page" else "pages"}")
        }
    }

    private fun splitInto(tree: Uri) {
        work("Splitting…", {
            val into = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
            val parts = PageList.parts(pages, splitEvery)
            parts.forEachIndexed { i, part ->
                val made = File(folder, "out.pdf")
                tools.write(part, made)
                // Creating never replaces a file: one with the same name gets a new name.
                val uri = DocumentsContract.createDocument(contentResolver, into, "application/pdf", PageList.partName(name, i + 1))
                    ?: error("A file could not be made in that folder.")
                (contentResolver.openOutputStream(uri, "wt") ?: error("A file could not be written."))
                    .use { out -> made.inputStream().use { it.copyTo(out) } }
            }
            parts.size
        }) { made -> say("Split into $made files") }
    }

    /** Engine work behind a "please wait" line. Failures are told, and nothing is changed. */
    private fun <T> work(words: String, job: () -> T, done: (T) -> Unit) {
        busy = true
        working.text = words
        working.visibility = View.VISIBLE
        save.isEnabled = false
        Pdf.worker.execute {
            val result = runCatching(job)
            screen.post {
                if (isDestroyed) return@post
                busy = false
                working.visibility = View.GONE
                save.isEnabled = true
                result.onSuccess {
                    done(it)
                    waiting?.also { waiting = null }?.invoke()
                }.onFailure {
                    say((it as? IllegalStateException)?.message ?: "That did not work. Nothing was changed.")
                    if (pages.isEmpty()) finish()
                }
            }
        }
    }

    private fun say(words: String) = Toast.makeText(this, words, Toast.LENGTH_LONG).show()

    private fun leave() {
        if (!changed) return finish()
        AlertDialog.Builder(this)
            .setTitle("Leave without saving?")
            .setMessage("The arranged pages are not saved yet. Your files stay as they were.")
            .setPositiveButton("Leave") { _, _ -> finish() }
            .setNegativeButton("Stay", null)
            .show()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = leave()

    companion object {
        const val URIS = "uris"
        const val FILE = "file"
        const val PASSWORD = "password"
        const val NAME = "name"
        const val ORIGINALS = "originals"
        private const val ADD = 1
        private const val SAVE = 2
        private const val SPLIT = 3
    }
}
