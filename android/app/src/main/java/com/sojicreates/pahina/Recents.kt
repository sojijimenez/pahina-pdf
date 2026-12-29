package com.sojicreates.pahina

/** The recent-files list: newest first, one entry per file, at most [MAX]. Plain Kotlin so it can be tested. */
data class Recent(val uri: String, val name: String, val time: Long)

object Recents {
    const val MAX = 20

    fun add(list: List<Recent>, item: Recent): List<Recent> =
        (listOf(item) + list.filter { it.uri != item.uri }).take(MAX)

    fun remove(list: List<Recent>, uri: String): List<Recent> = list.filter { it.uri != uri }

    fun encode(list: List<Recent>): String =
        list.joinToString("\n") { "${it.time}\t${it.uri}\t${clean(it.name)}" }

    fun decode(text: String): List<Recent> = text.lineSequence().mapNotNull { line ->
        val parts = line.split('\t', limit = 3)
        val time = parts.getOrNull(0)?.toLongOrNull()
        if (parts.size == 3 && time != null) Recent(parts[1], parts[2], time) else null
    }.toList()

    /** A file name that is safe to create on the phone and to keep on one line. */
    fun clean(name: String): String {
        val safe = name.replace(Regex("[\\\\/:*?\"<>|\\p{Cntrl}]"), "_").trim().trimStart('.')
        val base = safe.ifEmpty { "Document.pdf" }
        return if (base.length <= 100) base else base.take(96) + base.takeLast(4)
    }
}
