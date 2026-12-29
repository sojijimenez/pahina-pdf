package com.sojicreates.pahina

import android.content.Context
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import android.print.PrintManager
import java.io.File
import java.io.FileOutputStream

/** Hands the PDF to Android's print screen. */
fun print(context: Context, file: File, name: String, pages: Int) {
    val adapter = object : PrintDocumentAdapter() {
        override fun onLayout(
            old: PrintAttributes?, new: PrintAttributes?, cancel: CancellationSignal?,
            callback: LayoutResultCallback, extras: Bundle?,
        ) {
            if (cancel?.isCanceled == true) return callback.onLayoutCancelled()
            val info = PrintDocumentInfo.Builder(name)
                .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT)
                .setPageCount(pages)
                .build()
            callback.onLayoutFinished(info, old != new)
        }

        override fun onWrite(
            ranges: Array<out PageRange>?, target: ParcelFileDescriptor,
            cancel: CancellationSignal?, callback: WriteResultCallback,
        ) {
            try {
                file.inputStream().use { input -> FileOutputStream(target.fileDescriptor).use { input.copyTo(it) } }
                callback.onWriteFinished(arrayOf(PageRange.ALL_PAGES))
            } catch (e: Exception) {
                callback.onWriteFailed("The file could not be read for printing.")
            }
        }
    }
    context.getSystemService(PrintManager::class.java).print(name, adapter, null)
}
