package com.rongon.remote

import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.graphics.BitmapFactory
import android.os.Build
import android.provider.MediaStore
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
private fun Section(title: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, fontWeight = FontWeight.Bold)
            content()
        }
    }
}

@Composable
private fun UsageBar(label: String, value: Int?, max: Int = 100, unit: String = "%") {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.padding(end = 8.dp), fontSize = 13.sp)
        LinearProgressIndicator(progress = { ((value ?: 0).toFloat() / max).coerceIn(0f, 1f) }, modifier = Modifier.weight(1f))
        Text(if (value == null) " —" else " $value$unit", fontSize = 13.sp)
    }
}

@Composable
fun ControlScreen() {
    val ctx = LocalContext.current
    var confirm by remember { mutableStateOf<Pair<String, String>?>(null) }
    var text by remember { mutableStateOf("") }
    var vol by remember { mutableFloatStateOf(Link.volume.coerceAtLeast(0).toFloat()) }
    LaunchedEffect(Link.volume) { if (Link.volume >= 0) vol = Link.volume.toFloat() }
    LaunchedEffect(Link.connected) { if (Link.connected) Link.action("volume_get") }
    val pickFile = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri -> uri?.let { Link.sendFile(it) } }
    val on = Link.connected

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(10.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Section("PC usage") {
            val u = Link.usage
            Text("Jarvis app", fontSize = 12.sp, color = Color.Gray)
            UsageBar("CPU", u["cpu"]); UsageBar("GPU", u["gpu"]); UsageBar("NPU", u["npu"])
            UsageBar("RAM", u["ram"], max = 4096, unit = " MB")
            Text("Whole PC", fontSize = 12.sp, color = Color.Gray)
            UsageBar("CPU", u["sys_cpu"]); UsageBar("RAM", u["sys_ram"])
        }
        Section("Volume") {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Slider(value = vol, onValueChange = { vol = it }, onValueChangeFinished = { Link.action("volume_set", vol.toInt()) },
                    valueRange = 0f..100f, enabled = on, modifier = Modifier.weight(1f))
                Text(" ${vol.toInt()}%")
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedButton(onClick = { Link.action("mute", !Link.muted) }, enabled = on) { Text(if (Link.muted) "🔇 Unmute" else "🔈 Mute") }
                OutlinedButton(onClick = { Link.action("prev") }, enabled = on) { Text("⏮") }
                OutlinedButton(onClick = { Link.action("playpause") }, enabled = on) { Text("⏯") }
                OutlinedButton(onClick = { Link.action("next") }, enabled = on) { Text("⏭") }
            }
        }
        Section("Power") {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(onClick = { Link.action("lock") }, enabled = on) { Text("🔒 Lock") }
                OutlinedButton(onClick = { confirm = "sleep" to "Put the PC to sleep?" }, enabled = on) { Text("🌙 Sleep") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedButton(onClick = { confirm = "shutdown" to "Shut down the PC? It turns off after 30 seconds." }, enabled = on) { Text("⏻ Shut down") }
                OutlinedButton(onClick = { Link.action("cancel_shutdown") }, enabled = on) { Text("Cancel shutdown") }
            }
        }
        Section("Screen") {
            Button(onClick = { Link.action("screenshot") }, enabled = on && !Link.waitingShot) {
                Text(if (Link.waitingShot) "Taking screenshot…" else "📸 Show PC screen")
            }
        }
        Section("Share with PC") {
            Text("Tip: in any app, tap Share → Rongon's Remote to send a link, text or file to the PC.", fontSize = 12.sp, color = Color.Gray)
            OutlinedTextField(text, { text = it }, label = { Text("Text or link") }, modifier = Modifier.fillMaxWidth())
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(onClick = { Link.shareText(text.trim()); text = "" }, enabled = on && text.isNotBlank()) { Text("Send") }
                OutlinedButton(onClick = { Link.shareText(text.trim(), "clipboard"); text = "" }, enabled = on && text.isNotBlank()) { Text("To PC clipboard") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedButton(onClick = {
                    val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    val t = cm.primaryClip?.getItemAt(0)?.coerceToText(ctx)?.toString().orEmpty()
                    if (t.isBlank()) Link.toast = "Phone clipboard is empty" else Link.shareText(t, "clipboard")
                }, enabled = on) { Text("Phone clipboard → PC") }
                OutlinedButton(onClick = { Link.getPcClipboard() }, enabled = on) { Text("PC clipboard → phone") }
            }
            Button(onClick = { pickFile.launch(arrayOf("*/*")) }, enabled = on && Link.sending == null) {
                Text(Link.sending?.let { "Sending $it…" } ?: "📁 Send a file to PC")
            }
            Text("Files are saved in Downloads\\Rongon's Remote on the PC.", fontSize = 12.sp, color = Color.Gray)
        }
    }

    confirm?.let { (action, q) ->
        AlertDialog(onDismissRequest = { confirm = null }, title = { Text("Are you sure?") }, text = { Text(q) },
            confirmButton = { Button(onClick = { Link.action(action); confirm = null }) { Text("Yes") } },
            dismissButton = { OutlinedButton(onClick = { confirm = null }) { Text("Cancel") } })
    }
    Link.screenshot?.let { bytes ->
        val bmp = remember(bytes) { BitmapFactory.decodeByteArray(bytes, 0, bytes.size) }
        AlertDialog(onDismissRequest = { Link.screenshot = null }, title = { Text("PC screen") },
            text = { if (bmp != null) Image(bmp.asImageBitmap(), null, Modifier.fillMaxWidth(), contentScale = ContentScale.FillWidth) },
            confirmButton = { Button(onClick = { saveImage(ctx, bytes); Link.screenshot = null }) { Text("Save") } },
            dismissButton = { OutlinedButton(onClick = { Link.screenshot = null }) { Text("Close") } })
    }
}

private fun saveImage(ctx: Context, bytes: ByteArray) {
    if (Build.VERSION.SDK_INT < 29) {
        Link.toast = "Saving needs Android 10 or newer"
        return
    }
    runCatching {
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "PC screen ${System.currentTimeMillis()}.jpg")
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
            put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/Rongon's Remote")
        }
        val uri = ctx.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)!!
        ctx.contentResolver.openOutputStream(uri)!!.use { it.write(bytes) }
        Link.toast = "Saved to Pictures/Rongon's Remote"
    }.onFailure { Link.toast = "Save failed: ${it.message}" }
}

private val TYPES = listOf("link", "folder", "file", "text", "contact")

@Composable
fun MemoryScreen() {
    var editing by remember { mutableStateOf<Int?>(null) } // index, or -1 for new
    LaunchedEffect(Link.connected) { if (Link.connected) Link.loadMemory() }
    Column(Modifier.fillMaxSize().padding(10.dp)) {
        Text("Things Jarvis knows by name: links, folders, files, texts and WhatsApp contacts. " +
            "Edit here, then tap Save to PC.", fontSize = 13.sp, color = Color.Gray)
        Spacer(Modifier.height(8.dp))
        if (!Link.connected) Text("Connect to the PC to edit Memory.")
        else if (!Link.memoryLoaded) Text("Loading…")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            itemsIndexed(Link.memory) { i, m ->
                Column(Modifier.fillMaxWidth().background(Color.White, RoundedCornerShape(10.dp)).clickable { editing = i }.padding(12.dp)) {
                    Text("${m.name}  ·  ${m.type}", fontWeight = FontWeight.Bold)
                    if (m.aliases.isNotBlank()) Text("Also: ${m.aliases}", fontSize = 12.sp, color = Color.Gray)
                    Text(m.value, fontSize = 13.sp, maxLines = 2)
                }
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { editing = -1 }, enabled = Link.memoryLoaded) { Text("+ Add") }
            OutlinedButton(onClick = { Link.loadMemory() }, enabled = Link.connected) { Text("Reload") }
            Spacer(Modifier.weight(1f))
            Button(onClick = { Link.saveMemory() }, enabled = Link.connected && Link.memoryLoaded) { Text("Save to PC") }
        }
    }
    editing?.let { idx ->
        val start = if (idx >= 0) Link.memory[idx] else MemItem("", "", "link", "")
        var name by remember(idx) { mutableStateOf(start.name) }
        var aliases by remember(idx) { mutableStateOf(start.aliases) }
        var type by remember(idx) { mutableStateOf(start.type) }
        var value by remember(idx) { mutableStateOf(start.value) }
        AlertDialog(onDismissRequest = { editing = null }, title = { Text(if (idx >= 0) "Edit item" else "New item") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(name, { name = it }, label = { Text("Name (what you say)") }, singleLine = true)
                    OutlinedTextField(aliases, { aliases = it }, label = { Text("Other names (comma)") }, singleLine = true)
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        TYPES.take(3).forEach { t -> FilterChip(selected = type == t, onClick = { type = t }, label = { Text(t, fontSize = 12.sp) }) }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        TYPES.drop(3).forEach { t -> FilterChip(selected = type == t, onClick = { type = t }, label = { Text(t, fontSize = 12.sp) }) }
                    }
                    OutlinedTextField(value, { value = it }, label = {
                        Text(when (type) { "contact" -> "WhatsApp number (8801…)"; "folder", "file" -> "Path on PC"; "link" -> "Link"; else -> "Text" })
                    })
                }
            },
            confirmButton = {
                Button(onClick = {
                    val item = MemItem(name.trim(), aliases.trim(), type, value.trim())
                    if (item.name.isNotEmpty()) { if (idx >= 0) Link.memory[idx] = item else Link.memory.add(item) }
                    editing = null
                }) { Text("OK") }
            },
            dismissButton = {
                Row {
                    if (idx >= 0) TextButton(onClick = { Link.memory.removeAt(idx); editing = null }) { Text("Delete", color = Color(0xFFC62828)) }
                    OutlinedButton(onClick = { editing = null }) { Text("Cancel") }
                }
            })
    }
}
