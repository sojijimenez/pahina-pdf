package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MarkTest {
    @Test fun eraserTouchesTheLineNotTheBoxAroundIt() {
        val line = listOf(0f to 0f, 100f to 100f)
        assertTrue(Geometry.near(50f, 52f, line, 3f))
        assertFalse(Geometry.near(90f, 10f, line, 3f))
        assertTrue(Geometry.near(1f, 1f, listOf(0f to 0f), 3f))
    }

    @Test fun signatureIsTrimmedScaledAndKept() {
        val made = Signature.of(listOf(listOf(10f to 20f, 210f to 70f), listOf(110f to 45f)))!!
        assertEquals(0.25f, made.height, 0.0001f)
        assertEquals(0f to 0f, made.strokes[0][0])
        assertEquals(1f to 0.25f, made.strokes[0][1])
        val back = Signature.decode(made.encode())!!
        assertEquals(made.strokes, back.strokes)
        assertEquals(made.height, back.height, 0f)
    }

    @Test fun nothingDrawnIsNoSignature() {
        assertNull(Signature.of(emptyList()))
        assertNull(Signature.of(listOf(listOf(5f to 5f, 5f to 5f))))
        assertNull(Signature.decode(""))
    }
}
