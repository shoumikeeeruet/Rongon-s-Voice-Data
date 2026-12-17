package com.rongon.voicerecorder

import android.content.Context
import java.io.File

data class Sentence(val label: String, val folder: String, val text: String)

/** Holds the sentence list, recorded files and skip state. */
class Repo(private val ctx: Context) {
    private val baseDir: File = ctx.getExternalFilesDir(null) ?: ctx.filesDir
    private val recDir = File(baseDir, "recordings").apply { mkdirs() }
    private val packDir = File(ctx.filesDir, "packs").apply { mkdirs() }
    val tempRaw = File(baseDir, "take.pcm")
    val takeFile = File(baseDir, "take.wav")
    private val prefs = ctx.getSharedPreferences("state", Context.MODE_PRIVATE)

    var sentences: List<Sentence> = emptyList()
        private set
    var folders: List<String> = emptyList()
        private set

    fun load() {
        val map = LinkedHashMap<String, Sentence>()
        val builtIn = ctx.assets.open("sentences.tsv").bufferedReader(Charsets.UTF_8).use { it.readText() }
        parse(builtIn).forEach { map[it.label] = it }
        packDir.listFiles()?.sortedBy { it.name }?.forEach { f ->
            parse(f.readText(Charsets.UTF_8)).forEach { map[it.label] = it }
        }
        sentences = map.values.toList()
        folders = sentences.map { it.folder }.distinct()
    }

    fun inFolder(folder: String): List<Sentence> = sentences.filter { it.folder == folder }

    fun file(label: String) = File(recDir, "$label.wav")

    fun isRecorded(label: String) = file(label).exists()

    fun skipped(): Set<String> = prefs.getStringSet("skipped", emptySet())?.toSet() ?: emptySet()

    fun setSkipped(label: String, value: Boolean) {
        val s = skipped().toMutableSet()
        if (value) s.add(label) else s.remove(label)
        prefs.edit().putStringSet("skipped", s).apply()
    }

    /** Saves the current take as the final recording for [label]. */
    fun saveTake(label: String): Boolean {
        if (!takeFile.exists()) return false
        val target = file(label)
        val tmp = File(recDir, "$label.wav.tmp")
        takeFile.copyTo(tmp, overwrite = true)
        if (target.exists()) target.delete()
        val ok = tmp.renameTo(target)
        takeFile.delete()
        setSkipped(label, false)
        return ok
    }

    /** Adds a new sentence pack (label TAB folder TAB text per line). Returns the number of sentences. */
    fun importPack(text: String): Int {
        val items = parse(text)
        if (items.isEmpty()) return 0
        File(packDir, "pack_${System.currentTimeMillis()}.tsv").writeText(text, Charsets.UTF_8)
        load()
        return items.size
    }

    companion object {
        private val LABEL_OK = Regex("^[A-Za-z0-9_\\-]+$")

        fun parse(text: String): List<Sentence> = text.lineSequence()
            .map { it.trimEnd('\r').removePrefix("\uFEFF") }
            .filter { it.isNotBlank() && !it.startsWith("#") }
            .mapNotNull { line ->
                val p = line.split('\t')
                if (p.size >= 3 && LABEL_OK.matches(p[0].trim()) && p[2].isNotBlank())
                    Sentence(p[0].trim(), p[1].trim(), p[2].trim())
                else null
            }
            .toList()
    }
}
