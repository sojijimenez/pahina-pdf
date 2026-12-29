package com.sojicreates.pahina

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import java.io.File

/** Files on the phone: working copies, the recent list and the kept copies behind it. */
class Store(private val context: Context) {
    private val prefs = context.getSharedPreferences("pahina", Context.MODE_PRIVATE)
    private val kept = File(context.filesDir, "recent")

    fun recents(): List<Recent> = Recents.decode(prefs.getString("recents", "") ?: "")

    private fun write(list: List<Recent>) {
        prefs.edit().putString("recents", Recents.encode(list)).apply()
        // Drop the kept copies that nothing points to any more.
        val used = list.map { it.uri }.toSet()
        kept.walkBottomUp().filter { it != kept && Uri.fromFile(it).toString() !in used }
            .forEach { it.delete() } // a folder that still holds a file is left alone
    }

    fun forget(uri: String) = write(Recents.remove(recents(), uri))

    fun displayName(uri: Uri): String {
        if (uri.scheme == "content") {
            runCatching {
                context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
                    if (it.moveToFirst()) it.getString(0)?.let { name -> return Recents.clean(name) }
                }
            }
        }
        return Recents.clean(uri.lastPathSegment?.substringAfterLast('/') ?: "")
    }

    /** A private working copy: the original is only ever read. */
    fun workingCopy(uri: Uri, name: String, session: String): File {
        val root = File(context.cacheDir, "open")
        Folders.sweep(root, System.currentTimeMillis())
        val folder = File(root, session)
        folder.deleteRecursively()
        folder.mkdirs()
        val target = File(folder, name)
        val input = context.contentResolver.openInputStream(uri) ?: error("The file could not be read.")
        input.use { source -> target.outputStream().use { source.copyTo(it) } }
        return target
    }

    /**
     * Adds to the recent list. When the sending app only lends the file (a mail or chat
     * attachment), a copy is kept on the phone so the entry still opens tomorrow.
     */
    fun remember(uri: Uri, name: String, copy: File) {
        val lasting = uri.scheme == "content" && runCatching {
            context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }.isSuccess
        val address = when {
            lasting -> uri
            uri.scheme == "file" && uri.path?.startsWith(kept.path) == true -> uri
            else -> {
                // The size is a folder, so the file keeps its own name.
                val target = File(kept, "${copy.length()}/$name")
                target.parentFile?.mkdirs()
                copy.copyTo(target, overwrite = true)
                Uri.fromFile(target)
            }
        }
        write(Recents.add(recents(), Recent(address.toString(), name, System.currentTimeMillis())))
    }
}
