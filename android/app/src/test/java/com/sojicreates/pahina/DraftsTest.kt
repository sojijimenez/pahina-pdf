package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File
import java.nio.file.Files

class DraftsTest {
    private val folder = Files.createTempDirectory("drafts").toFile()
    private val drafts = Drafts(File(folder, "kept"))
    private val source = File(folder, "source.pdf").apply { writeText("original") }

    @Test
    fun marksComeBackAsTheyWereKept() {
        val edits = listOf(
            Edit.Ink(0, listOf(listOf(1f, 2f, 3f, 4f)), -1, 2f),
            Edit.Note(1, listOf(5f, 6f), "Paid ₱100", 14f),
            Edit.Fill(0, 3, null),
        )
        drafts.write("k", "content://copy", source, edits)
        assertEquals(edits, drafts.read("k")!!.edits)
        assertEquals("original", drafts.read("k")!!.base.readText())
        assertEquals("content://copy", drafts.target("k"))
    }

    @Test
    fun aLaterWriteKeepsTheFirstStartingFile() {
        drafts.write("k", null, source, listOf(Edit.Fill(0, 0, "a")))
        source.writeText("something else")
        drafts.write("k", null, source, emptyList())
        assertEquals("original", drafts.read("k")!!.base.readText())
        assertEquals(emptyList<Edit>(), drafts.read("k")!!.edits)
    }

    @Test
    fun aDeletedOrBrokenDraftIsNoDraft() {
        drafts.write("k", null, source, emptyList())
        File(folder, "kept/k.edits").writeText("rubbish")
        assertNull(drafts.read("k"))
        drafts.delete("k")
        assertNull(drafts.read("k"))
    }

    @Test
    fun aVeryLargeStreamIsHashedWithoutHoldingIt() {
        val size = 3L * 1024 * 1024 * 1024
        val zeros = object : java.io.InputStream() {
            var left = size
            override fun read(): Int = throw UnsupportedOperationException()
            override fun read(b: ByteArray): Int {
                if (left == 0L) return -1
                val n = minOf(left, b.size.toLong()).toInt()
                left -= n
                return n
            }
        }
        org.junit.Assert.assertEquals(size, Drafts.read(zeros).first)
    }
}
