package com.rongon.voicerecorder

import android.Manifest
import android.content.pm.PackageManager
import android.media.MediaPlayer
import android.os.Bundle
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

class MainActivity : ComponentActivity() {
    private lateinit var repo: Repo
    private lateinit var recorder: WavRecorder

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        repo = Repo(this).also { it.load() }
        recorder = WavRecorder(this)
        setContent {
            MaterialTheme(colorScheme = lightColorScheme(primary = Color(0xFF1565C0), secondary = Color(0xFF2E7D32))) {
                Surface(Modifier.fillMaxSize()) {
                    Box(Modifier.safeDrawingPadding()) { App(repo, recorder) }
                }
            }
        }
    }

    override fun onStop() {
        super.onStop()
        // Never keep the mic running in the background.
        if (recorder.running) try { recorder.stop(null) } catch (_: Exception) {}
    }
}

private sealed class Screen {
    data object Home : Screen()
    data class Folder(val name: String) : Screen()
    data class Record(val folder: String, val index: Int, val training: Boolean) : Screen()
}

private enum class Phase { Idle, Recording, Review }

/** Simple audio player that plays one file at a time. */
private class Player {
    private var mp: MediaPlayer? = null
    fun play(f: File, onDone: () -> Unit = {}) {
        stop()
        if (!f.exists()) return
        mp = MediaPlayer().apply {
            setDataSource(f.absolutePath)
            setOnCompletionListener { onDone(); stop() }
            prepare()
            start()
        }
    }
    fun stop() {
        mp?.let { try { it.stop() } catch (_: Exception) {}; it.release() }
        mp = null
    }
}

@Composable
private fun App(repo: Repo, recorder: WavRecorder) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var screen by remember { mutableStateOf<Screen>(Screen.Home) }
    var version by remember { mutableIntStateOf(0) }
    var pendingExport by remember { mutableStateOf<String?>(null) } // folder name, or "" for all
    var busy by remember { mutableStateOf<String?>(null) }

    fun toast(msg: String) = Toast.makeText(ctx, msg, Toast.LENGTH_LONG).show()

    val exportLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/zip")) { uri ->
        val scopeName = pendingExport
        pendingExport = null
        if (uri == null || scopeName == null) return@rememberLauncherForActivityResult
        busy = "Exporting… please wait"
        scope.launch {
            val msg = withContext(Dispatchers.IO) {
                try {
                    val items = if (scopeName.isEmpty()) repo.sentences else repo.inFolder(scopeName)
                    val n = ctx.contentResolver.openOutputStream(uri)?.use { Exporter.export(it, items, repo) } ?: -1
                    if (n >= 0) "Exported $n recordings" else "Could not open the file"
                } catch (e: Exception) { "Export failed: ${e.message}" }
            }
            busy = null
            toast(msg)
        }
    }

    val importLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            val msg = withContext(Dispatchers.IO) {
                try {
                    val text = ctx.contentResolver.openInputStream(uri)?.use { it.readBytes().toString(Charsets.UTF_8) } ?: ""
                    val n = repo.importPack(text)
                    if (n > 0) "Added $n sentences" else "No valid sentences found. Format: label TAB folder TAB text"
                } catch (e: Exception) { "Import failed: ${e.message}" }
            }
            version++
            toast(msg)
        }
    }

    var afterPermission by remember { mutableStateOf<(() -> Unit)?>(null) }
    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (ok) afterPermission?.invoke() else toast("Microphone permission is needed to record")
        afterPermission = null
    }
    val withMic: (() -> Unit) -> Unit = { action ->
        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) action()
        else { afterPermission = action; permLauncher.launch(Manifest.permission.RECORD_AUDIO) }
    }

    fun startExport(folder: String) {
        pendingExport = folder
        val name = if (folder.isEmpty()) "voice_dataset_all.zip"
        else "voice_dataset_" + folder.replace(Regex("[^A-Za-z0-9]+"), "_").trim('_') + ".zip"
        exportLauncher.launch(name)
    }

    BackHandler(enabled = screen !is Screen.Home) {
        screen = when (val s = screen) {
            is Screen.Record -> Screen.Folder(s.folder)
            else -> Screen.Home
        }
        version++
    }

    Column(Modifier.fillMaxSize()) {
        busy?.let {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(it, Modifier.padding(8.dp))
        }
        when (val s = screen) {
            is Screen.Home -> HomeScreen(
                repo, version,
                onOpen = { screen = Screen.Folder(it) },
                onImport = { importLauncher.launch(arrayOf("text/*", "text/tab-separated-values", "application/octet-stream", "*/*")) },
                onExportAll = { startExport("") },
            )
            is Screen.Folder -> FolderScreen(
                repo, s.name, version,
                onBack = { screen = Screen.Home; version++ },
                onRecord = { idx, training -> screen = Screen.Record(s.name, idx, training) },
                onExport = { startExport(s.name) },
            )
            is Screen.Record -> RecordScreen(
                repo, recorder, s.folder, s.index, s.training, version, withMic,
                onGo = { idx -> screen = s.copy(index = idx) },
                onChanged = { version++ },
                onBack = { screen = Screen.Folder(s.folder); version++ },
            )
        }
    }
}

@Composable
private fun HomeScreen(repo: Repo, version: Int, onOpen: (String) -> Unit, onImport: () -> Unit, onExportAll: () -> Unit) {
    val skipped = remember(version) { repo.skipped() }
    val total = repo.sentences.size
    val done = remember(version) { repo.sentences.count { repo.isRecorded(it.label) } }
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Text("Voice Dataset Recorder", fontSize = 24.sp, fontWeight = FontWeight.Bold)
        Text("Recorded $done of $total sentences", color = Color.Gray)
        Spacer(Modifier.height(4.dp))
        LinearProgressIndicator(progress = { if (total == 0) 0f else done.toFloat() / total }, modifier = Modifier.fillMaxWidth())
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onImport) { Text("Import sentence pack") }
            Button(onClick = onExportAll) { Text("Export all") }
        }
        Spacer(Modifier.height(12.dp))
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(repo.folders) { folder ->
                val list = repo.inFolder(folder)
                val d = list.count { repo.isRecorded(it.label) }
                val sk = list.count { it.label in skipped && !repo.isRecorded(it.label) }
                Card(Modifier.fillMaxWidth().clickable { onOpen(folder) }) {
                    Column(Modifier.padding(14.dp)) {
                        Text("📁 $folder", fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                        Text("$d / ${list.size} recorded" + if (sk > 0) "  •  $sk skipped" else "", color = Color.Gray)
                        Spacer(Modifier.height(6.dp))
                        LinearProgressIndicator(progress = { if (list.isEmpty()) 0f else d.toFloat() / list.size }, modifier = Modifier.fillMaxWidth())
                    }
                }
            }
        }
    }
}

@Composable
private fun FolderScreen(
    repo: Repo, folder: String, version: Int,
    onBack: () -> Unit, onRecord: (Int, Boolean) -> Unit, onExport: () -> Unit,
) {
    val list = remember(folder, version) { repo.inFolder(folder) }
    val skipped = remember(version) { repo.skipped() }
    var query by remember { mutableStateOf("") }
    val done = list.count { repo.isRecorded(it.label) }
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBack) { Text("◀ Back") }
            Text(folder, fontSize = 20.sp, fontWeight = FontWeight.Bold)
        }
        Text("$done / ${list.size} recorded", color = Color.Gray)
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = {
                val first = list.indexOfFirst { !repo.isRecorded(it.label) && it.label !in skipped }
                    .takeIf { it >= 0 } ?: list.indexOfFirst { !repo.isRecorded(it.label) }.takeIf { it >= 0 } ?: 0
                onRecord(first, true)
            }) { Text(if (done == 0) "▶ Start training" else "▶ Continue") }
            OutlinedButton(onClick = onExport) { Text("Export folder") }
        }
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(
            value = query, onValueChange = { query = it },
            label = { Text("Search by label or word") }, singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(8.dp))
        val shown = list.withIndex().filter {
            query.isBlank() || it.value.label.contains(query, true) || it.value.text.contains(query, true)
        }
        LazyColumn {
            items(shown, key = { it.value.label }) { (idx, s) ->
                val status = when {
                    repo.isRecorded(s.label) -> "✅"
                    s.label in skipped -> "⏭"
                    else -> "⏳"
                }
                Column(Modifier.fillMaxWidth().clickable { onRecord(idx, false) }.padding(vertical = 10.dp)) {
                    Text("$status  ${s.label}", fontSize = 13.sp, color = Color.Gray)
                    Text(s.text, fontSize = 17.sp)
                }
                HorizontalDivider()
            }
        }
    }
}

@Composable
private fun RecordScreen(
    repo: Repo, recorder: WavRecorder, folder: String, index: Int, training: Boolean, version: Int,
    withMic: (() -> Unit) -> Unit,
    onGo: (Int) -> Unit, onChanged: () -> Unit, onBack: () -> Unit,
) {
    val ctx = LocalContext.current
    val list = remember(folder, version) { repo.inFolder(folder) }
    if (list.isEmpty()) {
        Column(Modifier.padding(16.dp)) {
            Text("This folder has no sentences.")
            TextButton(onClick = onBack) { Text("◀ Back") }
        }
        return
    }
    val i = index.coerceIn(0, list.size - 1)
    val s = list[i]

    var phase by remember(s.label) { mutableStateOf(Phase.Idle) }
    var result by remember(s.label) { mutableStateOf<WavRecorder.Result?>(null) }
    var level by remember { mutableFloatStateOf(0f) }
    var elapsed by remember { mutableLongStateOf(0L) }
    var playing by remember(s.label) { mutableStateOf(false) }
    val recorded = remember(s.label, version) { repo.isRecorded(s.label) }
    val player = remember { Player() }

    fun toast(m: String) = Toast.makeText(ctx, m, Toast.LENGTH_SHORT).show()

    DisposableEffect(s.label) {
        onDispose {
            player.stop()
            if (recorder.running) try { recorder.stop(null) } catch (_: Exception) {}
            repo.takeFile.delete()
        }
    }

    LaunchedEffect(phase) {
        if (phase == Phase.Recording) {
            val t0 = System.currentTimeMillis()
            while (phase == Phase.Recording) {
                level = recorder.level
                elapsed = System.currentTimeMillis() - t0
                delay(50)
            }
            level = 0f
        }
    }

    fun nextIndex(): Int? {
        if (training) {
            val sk = repo.skipped()
            val after = (i + 1 until list.size).firstOrNull { !repo.isRecorded(list[it].label) && list[it].label !in sk }
            if (after != null) return after
            val before = (0 until i).firstOrNull { !repo.isRecorded(list[it].label) && list[it].label !in sk }
            return before
        }
        return if (i + 1 < list.size) i + 1 else null
    }

    fun goNext() {
        val n = nextIndex()
        if (n == null) { toast("Folder finished! 🎉"); onBack() } else onGo(n)
    }

    fun startRec() = withMic {
        try {
            player.stop(); playing = false
            repo.takeFile.delete()
            recorder.start(repo.tempRaw)
            phase = Phase.Recording
        } catch (e: Exception) { toast(e.message ?: "Cannot start recording") }
    }

    fun stopRec() {
        try {
            result = recorder.stop(repo.takeFile)
            phase = Phase.Review
        } catch (e: Exception) { phase = Phase.Idle; toast(e.message ?: "Recording failed") }
    }

    Column(Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState())) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBack, enabled = phase != Phase.Recording) { Text("◀ List") }
            Text("${i + 1} / ${list.size}   •   ${s.label}", color = Color.Gray)
        }
        val status = when {
            recorded -> "✅ Saved recording exists"
            s.label in repo.skipped() -> "⏭ Skipped earlier"
            else -> "⏳ Not recorded yet"
        }
        Text(status, color = Color.Gray, fontSize = 13.sp)
        Spacer(Modifier.height(24.dp))
        Text(
            s.text, fontSize = 28.sp, lineHeight = 40.sp, fontWeight = FontWeight.Medium,
            textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(28.dp))

        // Live mic level
        LinearProgressIndicator(
            progress = { level.coerceIn(0f, 1f) },
            modifier = Modifier.fillMaxWidth().height(10.dp),
            color = when { level > 0.97f -> Color.Red; level > 0.6f -> Color(0xFFF9A825); else -> Color(0xFF2E7D32) },
        )
        Text(
            if (phase == Phase.Recording) "● Recording  %.1f s".format(elapsed / 1000.0) else " ",
            color = Color.Red, modifier = Modifier.padding(top = 4.dp),
        )
        Spacer(Modifier.height(16.dp))

        when (phase) {
            Phase.Idle -> {
                Button(
                    onClick = { startRec() },
                    shape = CircleShape,
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFC62828)),
                    modifier = Modifier.align(Alignment.CenterHorizontally).size(120.dp),
                ) { Text(if (recorded) "● Re-\nrecord" else "●\nRecord", textAlign = TextAlign.Center, fontSize = 18.sp) }
                Spacer(Modifier.height(16.dp))
                if (recorded) {
                    OutlinedButton(
                        onClick = {
                            if (playing) { player.stop(); playing = false }
                            else { playing = true; player.play(repo.file(s.label)) { playing = false } }
                        },
                        modifier = Modifier.fillMaxWidth(),
                    ) { Text(if (playing) "■ Stop playing" else "▶ Play saved recording") }
                }
            }
            Phase.Recording -> {
                Button(
                    onClick = { stopRec() },
                    shape = CircleShape,
                    colors = ButtonDefaults.buttonColors(containerColor = Color.Black),
                    modifier = Modifier.align(Alignment.CenterHorizontally).size(120.dp),
                ) { Text("■\nStop", textAlign = TextAlign.Center, fontSize = 18.sp) }
            }
            Phase.Review -> {
                result?.let { r -> Warnings(r) }
                Spacer(Modifier.height(8.dp))
                OutlinedButton(
                    onClick = {
                        if (playing) { player.stop(); playing = false }
                        else { playing = true; player.play(repo.takeFile) { playing = false } }
                    },
                    modifier = Modifier.fillMaxWidth(),
                ) { Text(if (playing) "■ Stop playing" else "▶ Play this take") }
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    Button(
                        onClick = {
                            player.stop(); playing = false
                            if (repo.saveTake(s.label)) { onChanged(); goNext() } else toast("Could not save")
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2E7D32)),
                        modifier = Modifier.weight(1f).height(56.dp),
                    ) { Text("✅ Save", fontSize = 17.sp) }
                    OutlinedButton(
                        onClick = { player.stop(); playing = false; repo.takeFile.delete(); result = null; startRec() },
                        modifier = Modifier.weight(1f).height(56.dp),
                    ) { Text("🔁 Record again", fontSize = 15.sp) }
                }
                if (recorded) Text(
                    "Your old recording stays until you press Save.",
                    color = Color.Gray, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp),
                )
            }
        }

        Spacer(Modifier.height(24.dp))
        Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            TextButton(onClick = { if (i > 0) onGo(i - 1) }, enabled = phase != Phase.Recording && i > 0) { Text("◀ Previous") }
            if (!recorded) TextButton(
                onClick = { repo.setSkipped(s.label, true); onChanged(); goNext() },
                enabled = phase != Phase.Recording,
            ) { Text("Skip ⏭") }
            TextButton(onClick = { if (i + 1 < list.size) onGo(i + 1) }, enabled = phase != Phase.Recording && i + 1 < list.size) { Text("Next ▶") }
        }
    }
}

@Composable
private fun Warnings(r: WavRecorder.Result) {
    val warnings = buildList {
        if (r.seconds < 1.0) add("⚠ Too short. Did the whole sentence get recorded?")
        if (r.seconds > 15.0) add("⚠ Longer than 15 seconds. Try reading a little faster.")
        if (r.clippedSamples > 20) add("⚠ Too loud (clipping). Hold the phone a bit farther away.")
        if (r.rmsDb < -38.0) add("⚠ Too quiet. Speak a little louder or closer.")
        if (r.noiseDb > -45.0) add("⚠ Background noise at the start. Wait a moment before speaking, or find a quieter place.")
    }
    Text("Length: %.1f s   •   Level: %.0f dB   •   Noise: %.0f dB".format(r.seconds, r.rmsDb, r.noiseDb), color = Color.Gray, fontSize = 13.sp)
    if (warnings.isEmpty()) Text("👍 Sounds good", color = Color(0xFF2E7D32))
    warnings.forEach { Text(it, color = Color(0xFFC62828)) }
}
