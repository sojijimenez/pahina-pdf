package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Test

class PageListTest {
    private val three = listOf(PageRef(0, 0), PageRef(0, 1), PageRef(0, 2))
    private fun order(list: List<PageRef>) = list.map { it.page }

    @Test fun rotateTurnsOnlyChosenAndComesRound() {
        var list = three
        repeat(4) { list = PageList.rotate(list, setOf(1)) }
        assertEquals(three, list)
        assertEquals(listOf(0, 90, 0), PageList.rotate(three, setOf(1)).map { it.turn })
    }

    @Test fun deleteAndPick() {
        assertEquals(listOf(0, 2), order(PageList.delete(three, setOf(1))))
        assertEquals(listOf(1, 2), order(PageList.pick(three, setOf(2, 1))))
    }

    @Test fun nudgeStopsAtTheEnds() {
        val (list, now) = PageList.nudge(three, setOf(0, 1), -1)
        assertEquals(listOf(0, 1, 2), order(list))
        assertEquals(setOf(0, 1), now)
        val (on, there) = PageList.nudge(three, setOf(0, 1), 1)
        assertEquals(listOf(2, 0, 1), order(on))
        assertEquals(setOf(1, 2), there)
    }

    @Test fun moveByDragging() {
        assertEquals(listOf(1, 2, 0), order(PageList.move(three, 0, 2)))
        assertEquals(listOf(2, 0, 1), order(PageList.move(three, 2, 0)))
        assertEquals(three, PageList.move(three, 5, 0))
    }

    @Test fun splittingAndNames() {
        assertEquals(listOf(listOf(0, 1), listOf(2)), PageList.parts(three, 2).map(::order))
        assertEquals(3, PageList.parts(three, 0).size)
        assertEquals("Report part 2.pdf", PageList.partName("Report.PDF", 2))
        assertEquals("scan (new).pdf", PageList.newName("scan", "new"))
    }
}
