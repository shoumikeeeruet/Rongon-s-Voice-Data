package com.rongon.voicerecorder

import java.io.FileInputStream
import java.io.OutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Writes a training-ready ZIP:
 *   wavs/<label>.wav
 *   metadata.csv          label|text           (LJSpeech / Piper format)
 *   metadata_full.tsv     label, folder, text
 *   skipped.txt           labels that were skipped
 */
object Exporter {
    fun export(out: OutputStream, items: List<Sentence>, repo: Repo): Int {
        val recorded = items.filter { repo.isRecorded(it.label) }
        val skipped = repo.skipped()
        ZipOutputStream(out).use { zip ->
            for (s in recorded) {
                zip.putNextEntry(ZipEntry("wavs/${s.label}.wav"))
                FileInputStream(repo.file(s.label)).use { it.copyTo(zip, 64 * 1024) }
                zip.closeEntry()
            }
            zip.putNextEntry(ZipEntry("metadata.csv"))
            zip.write(recorded.joinToString("\n", postfix = "\n") { "${it.label}|${it.text.replace("|", " ")}" }.toByteArray(Charsets.UTF_8))
            zip.closeEntry()
            zip.putNextEntry(ZipEntry("metadata_full.tsv"))
            zip.write(("label\tfolder\ttext\n" + recorded.joinToString("\n", postfix = "\n") { "${it.label}\t${it.folder}\t${it.text}" }).toByteArray(Charsets.UTF_8))
            zip.closeEntry()
            zip.putNextEntry(ZipEntry("skipped.txt"))
            zip.write(items.filter { it.label in skipped && !repo.isRecorded(it.label) }.joinToString("\n") { it.label }.toByteArray(Charsets.UTF_8))
            zip.closeEntry()
        }
        return recorded.size
    }
}
