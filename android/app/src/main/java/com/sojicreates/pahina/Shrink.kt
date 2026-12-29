package com.sojicreates.pahina

import android.graphics.Bitmap
import com.artifex.mupdf.fitz.Buffer
import com.artifex.mupdf.fitz.PDFDocument
import com.artifex.mupdf.fitz.PDFObject
import java.io.ByteArrayOutputStream
import java.io.File

/**
 * Makes a PDF smaller. Basic repacks the file and loses nothing. Strong also redraws large
 * pictures at 150 dots per inch.
 */
object Shrink {
    private const val DPI = 150f
    private const val QUALITY = 65

    /** Call on [Pdf.worker]. */
    fun run(source: File, password: String?, target: File, strong: Boolean, progress: (Int, Int) -> Boolean) {
        val doc = Convert.openPdf(source, password)
        try {
            if (strong) pictures(doc, progress)
            doc.subsetFonts()
            doc.save(target.path, "garbage=4,compress=yes,compress-images=yes,compress-fonts=yes,objstms=yes")
        } finally {
            doc.destroy()
        }
    }

    private fun PDFObject.entry(key: String): PDFObject? = get(key)?.held()

    private fun PDFObject.name(key: String): String? = entry(key)?.takeIf { !it.isNull && it.isName }?.asName()

    private fun PDFObject.number(key: String): Int = entry(key)?.takeIf { !it.isNull }?.asInteger() ?: 0

    private fun pictures(doc: PDFDocument, progress: (Int, Int) -> Boolean) {
        var longest = 0f
        for (i in 0 until doc.countPages()) {
            val page = doc.loadPage(i)
            val b = page.bounds
            longest = maxOf(longest, b.x1 - b.x0, b.y1 - b.y0)
            page.destroy()
        }
        val most = (longest / 72f * DPI).toInt()
        val count = doc.countObjects()
        // A see-through layer is a picture too, but it has to stay exactly as it is.
        val layers = HashSet<Int>()
        for (number in 1 until count) {
            val mask = runCatching {
                val ref = doc.newIndirect(number, 0).held()
                if (ref.isStream) ref.entry("SMask")?.takeIf { it.isIndirect }?.asIndirect() else null
            }.getOrNull()
            if (mask != null) layers.add(mask)
        }
        for (number in 1 until count) {
            check(progress(number, count)) { "Stopped." }
            if (number in layers) continue
            // One picture that cannot be handled is left as it was.
            try {
                redraw(doc, doc.newIndirect(number, 0).held(), most)
            } catch (e: RuntimeException) {
                android.util.Log.w("Pahina", "picture $number left as it was", e)
            } catch (e: OutOfMemoryError) {
                android.util.Log.w("Pahina", "picture $number is too large to redraw", e)
            }
        }
    }

    private fun redraw(doc: PDFDocument, ref: PDFObject, most: Int) {
        if (!ref.isStream || ref.name("Subtype") != "Image") return
        // Black-and-white scans are already small, and colour-keyed pictures would break.
        if (ref.number("BitsPerComponent") <= 1 || ref.entry("ImageMask")?.takeIf { !it.isNull }?.asBoolean() == true) return
        if (ref.entry("Mask")?.let { !it.isNull } == true) return
        val before = ref.number("Length")
        if (before < 20_000) return
        val image = doc.loadImage(ref)
        val pixmap = image.toPixmap()
        image.destroy()
        try {
            val w = pixmap.width
            val h = pixmap.height
            val samples = pixmap.samples
            val stride = samples.size / h
            val parts = pixmap.numberOfComponents
            // Plain gray and colour only: ink separations and other kinds would change colour.
            val colour = pixmap.colorSpace
            if (pixmap.alpha || colour == null || !(colour.isGray && parts == 1 || colour.isRGB && parts == 3)) return
            val scale = minOf(1f, most.toFloat() / maxOf(w, h))
            val toW = maxOf(1, (w * scale).toInt())
            val toH = maxOf(1, (h * scale).toInt())
            val colours = Pixels.shrink(samples, w, h, parts, stride, toW, toH)
            val bitmap = Bitmap.createBitmap(colours, toW, toH, Bitmap.Config.ARGB_8888)
            val jpeg = ByteArrayOutputStream()
            bitmap.compress(Bitmap.CompressFormat.JPEG, QUALITY, jpeg)
            bitmap.recycle()
            if (jpeg.size() >= before * 0.9) return
            val data = Buffer()
            data.writeBytes(jpeg.toByteArray())
            ref.writeRawStream(data)
            ref.put("Filter", doc.newName("DCTDecode").held())
            ref.put("ColorSpace", doc.newName("DeviceRGB").held())
            ref.put("BitsPerComponent", 8)
            ref.put("Width", toW)
            ref.put("Height", toH)
            ref.delete("DecodeParms")
            ref.delete("Decode")
        } finally {
            pixmap.destroy()
        }
    }
}
