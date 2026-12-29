package com.sojicreates.pahina.trial

import android.content.Context
import com.office2pdf.api.Office2Pdf
import com.office2pdf.api.OfficeSink
import com.office2pdf.api.OfficeSource
import java.io.File

/** Word to PDF through the LibreOffice engine inside the app. */
object WordToPdf {
    fun convert(context: Context, source: File, target: File): String {
        val result = Office2Pdf.convertBlocking(
            context, OfficeSource.FileSource(source), OfficeSink.FileSink(target),
        )
        return "${result.pageCount} pages, ${target.length()} bytes, engine ${result.elapsedMillis} ms"
    }
}
