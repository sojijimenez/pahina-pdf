package com.sojicreates.pahina

import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Tables as the engine writes them (CSV), and the Excel file made from them. */
object Tables {
    /**
     * Reads the engine's CSV: a "Table n,..." line starts each table, then one record per row.
     * A quoted cell may hold commas, quotes and line breaks.
     */
    fun parse(csv: String): List<List<List<String>>> {
        val tables = ArrayList<ArrayList<List<String>>>()
        var row = ArrayList<String>()
        val cell = StringBuilder()
        var quoted = false
        var any = false // the line holds something
        var i = 0
        val text = csv.replace("\uFEFF", "") // the engine writes one before every page
        fun endRow() {
            row.add(cell.toString())
            cell.setLength(0)
            if (any) {
                if (tables.isEmpty()) tables.add(ArrayList())
                tables.last().add(row)
            }
            row = ArrayList()
            any = false
        }
        while (i < text.length) {
            val c = text[i]
            if (quoted) {
                if (c != '"') cell.append(c)
                else if (text.getOrNull(i + 1) == '"') { cell.append('"'); i++ }
                else quoted = false
            } else if (!any && row.isEmpty() && cell.isEmpty() && text.startsWith("Table ", i)) {
                tables.add(ArrayList())
                while (i < text.length && text[i] != '\n') i++
            } else when (c) {
                '"' -> { quoted = true; any = true }
                ',' -> { row.add(cell.toString()); cell.setLength(0); any = true }
                '\n' -> endRow()
                '\r' -> {}
                else -> { cell.append(c); any = true }
            }
            i++
        }
        if (any) endRow()
        return tables.filter { it.isNotEmpty() }
    }

    private val amountShape = Regex("(\\()?\\s*(-)?\\s*(?:₱\\s*)?(\\d{1,3}(?:,\\d{3})+|\\d+)(\\.\\d+)?\\s*(\\))?")

    /**
     * The number a cell stands for, or null to keep it as words. Codes with a leading zero and
     * numbers longer than Excel holds exactly stay as words.
     */
    fun amount(cell: String): String? {
        val match = amountShape.matchEntire(cell.trim()) ?: return null
        val (open, minus, whole, decimals, close) = match.destructured
        if (open.isEmpty() != close.isEmpty()) return null
        val digits = whole.replace(",", "")
        if (digits.length > 1 && digits.startsWith("0")) return null
        if (digits.length + decimals.length - (if (decimals.isEmpty()) 0 else 1) > 15) return null
        val sign = if (minus.isNotEmpty() || open.isNotEmpty()) "-" else ""
        return sign + digits + decimals
    }

    fun column(index: Int): String =
        if (index < 26) "${'A' + index}" else column(index / 26 - 1) + column(index % 26)

    private fun escape(s: String) = s
        .filter { it >= ' ' || it == '\n' || it == '\t' }
        .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    private fun sheet(rows: List<List<String>>): String {
        val body = rows.mapIndexed { r, row ->
            row.mapIndexed { c, value ->
                val at = "${column(c)}${r + 1}"
                val number = amount(value)
                if (number != null) "<c r=\"$at\"><v>$number</v></c>"
                else "<c r=\"$at\" t=\"inlineStr\"><is><t xml:space=\"preserve\">${escape(value)}</t></is></c>"
            }.joinToString("", "<row r=\"${r + 1}\">", "</row>")
        }.joinToString("")
        val width = rows.maxOf { it.size }
        return "<worksheet xmlns=\"$MAIN\"><cols><col min=\"1\" max=\"$width\" width=\"15\" customWidth=\"1\"/></cols>" +
            "<sheetData>$body</sheetData></worksheet>"
    }

    private const val MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    private const val REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    private const val PACK = "http://schemas.openxmlformats.org/package/2006"
    private const val KIND = "application/vnd.openxmlformats-officedocument.spreadsheetml"

    /** One sheet per table. */
    fun write(target: File, tables: List<List<List<String>>>) {
        val numbers = tables.indices.map { it + 1 }
        val parts = LinkedHashMap<String, String>()
        parts["[Content_Types].xml"] = "<Types xmlns=\"$PACK/content-types\">" +
            "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>" +
            "<Default Extension=\"xml\" ContentType=\"application/xml\"/>" +
            "<Override PartName=\"/xl/workbook.xml\" ContentType=\"$KIND.sheet.main+xml\"/>" +
            numbers.joinToString("") { "<Override PartName=\"/xl/worksheets/sheet$it.xml\" ContentType=\"$KIND.worksheet+xml\"/>" } +
            "</Types>"
        parts["_rels/.rels"] = "<Relationships xmlns=\"$PACK/relationships\"><Relationship Id=\"rId1\" Type=\"$REL/officeDocument\" Target=\"xl/workbook.xml\"/></Relationships>"
        parts["xl/workbook.xml"] = "<workbook xmlns=\"$MAIN\" xmlns:r=\"$REL\"><sheets>" +
            numbers.joinToString("") { "<sheet name=\"Table $it\" sheetId=\"$it\" r:id=\"rId$it\"/>" } +
            "</sheets></workbook>"
        parts["xl/_rels/workbook.xml.rels"] = "<Relationships xmlns=\"$PACK/relationships\">" +
            numbers.joinToString("") { "<Relationship Id=\"rId$it\" Type=\"$REL/worksheet\" Target=\"worksheets/sheet$it.xml\"/>" } +
            "</Relationships>"
        tables.forEachIndexed { i, rows -> parts["xl/worksheets/sheet${i + 1}.xml"] = sheet(rows) }
        ZipOutputStream(target.outputStream()).use { zip ->
            for ((name, body) in parts) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(body.toByteArray())
            }
        }
    }
}
