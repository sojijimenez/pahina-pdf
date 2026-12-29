package com.sojicreates.pahina

import kotlin.math.hypot

object Geometry {
    /** Whether a point is within [reach] of a line drawn through [points]. */
    fun near(x: Float, y: Float, points: List<Pair<Float, Float>>, reach: Float): Boolean {
        if (points.size == 1) return hypot(x - points[0].first, y - points[0].second) <= reach
        return points.zipWithNext().any { (a, b) ->
            val dx = b.first - a.first
            val dy = b.second - a.second
            val length = dx * dx + dy * dy
            val t = if (length == 0f) 0f else (((x - a.first) * dx + (y - a.second) * dy) / length).coerceIn(0f, 1f)
            hypot(x - (a.first + t * dx), y - (a.second + t * dy)) <= reach
        }
    }
}
