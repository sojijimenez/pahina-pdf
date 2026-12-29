package com.sojicreates.pahina

/** One page of the document being arranged: which file it comes from and how far it is turned. */
data class PageRef(val source: Int, val page: Int, val turn: Int = 0)

/** The page tools as plain list work, so they can be checked without a phone. */
object PageList {
    fun rotate(pages: List<PageRef>, chosen: Set<Int>): List<PageRef> =
        pages.mapIndexed { i, p -> if (i in chosen) p.copy(turn = (p.turn + 90) % 360) else p }

    fun delete(pages: List<PageRef>, chosen: Set<Int>): List<PageRef> = pages.filterIndexed { i, _ -> i !in chosen }

    fun pick(pages: List<PageRef>, chosen: Set<Int>): List<PageRef> = pages.filterIndexed { i, _ -> i in chosen }

    /** Moves every chosen page one place; returns the new list and where the chosen pages are now. */
    fun nudge(pages: List<PageRef>, chosen: Set<Int>, by: Int): Pair<List<PageRef>, Set<Int>> {
        val list = pages.toMutableList()
        val now = chosen.filter { it in list.indices }.toMutableSet()
        val order = if (by < 0) now.sorted() else now.sortedDescending()
        for (from in order) {
            val to = from + if (by < 0) -1 else 1
            if (to !in list.indices || to in now) continue
            list[from] = list[to].also { list[to] = list[from] }
            now.remove(from)
            now.add(to)
        }
        return list to now
    }

    /** Takes the page at [from] and puts it where [to] is. */
    fun move(pages: List<PageRef>, from: Int, to: Int): List<PageRef> {
        if (from !in pages.indices || to !in pages.indices) return pages
        val list = pages.toMutableList()
        list.add(to, list.removeAt(from))
        return list
    }

    fun parts(pages: List<PageRef>, every: Int): List<List<PageRef>> = pages.chunked(every.coerceAtLeast(1))

    private fun stem(name: String) = if (name.endsWith(".pdf", ignoreCase = true)) name.dropLast(4) else name

    fun partName(name: String, part: Int) = "${stem(name)} part $part.pdf"

    fun newName(name: String, what: String) = "${stem(name)} ($what).pdf"
}
