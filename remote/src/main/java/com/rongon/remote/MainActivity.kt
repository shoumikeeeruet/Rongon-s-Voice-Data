package com.rongon.remote

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.widget.Toast
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat

private val Blue = Color(0xFF3A7AFE)

class MainActivity : ComponentActivity() {
    private val askMic = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Link.init(this)
        val need = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (android.os.Build.VERSION.SDK_INT >= 33) need.add(Manifest.permission.POST_NOTIFICATIONS)
        val missing = need.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) askMic.launch(missing.toTypedArray())
        handleShare(intent)
        setContent {
            MaterialTheme {
                Surface(Modifier.fillMaxSize().systemBarsPadding().imePadding(), color = Color(0xFFF4F6FB)) {
                    val ctx = LocalContext.current
                    LaunchedEffect(Link.toast) {
                        Link.toast?.let { Toast.makeText(ctx, it, Toast.LENGTH_SHORT).show(); Link.toast = null }
                    }
                    if (Link.paired) HomeScreen() else PairScreen()
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShare(intent)
    }

    /** "Share → Rongon's Remote" from any app: links open on the PC, text goes to its clipboard, files are saved. */
    private fun handleShare(i: Intent?) {
        if (i == null || !Link.paired) return
        when (i.action) {
            Intent.ACTION_SEND -> {
                @Suppress("DEPRECATION")
                val uri = i.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
                val text = i.getStringExtra(Intent.EXTRA_TEXT)
                when {
                    uri != null -> Link.sendFile(uri)
                    !text.isNullOrBlank() -> Link.shareText(text.trim())
                }
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                @Suppress("DEPRECATION")
                i.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.forEach { Link.sendFile(it) }
            }
            else -> return
        }
        setIntent(Intent(this, MainActivity::class.java))
        if (!Link.connected) Link.reconnect()
    }

    override fun onStart() {
        super.onStart()
        if (Link.paired && !Link.connected) Link.reconnect()
    }
}

@Composable
fun PairScreen() {
    var manualHost by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var picked by remember { mutableStateOf<FoundPc?>(null) }
    LaunchedEffect(Unit) { Link.discover() }
    Column(Modifier.fillMaxSize().padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Rongon's Remote", fontSize = 26.sp, fontWeight = FontWeight.Bold)
        Text("Connect to Jarvis on your PC. The phone and PC must be on the same Wi-Fi, and the app must be running on the PC.")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (Link.searching) "Searching…" else "PCs found:", fontWeight = FontWeight.Bold)
            Spacer(Modifier.weight(1f))
            OutlinedButton(onClick = { Link.discover() }, enabled = !Link.searching) { Text("Search again") }
        }
        if (Link.found.isEmpty() && !Link.searching) Text("No PC found. Type the PC address from the PC's Phone tab below.", color = Color.Gray)
        Link.found.forEach { pc ->
            Card(Modifier.fillMaxWidth().clickable { picked = pc; manualHost = pc.host }) {
                Column(Modifier.padding(14.dp)) {
                    Text("💻 ${pc.name}", fontWeight = FontWeight.Bold)
                    Text(pc.host, color = Color.Gray, fontSize = 13.sp)
                    if (picked == pc) Text("Selected", color = Blue, fontSize = 13.sp)
                }
            }
        }
        OutlinedTextField(manualHost, { manualHost = it.trim(); picked = null }, label = { Text("PC address (e.g. 192.168.0.105)") },
            singleLine = true, modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
        OutlinedTextField(code, { if (it.length <= 6) code = it.filter(Char::isDigit) }, label = { Text("6-digit code from the PC's Phone tab") },
            singleLine = true, modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
        Button(onClick = { Link.connect(manualHost, picked?.port ?: 8765, code) },
            enabled = manualHost.isNotBlank() && code.length == 6, modifier = Modifier.fillMaxWidth()) { Text("Connect") }
        Text(Link.status, color = Color.Gray, fontSize = 13.sp)
        Link.error?.let { Text(it, color = Color(0xFFC62828)) }
    }
}

@Composable
fun HomeScreen() {
    var tab by remember { mutableStateOf(0) }
    var menu by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().background(Color.White).padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(10.dp).background(if (Link.connected) Color(0xFF2E7D32) else Color(0xFFC62828), CircleShape))
            Spacer(Modifier.size(8.dp))
            Column(Modifier.weight(1f)) {
                Text("Jarvis · ${Link.pcName.ifEmpty { "PC" }}", fontWeight = FontWeight.Bold)
                Text(if (Link.connected) Link.pcState else Link.status, fontSize = 12.sp, color = Color.Gray, maxLines = 1)
            }
            if (Link.connected && (Link.pcState.contains("Screen") || Link.pcState.contains("Thinking")))
                TextButton(onClick = { Link.stopTask() }) { Text("■ Stop", color = Color(0xFFC62828)) }
            TextButton(onClick = { menu = true }) { Text("⋮", fontSize = 22.sp) }
        }
        Link.error?.let { Text(it, color = Color(0xFFC62828), modifier = Modifier.padding(8.dp)) }
        Box(Modifier.weight(1f)) {
            when (tab) {
                0 -> ChatScreen()
                1 -> ControlScreen()
                else -> MemoryScreen()
            }
        }
        NavigationBar(containerColor = Color.White) {
            listOf("💬" to "Chat", "🎛" to "Control", "🧠" to "Memory").forEachIndexed { i, (icon, label) ->
                NavigationBarItem(selected = tab == i, onClick = { tab = i }, icon = { Text(icon, fontSize = 20.sp) },
                    label = { Text(label) })
            }
        }
    }
    Link.ask?.let { q ->
        AlertDialog(onDismissRequest = {}, title = { Text("Jarvis asks") }, text = { Text(q) },
            confirmButton = { Button(onClick = { Link.answer(true) }) { Text("Yes") } },
            dismissButton = { OutlinedButton(onClick = { Link.answer(false) }) { Text("Cancel") } })
    }
    if (menu) {
        AlertDialog(onDismissRequest = { menu = false }, title = { Text("Connection") },
            text = { Text("${Link.status}\n\nUnpair removes this PC from the phone. You will need a new code from the PC's Phone tab.") },
            confirmButton = { Button(onClick = { menu = false; Link.reconnect() }) { Text("Reconnect") } },
            dismissButton = { OutlinedButton(onClick = { menu = false; Link.unpair() }) { Text("Unpair") } })
    }
}

@Composable
fun ChatScreen() {
    var mode by remember { mutableStateOf("command") }
    var input by remember { mutableStateOf("") }
    val list = rememberLazyListState()
    val view = LocalView.current
    LaunchedEffect(Link.chat.size) { if (Link.chat.isNotEmpty()) list.animateScrollToItem(Link.chat.size - 1) }
    DisposableEffect(Mic.recording) {  // keep the screen on while the mic is open
        view.keepScreenOn = Mic.recording
        onDispose { view.keepScreenOn = false }
    }

    Column(Modifier.fillMaxSize()) {
        LazyColumn(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 10.dp), state = list,
            verticalArrangement = Arrangement.spacedBy(6.dp)) {
            item { Spacer(Modifier.height(6.dp)) }
            items(Link.chat) { Bubble(it) }
            item { Spacer(Modifier.height(6.dp)) }
        }

        // always listening for "Jarvis"
        val ctx = LocalContext.current
        Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            FilterChip(selected = ListenService.running, enabled = Link.connected || ListenService.running, onClick = {
                if (ListenService.running) ListenService.stop(ctx) else ListenService.start(ctx)
            }, label = { Text(if (ListenService.running) "👂 Always listening — say “Jarvis”" else "👂 Always listen (say “Jarvis”)", fontSize = 13.sp) })
        }
        // where replies play
        Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp), horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text("🔊 Replies:", fontSize = 13.sp, color = Color.Gray)
            listOf("pc" to "PC", "phone" to "Phone", "both" to "Both").forEach { (m, label) ->
                FilterChip(selected = Link.speakMode == m, onClick = { Link.setSpeak(m) }, label = { Text(label, fontSize = 12.sp) })
            }
        }
        // mode chips
        Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("command" to "🤖 Jarvis", "dictate_bn" to "⌨ Type Bangla", "dictate_en" to "⌨ Type English").forEach { (m, label) ->
                FilterChip(selected = mode == m, onClick = { if (!Mic.recording) mode = m }, label = { Text(label, fontSize = 13.sp) })
            }
        }
        // input row
        Row(Modifier.fillMaxWidth().background(Color.White).padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(input, { input = it }, placeholder = { Text("Type a command…") }, singleLine = true,
                modifier = Modifier.weight(1f))
            Spacer(Modifier.size(6.dp))
            if (input.isNotBlank()) {
                Button(onClick = { Link.sendText(input.trim()); input = "" }, enabled = Link.connected) { Text("Send") }
            } else {
                val ring = 64.dp + (Mic.level * 18).dp
                Box(Modifier.size(82.dp), contentAlignment = Alignment.Center) {
                    if (Mic.recording) Box(Modifier.size(ring).background(Blue.copy(alpha = 0.25f), CircleShape))
                    Box(Modifier.size(64.dp).background(if (!Link.connected) Color.Gray else if (Mic.recording) Color(0xFFE53935) else Blue, CircleShape)
                        .clickable(enabled = Link.connected) { Mic.toggle(mode) }, contentAlignment = Alignment.Center) {
                        Text(if (Mic.recording) "■" else "🎙", fontSize = 26.sp, color = Color.White)
                    }
                }
            }
        }
    }

}

@Composable
fun Bubble(c: ChatItem) {
    when (c.who) {
        "action" -> Text("⚙ ${c.text}  ${c.time}", fontSize = 12.sp, color = Color(0xFF5A6475),
            modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp))
        "you" -> Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.End) {
            Text(c.text, color = Color.White, modifier = Modifier.widthIn(max = 300.dp)
                .background(Blue, RoundedCornerShape(14.dp)).padding(10.dp))
            Text("You · ${c.time}${if (c.meta.isNotEmpty()) " · " + c.meta else ""}", fontSize = 11.sp, color = Color.Gray)
        }
        else -> Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.Start) {
            Text(c.text, color = Color(0xFF1F2430), modifier = Modifier.widthIn(max = 300.dp)
                .background(Color.White, RoundedCornerShape(14.dp)).padding(10.dp))
            Text("Jarvis · ${c.time}", fontSize = 11.sp, color = Color.Gray)
        }
    }
}
