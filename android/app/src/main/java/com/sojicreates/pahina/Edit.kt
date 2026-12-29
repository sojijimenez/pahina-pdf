package com.sojicreates.pahina

import java.io.Serializable

/**
 * One change to the document. The list of them is the undo history and the draft: replaying
 * it on the untouched file gives the marked document. Points are page points, as x, y pairs.
 */
sealed class Edit : Serializable {
    abstract val page: Int

    data class Highlight(override val page: Int, val from: List<Float>, val to: List<Float>) : Edit()
    data class Ink(override val page: Int, val strokes: List<List<Float>>, val color: Int, val width: Float) : Edit()
    data class Erase(override val page: Int, val at: List<Float>, val reach: Float) : Edit()
    data class Note(override val page: Int, val at: List<Float>, val words: String, val size: Float) : Edit()

    /** A null [value] ticks or unticks the box. */
    data class Fill(override val page: Int, val field: Int, val value: String?) : Edit()
}
