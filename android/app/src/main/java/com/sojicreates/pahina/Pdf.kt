package com.sojicreates.pahina

import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.PointF
import android.graphics.RectF
import android.os.Handler
import android.os.Looper
import com.artifex.mupdf.fitz.Document
import com.artifex.mupdf.fitz.Matrix
import com.artifex.mupdf.fitz.PDFAnnotation
import com.artifex.mupdf.fitz.PDFDocument
import com.artifex.mupdf.fitz.PDFPage
import com.artifex.mupdf.fitz.PDFWidget
import com.artifex.mupdf.fitz.Rect
import com.artifex.mupdf.fitz.Page
import com.artifex.mupdf.fitz.Point
import com.artifex.mupdf.fitz.StructuredText
import com.artifex.mupdf.fitz.android.AndroidDrawDevice
import java.io.File
import java.util.concurrent.Executors

/**
 * One open PDF. The engine is not thread-safe, so every call runs on one worker thread
 * and answers on the screen thread. Page rectangles are in points from the page's top left.
 */
class Pdf {
    private val screen = Handler(Looper.getMainLooper())
    private var document: Document? = null
    private var loaded: Pair<Int, Page>? = null
    private var text: Pair<Int, StructuredText>? = null

    @Volatile private var closed = false

    /** The file that was opened, never written to. Undo starts again from it. */
    private var source: File? = null
    private var password: String? = null
    private val done = ArrayList<Edit>()
    private val undone = ArrayList<Edit>()

    /** Width and height of each page, in points. */
    var sizes: List<PointF> = emptyList()
        private set

    class NeedsPassword : Exception()

    companion object {
        /** One engine thread for the whole app, so a draft being written is finished before it is read again. */
        val worker: java.util.concurrent.ExecutorService = Executors.newSingleThreadExecutor()
    }

    fun <T> run(job: () -> T, done: (Result<T>) -> Unit) {
        if (closed) return
        worker.execute {
            if (closed) return@execute
            val result = runCatching(job)
            screen.post { if (!closed) done(result) }
        }
    }

    /** Like [run] without an answer, and still carried out when the viewer is being closed. */
    fun keep(job: () -> Unit) {
        worker.execute { runCatching(job) }
    }

    /** Opens [file] and replays [edits] on it. */
    fun open(file: File, password: String?, edits: List<Edit> = emptyList(), done: (Result<Int>) -> Unit) = run({
        source = file
        this.password = password
        this.done.clear()
        undone.clear()
        reload()
        edits.forEach { if (perform(it)) this.done += it }
        sizes.size
    }, done)

    private fun reload() {
        release()
        val file = source!!
        check(file.length() > 0) { "This file is empty." }
        val doc = Document.openDocument(file.path)
        if (doc.needsPassword() && (password == null || !doc.authenticatePassword(password))) {
            doc.destroy()
            throw NeedsPassword()
        }
        check(doc.isPDF && doc.countPages() > 0) { "This file is not a readable PDF." }
        document = doc
        sizes = (0 until doc.countPages()).map { i ->
            val page = doc.loadPage(i)
            val box = page.bounds
            page.destroy()
            PointF((box.x1 - box.x0).coerceAtLeast(1f), (box.y1 - box.y0).coerceAtLeast(1f))
        }
    }

    private fun page(index: Int): Page {
        loaded?.let { if (it.first == index) return it.second }
        loaded?.second?.destroy()
        val page = document!!.loadPage(index)
        loaded = index to page
        return page
    }

    private fun textOf(index: Int): StructuredText {
        text?.let { if (it.first == index) return it.second }
        text?.second?.destroy()
        val found = page(index).toStructuredText()
        text = index to found
        return found
    }

    /** Draws the part of page [index] starting at ([left], [top]) pixels, at [scale] pixels per point. */
    fun render(index: Int, scale: Float, left: Int, top: Int, width: Int, height: Int): Bitmap {
        val page = page(index)
        val box = page.bounds
        val bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        bitmap.eraseColor(Color.WHITE)
        val device = AndroidDrawDevice(bitmap, (box.x0 * scale).toInt() + left, (box.y0 * scale).toInt() + top)
        page.run(device, Matrix(scale), null)
        device.close()
        device.destroy()
        return bitmap
    }

    /** Every place [needle] appears on a page, each as one or more rectangles. */
    fun search(index: Int, needle: String): List<List<RectF>> {
        val page = page(index)
        val box = page.bounds
        return page.search(needle).orEmpty().map { hit ->
            hit.map { quad -> quad.toRect().let { RectF(it.x0 - box.x0, it.y0 - box.y0, it.x1 - box.x0, it.y1 - box.y0) } }
        }
    }

    class Selection(val marks: List<RectF>, val words: String, val start: PointF, val end: PointF)

    /** The text between two points of a page; with [word] the points snap to the word under them. */
    fun select(index: Int, from: PointF, to: PointF, word: Boolean): Selection? {
        val box = page(index).bounds
        val text = textOf(index)
        val a = Point(from.x + box.x0, from.y + box.y0)
        val b = Point(to.x + box.x0, to.y + box.y0)
        if (word) text.snapSelection(a, b, StructuredText.SELECT_WORDS)
        val marks = text.highlight(a, b).orEmpty().map { quad ->
            quad.toRect().let { RectF(it.x0 - box.x0, it.y0 - box.y0, it.x1 - box.x0, it.y1 - box.y0) }
        }
        if (marks.isEmpty()) return null
        val words = text.copy(a, b)
        if (words.isBlank()) return null
        return Selection(
            marks, words,
            PointF(marks.first().left, marks.first().centerY()),
            PointF(marks.last().right, marks.last().centerY()),
        )
    }

    // ---- marking and filling --------------------------------------------------

    private fun pdfDocument() = document as PDFDocument

    private fun pdfPage(index: Int) = page(index) as PDFPage

    private fun change(index: Int, work: (PDFPage) -> Unit) {
        val page = pdfPage(index)
        work(page)
        page.update()
        text?.second?.destroy()
        text = null
    }

    private fun toPage(index: Int, p: PointF): Point {
        val box = page(index).bounds
        return Point(p.x + box.x0, p.y + box.y0)
    }

    /** Makes one change. False when there was nothing there to change. */
    fun apply(edit: Edit): Boolean {
        val made = try {
            perform(edit)
        } catch (e: Throwable) {
            rebuild() // Nothing of a half made change is left behind.
            throw e
        }
        if (made) {
            done += edit
            undone.clear()
        }
        return made
    }

    private fun perform(edit: Edit): Boolean {
        fun point(xy: List<Float>) = PointF(xy[0], xy[1])
        when (edit) {
            is Edit.Highlight -> return highlight(edit.page, point(edit.from), point(edit.to))
            is Edit.Ink -> ink(edit.page, edit.strokes.map { s -> s.chunked(2).map(::point) }, edit.color, edit.width)
            is Edit.Erase -> return erase(edit.page, point(edit.at), edit.reach)
            is Edit.Note -> note(edit.page, point(edit.at), edit.words, edit.size)
            is Edit.Fill -> setField(edit.page, edit.field, edit.value)
        }
        return true
    }

    private fun highlight(index: Int, from: PointF, to: PointF): Boolean {
        val text = textOf(index)
        val a = toPage(index, from)
        val b = toPage(index, to)
        text.snapSelection(a, b, StructuredText.SELECT_WORDS)
        val quads = text.highlight(a, b)
        if (quads == null || quads.isEmpty()) return false
        change(index) { page ->
            page.createAnnotation(PDFAnnotation.TYPE_HIGHLIGHT).apply {
                setQuadPoints(quads)
                setColor(floatArrayOf(1f, 0.86f, 0f))
                update()
            }
        }
        return true
    }

    /** Freehand lines, in page points. A drawn signature is placed this way too. */
    private fun ink(index: Int, strokes: List<List<PointF>>, color: Int, width: Float) = change(index) { page ->
        val lines = strokes.filter { it.isNotEmpty() }.map { stroke ->
            // A single tap still leaves a dot.
            val points = if (stroke.size == 1) stroke + PointF(stroke[0].x + 0.1f, stroke[0].y) else stroke
            points.map { toPage(index, it) }.toTypedArray()
        }.toTypedArray()
        page.createAnnotation(PDFAnnotation.TYPE_INK).apply {
            setInkList(lines)
            setColor(rgb(color))
            borderWidth = width
            update()
        }
    }

    private fun rgb(color: Int) = floatArrayOf(Color.red(color) / 255f, Color.green(color) / 255f, Color.blue(color) / 255f)

    private val erasable = setOf(
        PDFAnnotation.TYPE_TEXT, PDFAnnotation.TYPE_FREE_TEXT, PDFAnnotation.TYPE_LINE, PDFAnnotation.TYPE_SQUARE,
        PDFAnnotation.TYPE_CIRCLE, PDFAnnotation.TYPE_POLYGON, PDFAnnotation.TYPE_POLY_LINE,
        PDFAnnotation.TYPE_HIGHLIGHT, PDFAnnotation.TYPE_UNDERLINE, PDFAnnotation.TYPE_SQUIGGLY,
        PDFAnnotation.TYPE_STRIKE_OUT, PDFAnnotation.TYPE_STAMP, PDFAnnotation.TYPE_INK,
    )

    /** The topmost mark at a point, or null. Lines must be touched; boxes count anywhere inside. */
    private fun markAt(index: Int, at: Point, reach: Float): PDFAnnotation? =
        pdfPage(index).annotations.orEmpty().lastOrNull { mark ->
            if (mark.type !in erasable) return@lastOrNull false
            if (mark.type == PDFAnnotation.TYPE_INK) {
                mark.inkList.orEmpty().any { stroke ->
                    Geometry.near(at.x, at.y, stroke.map { it.x to it.y }, reach + 1f)
                }
            } else {
                val box = mark.bounds
                at.x >= box.x0 - reach && at.x <= box.x1 + reach && at.y >= box.y0 - reach && at.y <= box.y1 + reach
            }
        }

    private fun erase(index: Int, point: PointF, reach: Float): Boolean {
        val mark = markAt(index, toPage(index, point), reach) ?: return false
        change(index) { it.deleteAnnotation(mark) }
        return true
    }

    /** The words of a typed note at a point, or null when there is none. */
    fun noteAt(index: Int, point: PointF): String? {
        val mark = markAt(index, toPage(index, point), 4f)
        return if (mark?.type == PDFAnnotation.TYPE_FREE_TEXT) mark.contents else null
    }

    /** Puts a note with its top left corner at [point], or rewrites the note already there. */
    private fun note(index: Int, point: PointF, words: String, size: Float) {
        val at = toPage(index, point)
        val old = markAt(index, at, 4f)?.takeIf { it.type == PDFAnnotation.TYPE_FREE_TEXT }
        val paint = android.graphics.Paint().apply { textSize = size }
        val lines = words.split('\n')
        val width = lines.maxOf { paint.measureText(it) } * 1.08f + size
        val height = lines.size * size * 1.25f + size * 0.5f
        change(index) { page ->
            val x = old?.rect?.x0 ?: at.x
            val y = old?.rect?.y0 ?: at.y
            if (old != null) page.deleteAnnotation(old)
            if (words.isBlank()) return@change
            val box = page.bounds
            val right = minOf(x + width, box.x1)
            page.createAnnotation(PDFAnnotation.TYPE_FREE_TEXT).apply {
                rect = Rect(minOf(x, right - size * 3), y, right, y + height)
                setDefaultAppearance("Helv", size, floatArrayOf(0f, 0f, 0.55f))
                borderWidth = 0f
                contents = words
                update()
            }
        }
    }

    class Field(
        val index: Int,
        val area: RectF,
        val kind: Int,
        val label: String,
        val value: String,
        val options: List<String>,
        val multiline: Boolean,
    )

    private fun area(page: Page, box: Rect) = page.bounds.let { RectF(box.x0 - it.x0, box.y0 - it.y0, box.x1 - it.x0, box.y1 - it.y0) }

    /** The form fields of a page that can be typed in or ticked. */
    fun fields(index: Int): List<Field> {
        val page = pdfPage(index)
        return page.widgets.orEmpty().withIndex().mapNotNull { (n, w) ->
            if (w.isReadOnly || !(w.isText || w.isCheckbox || w.isRadioButton || w.isChoice)) return@mapNotNull null
            val kind = when {
                w.isText -> PDFWidget.TYPE_TEXT
                w.isChoice -> PDFWidget.TYPE_COMBOBOX
                else -> PDFWidget.TYPE_CHECKBOX
            }
            Field(
                n, area(page, w.bounds), kind, w.label.orEmpty().ifBlank { w.name.orEmpty() }, w.value.orEmpty(),
                if (w.isChoice) w.options.orEmpty().toList() else emptyList(), w.isText && w.isMultiline,
            )
        }
    }

    fun hasForm(): Boolean = sizes.indices.any { i ->
        val page = document!!.loadPage(i) as PDFPage
        val found = !page.widgets.isNullOrEmpty()
        page.destroy()
        found
    }

    /** Types into or picks for a field; a null [value] ticks or unticks it. */
    private fun setField(index: Int, field: Int, value: String?) = change(index) { page ->
        val widget = page.widgets[field]
        when {
            value == null -> widget.toggle()
            widget.isChoice -> widget.setChoiceValue(value)
            else -> widget.setTextValue(value)
        }
        widget.update()
    }

    // ---- undo and saving ------------------------------------------------------

    fun canUndo() = done.isNotEmpty()

    fun canRedo() = undone.isNotEmpty()

    fun undo() {
        if (done.isEmpty()) return
        undone += done.removeAt(done.lastIndex)
        rebuild()
    }

    fun redo() {
        if (undone.isEmpty()) return
        val edit = undone.removeAt(undone.lastIndex)
        if (perform(edit)) done += edit
    }

    private fun rebuild() {
        reload()
        done.forEach { perform(it) }
    }

    /** What a draft needs: the file the marks started from, and the marks. */
    fun history(): Pair<File, List<Edit>> = source!! to done.toList()

    /** Writes the document as it stands. The password, when there is one, stays on it. */
    fun saveTo(target: File) {
        forgetPage()
        pdfDocument().save(target.path, "")
    }

    private fun forgetPage() {
        text?.second?.destroy()
        text = null
        loaded?.second?.destroy()
        loaded = null
    }

    /** A copy without the password, for the print service. */
    fun writeUnlocked(target: File) {
        (document as PDFDocument).save(target.path, "decrypt")
    }

    private fun release() {
        text?.second?.destroy()
        text = null
        loaded?.second?.destroy()
        loaded = null
        document?.destroy()
        document = null
        sizes = emptyList()
    }

    fun close() {
        closed = true
        worker.execute { release() }
    }
}
