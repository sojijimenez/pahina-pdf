package com.sojicreates.pahina

import com.artifex.mupdf.fitz.PDFObject

/**
 * Keeps a piece of a PDF for as long as the app runs. The engine's wrapper frees some of them a
 * second time when Java tidies up (found by test with fitz 1.28.5: new dictionaries, arrays,
 * streams and array items), which emptied pages. Use it on every new piece that goes into a file.
 */
fun PDFObject.held(): PDFObject = also { synchronized(held) { held.add(it) } }

private val held = ArrayList<PDFObject>()
