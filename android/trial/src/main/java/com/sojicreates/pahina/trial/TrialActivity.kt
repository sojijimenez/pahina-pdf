package com.sojicreates.pahina.trial

import android.app.Activity
import android.graphics.Bitmap
import android.os.Bundle
import android.util.Log
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.io.File

/** Plain first-trial screen: one button per pass mark. Results go to results.txt and logcat. */
class TrialActivity : Activity() {
    private lateinit var log: TextView
    private val work by lazy { File(cacheDir, "in").apply { mkdirs() } }
    private val out by lazy { File(getExternalFilesDir(null), "out").apply { mkdirs() } }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        log = TextView(this).apply { setPadding(24, 24, 24, 24); setTextIsSelectable(true) }
        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val trials = Trials(this, work, out)
        trials.all.forEach { (name, step) ->
            column.addView(Button(this).apply {
                text = name
                setOnClickListener { run(listOf(name to step)) }
            })
        }
        column.addView(Button(this).apply {
            text = "Run all"
            setOnClickListener { run(trials.all) }
        })
        column.addView(log)
        setContentView(ScrollView(this).apply { addView(column); fitsSystemWindows = true })
        // adb shell am start -n .../.TrialActivity --es run all
        intent.getStringExtra("run")?.let { wanted ->
            run(trials.all.filter { wanted == "all" || it.first == wanted })
        }
    }

    private fun run(steps: List<Pair<String, () -> String>>) = Thread {
        copyAssets()
        for ((name, step) in steps) {
            val start = System.currentTimeMillis()
            val result = try {
                "OK   $name: ${step()}"
            } catch (e: Throwable) {
                Log.e("PahinaTrial", name, e)
                "FAIL $name: $e"
            }
            report("$result (${System.currentTimeMillis() - start} ms)")
        }
        report("DONE")
    }.start()

    private fun report(line: String) {
        Log.i("PahinaTrial", line)
        File(out, "results.txt").appendText(line + "\n")
        runOnUiThread { log.append(line + "\n") }
    }

    private fun copyAssets() {
        val names = listOf("form.pdf", "letter.docx", "large.pdf", "scan.pdf", "scan_words.txt", "table.pdf", "tessdata/eng.traineddata")
        for (name in names) {
            val target = File(work, name)
            target.parentFile!!.mkdirs()
            assets.open(name).use { input -> target.outputStream().use { input.copyTo(it) } }
        }
    }
}
