package com.sojicreates.pahina

/** A drawn signature: strokes inside a box as wide as 1, and [height] tall. */
class Signature(val height: Float, val strokes: List<List<Pair<Float, Float>>>) {
    fun encode(): String = "$height|" + strokes.joinToString(";") { s -> s.joinToString(" ") { "${it.first},${it.second}" } }

    companion object {
        fun decode(saved: String): Signature? = runCatching {
            val (height, body) = saved.split('|', limit = 2)
            val strokes = body.split(';').map { line ->
                line.split(' ').map { p -> p.split(',').let { it[0].toFloat() to it[1].toFloat() } }
            }
            Signature(height.toFloat(), strokes)
        }.getOrNull()

        /** Trims the empty space around what was drawn and scales it to a width of 1. */
        fun of(drawn: List<List<Pair<Float, Float>>>): Signature? {
            val all = drawn.flatten()
            if (all.size < 2) return null
            val left = all.minOf { it.first }
            val top = all.minOf { it.second }
            val wide = all.maxOf { it.first } - left
            val tall = all.maxOf { it.second } - top
            val size = maxOf(wide, tall / 2)
            if (size <= 0f) return null
            return Signature(tall / size, drawn.map { s -> s.map { (it.first - left) / size to (it.second - top) / size } })
        }
    }
}
