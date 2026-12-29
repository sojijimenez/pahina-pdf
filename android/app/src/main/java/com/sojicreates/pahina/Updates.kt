package com.sojicreates.pahina

import android.content.Context
import java.net.HttpURLConnection
import java.net.URL

/** Version numbers as written on the release page: "1.2.0", "v1.3.0-beta.2". */
object Versions {
    private val FORM = Regex("""v?(\d+(?:\.\d+)*)(?:-[A-Za-z]+\.?(\d*))?""")

    private fun parse(text: String): Pair<List<Int>, Int>? {
        val match = FORM.matchEntire(text.trim()) ?: return null
        val numbers = match.groupValues[1].split(".").map { it.toIntOrNull() ?: return null }
        // A finished release comes after every beta of the same number.
        val beta = if ('-' in text) match.groupValues[2].toIntOrNull() ?: 0 else Int.MAX_VALUE
        return numbers to beta
    }

    private fun compare(a: Pair<List<Int>, Int>, b: Pair<List<Int>, Int>): Int {
        for (i in 0 until maxOf(a.first.size, b.first.size)) {
            val c = a.first.getOrElse(i) { 0 }.compareTo(b.first.getOrElse(i) { 0 })
            if (c != 0) return c
        }
        return a.second.compareTo(b.second)
    }

    fun isNewer(found: String, own: String): Boolean {
        return compare(parse(found) ?: return false, parse(own) ?: return false) > 0
    }

    /** The newest version among the releases GitHub lists, betas included. */
    fun newest(json: String): String? = Regex(""""tag_name"\s*:\s*"([^"]*)"""").findAll(json)
        .map { it.groupValues[1] }
        .filter { parse(it) != null }
        .maxWithOrNull { a, b -> compare(parse(a)!!, parse(b)!!) }
        ?.removePrefix("v")
}

/** The only time the app goes online. It asks for the list of releases and sends nothing about the user. */
object Updates {
    const val PAGE = "https://github.com/sojijimenez/pahina-android/releases"
    const val SOURCE = "https://github.com/sojijimenez/pahina-android"
    private const val LIST = "https://api.github.com/repos/sojijimenez/pahina-android/releases?per_page=10"

    private fun prefs(context: Context) = context.getSharedPreferences("pahina", Context.MODE_PRIVATE)

    fun on(context: Context) = prefs(context).getBoolean("check_updates", true)

    fun set(context: Context, on: Boolean) = prefs(context).edit().putBoolean("check_updates", on).apply()

    fun own(context: Context): String = context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: ""

    /** Calls [found] on the screen thread only when there is a newer version. Every failure is silent. */
    fun check(context: Context, post: (Runnable) -> Unit, found: (String) -> Unit) {
        if (!on(context)) return
        val own = own(context)
        Thread {
            val latest = runCatching {
                val link = URL(LIST).openConnection() as HttpURLConnection
                link.connectTimeout = 5000
                link.readTimeout = 5000
                // A generic name, so the request says nothing about the phone either.
                link.setRequestProperty("User-Agent", "app")
                try {
                    Versions.newest(link.inputStream.bufferedReader().use { it.readText() })
                } finally {
                    link.disconnect()
                }
            }.getOrNull() ?: return@Thread
            if (Versions.isNewer(latest, own)) post { found(latest) }
        }.start()
    }
}
