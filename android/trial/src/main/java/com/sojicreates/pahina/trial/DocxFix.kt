package com.sojicreates.pahina.trial

import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream

/**
 * MuPDF's Word output leaves out each table's properties block and column grid,
 * and writes font sizes as decimals.
 */
object DocxFix {
    fun apply(file: File) {
        val fixed = File(file.path + ".tmp")
        ZipFile(file).use { zip ->
            ZipOutputStream(fixed.outputStream()).use { output ->
                for (entry in zip.entries()) {
                    var bytes = zip.getInputStream(entry).readBytes()
                    if (entry.name == "word/document.xml") bytes = repair(bytes.decodeToString()).encodeToByteArray()
                    output.putNextEntry(ZipEntry(entry.name))
                    output.write(bytes)
                }
            }
        }
        check(file.delete() && fixed.renameTo(file)) { "could not replace ${file.name}" }
    }

    fun repair(xml: String): String {
        // The PDF's fonts can report a plain space and hyphen as their look-alikes.
        val plain = xml.replace("&#xa0;", " ").replace("&#xad;", "-")
        val sizes = Regex("w:val=\"(\\d+)\\.\\d+\"").replace(plain) { "w:val=\"${it.groupValues[1]}\"" }
        return Regex("<w:tbl>[\\s\\S]*?</w:tbl>").replace(sizes) { match ->
            val table = match.value
            val columns = Regex("<w:tr[ >/][\\s\\S]*?</w:tr>").findAll(table)
                .maxOfOrNull { row -> Regex("<w:tc>").findAll(row.value).count() } ?: 0
            val grid = "<w:gridCol w:w=\"${9000 / columns.coerceAtLeast(1)}\"/>".repeat(columns)
            val layout = "<w:tblLayout w:type=\"autofit\"/>"
            table.replaceFirst(
                layout,
                "<w:tblPr><w:tblW w:w=\"0\" w:type=\"auto\"/>$layout</w:tblPr><w:tblGrid>$grid</w:tblGrid>",
            )
        }
    }
}
