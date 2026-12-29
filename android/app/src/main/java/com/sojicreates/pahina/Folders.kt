package com.sojicreates.pahina

import java.io.File

/** One private working folder per viewer, so two open files never overwrite each other. */
object Folders {
    private const val KEEP_FOR = 24 * 60 * 60 * 1000L

    /** Viewers alive in this app process. Their folders are never cleared. */
    val inUse: MutableSet<String> = java.util.Collections.synchronizedSet(mutableSetOf())

    /** Clears folders that no live viewer uses and that have not been touched for a day. */
    fun sweep(root: File, now: Long) {
        val live = synchronized(inUse) { inUse.toSet() }
        root.listFiles()?.filter { it.name !in live && now - it.lastModified() > KEEP_FOR }
            ?.forEach { it.deleteRecursively() }
    }
}
