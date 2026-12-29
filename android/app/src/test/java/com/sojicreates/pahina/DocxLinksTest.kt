package com.sojicreates.pahina

import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DocxLinksTest {
    private val r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    private fun strip(parts: Map<String, String>): Map<String, String> {
        val source = File.createTempFile("before", ".docx")
        val target = File.createTempFile("after", ".docx")
        ZipOutputStream(source.outputStream()).use { zip ->
            parts.forEach { (name, text) -> zip.putNextEntry(ZipEntry(name)); zip.write(text.toByteArray()) }
        }
        DocxLinks.strip(source, target)
        return ZipFile(target).use { zip ->
            zip.entries().toList().associate { it.name to zip.getInputStream(it).readBytes().decodeToString() }
        }.also { source.delete(); target.delete() }
    }

    private fun rel(id: String, type: String, to: String) =
        """<Relationship Id="$id" Type="$r/$type" Target="$to" TargetMode="Extern&#97;l"/>"""

    private fun body(inner: String) =
        """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="$r">$inner</w:document>"""

    private fun instr(text: String) = "<w:r><w:instrText>$text</w:instrText></w:r>"
    private fun mark(kind: String) = """<w:r><w:fldChar w:fldCharType="$kind"/></w:r>"""

    @Test
    fun outsideThingsGoAndClickableLinksStay() {
        val rels = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">""" +
            rel("p", "image", "http://a.test/pic.png") + rel("h", "hyperlink", "http://a.test/page") +
            rel("t", "attachedTemplate", "http://a.test/t.dotx") + "</Relationships>"
        val text = body(
            """<w:hyperlink r:id="h"/><blip r:link="h"/><shape src="http://a.test/v.png"/>""" +
                mark("begin") + instr(" INCLUDE") + instr("PICTURE \"http://a.test/f.png\" ") + mark("separate") + mark("end") +
                mark("begin") + instr(" PAGE ") + mark("end") +
                """<w:fldSimple w:instr=" INCLUDETEXT &quot;http://a.test/x&quot; "/>""",
        )
        val out = strip(
            mapOf(
                "word/document.xml" to text,
                "word/_rels/document.xml.rels" to rels,
                "content.xml" to "<x/>",
                "word/chunk.html" to "<html><img src=\"http://a.test/c.png\"></html>",
            ),
        )
        val document = out.getValue("word/document.xml")
        val kept = out.getValue("word/_rels/document.xml.rels")
        assertTrue(kept.contains("a.test/page"))
        assertFalse(kept.contains("pic.png") || kept.contains("t.dotx"))
        assertTrue(document.contains("r:id=\"h\"") && document.contains(" PAGE "))
        assertFalse(document.contains("r:link") || document.contains("a.test"))
        assertFalse("content.xml" in out || "word/chunk.html" in out)
    }

    @Test(expected = IllegalStateException::class)
    fun somethingThatIsNotAWordFileIsRefused() {
        strip(mapOf("content.xml" to "<x/>"))
    }
}
