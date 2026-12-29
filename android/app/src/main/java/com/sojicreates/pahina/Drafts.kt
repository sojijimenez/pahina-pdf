package com.sojicreates.pahina

import android.content.Context
import java.io.File
import java.io.InputStream
import java.io.ObjectInputStream
import java.io.ObjectOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

/**
 * Unsaved marks kept privately, so Android closing the app loses nothing. A draft belongs to
 * the exact contents of the file that was opened, whichever way it is opened again. It is the
 * file the marks started from plus the list of marks.
 */
class Drafts(private val folder: File) {
    constructor(context: Context) : this(File(context.filesDir, "drafts"))

    class Draft(val base: File, val edits: List<Edit>)

    private fun base(key: String) = File(folder, "$key.pdf")

    private fun list(key: String) = File(folder, "$key.edits")

    private fun note(key: String) = File(folder, "$key.to")

    /** The draft for a file, or null when there is none that can be read. */
    fun read(key: String): Draft? = runCatching {
        check(base(key).exists())
        @Suppress("UNCHECKED_CAST")
        val edits = ObjectInputStream(list(key).inputStream().buffered()).use { it.readObject() as List<Edit> }
        Draft(base(key), edits)
    }.getOrNull()

    /** The saved copy this draft goes to, when there already is one. */
    fun target(key: String): String? = note(key).takeIf { it.exists() }?.readText()

    /** Writes beside the old draft first, so a stop half way leaves the old one whole. */
    fun write(key: String, target: String?, source: File, edits: List<Edit>) {
        folder.mkdirs()
        val part = File(folder, "$key.part")
        if (!list(key).exists() || !base(key).exists()) {
            source.copyTo(part, overwrite = true)
            replace(part, base(key))
        }
        if (target == null) note(key).delete() else note(key).writeText(target)
        ObjectOutputStream(part.outputStream()).use { it.writeObject(ArrayList(edits)) }
        replace(part, list(key))
    }

    private fun replace(from: File, to: File) {
        Files.move(from.toPath(), to.toPath(), StandardCopyOption.REPLACE_EXISTING)
    }

    fun delete(key: String) {
        list(key).delete()
        base(key).delete()
        note(key).delete()
    }

    companion object {
        fun key(source: File): String = source.inputStream().use { read(it).second }

        /** The length and key of a stream, read a block at a time so any size of file fits. */
        fun read(input: InputStream): Pair<Long, String> {
            val digest = MessageDigest.getInstance("SHA-256")
            val block = ByteArray(1 shl 16)
            var length = 0L
            while (true) {
                val read = input.read(block)
                if (read < 0) break
                digest.update(block, 0, read)
                length += read
            }
            return length to digest.digest().joinToString("") { "%02x".format(it) }
        }
    }
}
