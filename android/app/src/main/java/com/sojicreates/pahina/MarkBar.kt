package com.sojicreates.pahina

import android.content.Context
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import com.sojicreates.pahina.PagesView.Tool

/** The marking tools along the bottom, with a second row for the chosen tool's choices. */
class MarkBar(context: Context) : LinearLayout(context) {
    private val choices = LinearLayout(context).apply {
        gravity = Gravity.CENTER_VERTICAL
        setPadding(context.dp(8), context.dp(4), context.dp(8), 0)
    }
    private val row = LinearLayout(context).apply { setPadding(context.dp(4), context.dp(4), context.dp(4), context.dp(4)) }
    private val tools = mutableMapOf<Tool, TextView>()
    private val undo: TextView
    private val redo: TextView

    var onTool: (Tool) -> Unit = {}
    var onUndo: () -> Unit = {}
    var onRedo: () -> Unit = {}
    var onPages: () -> Unit = {}

    init {
        orientation = VERTICAL
        setBackgroundColor(context.getColor(R.color.surface))
        fun add(label: String, click: () -> Unit) = chip(label, click).also { row.addView(it) }
        tools[Tool.HIGHLIGHT] = add("Highlight") { onTool(Tool.HIGHLIGHT) }
        tools[Tool.PEN] = add("Pen") { onTool(Tool.PEN) }
        tools[Tool.ERASER] = add("Eraser") { onTool(Tool.ERASER) }
        tools[Tool.TEXT] = add("Text") { onTool(Tool.TEXT) }
        tools[Tool.FORM] = add("Fill form") { onTool(Tool.FORM) }.apply { visibility = View.GONE }
        tools[Tool.SIGN] = add("Sign") { onTool(Tool.SIGN) }
        add("Pages") { onPages() }
        undo = add("Undo") { onUndo() }
        redo = add("Redo") { onRedo() }
        addView(HorizontalScrollView(context).apply { addView(choices); isHorizontalScrollBarEnabled = false })
        addView(HorizontalScrollView(context).apply { addView(row); isHorizontalScrollBarEnabled = false })
        canStep(false, false)
    }

    private fun chip(label: String, click: () -> Unit) = context.label(label, 15f).apply {
        gravity = Gravity.CENTER
        minHeight = context.dp(48)
        minWidth = context.dp(48)
        setPadding(context.dp(9), 0, context.dp(9), 0)
        setOnClickListener { click() }
    }

    fun hasForm(yes: Boolean) {
        tools.getValue(Tool.FORM).visibility = if (yes) View.VISIBLE else View.GONE
    }

    fun canStep(back: Boolean, forward: Boolean) {
        for ((view, on) in listOf(undo to back, redo to forward)) {
            view.isEnabled = on
            view.alpha = if (on) 1f else 0.35f
        }
    }

    /** Shows which tool is chosen. Fill in [show] afterwards for its choices. */
    fun chosen(tool: Tool) {
        for ((key, view) in tools) {
            view.isSelected = key == tool
            view.background = if (key == tool) context.rounded(R.color.gold, 24) else null
            view.setTextColor(context.getColor(if (key == tool) R.color.navy else R.color.text))
        }
        choices.removeAllViews()
    }

    fun hint(words: String) = choices.addView(context.label(words, 13f, R.color.muted).apply {
        setPadding(context.dp(8), context.dp(8), context.dp(8), context.dp(8))
    })

    fun option(label: String, on: Boolean, click: () -> Unit) = choices.addView(chip(label, click).apply {
        isSelected = on
        if (on) background = context.rounded(R.color.card, 24)
    })

    fun dot(color: Int, name: String, on: Boolean, click: () -> Unit) = choices.addView(View(context).apply {
        contentDescription = name
        isSelected = on
        background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(color)
            // A thin grey ring keeps the black circle visible on a dark bar.
            if (on) setStroke(context.dp(3), context.getColor(R.color.gold)) else setStroke(context.dp(1), 0xFF808890.toInt())
        }
        layoutParams = LayoutParams(context.dp(32), context.dp(32)).apply { setMargins(context.dp(8), 0, context.dp(8), 0) }
        setOnClickListener { click() }
    })
}
