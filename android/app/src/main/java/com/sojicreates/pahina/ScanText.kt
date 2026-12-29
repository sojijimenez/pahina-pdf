package com.sojicreates.pahina

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Rect
import com.artifex.mupdf.fitz.Font
import com.artifex.mupdf.fitz.PDFDocument
import com.artifex.mupdf.fitz.PDFObject
import com.artifex.mupdf.fitz.PDFPage
import com.artifex.mupdf.fitz.android.AndroidDrawDevice
import com.googlecode.tesseract.android.TessBaseAPI
import java.io.File
import java.util.Locale

/** Reads the words on scanned pages and lays them, unseen, over the picture. */
object ScanText {
    private const val DPI = 300f
    private const val LONGEST = 4200 // pixels; a very large page is read at fewer dots per inch

    /** Call on [Pdf.worker]. Pages that already have text are left alone. */
    fun run(context: Context, source: File, password: String?, target: File, progress: (Int, Int) -> Boolean) {
        val doc = Convert.openPdf(source, password)
        var tess: TessBaseAPI? = null
        try {
            val todo = (0 until doc.countPages()).filter { i ->
                val page = doc.loadPage(i)
                val text = page.toStructuredText()
                val blank = text.asText().isBlank()
                text.destroy()
                page.destroy()
                blank
            }
            check(todo.isNotEmpty()) { "This file already has text. There is nothing to scan." }
            val reader = TessBaseAPI().also { tess = it }
            check(reader.init(data(context).path, "eng")) { "The English reading data did not load." }
            val font = Font("Helvetica")
            val fontObject = doc.addSimpleFont(font, Font.SIMPLE_ENCODING_LATIN).held()
            var found = 0
            todo.forEachIndexed { at, number ->
                check(progress(at + 1, todo.size)) { "Stopped." }
                val page = doc.loadPage(number) as PDFPage
                found += read(doc, page, reader, font, fontObject)
                page.destroy()
            }
            check(found > 0) { "No words could be read on these pages." }
            doc.save(target.path, "compress=yes")
        } finally {
            tess?.recycle()
            doc.destroy()
        }
    }

    private fun data(context: Context): File {
        val root = File(context.filesDir, "ocr")
        val file = File(root, "tessdata/eng.traineddata")
        val length = context.assets.openFd("tessdata/eng.traineddata").use { it.length }
        if (file.length() != length) {
            file.parentFile?.mkdirs()
            context.assets.open("tessdata/eng.traineddata").use { from -> file.outputStream().use { from.copyTo(it) } }
        }
        return root
    }

    private fun clean(bitmap: Bitmap, dpi: Float) {
        val w = bitmap.width
        val h = bitmap.height
        val pixels = IntArray(w * h)
        bitmap.getPixels(pixels, 0, w, 0, 0, w, h)
        fun gray(p: Int) = (((p shr 16) and 255) * 3 + ((p shr 8) and 255) * 6 + (p and 255)) / 10
        val dark = BooleanArray(w * h) { gray(pixels[it]) < 170 }
        val lines = Pixels.ruled(
            dark, w, h,
            maxOf(20, (dpi * 0.4f).toInt()), maxOf(20, (dpi * 0.3f).toInt()), maxOf(3, (dpi * 0.03f).toInt()) + 1,
        )
        val white = -1
        for (y in 0 until h) for (x in 0 until w) {
            if (!lines[y * w + x]) continue
            // Take the line's grey edges too.
            for (yy in maxOf(0, y - 1)..minOf(h - 1, y + 1)) for (xx in maxOf(0, x - 1)..minOf(w - 1, x + 1)) {
                if (gray(pixels[yy * w + xx]) < 230) pixels[yy * w + xx] = white
            }
        }
        bitmap.setPixels(pixels, 0, w, 0, 0, w, h)
    }

    /** Returns how many words were put on the page. */
    private fun read(doc: PDFDocument, page: PDFPage, tess: TessBaseAPI, font: Font, fontObject: PDFObject): Int {
        val bounds = page.bounds
        val dpi = minOf(DPI, LONGEST * 72f / maxOf(bounds.x1 - bounds.x0, bounds.y1 - bounds.y0))
        val drawn = AndroidDrawDevice.drawPage(page, dpi)
        val bitmap = if (drawn.isMutable) drawn else drawn.copy(Bitmap.Config.ARGB_8888, true)
        clean(bitmap, dpi)
        tess.setImage(bitmap)
        tess.utF8Text // does the reading
        val back = page.transform.invert()
        val scale = 72f / dpi
        val body = StringBuilder()
        var count = 0
        val words = tess.resultIterator
        if (words != null) {
            val level = TessBaseAPI.PageIteratorLevel.RIL_WORD
            words.begin()
            do {
                val word = words.getUTF8Text(level)?.trim().orEmpty()
                val box: Rect = words.getBoundingRect(level) ?: continue
                if (word.isEmpty() || box.width() <= 0 || box.height() <= 0) continue
                val size = box.height() * scale
                val natural = word.sumOf { font.advanceGlyph(font.encodeCharacter(it.code)).toDouble() }.toFloat()
                if (natural <= 0f) continue
                val stretch = box.width() * scale / (natural * size)
                val x = bounds.x0 + box.left * scale
                val y = bounds.y0 + box.bottom * scale - 0.2f * size
                body.append("BT /PahinaOcr ")
                    .append(numbers(size)).append(" Tf 3 Tr ")
                    .append(
                        numbers(
                            back.a * stretch, back.b * stretch, -back.c, -back.d,
                            back.a * x + back.c * y + back.e, back.b * x + back.d * y + back.f,
                        ),
                    )
                    .append(" Tm <")
                for (byte in word.toByteArray(charset("windows-1252"))) body.append(String.format("%02X", byte))
                body.append("> Tj ET\n")
                count++
            } while (words.next(level))
            words.delete()
        }
        bitmap.recycle()
        if (count > 0) add(doc, page.`object`.held(), fontObject, body.toString())
        return count
    }

    private fun numbers(vararg values: Float) = values.joinToString(" ") { String.format(Locale.US, "%.4f", it) }

    private fun stream(doc: PDFDocument, text: String): PDFObject = doc.addStream(text).held()

    private fun add(doc: PDFDocument, page: PDFObject, fontObject: PDFObject, body: String) {
        var resources = page.getInheritable("Resources")?.held()
        if (resources == null || resources.isNull) {
            resources = doc.newDictionary().held()
            page.put("Resources", resources)
        }
        var fonts = resources.get("Font")?.held()
        if (fonts == null || fonts.isNull) {
            fonts = doc.newDictionary().held()
            resources.put("Font", fonts)
        }
        fonts.put("PahinaOcr", fontObject)
        // The page's own drawing is boxed in, so nothing it changed moves the added words.
        val contents = doc.newArray().held()
        contents.push(stream(doc, "q\n"))
        val old = page.get("Contents")?.held()
        if (old != null && !old.isNull) {
            if (old.isArray) for (i in 0 until old.size()) contents.push(old.get(i).held()) else contents.push(old)
        }
        contents.push(stream(doc, "\nQ\n$body"))
        page.put("Contents", contents)
    }
}
