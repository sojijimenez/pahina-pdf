package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PixelsTest {
    private val w = 100
    private val h = 60

    @Test
    fun aTableLineIsFoundAndALetterIsNot() {
        val dark = BooleanArray(w * h)
        for (x in 5 until 95) dark[10 * w + x] = true // a thin line across
        for (y in 5 until 55) dark[y * w + 50] = true // crossing a thin line down
        for (y in 30 until 48) for (x in 10 until 22) dark[y * w + x] = true // a thick letter
        val found = Pixels.ruled(dark, w, h, 40, 30, 4)
        assertTrue(found[10 * w + 20])
        assertTrue(found[10 * w + 50]) // where they cross
        assertTrue(found[40 * w + 50])
        assertFalse(found[40 * w + 15])
    }

    @Test
    fun shrinkingAveragesGrayAndColour() {
        val gray = byteArrayOf(0, 100, 0, 100)
        assertEquals(0xFF323232.toInt(), Pixels.shrink(gray, 2, 2, 1, 2, 1, 1)[0])
        val colour = byteArrayOf(10, 20, 30, 30, 40, 50)
        assertEquals(0xFF141E28.toInt(), Pixels.shrink(colour, 2, 1, 3, 6, 1, 1)[0])
        assertEquals("1.5 MB", Pixels.size(1_500_000))
    }
}
