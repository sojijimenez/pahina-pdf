package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File
import java.nio.file.Files

class FoldersTest {
    @Test fun sweepKeepsLiveAndRecentFolders() {
        val root = Files.createTempDirectory("open").toFile()
        val now = System.currentTimeMillis()
        fun folder(name: String, ageHours: Int) = File(root, name).apply {
            mkdirs()
            File(this, "a.pdf").writeText("x")
            setLastModified(now - ageHours * 3_600_000L)
        }
        folder("live", 48)
        folder("recent", 1)
        folder("old", 48)
        Folders.inUse += "live"
        try {
            Folders.sweep(root, now)
        } finally {
            Folders.inUse -= "live"
        }
        assertEquals(listOf("live", "recent"), root.list()!!.sorted())
        root.deleteRecursively()
    }
}
