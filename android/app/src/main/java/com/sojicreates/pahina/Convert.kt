package com.sojicreates.pahina

import android.content.Context
import com.artifex.mupdf.fitz.Document
import com.artifex.mupdf.fitz.DocumentWriter
import com.artifex.mupdf.fitz.Matrix
import com.artifex.mupdf.fitz.PDFDocument
import com.office2pdf.api.ConversionOptions
import com.office2pdf.api.ExecutionMode
import com.office2pdf.api.Office2Pdf
import com.office2pdf.api.OfficeSink
import com.office2pdf.api.OfficeSource
import java.io.File

/** The three conversions. Each reads a private copy of the file and writes a new one. */
object Convert {
    enum class Kind(val title: String, val note: String, val input: String, val suffix: String, val output: String) {
        WORD(
            "PDF to Word",
            "Gives text and simple tables. Complicated layouts may look different. A scan needs Scan text first.",
            "application/pdf", "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        EXCEL(
            "PDF to Excel",
            "Takes the tables only, one sheet each. Complicated tables may come out wrong: check the figures. A scan needs Scan text first.",
            "application/pdf", "xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
        SCAN(
            "Scan text",
            "Reads the words on scanned pages (English) so you can find and copy them. The pages look the same. Check anything important: it can misread.",
            "application/pdf", "pdf", "application/pdf",
        ),
        SMALLER(
            "Make smaller",
            "Basic keeps everything as it looks. Strong also lowers the quality of large pictures. A digitally signed file loses its signature.",
            "application/pdf", "pdf", "application/pdf",
        ),
        PDF(
            "Word to PDF",
            "For .docx files. The look can differ a little from Microsoft Word, above all with fonts this phone does not have.",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf",
            "application/pdf",
        ),
    }

    class NeedsPassword : Exception()

    /** Opens a private copy of a PDF, or says why it cannot. */
    fun openPdf(source: File, password: String?): PDFDocument {
        check(source.length() > 0) { "That file is empty." }
        val doc = runCatching { Document.openDocument(source.path) }.getOrNull()
            ?: error("That file could not be read. It may be damaged.")
        if (doc.needsPassword() && (password == null || !doc.authenticatePassword(password))) {
            doc.destroy()
            throw NeedsPassword()
        }
        if (doc !is PDFDocument || doc.countPages() == 0) {
            doc.destroy()
            error("That file is not a readable PDF.")
        }
        return doc
    }

    /**
     * PDF to Word or Excel. Call on [Pdf.worker]. [progress] gets the page being read and the
     * number of pages; returning false stops the work.
     */
    fun fromPdf(kind: Kind, source: File, password: String?, target: File, progress: (Int, Int) -> Boolean) {
        val doc = openPdf(source, password)
        val raw = File(target.path + ".raw")
        try {
            val writer = DocumentWriter(raw.path, if (kind == Kind.WORD) "docx" else "csv", "")
            var words = false
            val count = doc.countPages()
            for (i in 0 until count) {
                check(progress(i + 1, count)) { "Stopped." }
                val page = doc.loadPage(i)
                if (!words) {
                    val text = page.toStructuredText()
                    words = text.asText().isNotBlank()
                    text.destroy()
                }
                val device = writer.beginPage(page.bounds)
                page.run(device, Matrix())
                writer.endPage()
                page.destroy()
            }
            writer.close()
            writer.destroy()
            check(words) { "This file is a scan: it holds pictures of pages, no text. Run Scan text on it first." }
            if (kind == Kind.WORD) {
                DocxFix.apply(raw)
                check(raw.renameTo(target)) { "The Word file could not be written." }
            } else {
                val tables = if (raw.exists()) Tables.parse(raw.readText()) else emptyList()
                check(tables.isNotEmpty()) { "No tables were found in this PDF." }
                Tables.write(target, tables)
            }
        } finally {
            doc.destroy()
            raw.delete()
        }
    }

    /** Word to PDF, by the office program inside the app, in its own process. Never call on the screen thread. */
    fun wordToPdf(context: Context, source: File, target: File) {
        check(source.length() > 0) { "That file is empty." }
        val options = ConversionOptions.builder().setExecutionMode(ExecutionMode.ISOLATED).build()
        // Converted from a copy with outside links taken out: the app must not go online for a file.
        val safe = File(target.path + ".docx")
        try {
            DocxLinks.strip(source, safe)
            Office2Pdf.convertBlocking(context, OfficeSource.FileSource(safe), OfficeSink.FileSink(target), options)
        } finally {
            safe.delete()
        }
        check(target.length() > 0) { "The PDF could not be made." }
    }

    /** "report.pdf" becomes "report.docx". */
    fun outputName(name: String, kind: Kind): String {
        val stem = name.substringBeforeLast('.').ifBlank { "converted" }
        val tag = when (kind) {
            Kind.SCAN -> " (searchable)"
            Kind.SMALLER -> " (smaller)"
            else -> ""
        }
        return "$stem$tag.${kind.suffix}"
    }
}
