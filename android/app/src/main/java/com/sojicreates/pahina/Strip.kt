package com.sojicreates.pahina

import android.content.Context
import android.graphics.Bitmap
import android.graphics.drawable.GradientDrawable
import android.util.LruCache
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView

/** Small pictures of the pages down the left side, for a tablet held sideways. */
class Strip(context: Context, private val pdf: Pdf, picked: (Int) -> Unit) : ListView(context) {
    private val wide = context.dp(PICTURE)
    private val pictures = object : LruCache<Int, Bitmap>((Runtime.getRuntime().maxMemory() / 16).toInt()) {
        override fun sizeOf(key: Int, value: Bitmap) = value.byteCount
    }
    private val asked = HashSet<Int>()
    private val old = HashSet<Int>()
    private var generation = 0
    private var marked = 0

    private val rows = object : BaseAdapter() {
        override fun getCount() = pdf.sizes.size
        override fun getItem(position: Int) = position
        override fun getItemId(position: Int) = position.toLong()
        override fun getView(position: Int, reused: View?, parent: ViewGroup): View = row(position, reused as? LinearLayout)
    }

    init {
        setBackgroundColor(context.getColor(R.color.card))
        divider = null
        adapter = rows
        setOnItemClickListener { _, _, position, _ -> picked(position) }
    }

    /** A different document, or a different set of pages. */
    fun reset() {
        generation++
        pictures.evictAll()
        asked.clear()
        old.clear()
        marked = 0
        rows.notifyDataSetChanged()
        setSelection(0)
    }

    /** Draws changed pages again; [page] null means all of them. The list stays where it is. */
    fun changed(page: Int?) {
        if (page == null) old.addAll(pdf.sizes.indices) else old.add(page)
        if (page == null) asked.clear() else asked.remove(page)
        rows.notifyDataSetChanged()
    }

    fun show(page: Int) {
        marked = page
        rows.notifyDataSetChanged()
        if (page < firstVisiblePosition || page > lastVisiblePosition) setSelection(page)
    }

    private fun row(position: Int, reused: LinearLayout?): View {
        val row = reused ?: LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(0, context.dp(8), 0, 0)
            addView(ImageView(context).apply { setPadding(context.dp(3), context.dp(3), context.dp(3), context.dp(3)) })
            addView(context.label("", 12f, R.color.muted).apply { gravity = Gravity.CENTER_HORIZONTAL })
        }
        val size = pdf.sizes[position]
        // A very long page is shown squeezed rather than filling the whole strip.
        val tall = (wide * size.y / size.x).toInt().coerceIn(wide / 4, wide * 2)
        val image = row.getChildAt(0) as ImageView
        val edge = context.dp(3) * 2
        image.layoutParams = LinearLayout.LayoutParams(wide + edge, tall + edge)
        image.scaleType = ImageView.ScaleType.FIT_XY
        image.background = GradientDrawable().apply {
            setStroke(context.dp(3), context.getColor(if (position == marked) R.color.gold else R.color.card))
        }
        image.setImageBitmap(pictures.get(position))
        image.contentDescription = "Go to page ${position + 1}"
        (row.getChildAt(1) as TextView).text = "${position + 1}"
        if (pictures.get(position) == null || position in old) draw(position, tall)
        return row
    }

    private fun draw(position: Int, tall: Int) {
        if (!asked.add(position)) return
        val at = generation
        val scale = wide / pdf.sizes[position].x
        pdf.run({ pdf.render(position, scale, 0, 0, wide, tall) }) { result ->
            if (at != generation) return@run
            old.remove(position)
            result.onSuccess {
                pictures.put(position, it)
                asked.remove(position)
                rows.notifyDataSetChanged()
            }
        }
    }

    companion object {
        private const val PICTURE = 112 // width of a page picture
        const val WIDTH = 144

        /** A wide screen has room for it; a phone, or a tablet held upright, does not. */
        fun fits(context: Context) = context.resources.configuration.run {
            smallestScreenWidthDp >= 600 && screenWidthDp > screenHeightDp
        }
    }
}
