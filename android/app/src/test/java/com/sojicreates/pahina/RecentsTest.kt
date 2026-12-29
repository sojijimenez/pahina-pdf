package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class RecentsTest {
    private fun item(n: Int) = Recent("content://x/$n", "file $n.pdf", n.toLong())

    @Test fun newestFirstWithoutRepeats() {
        var list = listOf<Recent>()
        list = Recents.add(list, item(1))
        list = Recents.add(list, item(2))
        list = Recents.add(list, item(1).copy(time = 9))
        assertEquals(listOf("content://x/1", "content://x/2"), list.map { it.uri })
    }

    @Test fun keepsTwenty() {
        val list = (1..30).fold(listOf<Recent>()) { all, n -> Recents.add(all, item(n)) }
        assertEquals(20, list.size)
        assertEquals("file 30.pdf", list.first().name)
    }

    @Test fun savesAndReadsBack() {
        val list = listOf(item(2), item(1))
        assertEquals(list, Recents.decode(Recents.encode(list)))
        assertTrue(Recents.decode("").isEmpty())
        assertTrue(Recents.decode("rubbish").isEmpty())
    }

    @Test fun cleansFileNames() {
        assertEquals("a_b_c.pdf", Recents.clean("a/b\tc.pdf"))
        assertEquals("_secret.pdf", Recents.clean("../secret.pdf"))
        assertEquals("Document.pdf", Recents.clean("  "))
        assertTrue(Recents.clean("x".repeat(300) + ".pdf").let { it.length == 100 && it.endsWith(".pdf") })
    }
}
