package com.sojicreates.pahina

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.PointF
import android.graphics.RectF
import android.util.LruCache
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.widget.OverScroller
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * The pages, one under another. Pinch and double tap zoom; drag and fling move.
 * Each page is drawn once at normal size; when zoomed in, the visible part is drawn again sharp.
 */
@SuppressLint("ViewConstructor")
class PagesView(context: Context, private val pdf: Pdf) : View(context) {
    private val density = resources.displayMetrics.density
    private val gap = 8 * density
    private val widest = 900 * density

    private var zoom = 1f
    private var panX = 0f
    private var panY = 0f
    private var tops = FloatArray(0)
    private var pageScale = FloatArray(0) // view pixels per point at zoom 1
    private var total = 0f

    private val cache = object : LruCache<Int, Bitmap>((Runtime.getRuntime().maxMemory() / 6).toInt()) {
        override fun sizeOf(key: Int, value: Bitmap) = value.byteCount
    }
    private val asked = HashSet<Int>()
    private class Sharp(val page: Int, val zoom: Float, val area: RectF, val bitmap: Bitmap)
    private var sharp = listOf<Sharp>()
    private var generation = 0

    enum class Tool { READ, HIGHLIGHT, PEN, ERASER, TEXT, SIGN, FORM }

    var tool = Tool.READ
        set(value) {
            field = value
            stroke.clear()
            clearSelection()
            invalidate()
        }
    var penColor = INK
    var penWidth = 2f

    /** A finished pen line, an eraser touch, a highlight drag, or a tap for text, signing or a field. */
    var onStroke: (Int, List<PointF>) -> Unit = { _, _ -> }
    var onErase: (Int, PointF, Float) -> Unit = { _, _, _ -> }
    var onHighlight: (Int, PointF, PointF) -> Unit = { _, _, _ -> }
    var onTapPage: (Int, PointF) -> Boolean = { _, _ -> false }

    private val stroke = mutableListOf<PointF>()
    private var strokePage = -1
    private var twoFingers = false
    private var lastFocus = PointF()

    /** Pages changed since they were drawn; the old picture shows until the new one is ready. */
    private val stale = HashSet<Int>()
    private var fields: Map<Int, List<RectF>> = emptyMap()

    private val penPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val fieldPaint = Paint().apply { color = 0x333B82F6 }

    /** Told when pages are drawn again, so other pictures of them can follow. */
    var onRedraw: (Int?) -> Unit = {}
    var onPageChanged: (Int) -> Unit = {}
    var onSelection: (String?) -> Unit = {}
    private var shownPage = -1

    private var hits: Map<Int, List<RectF>> = emptyMap()
    private var current: Pair<Int, List<RectF>>? = null

    private var selectionPage = -1
    private var selection: Pdf.Selection? = null
    private var handle = 0 // 1 start, 2 end

    private val paper = Paint(Paint.FILTER_BITMAP_FLAG)
    private val white = Paint().apply { color = 0xFFFFFFFF.toInt() }
    private val hitPaint = Paint().apply { color = 0x66FFC000 }
    private val currentPaint = Paint().apply { color = 0x99ED8800.toInt() }
    private val selectPaint = Paint().apply { color = 0x553B82F6 }
    private val handlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFF2563EB.toInt() }

    private val scroller = OverScroller(context)
    private val sharpen = Runnable { drawSharp() }

    init {
        setBackgroundColor(context.getColor(R.color.desk))
    }

    // ---- layout -------------------------------------------------------------

    private fun column() = min(width - 2 * gap, widest)

    private fun measure() {
        val sizes = pdf.sizes
        if (width == 0 || sizes.isEmpty()) return
        val widestPage = sizes.maxOf { it.x }
        tops = FloatArray(sizes.size)
        pageScale = FloatArray(sizes.size)
        var y = gap
        for (i in sizes.indices) {
            pageScale[i] = column() / widestPage
            tops[i] = y
            y += sizes[i].y * pageScale[i] + gap
        }
        total = y
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        // Keep the same place when the screen turns or the keyboard shows.
        val page = if (tops.isNotEmpty() && oldw != w) currentPage() else -1
        measure()
        if (page >= 0) {
            reset()
            showPage(page)
        } else limit()
    }

    fun documentChanged() {
        reset()
        zoom = 1f
        panX = 0f
        panY = 0f
        clearSelection()
        measure()
        limit()
        invalidate()
        pageMayHaveChanged()
        scheduleSharp()
    }

    private fun reset() {
        generation++
        cache.evictAll()
        asked.clear()
        stale.clear()
        sharp = emptyList()
    }

    /** Draws changed pages again; [page] null means all of them. */
    fun pagesChanged(page: Int?) {
        onRedraw(page)
        val changed = if (page == null) pdf.sizes.indices.toList() else listOf(page)
        stale.addAll(changed)
        asked.removeAll(changed.toSet())
        sharp = sharp.filter { it.page !in changed }
        stroke.clear()
        invalidate()
        scheduleSharp()
    }

    /** Form fields to tint, by page. */
    fun showFields(all: Map<Int, List<RectF>>) {
        fields = all
        invalidate()
    }

    /** The page's place on screen. */
    private fun frame(i: Int): RectF {
        val w = pdf.sizes[i].x * pageScale[i] * zoom
        val h = pdf.sizes[i].y * pageScale[i] * zoom
        val left = if (w <= width) (width - w) / 2 else (width - column() * zoom) / 2 - panX + (column() * zoom - w) / 2
        val top = tops[i] * zoom - panY
        return RectF(left, top, left + w, top + h)
    }

    private fun maxPanX() = max(0f, (column() * zoom - width) / 2 + if (column() * zoom > width) gap else 0f)

    private fun limit() {
        val x = maxPanX()
        panX = panX.coerceIn(-x, x)
        panY = panY.coerceIn(0f, max(0f, total * zoom - height))
    }

    fun currentPage(): Int {
        if (tops.isEmpty()) return 0
        val middle = (panY + height / 2f) / zoom
        var i = tops.binarySearch(middle)
        if (i < 0) i = -i - 2
        return i.coerceIn(0, tops.size - 1)
    }

    private fun pageMayHaveChanged() {
        val page = currentPage()
        if (page != shownPage) {
            shownPage = page
            onPageChanged(page)
        }
    }

    fun showPage(i: Int) {
        if (i !in tops.indices) return
        scroller.forceFinished(true)
        panY = (tops[i] - gap) * zoom
        moved()
    }

    private fun moved() {
        limit()
        invalidate()
        pageMayHaveChanged()
        scheduleSharp()
    }

    // ---- drawing ------------------------------------------------------------

    private fun visible(): IntRange {
        if (tops.isEmpty()) return IntRange.EMPTY
        var first = tops.binarySearch(panY / zoom)
        if (first < 0) first = max(0, -first - 2)
        var last = first
        while (last + 1 < tops.size && tops[last + 1] * zoom - panY < height) last++
        return first..last
    }

    override fun onDraw(canvas: Canvas) {
        if (tops.size != pdf.sizes.size) return
        for (i in visible()) {
            val frame = frame(i)
            canvas.drawRect(frame, white)
            val image = cache.get(i)
            if (image != null) canvas.drawBitmap(image, null, frame, paper)
            if (image == null || i in stale) askFor(i)
            for (piece in sharp) if (piece.page == i && piece.zoom == zoom) {
                canvas.drawBitmap(piece.bitmap, frame.left + piece.area.left, frame.top + piece.area.top, paper)
            }
            hits[i]?.forEach { canvas.drawRect(onScreen(i, it), hitPaint) }
            current?.takeIf { it.first == i }?.second?.forEach { canvas.drawRect(onScreen(i, it), currentPaint) }
            if (tool == Tool.FORM) fields[i]?.forEach { canvas.drawRect(onScreen(i, it), fieldPaint) }
            if (tool == Tool.PEN && strokePage == i && stroke.isNotEmpty()) drawStroke(canvas, i)
            selection?.takeIf { selectionPage == i }?.let { chosen ->
                chosen.marks.forEach { canvas.drawRect(onScreen(i, it), selectPaint) }
                if (tool == Tool.READ) for (point in listOf(handlePoint(1), handlePoint(2))) canvas.drawCircle(point.x, point.y, 9 * density, handlePaint)
            }
        }
    }

    private fun drawStroke(canvas: Canvas, i: Int) {
        val frame = frame(i)
        val s = pageScale[i] * zoom
        penPaint.color = penColor
        penPaint.strokeWidth = penWidth * s
        val path = android.graphics.Path()
        stroke.forEachIndexed { n, p ->
            if (n == 0) path.moveTo(frame.left + p.x * s, frame.top + p.y * s)
            else path.lineTo(frame.left + p.x * s, frame.top + p.y * s)
        }
        canvas.drawPath(path, penPaint)
    }

    private fun askFor(i: Int) {
        if (!asked.add(i)) return
        val mine = generation
        val size = pdf.sizes[i]
        var scale = pageScale[i]
        // A very long page would not fit in memory at full width.
        scale = min(scale, 4096f / size.y)
        val w = max(1, (size.x * scale).toInt())
        val h = max(1, (size.y * scale).toInt())
        pdf.run({
            // Skip pages that were scrolled past while waiting.
            pdf.render(i, scale, 0, 0, w, h)
        }) { result ->
            if (mine != generation) return@run
            asked.remove(i)
            result.onSuccess { stale.remove(i); cache.put(i, it); invalidate() }
        }
    }

    private fun scheduleSharp() {
        removeCallbacks(sharpen)
        if (zoom > 1.05f) postDelayed(sharpen, 180)
    }

    private fun drawSharp() {
        if (!scroller.isFinished) return scheduleSharp()
        val mine = generation
        val at = zoom
        val jobs = visible().mapNotNull { i ->
            val frame = frame(i)
            val seen = RectF(max(0f, -frame.left), max(0f, -frame.top),
                min(frame.width(), width - frame.left), min(frame.height(), height - frame.top))
            if (seen.width() < 1 || seen.height() < 1) null else Triple(i, seen, pageScale[i] * at)
        }
        pdf.run({
            jobs.map { (i, area, scale) ->
                Sharp(i, at, area, pdf.render(i, scale, area.left.toInt(), area.top.toInt(), area.width().toInt(), area.height().toInt()))
            }
        }) { result ->
            if (mine == generation && at == zoom) result.onSuccess { sharp = it; invalidate() }
        }
    }

    // ---- search and selection ----------------------------------------------

    private fun onScreen(i: Int, r: RectF): RectF {
        val frame = frame(i)
        val s = pageScale[i] * zoom
        return RectF(frame.left + r.left * s, frame.top + r.top * s, frame.left + r.right * s, frame.top + r.bottom * s)
    }

    private fun onPage(i: Int, x: Float, y: Float): PointF {
        val frame = frame(i)
        val s = pageScale[i] * zoom
        return PointF((x - frame.left) / s, (y - frame.top) / s)
    }

    private fun pageAt(x: Float, y: Float): Int = visible().firstOrNull { frame(it).contains(x, y) } ?: -1

    fun showHits(all: Map<Int, List<RectF>>, chosen: Pair<Int, List<RectF>>?, scroll: Boolean) {
        hits = all
        current = chosen
        if (scroll && chosen != null && chosen.second.isNotEmpty() && tops.isNotEmpty()) {
            val (i, rects) = chosen
            scroller.forceFinished(true)
            val s = pageScale[i]
            panY = (tops[i] + rects[0].top * s) * zoom - height / 3f
            limit()
            val box = onScreen(i, rects[0])
            if (box.left < 0 || box.right > width) panX += box.centerX() - width / 2f
            moved()
        }
        invalidate()
    }

    private fun handlePoint(which: Int): PointF {
        val chosen = selection!!
        val at = if (which == 1) chosen.marks.first().let { PointF(it.left, it.bottom) }
        else chosen.marks.last().let { PointF(it.right, it.bottom) }
        val box = onScreen(selectionPage, RectF(at.x, at.y, at.x, at.y))
        return PointF(box.left, box.top + 7 * density)
    }

    /** The page and end points of the words selected, if any. */
    fun selected(): Triple<Int, PointF, PointF>? = selection?.let { Triple(selectionPage, it.start, it.end) }

    fun clearSelection() {
        if (selection == null) return
        selection = null
        onSelection(null)
        invalidate()
    }

    private fun selectWord(x: Float, y: Float) {
        val i = pageAt(x, y)
        if (i < 0) return
        val point = onPage(i, x, y)
        pdf.run({ pdf.select(i, point, point, true) }) { result ->
            val found = result.getOrNull() ?: return@run
            selectionPage = i
            selection = found
            performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
            onSelection(found.words)
            invalidate()
        }
    }

    private var dragging = false

    /** The newest finger position that arrived while the last one was still being worked out. */
    private var waiting: Triple<Float, Float, Int>? = null

    private fun dragHandle(x: Float, y: Float, which: Int = handle) {
        val chosen = selection ?: return
        if (dragging) {
            waiting = Triple(x, y, which)
            return
        }
        dragging = true
        // The finger sits below the line it is choosing.
        val point = onPage(selectionPage, x, y - 24 * density)
        val from = if (which == 1) point else chosen.start
        val to = if (which == 2) point else chosen.end
        val page = selectionPage
        pdf.run({ pdf.select(page, from, to, false) }) { result ->
            dragging = false
            result.getOrNull()?.let {
                selection = it
                onSelection(it.words)
                invalidate()
            }
            waiting?.let { (nextX, nextY, next) ->
                waiting = null
                dragHandle(nextX, nextY, next)
            }
        }
    }

    // ---- touch --------------------------------------------------------------

    private fun zoomTo(value: Float, focusX: Float, focusY: Float) {
        val next = value.coerceIn(1f, 6f)
        val ratio = next / zoom
        panY = (panY + focusY) * ratio - focusY
        panX = (panX + focusX - width / 2f) * ratio - (focusX - width / 2f)
        zoom = next
        moved()
    }

    private val pinch = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(detector: ScaleGestureDetector): Boolean {
            zoomTo(zoom * detector.scaleFactor, detector.focusX, detector.focusY)
            return true
        }
    })

    private val gestures = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent): Boolean {
            scroller.forceFinished(true)
            return true
        }

        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
            panX += dx
            panY += dy
            moved()
            return true
        }

        override fun onFling(e1: MotionEvent?, e2: MotionEvent, vx: Float, vy: Float): Boolean {
            val x = maxPanX().toInt()
            scroller.fling(panX.toInt(), panY.toInt(), -vx.toInt(), -vy.toInt(),
                -x, x, 0, max(0f, total * zoom - height).toInt())
            postInvalidateOnAnimation()
            return true
        }

        override fun onDoubleTap(e: MotionEvent): Boolean {
            zoomTo(if (zoom > 1.05f) 1f else 2.5f, e.x, e.y)
            return true
        }

        override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
            if (selection == null && tapped(e.x, e.y)) return true
            clearSelection()
            return true
        }

        override fun onLongPress(e: MotionEvent) = selectWord(e.x, e.y)
    })

    private fun tapped(x: Float, y: Float): Boolean {
        val i = pageAt(x, y)
        return i >= 0 && onTapPage(i, onPage(i, x, y))
    }

    /** Taps for the text, sign and form tools answer at once and never select words. */
    private val tapGestures = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent): Boolean {
            scroller.forceFinished(true)
            return true
        }

        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
            panX += dx
            panY += dy
            moved()
            return true
        }

        override fun onSingleTapUp(e: MotionEvent): Boolean {
            tapped(e.x, e.y)
            return true
        }
    }).apply { setIsLongpressEnabled(false) }

    private fun focus(event: MotionEvent): PointF {
        val skip = if (event.actionMasked == MotionEvent.ACTION_POINTER_UP) event.actionIndex else -1
        var x = 0f
        var y = 0f
        var n = 0
        for (i in 0 until event.pointerCount) if (i != skip) {
            x += event.getX(i)
            y += event.getY(i)
            n++
        }
        return PointF(x / n, y / n)
    }

    /** Pen, eraser and highlighter: one finger marks, two fingers move and zoom the page. */
    private fun markTouch(event: MotionEvent) {
        pinch.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                scroller.forceFinished(true)
                twoFingers = false
                stroke.clear()
                strokePage = pageAt(event.x, event.y)
                if (strokePage >= 0) addPoint(event.x, event.y)
            }
            MotionEvent.ACTION_POINTER_DOWN, MotionEvent.ACTION_POINTER_UP -> {
                twoFingers = true
                stroke.clear()
                clearSelection()
                lastFocus = focus(event)
                invalidate()
            }
            MotionEvent.ACTION_MOVE -> if (twoFingers) {
                if (event.pointerCount > 1) {
                    val at = focus(event)
                    panX -= at.x - lastFocus.x
                    panY -= at.y - lastFocus.y
                    lastFocus = at
                    moved()
                }
            } else if (strokePage >= 0) {
                for (n in 0 until event.historySize) addPoint(event.getHistoricalX(n), event.getHistoricalY(n))
                addPoint(event.x, event.y)
            }
            MotionEvent.ACTION_UP -> if (!twoFingers && strokePage >= 0 && stroke.isNotEmpty()) finishStroke()
            MotionEvent.ACTION_CANCEL -> {
                stroke.clear()
                clearSelection()
                invalidate()
            }
        }
    }

    private fun addPoint(x: Float, y: Float) {
        val size = pdf.sizes[strokePage]
        val p = onPage(strokePage, x, y)
        p.set(p.x.coerceIn(0f, size.x), p.y.coerceIn(0f, size.y))
        when (tool) {
            Tool.ERASER -> onErase(strokePage, p, 10 * density / (pageScale[strokePage] * zoom))
            Tool.HIGHLIGHT -> {
                if (stroke.isEmpty()) stroke.add(p) else preview(strokePage, stroke[0], p)
                if (stroke.size == 1) stroke.add(p) else stroke[1] = p
            }
            else -> {
                stroke.add(p)
                invalidate()
            }
        }
    }

    private fun finishStroke() {
        when (tool) {
            Tool.PEN -> onStroke(strokePage, stroke.toList())
            Tool.HIGHLIGHT -> {
                if (stroke.size > 1) onHighlight(strokePage, stroke[0], stroke[1])
                stroke.clear()
                clearSelection()
            }
            else -> stroke.clear()
        }
    }

    private var previewing = false

    /** Shows the words a highlight drag would cover. */
    private fun preview(page: Int, from: PointF, to: PointF) {
        if (previewing) return
        previewing = true
        pdf.run({ pdf.select(page, from, to, false) }) { result ->
            previewing = false
            if (stroke.size > 1 && tool == Tool.HIGHLIGHT) {
                selectionPage = page
                selection = result.getOrNull()
                invalidate()
            }
        }
    }

    override fun computeScroll() {
        if (scroller.computeScrollOffset()) {
            panX = scroller.currX.toFloat()
            panY = scroller.currY.toFloat()
            moved()
            postInvalidateOnAnimation()
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (tops.isEmpty()) return false
        when (tool) {
            Tool.PEN, Tool.ERASER, Tool.HIGHLIGHT -> {
                markTouch(event)
                return true
            }
            Tool.TEXT, Tool.SIGN, Tool.FORM -> {
                pinch.onTouchEvent(event)
                if (!pinch.isInProgress) tapGestures.onTouchEvent(event)
                return true
            }
            Tool.READ -> Unit
        }
        if (event.actionMasked == MotionEvent.ACTION_DOWN && selection != null) {
            handle = listOf(1, 2).firstOrNull {
                val p = handlePoint(it)
                hypot(abs(p.x - event.x), abs(p.y - event.y)) < 28 * density
            } ?: 0
        }
        if (handle != 0) {
            when (event.actionMasked) {
                MotionEvent.ACTION_MOVE -> dragHandle(event.x, event.y)
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> handle = 0
            }
            return true
        }
        pinch.onTouchEvent(event)
        if (!pinch.isInProgress) gestures.onTouchEvent(event)
        return true
    }
}
