package com.sojicreates.pahina

/** Plain picture arithmetic for scan text and compress. */
object Pixels {
    /**
     * Marks the ruled lines of tables and forms, so they can be whitened before reading: the
     * reader takes cell borders for letters and loses rows. A line is long and thin; a letter
     * is neither. [dark] is row by row.
     */
    fun ruled(dark: BooleanArray, width: Int, height: Int, minAcross: Int, minDown: Int, thick: Int): BooleanArray {
        val out = BooleanArray(dark.size)
        scan(dark, out, height, width, minAcross, thick, width, 1)
        scan(dark, out, width, height, minDown, thick, 1, width)
        return out
    }

    /** [lineStep] and [alongStep] say how far apart neighbours are in [dark]. */
    private fun scan(
        dark: BooleanArray, out: BooleanArray, lines: Int, length: Int, min: Int, thick: Int,
        lineStep: Int, alongStep: Int,
    ) {
        fun on(line: Int, along: Int) = line in 0 until lines && dark[line * lineStep + along * alongStep]
        for (line in 0 until lines) {
            var start = 0
            // A scanned line is slightly tilted, so a neighbouring pixel keeps the run going.
            for (along in 0..length) {
                if (along < length && (on(line, along) || on(line - 1, along) || on(line + 1, along))) continue
                if (along - start >= min) {
                    var thin = 0
                    var own = 0
                    for (i in start until along) {
                        if (!on(line, i)) continue
                        own++
                        var size = 1
                        var step = 1
                        while (size <= thick && on(line - step, i)) { size++; step++ }
                        step = 1
                        while (size <= thick && on(line + step, i)) { size++; step++ }
                        if (size <= thick) thin++
                    }
                    if (own > 0 && thin * 2 > own) for (i in start until along) if (on(line, i)) out[line * lineStep + i * alongStep] = true
                }
                start = along + 1
            }
        }
    }

    /**
     * Shrinks a gray (1 value a pixel) or colour (3 values) picture by averaging, straight from
     * the engine's samples into Android colours.
     */
    fun shrink(samples: ByteArray, width: Int, height: Int, parts: Int, stride: Int, toWidth: Int, toHeight: Int): IntArray {
        val out = IntArray(toWidth * toHeight)
        for (y in 0 until toHeight) {
            val y0 = (y.toLong() * height / toHeight).toInt()
            val y1 = maxOf(y0 + 1, ((y + 1L) * height / toHeight).toInt())
            for (x in 0 until toWidth) {
                val x0 = (x.toLong() * width / toWidth).toInt()
                val x1 = maxOf(x0 + 1, ((x + 1L) * width / toWidth).toInt())
                var r = 0
                var g = 0
                var b = 0
                for (row in y0 until y1) {
                    var i = row * stride + x0 * parts
                    repeat(x1 - x0) {
                        r += samples[i].toInt() and 255
                        g += samples[i + if (parts == 3) 1 else 0].toInt() and 255
                        b += samples[i + if (parts == 3) 2 else 0].toInt() and 255
                        i += parts
                    }
                }
                val n = (x1 - x0) * (y1 - y0)
                out[y * toWidth + x] = (255 shl 24) or ((r / n) shl 16) or ((g / n) shl 8) or (b / n)
            }
        }
        return out
    }

    fun size(bytes: Long): String = when {
        bytes >= 1_000_000 -> String.format(java.util.Locale.US, "%.1f MB", bytes / 1e6)
        else -> "${maxOf(1, bytes / 1000)} KB"
    }
}
