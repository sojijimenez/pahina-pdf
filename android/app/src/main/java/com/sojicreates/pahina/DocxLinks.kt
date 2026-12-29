package com.sojicreates.pahina

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import javax.xml.parsers.DocumentBuilderFactory
import javax.xml.transform.TransformerFactory
import javax.xml.transform.dom.DOMSource
import javax.xml.transform.stream.StreamResult
import org.w3c.dom.Document
import org.w3c.dom.Element

/**
 * Copies a Word file with everything that points outside it taken out, so that converting it
 * cannot fetch anything. Plain clickable links stay. The original is only read.
 */
object DocxLinks {
    private const val BAD = "That file is not a Word (.docx) file, or it is damaged."

    /** Parts of a Word file. Anything else is dropped, so the converter cannot take it for another format. */
    private val folders = listOf("word/", "_rels/", "docProps/", "customXml/")

    /** Field instructions that read from somewhere else. */
    private val reaching = setOf("INCLUDEPICTURE", "INCLUDETEXT", "INCLUDE", "IMPORT", "LINK", "DDE", "DDEAUTO", "DATABASE", "RD")

    fun strip(source: File, target: File) {
        val parts = LinkedHashMap<String, ByteArray>()
        ZipFile(source).use { zip ->
            for (entry in zip.entries()) {
                val name = entry.name
                if (name != "[Content_Types].xml" && folders.none { name.startsWith(it) }) continue
                check(parts.put(name, zip.getInputStream(entry).readBytes()) == null) { BAD }
            }
        }
        check("word/document.xml" in parts) { BAD }

        val xml = LinkedHashMap<String, Document>()
        for ((name, bytes) in parts.toList()) {
            if (!looksLikeXml(bytes)) continue
            val document = runCatching { parse(bytes) }
            when {
                document.isSuccess -> xml[name] = document.getOrThrow()
                // A broken part of the document itself means a damaged file.
                listOf(".xml", ".rels", ".vml").any { name.endsWith(it, ignoreCase = true) } -> throw document.exceptionOrNull()!!
                // Anything else (an embedded web page, say) cannot be checked, so it is left out.
                else -> parts.remove(name)
            }
        }
        val changed = HashSet<String>()

        // Relationships first: which ids of each part lead outside and are kept as clickable links.
        val links = HashMap<String, MutableSet<String>>()
        for ((name, document) in xml) {
            if (!name.endsWith(".rels", ignoreCase = true)) continue
            val owner = name.replace("_rels/", "").dropLast(".rels".length)
            for (rel in elements(document).filter { it.localName == "Relationship" }) {
                val type = rel.getAttribute("Type")
                val to = rel.getAttribute("Target")
                val outside = rel.getAttribute("TargetMode").equals("External", ignoreCase = true) ||
                    ':' in to || to.startsWith("//") || to.startsWith("\\\\")
                val link = outside && type.endsWith("/hyperlink")
                if (link) links.getOrPut(owner) { HashSet() } += rel.getAttribute("Id")
                // An embedded web page (altChunk) can carry remote pictures of its own.
                if ((outside && !link) || type.endsWith("/aFChunk")) {
                    rel.parentNode.removeChild(rel)
                    changed += name
                }
            }
        }

        for ((name, document) in xml) {
            if (name.endsWith(".rels", ignoreCase = true)) continue
            var touched = false
            for (element in elements(document)) {
                val isLink = element.localName.startsWith("hyperlink") || element.localName.startsWith("hlink")
                val attributes = element.attributes
                for (i in attributes.length - 1 downTo 0) {
                    val attribute = attributes.item(i)
                    if (attribute.namespaceURI == "http://www.w3.org/2000/xmlns/") continue
                    val key = attribute.localName ?: attribute.nodeName
                    val value = attribute.nodeValue.trim()
                    val isId = attribute.namespaceURI?.endsWith("relationships") == true || key == "relid"
                    // A picture or object must not borrow the id of a clickable link.
                    val borrowed = isId && !isLink && value in links[name].orEmpty()
                    val address = (key == "src" || key == "href") &&
                        (':' in value && !value.startsWith("data:") || value.startsWith("//") || value.startsWith("\\\\"))
                    if (borrowed || address) {
                        element.removeAttributeNode(attribute as org.w3c.dom.Attr)
                        touched = true
                    }
                }
            }
            if (quietFields(document)) touched = true
            if (touched) changed += name
        }

        ZipOutputStream(target.outputStream()).use { out ->
            for ((name, bytes) in parts) {
                out.putNextEntry(ZipEntry(name))
                out.write(if (name in changed) write(xml.getValue(name)) else bytes)
            }
        }
    }

    /** Empties field instructions that fetch; the text last shown in the field stays. */
    private fun quietFields(document: Document): Boolean {
        class Field(val pieces: MutableList<Element> = ArrayList(), var open: Boolean = true)
        var changed = false
        val stack = ArrayList<Field>()
        fun reaches(words: String) = words.trim().trimStart('"', '\\').takeWhile { it.isLetter() }.uppercase() in reaching
        for (element in elements(document)) {
            when (element.localName) {
                "fldSimple" -> {
                    val attributes = element.attributes
                    for (i in 0 until attributes.length) {
                        val attribute = attributes.item(i)
                        if (attribute.localName == "instr" && reaches(attribute.nodeValue)) {
                            attribute.nodeValue = ""
                            changed = true
                        }
                    }
                }
                "fldChar" -> {
                    val attributes = element.attributes
                    val kind = (0 until attributes.length).map { attributes.item(it) }
                        .firstOrNull { it.localName == "fldCharType" }?.nodeValue
                    if (kind == "begin") stack += Field()
                    if (kind == "separate") stack.lastOrNull()?.open = false
                    if (kind == "end") stack.removeLastOrNull()?.let {
                        if (reaches(it.pieces.joinToString("") { piece -> piece.textContent })) {
                            it.pieces.forEach { piece -> piece.textContent = "" }
                            changed = true
                        }
                    }
                }
                "instrText", "delInstrText" -> {
                    val field = stack.lastOrNull { it.open }
                    // An instruction outside any field is not normal; judge it on its own.
                    if (field != null) field.pieces += element
                    else if (reaches(element.textContent)) {
                        element.textContent = ""
                        changed = true
                    }
                }
            }
        }
        // A field left open by a damaged file is judged too.
        for (field in stack) {
            if (reaches(field.pieces.joinToString("") { it.textContent })) {
                field.pieces.forEach { it.textContent = "" }
                changed = true
            }
        }
        return changed
    }

    private fun elements(document: Document): List<Element> {
        val all = document.getElementsByTagName("*")
        return (0 until all.length).map { all.item(it) as Element }
    }

    private fun looksLikeXml(bytes: ByteArray): Boolean {
        // Skips a byte order mark, blank space and the zero bytes of UTF-16.
        val first = bytes.take(64).firstOrNull { it.toInt() and 0xff !in listOf(0, 9, 10, 13, 32, 0xEF, 0xBB, 0xBF, 0xFE, 0xFF) }
        return first == '<'.code.toByte()
    }

    private fun parse(bytes: ByteArray): Document {
        // A DOCTYPE has no place in a Word file and could itself name outside addresses.
        val head = String(bytes.copyOf(minOf(bytes.size, 4096)).filter { it.toInt() != 0 }.toByteArray(), Charsets.ISO_8859_1)
        check("<!DOCTYPE" !in head) { BAD }
        val factory = DocumentBuilderFactory.newInstance().apply { isNamespaceAware = true }
        val document = runCatching { factory.newDocumentBuilder().parse(ByteArrayInputStream(bytes)) }.getOrNull()
        check(document != null && document.doctype == null) { BAD }
        return document
    }

    private fun write(document: Document): ByteArray {
        val out = ByteArrayOutputStream()
        TransformerFactory.newInstance().newTransformer().transform(DOMSource(document), StreamResult(out))
        return out.toByteArray()
    }
}
