package com.sojicreates.pahina

import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.ImageDecoder
import com.artifex.mupdf.fitz.Image
import com.artifex.mupdf.fitz.Matrix
import com.artifex.mupdf.fitz.PDFDocument
import com.artifex.mupdf.fitz.Rect
import com.artifex.mupdf.fitz.android.AndroidDrawDevice
import java.io.ByteArrayOutputStream
import java.io.File
import kotlin.math.max

/**
 * The engine side of the page tools. Every call must be made on [Pdf.worker], the one thread
 * the engine is used from. The source files are private copies and are only ever read.
 */
class PageTools {
    private val files = ArrayList<File>()
    private val open = HashMap<Int, PDFDocument>()

    class NeedsPassword : Exception()

    private fun load(file: File, password: String?): PDFDocument {
        check(file.length() > 0) { "That file is empty." }
        val doc = com.artifex.mupdf.fitz.Document.openDocument(file.path)
        if (doc.needsPassword() && (password == null || !doc.authenticatePassword(password))) {
            doc.destroy()
            throw NeedsPassword()
        }
        check(doc.isPDF && doc.countPages() > 0) { "That file is not a readable PDF." }
        return doc as PDFDocument
    }

    private val passwords = HashMap<Int, String?>()

    /** Takes in a PDF and returns a reference to each of its pages. */
    fun add(file: File, password: String? = null): List<PageRef> {
        val doc = load(file, password)
        val source = files.size
        files += file
        open[source] = doc
        passwords[source] = password
        return (0 until doc.countPages()).map { PageRef(source, it) }
    }

    fun sources(): List<Pair<File, String?>> = files.mapIndexed { i, f -> f to passwords[i] }

    /** A small picture of a page, [width] pixels wide, turned the way it will be saved. */
    fun thumbnail(ref: PageRef, width: Int): Bitmap {
        val page = open.getValue(ref.source).loadPage(ref.page)
        try {
            val box = page.bounds
            val w = (box.x1 - box.x0).coerceAtLeast(1f)
            val h = (box.y1 - box.y0).coerceAtLeast(1f)
            // Very tall or wide pages are limited so one page cannot use up the memory.
            val scale = minOf(width / w, width * 2 / h)
            val bitmap = Bitmap.createBitmap(max(1, (w * scale).toInt()), max(1, (h * scale).toInt()), Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(Color.WHITE)
            val device = AndroidDrawDevice(bitmap, (box.x0 * scale).toInt(), (box.y0 * scale).toInt())
            page.run(device, Matrix(scale), null)
            device.close()
            device.destroy()
            if (ref.turn == 0) return bitmap
            val turn = android.graphics.Matrix().apply { postRotate(ref.turn.toFloat()) }
            return Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, turn, true)
        } finally {
            page.destroy()
        }
    }

    /**
     * Writes [pages], in that order, to [target]. Pages of the first file they come from are
     * only rearranged, so its filled fields and links stay; pages from other files are copied
     * in with their fields fixed on the page. Pages left out are removed from the file.
     */
    fun write(pages: List<PageRef>, target: File) {
        check(pages.isNotEmpty()) { "There are no pages to save." }
        val main = pages.first().source
        val base = load(files[main], passwords[main])
        try {
            val start = HashMap<Int, Int>()
            start[main] = 0
            var count = base.countPages()
            for (source in pages.map { it.source }.distinct().filter { it != main }) {
                val other = load(files[source], passwords[source])
                try {
                    other.bake(true, true)
                    start[source] = count
                    for (i in 0 until other.countPages()) base.graftPage(-1, other, i)
                    count += other.countPages()
                } finally {
                    other.destroy()
                }
            }
            base.rearrangePages(IntArray(pages.size) { start.getValue(pages[it].source) + pages[it].page })
            pages.forEachIndexed { i, ref ->
                if (ref.turn == 0) return@forEachIndexed
                val page = base.findPage(i).held()
                val old = page.getInheritable("Rotate")?.held()
                val was = if (old == null || old.isNull) 0 else old.asInteger()
                page.put("Rotate", ((was + ref.turn) % 360 + 360) % 360)
            }
            base.save(target.path, "garbage=3,compress")
        } finally {
            base.destroy()
        }
    }

    fun close() {
        open.values.forEach { it.destroy() }
        open.clear()
    }

    companion object {
        private const val LONG_SIDE = 842f // the long side of an A4 page, in points
        private const val MOST_PIXELS = 2500

        /** Makes a one page PDF from a picture, the page shaped like the picture. */
        fun picture(source: ImageDecoder.Source, target: File) {
            val bitmap = ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
                decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                val long = max(info.size.width, info.size.height)
                if (long > MOST_PIXELS) {
                    decoder.setTargetSize(
                        max(1, info.size.width * MOST_PIXELS / long), max(1, info.size.height * MOST_PIXELS / long),
                    )
                }
            }
            // A see-through picture goes on white paper, not black.
            val flat = Bitmap.createBitmap(bitmap.width, bitmap.height, Bitmap.Config.ARGB_8888)
            android.graphics.Canvas(flat).apply { drawColor(Color.WHITE); drawBitmap(bitmap, 0f, 0f, null) }
            val jpeg = ByteArrayOutputStream().also { flat.compress(Bitmap.CompressFormat.JPEG, 90, it) }.toByteArray()
            val scale = LONG_SIDE / max(flat.width, flat.height)
            val w = flat.width * scale
            val h = flat.height * scale
            val doc = PDFDocument()
            try {
                val names = doc.newDictionary().held()
                names.put("I", doc.addImage(Image(jpeg)).held())
                val resources = doc.newDictionary().held()
                resources.put("XObject", names)
                val page = doc.addPage(Rect(0f, 0f, w, h), 0, resources, "q $w 0 0 $h 0 0 cm /I Do Q").held()
                doc.insertPage(-1, page)
                doc.save(target.path, "compress")
            } finally {
                doc.destroy()
            }
        }
    }
}
