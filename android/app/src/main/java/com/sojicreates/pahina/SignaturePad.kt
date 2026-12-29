package com.sojicreates.pahina

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.view.MotionEvent
import android.view.View
import android.widget.FrameLayout

/** A white box to sign in with a finger. */
@SuppressLint("ViewConstructor")
private class SignaturePad(context: Context) : View(context) {
    val strokes = mutableListOf<MutableList<Pair<Float, Float>>>()
    private val path = Path()
    private val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        strokeWidth = context.dp(3).toFloat()
        color = INK
    }

    init {
        setBackgroundColor(0xFFFFFFFF.toInt())
        contentDescription = "Sign here"
    }

    fun clear() {
        strokes.clear()
        path.reset()
        invalidate()
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(event: MotionEvent): Boolean {
        val point = event.x to event.y
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                parent.requestDisallowInterceptTouchEvent(true)
                strokes += mutableListOf(point)
                path.moveTo(event.x, event.y)
            }
            MotionEvent.ACTION_MOVE -> {
                strokes.lastOrNull()?.add(point)
                path.lineTo(event.x, event.y)
            }
        }
        invalidate()
        return true
    }

    override fun onDraw(canvas: Canvas) = canvas.drawPath(path, pen)
}

const val INK = 0xFF14285A.toInt()

/** Asks for a signature; [done] gets it once something has been drawn. */
fun Activity.drawSignature(done: (Signature) -> Unit) {
    val pad = SignaturePad(this)
    val frame = FrameLayout(this).apply {
        setPadding(dp(16), dp(8), dp(16), 0)
        setBackgroundColor(0xFFD9DCE3.toInt())
        addView(pad, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, dp(200)).apply { bottomMargin = dp(8) })
    }
    val dialog = AlertDialog.Builder(this)
        .setTitle("Sign with your finger")
        .setView(frame)
        .setPositiveButton("Keep") { _, _ -> Signature.of(pad.strokes)?.let(done) }
        .setNeutralButton("Clear", null)
        .setNegativeButton("Cancel", null)
        .create()
    dialog.show()
    // Set after showing, so Clear does not close the box.
    dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener { pad.clear() }
}
