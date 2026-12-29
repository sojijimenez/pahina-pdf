package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.util.zip.ZipFile

class TablesTest {
    @Test
    fun amountsBecomeNumbers() {
        assertEquals("2500.00", Tables.amount("2,500.00"))
        assertEquals("1280.50", Tables.amount("₱1,280.50"))
        assertEquals("-640.25", Tables.amount("(640.25)"))
        assertEquals("-5", Tables.amount("-5"))
        assertEquals("0.50", Tables.amount("0.50"))
    }

    @Test
    fun codesAndWordsStayAsWords() {
        for (cell in listOf("007", "1,2,3", "12/29/2026", "Item 4", "(5", "1234567890123456", "", "1,00")) {
            assertNull(cell, Tables.amount(cell))
        }
    }

    @Test
    fun aCellMayHoldCommasQuotesAndLineBreaks() {
        val csv = "\uFEFFTable 1,x\n\"Name\",\"Note\"\n\"Cruz, Juan\",\"said \"\"yes\"\"\nTable 2 is here\"\n\uFEFFTable 2,y\n\"a\",\"\"\n"
        val tables = Tables.parse(csv)
        assertEquals(2, tables.size)
        assertEquals(listOf("Cruz, Juan", "said \"yes\"\nTable 2 is here"), tables[0][1])
        assertEquals(listOf("a", ""), tables[1][0])
    }

    @Test
    fun eachTableGetsItsOwnSheet() {
        val file = File.createTempFile("tables", ".xlsx")
        Tables.write(file, listOf(listOf(listOf("A & B", "1,000")), listOf(listOf("c"))))
        ZipFile(file).use { zip ->
            val first = zip.getInputStream(zip.getEntry("xl/worksheets/sheet1.xml")).readBytes().decodeToString()
            assertTrue(first.contains("A &amp; B"))
            assertTrue(first.contains("<v>1000</v>"))
            assertTrue(zip.getEntry("xl/worksheets/sheet2.xml") != null)
        }
        file.delete()
        assertEquals("AA", Tables.column(26))
    }
}
