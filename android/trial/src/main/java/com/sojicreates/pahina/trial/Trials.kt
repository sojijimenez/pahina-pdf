package com.sojicreates.pahina.trial

import android.content.Context
import android.graphics.Bitmap
import com.artifex.mupdf.fitz.Document
import com.artifex.mupdf.fitz.DocumentWriter
import com.artifex.mupdf.fitz.Matrix
import com.artifex.mupdf.fitz.PDFAnnotation
import com.artifex.mupdf.fitz.PDFDocument
import com.artifex.mupdf.fitz.PDFPage
import com.artifex.mupdf.fitz.Point
import com.artifex.mupdf.fitz.Rect
import com.artifex.mupdf.fitz.android.AndroidDrawDevice
import com.googlecode.tesseract.android.TessBaseAPI
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** The first-trial checks. Each returns a short measured result or throws. */
class Trials(private val context: Context, private val work: File, private val out: File) {

    val all: List<Pair<String, () -> String>> = listOf(
        "save" to ::markAndSave,
        "word2pdf" to ::wordToPdf,
        "pdf2word" to ::pdfToWord,
        "pdf2excel" to ::pdfToExcel,
        "ocr" to ::ocr,
        "large" to ::large,
    )

    private fun markAndSave(): String {
        val original = File(work, "form.pdf")
        val before = original.readBytes()
        val doc = Document.openDocument(original.path) as PDFDocument
        val page = doc.loadPage(0) as PDFPage

        val hits = page.search("Highlight this sentence")
        check(hits.isNotEmpty()) { "sentence not found" }
        page.createAnnotation(PDFAnnotation.TYPE_HIGHLIGHT).apply {
            setQuadPoints(hits[0])
            setColor(floatArrayOf(1f, 0.9f, 0f))
            update()
        }
        page.createAnnotation(PDFAnnotation.TYPE_INK).apply {
            val stroke = Array(40) { Point(80f + it * 6, 260f + (it % 8) * 4) }
            setInkList(arrayOf(stroke))
            setColor(floatArrayOf(0.8f, 0f, 0f))
            borderWidth = 2f
            update()
        }
        page.createAnnotation(PDFAnnotation.TYPE_FREE_TEXT).apply {
            rect = Rect(80f, 320f, 420f, 350f)
            setDefaultAppearance("Helv", 14f, floatArrayOf(0f, 0f, 0.7f))
            contents = "Typed on the phone"
            update()
        }
        var filled = 0
        for (widget in page.widgets) {
            if (widget.isText) widget.setTextValue("Juan Dela Cruz") else widget.toggle()
            widget.update()
            filled++
        }
        page.update()
        val copy = File(out, "form-copy.pdf")
        doc.save(copy.path, "")
        doc.destroy()
        check(before.contentEquals(original.readBytes())) { "original changed" }
        return "3 marks, $filled fields, copy ${copy.length()} bytes, original unchanged"
    }

    private fun wordToPdf(): String = WordToPdf.convert(context, File(work, "letter.docx"), File(out, "letter.pdf"))

    private fun export(source: File, target: File, format: String) {
        val doc = Document.openDocument(source.path)
        val writer = DocumentWriter(target.path, format, "")
        for (i in 0 until doc.countPages()) {
            val page = doc.loadPage(i)
            val device = writer.beginPage(page.bounds)
            page.run(device, Matrix())
            writer.endPage()
            page.destroy()
        }
        writer.close()
        doc.destroy()
    }

    private fun pdfToWord(): String {
        val target = File(out, "table.docx")
        export(File(work, "table.pdf"), target, "docx")
        DocxFix.apply(target)
        return "docx ${target.length()} bytes"
    }

    private fun pdfToExcel(): String {
        val csv = File(out, "table.csv")
        export(File(work, "table.pdf"), csv, "csv")
        // MuPDF starts each table with a "Table n,..." line, then one CSV line per row.
        val rows = csv.readText().removePrefix("﻿").lines()
            .filter { it.isNotBlank() && !it.startsWith("Table ") }
            .map { line -> Regex("\"((?:[^\"]|\"\")*)\"").findAll(line).map { it.groupValues[1].replace("\"\"", "\"") }.toList() }
        check(rows.isNotEmpty()) { "no table found" }
        writeXlsx(File(out, "table.xlsx"), rows)
        return "${rows.size} rows x ${rows.maxOf { it.size }} columns"
    }

    private fun writeXlsx(target: File, rows: List<List<String>>) {
        fun escape(s: String) = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        val sheet = rows.mapIndexed { r, row ->
            row.mapIndexed { c, value ->
                val at = "${'A' + c}${r + 1}"
                val number = value.replace(",", "").toBigDecimalOrNull()
                if (number != null) "<c r=\"$at\"><v>${number.toPlainString()}</v></c>"
                else "<c r=\"$at\" t=\"inlineStr\"><is><t>${escape(value)}</t></is></c>"
            }.joinToString("", "<row r=\"${r + 1}\">", "</row>")
        }.joinToString("")
        val main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        val rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        val pack = "http://schemas.openxmlformats.org/package/2006"
        val kind = "application/vnd.openxmlformats-officedocument.spreadsheetml"
        val parts = mapOf(
            "[Content_Types].xml" to "<Types xmlns=\"$pack/content-types\">" +
                "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>" +
                "<Default Extension=\"xml\" ContentType=\"application/xml\"/>" +
                "<Override PartName=\"/xl/workbook.xml\" ContentType=\"$kind.sheet.main+xml\"/>" +
                "<Override PartName=\"/xl/worksheets/sheet1.xml\" ContentType=\"$kind.worksheet+xml\"/></Types>",
            "_rels/.rels" to "<Relationships xmlns=\"$pack/relationships\"><Relationship Id=\"rId1\" Type=\"$rel/officeDocument\" Target=\"xl/workbook.xml\"/></Relationships>",
            "xl/workbook.xml" to "<workbook xmlns=\"$main\" xmlns:r=\"$rel\"><sheets><sheet name=\"Table 1\" sheetId=\"1\" r:id=\"rId1\"/></sheets></workbook>",
            "xl/_rels/workbook.xml.rels" to "<Relationships xmlns=\"$pack/relationships\"><Relationship Id=\"rId1\" Type=\"$rel/worksheet\" Target=\"worksheets/sheet1.xml\"/></Relationships>",
            "xl/worksheets/sheet1.xml" to "<worksheet xmlns=\"$main\"><sheetData>$sheet</sheetData></worksheet>",
        )
        ZipOutputStream(target.outputStream()).use { zip ->
            for ((name, body) in parts) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(body.toByteArray())
            }
        }
    }

    private fun ocr(): String {
        val doc = Document.openDocument(File(work, "scan.pdf").path)
        val page = doc.loadPage(0)
        // The number is dots per inch, not a zoom factor.
        val bitmap: Bitmap = AndroidDrawDevice.drawPage(page, 300f)
        val tess = TessBaseAPI()
        check(tess.init(work.path, "eng")) { "English data did not load" }
        tess.setImage(bitmap)
        val found = tess.utF8Text.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }
        tess.recycle()
        bitmap.recycle()
        doc.destroy()
        val truth = File(work, "scan_words.txt").readText().lowercase().split(" ")
        File(out, "ocr.txt").writeText(found.joinToString(" "))
        // Words right, in order: longest common subsequence.
        val row = IntArray(found.size + 1)
        for (word in truth) {
            var diagonal = 0
            for (j in 1..found.size) {
                val above = row[j]
                row[j] = if (word == found[j - 1]) diagonal + 1 else maxOf(above, row[j - 1])
                diagonal = above
            }
        }
        val right = row[found.size]
        check(right >= 95) { "only $right of ${truth.size} words right" }
        return "$right of ${truth.size} words right"
    }

    private fun large(): String {
        val start = System.currentTimeMillis()
        val doc = Document.openDocument(File(work, "large.pdf").path)
        val count = doc.countPages()
        val width = context.resources.displayMetrics.widthPixels
        var opened = 0L
        for (i in 0 until count) {
            val page = doc.loadPage(i)
            AndroidDrawDevice.drawPageFitWidth(page, width).recycle()
            page.destroy()
            if (i == 0) opened = System.currentTimeMillis() - start
        }
        doc.destroy()
        check(count == 500) { "$count pages" }
        check(opened <= 3000) { "first page took $opened ms" }
        return "$count pages, first page in $opened ms, every page drawn"
    }
}
