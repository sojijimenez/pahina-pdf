package com.sojicreates.pahina

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns

/**
 * Call before writing over [uri]. Throws when it holds one of [originals], and also when
 * what it holds cannot be read, unless it is known to be empty.
 */
fun ContentResolver.refuseOriginal(uri: Uri, originals: Set<String>, words: String) {
    val there = runCatching { openInputStream(uri)!!.use { Drafts.read(it) } }.getOrNull()
    if (there == null) {
        val size = runCatching {
            query(uri, arrayOf(OpenableColumns.SIZE), null, null, null)?.use {
                if (it.moveToFirst() && !it.isNull(0)) it.getLong(0) else null
            }
        }.getOrNull()
        check(size == 0L) { "The file there could not be checked, so it was not replaced. Save under a new name." }
    } else {
        check(there.first == 0L || there.second !in originals) { words }
    }
}
