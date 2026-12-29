package com.sojicreates.pahina

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.PointF
import android.net.Uri
import android.text.InputType
import android.view.WindowManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.Toast
import com.sojicreates.pahina.PagesView.Tool
import java.io.File

/** Marking, filling, undo, the private draft and saving a copy, for one viewer. */
class Editing(
    private val activity: Activity,
    private val pdf: Pdf,
    private val pages: PagesView,
    private val store: Store,
    val bar: MarkBar,
    /** Called when there is something new to save, or nothing any more. */
    private val onState: () -> Unit,
) {
    private val drafts = Drafts(activity)
    private val prefs = activity.getSharedPreferences("pahina", Context.MODE_PRIVATE)

    /** Names the contents of the file that is open; drafts are filed under it. */
    var key = ""
        private set

    /**
     * Contents of every file the marks started from while this viewer has been open. None of
     * them is ever written over, however many times a copy has been saved since.
     */
    val originals: MutableSet<String> = java.util.concurrent.ConcurrentHashMap.newKeySet()

    /** The saved copy that later saves go to. */
    var target: String? = null

    /** There are changes that are not in a saved copy yet. */
    var dirty = false
        private set

    /** The pages differ from the working copy, so sharing and printing need a fresh file. */
    var changed = false
        private set

    private var penColor = INK
    private var penWidth = 2f
    private var textSize = 14f
    private val writeDraft = Runnable { keepDraft() }
    private var draftDue = false

    init {
        bar.onTool = { pick(if (pages.tool == it) Tool.READ else it) }
        bar.onUndo = { step({ pdf.undo() }) }
        bar.onRedo = { step({ pdf.redo() }) }
        pages.onStroke = { page, points ->
            val color = penColor
            val width = penWidth
            edit(page, Edit.Ink(page, listOf(flat(points)), color, width))
        }
        pages.onErase = { page, point, reach -> edit(page, Edit.Erase(page, flat(listOf(point)), reach)) }
        pages.onHighlight = { page, from, to -> edit(page, Edit.Highlight(page, flat(listOf(from)), flat(listOf(to)))) }
        pages.onTapPage = ::tap
    }

    /** Before the file is opened: returns the draft to open instead, when there is one. */
    fun prepare(source: File, keptTarget: String?): Drafts.Draft? {
        key = Drafts.key(source)
        val draft = drafts.read(key)
        // A draft made after an earlier save still starts from the first original.
        originals += if (draft != null) Drafts.key(draft.base) else key
        target = keptTarget ?: if (draft != null) drafts.target(key) else prefs.getString("copy:$key", null)
        dirty = draft != null
        changed = dirty
        return draft
    }

    /** The draft could not be opened, so it is thrown away. */
    fun discardDraft() {
        pages.removeCallbacks(writeDraft)
        draftDue = false
        drafts.delete(key)
        dirty = false
        changed = false
    }

    fun opened() {
        pick(Tool.READ)
        pdf.run({ pdf.canUndo() to pdf.canRedo() }) { r -> r.onSuccess { bar.canStep(it.first, it.second) } }
        pdf.run({ pdf.hasForm() }) { bar.hasForm(it.getOrDefault(false)) }
        onState()
    }

    fun pick(tool: Tool) {
        // A selection made while reading is highlighted straight away.
        val selected = pages.selected()
        if (tool == Tool.HIGHLIGHT && selected != null) {
            val (page, from, to) = selected
            pages.clearSelection()
            edit(page, Edit.Highlight(page, flat(listOf(from)), flat(listOf(to))))
            return
        }
        if (tool == Tool.SIGN && signature() == null) {
            activity.drawSignature { keep(it); pick(Tool.SIGN) }
            return
        }
        pages.penColor = penColor
        pages.penWidth = penWidth
        pages.tool = tool
        bar.chosen(tool)
        when (tool) {
            Tool.HIGHLIGHT -> bar.hint("Drag across words. Two fingers move the page.")
            Tool.PEN -> {
                for ((color, name) in listOf(INK to "Blue ink", 0xFF000000.toInt() to "Black ink", 0xFFC62828.toInt() to "Red ink")) {
                    bar.dot(color, name, penColor == color) { penColor = color; pick(Tool.PEN) }
                }
                for ((width, name) in listOf(1f to "Fine", 2f to "Medium", 5f to "Thick")) {
                    bar.option(name, penWidth == width) { penWidth = width; pick(Tool.PEN) }
                }
                bar.hint("Two fingers move the page.")
            }
            Tool.ERASER -> bar.hint("Touch a mark to remove it. Two fingers move the page.")
            Tool.TEXT -> {
                for ((size, name) in listOf(10f to "Small", 14f to "Medium", 20f to "Large")) {
                    bar.option(name, textSize == size) { textSize = size; pick(Tool.TEXT) }
                }
                bar.hint("Tap where the words go.")
            }
            Tool.SIGN -> {
                bar.hint("Tap where to sign.")
                bar.option("Draw a new one", false) { activity.drawSignature { keep(it); pick(Tool.SIGN) } }
            }
            Tool.FORM -> {
                bar.hint("Tap a tinted box to fill it.")
                showFields()
            }
            Tool.READ -> Unit
        }
    }

    // ---- taps ---------------------------------------------------------------

    private fun tap(page: Int, point: PointF): Boolean {
        when (pages.tool) {
            Tool.TEXT -> pdf.run({ pdf.noteAt(page, point) }) { askNote(page, point, it.getOrNull()) }
            Tool.SIGN -> sign(page, point)
            Tool.FORM, Tool.READ -> pdf.run({ pdf.fields(page).firstOrNull { it.area.contains(point.x, point.y) } }) { result ->
                result.getOrNull()?.let { fill(page, it) }
            }
            else -> return false
        }
        // While reading, the tap still clears a selection.
        return pages.tool != Tool.READ
    }

    private fun ask(title: String, value: String, multiline: Boolean, done: (String) -> Unit) {
        val box = EditText(activity).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or
                if (multiline) InputType.TYPE_TEXT_FLAG_MULTI_LINE else 0
            setText(value)
            setSelection(text.length)
        }
        val dialog = AlertDialog.Builder(activity)
            .setTitle(title)
            .setView(FrameLayout(activity).apply { setPadding(activity.dp(20), 0, activity.dp(20), 0); addView(box) })
            .setPositiveButton("OK") { _, _ -> done(box.text.toString()) }
            .setNegativeButton("Cancel", null)
            .create()
        dialog.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE)
        dialog.show()
        box.requestFocus()
    }

    private fun askNote(page: Int, point: PointF, old: String?) =
        ask(if (old == null) "Add text" else "Change text", old.orEmpty(), true) { words ->
            if (old == null && words.isBlank()) return@ask
            val size = textSize
            edit(page, Edit.Note(page, flat(listOf(point)), words, size))
        }

    private fun fill(page: Int, field: Pdf.Field) {
        fun set(value: String?) = edit(page, Edit.Fill(page, field.index, value))
        when {
            field.options.isNotEmpty() -> AlertDialog.Builder(activity)
                .setTitle(field.label.ifBlank { "Choose" })
                .setItems(field.options.toTypedArray()) { _, n -> set(field.options[n]) }
                .setNegativeButton("Cancel", null)
                .show()
            field.kind == com.artifex.mupdf.fitz.PDFWidget.TYPE_TEXT ->
                ask(field.label.ifBlank { "Fill in" }, field.value, field.multiline) { set(it) }
            else -> set(null)
        }
    }

    private fun showFields() {
        pdf.run({ pdf.sizes.indices.associateWith { page -> pdf.fields(page).map { it.area } } }) {
            pages.showFields(it.getOrDefault(emptyMap()))
        }
    }

    // ---- signature ----------------------------------------------------------

    private fun signature() = prefs.getString("signature", null)?.let { Signature.decode(it) }

    private fun keep(signature: Signature) = prefs.edit().putString("signature", signature.encode()).apply()

    private fun sign(page: Int, at: PointF) {
        val signature = signature() ?: return
        val size = pdf.sizes[page]
        val wide = size.x * 0.3f
        val tall = wide * signature.height
        val left = (at.x - wide / 2).coerceIn(0f, maxOf(0f, size.x - wide))
        val top = (at.y - tall / 2).coerceIn(0f, maxOf(0f, size.y - tall))
        val strokes = signature.strokes.map { s -> s.map { PointF(left + it.first * wide, top + it.second * wide) } }
        edit(page, Edit.Ink(page, strokes.map(::flat), INK, 1.5f))
        pick(Tool.READ)
    }

    // ---- changes, undo and the draft ------------------------------------------

    private fun flat(points: List<PointF>) = points.flatMap { listOf(it.x, it.y) }

    private fun edit(page: Int, change: Edit) {
        pdf.run({ pdf.apply(change) }) { result ->
            result.onSuccess { if (it) wasChanged(page) }
                .onFailure { say("That change could not be made to this file.") }
        }
    }

    private fun step(move: () -> Unit) {
        pages.clearSelection()
        pdf.run(move) { result ->
            result.onSuccess { wasChanged(null) }.onFailure { say("That could not be undone.") }
        }
    }

    private fun wasChanged(page: Int?) {
        dirty = true
        changed = true
        pages.pagesChanged(page)
        if (pages.tool == Tool.FORM) showFields()
        pdf.run({ pdf.canUndo() to pdf.canRedo() }) { r -> r.onSuccess { bar.canStep(it.first, it.second) } }
        pages.removeCallbacks(writeDraft)
        pages.postDelayed(writeDraft, 600)
        draftDue = true
        onState()
    }

    /** Also called when the screen is left, so a change made a moment ago is not lost. */
    fun flush() {
        if (!draftDue) return
        pages.removeCallbacks(writeDraft)
        keepDraft()
    }

    private fun keepDraft() {
        draftDue = false
        if (!dirty) return
        val under = key
        val to = target
        pdf.keep {
            val (source, edits) = pdf.history()
            drafts.write(under, to, source, edits)
        }
    }

    // ---- saving -------------------------------------------------------------

    /**
     * Writes the marked document to [uri], which is never the file that was opened unless that
     * file is itself a copy Pahina saved. Ends on the screen thread with the copy kept locally.
     */
    fun save(uri: Uri, folder: File, name: String, done: (Result<File>) -> Unit) {
        pages.removeCallbacks(writeDraft)
        draftDue = false
        val known = target == uri.toString()
        pdf.run({
            val copy = File(folder, "out/$name").apply { parentFile?.mkdirs() }
            pdf.saveTo(copy)
            val resolver = activity.contentResolver
            if (!known) resolver.refuseOriginal(uri, originals, "That is the original file. It is never changed.")
            (resolver.openOutputStream(uri, "wt") ?: error("The copy could not be written."))
                .use { out -> copy.inputStream().use { it.copyTo(out) } }
            copy
        }) { result ->
            result.onSuccess { copy ->
                runCatching {
                    activity.contentResolver.takePersistableUriPermission(
                        uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
                    )
                }
                drafts.delete(key)
                key = Drafts.key(copy)
                drafts.delete(key)
                target = uri.toString()
                prefs.edit().putString("copy:$key", target).apply()
                dirty = false
                onState()
            }.onFailure {
                // Nothing was saved, so the draft stays.
                draftDue = true
                flush()
            }
            done(result)
        }
    }

    private fun say(words: String) = Toast.makeText(activity, words, Toast.LENGTH_LONG).show()
}
