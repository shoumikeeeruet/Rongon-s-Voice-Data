package com.rongon.remote

import android.content.Context
import android.content.SharedPreferences
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.SocketTimeoutException
import java.util.concurrent.TimeUnit

data class ChatItem(val time: String, val who: String, val text: String, val meta: String)
data class FoundPc(val name: String, val host: String, val port: Int)
data class MemItem(val name: String, val aliases: String, val type: String, val value: String)

/** Connection to Rongon's Personal Assistant on the PC (same Wi-Fi). */
object Link {
    val chat = mutableStateListOf<ChatItem>()
    val found = mutableStateListOf<FoundPc>()
    var connected by mutableStateOf(false)
    var status by mutableStateOf("Not connected")
    var pcState by mutableStateOf("")
    var pcName by mutableStateOf("")
    var ask by mutableStateOf<String?>(null)
    var paired by mutableStateOf(false)
    var searching by mutableStateOf(false)
    var error by mutableStateOf<String?>(null)
    var toast by mutableStateOf<String?>(null)
    var volume by mutableStateOf(-1)
    var muted by mutableStateOf(false)
    var usage by mutableStateOf<Map<String, Int?>>(emptyMap())
    var screenshot by mutableStateOf<ByteArray?>(null)
    var waitingShot by mutableStateOf(false)
    var speakMode by mutableStateOf("pc")      // where Jarvis's replies play: pc / phone / both
    val memory = mutableStateListOf<MemItem>()
    var memoryLoaded by mutableStateOf(false)
    var sending by mutableStateOf<String?>(null) // file being sent
    private val pending = ArrayList<() -> Unit>() // shares waiting for the connection
    @Volatile var streamAnnounced = false            // PC knows the always-on mic stream is running

    private lateinit var prefs: SharedPreferences
    private lateinit var appContext: Context
    private val main = Handler(Looper.getMainLooper())
    private val client = OkHttpClient.Builder()
        .pingInterval(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .connectTimeout(5, TimeUnit.SECONDS)
        .build()
    private var ws: WebSocket? = null
    private var wantConnected = false
    private var generation = 0

    fun init(ctx: Context) {
        if (::prefs.isInitialized) return
        appContext = ctx.applicationContext
        prefs = ctx.getSharedPreferences("link", Context.MODE_PRIVATE)
        paired = prefs.getString("token", null) != null
        speakMode = prefs.getString("speak", "pc") ?: "pc"
        pcName = prefs.getString("pcName", "") ?: ""
    }

    private fun ui(block: () -> Unit) { main.post { block() } }

    // ---------------- discovery
    fun discover() {
        if (searching) return
        searching = true
        found.clear()
        Thread {
            val wifi = appContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            val lock = wifi.createMulticastLock("rpa-discovery").apply { setReferenceCounted(false) }
            try {
                lock.acquire()
                DatagramSocket().use { sock ->
                    sock.broadcast = true
                    sock.soTimeout = 700
                    val msg = "RPA_DISCOVER".toByteArray()
                    val targets = mutableListOf(InetAddress.getByName("255.255.255.255"))
                    subnetBroadcast(wifi)?.let { targets.add(it) }
                    val end = System.currentTimeMillis() + 3000
                    var lastSend = 0L
                    while (System.currentTimeMillis() < end) {
                        if (System.currentTimeMillis() - lastSend > 900) {
                            for (t in targets) runCatching { sock.send(DatagramPacket(msg, msg.size, t, 8766)) }
                            lastSend = System.currentTimeMillis()
                        }
                        val buf = ByteArray(1024)
                        val p = DatagramPacket(buf, buf.size)
                        try {
                            sock.receive(p)
                            val j = JSONObject(String(p.data, 0, p.length))
                            if (j.optString("app") == "RPA") {
                                val pc = FoundPc(j.optString("name", "PC"), p.address.hostAddress ?: "", j.optInt("port", 8765))
                                ui { if (found.none { it.host == pc.host }) found.add(pc) }
                            }
                        } catch (_: SocketTimeoutException) {
                        }
                    }
                }
            } catch (e: Exception) {
                ui { error = "Search failed: ${e.message}" }
            } finally {
                runCatching { lock.release() }
                ui { searching = false }
            }
        }.start()
    }

    @Suppress("DEPRECATION")
    private fun subnetBroadcast(wifi: WifiManager): InetAddress? = runCatching {
        val d = wifi.dhcpInfo ?: return null
        if (d.ipAddress == 0) return null
        val b = (d.ipAddress and d.netmask) or d.netmask.inv()
        val bytes = ByteArray(4) { k -> (b shr (k * 8) and 0xFF).toByte() }
        InetAddress.getByAddress(bytes)
    }.getOrNull()

    // ---------------- connection
    /** code = 6-digit pairing code (first time). null = use the saved token. */
    fun connect(host: String, port: Int, code: String?) {
        prefs.edit().putString("host", host).putInt("port", port).apply()
        wantConnected = true
        open(code)
    }

    fun reconnect() {
        if (prefs.getString("token", null) == null) return
        wantConnected = true
        open(null)
    }

    fun disconnect() {
        wantConnected = false
        ws?.close(1000, "bye")
        ws = null
    }

    fun unpair() {
        disconnect()
        prefs.edit().remove("token").remove("pcName").apply()
        paired = false
        connected = false
        chat.clear()
        status = "Not connected"
    }

    private fun open(code: String?) {
        val host = prefs.getString("host", null) ?: return
        val port = prefs.getInt("port", 8765)
        ws?.cancel()
        val gen = ++generation
        status = "Connecting to $host…"
        error = null
        val req = Request.Builder().url("ws://$host:$port/").build()
        ws = client.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val hello = JSONObject().put("type", "hello").put("device", "${Build.MANUFACTURER} ${Build.MODEL}")
                val token = prefs.getString("token", null)
                if (code != null) hello.put("code", code) else if (token != null) hello.put("token", token)
                webSocket.send(hello.toString())
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val j = runCatching { JSONObject(text) }.getOrNull() ?: return
                ui { handle(j) }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = lost(gen, null)
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = lost(gen, t.message)
        })
    }

    private fun lost(gen: Int, why: String?) {
        ui {
            if (gen != generation) return@ui
            connected = false
            status = if (why != null) "Disconnected ($why)" else "Disconnected"
            if (wantConnected && paired) {
                status += " — retrying…"
                main.postDelayed({ if (wantConnected && gen == generation && !connected) open(null) }, 3000)
            }
        }
    }

    private fun handle(j: JSONObject) {
        when (j.optString("type")) {
            "welcome" -> {
                prefs.edit().putString("token", j.getString("token")).putString("pcName", j.optString("pc")).apply()
                paired = true
                connected = true
                pcName = j.optString("pc")
                status = "Connected to $pcName"
                streamAnnounced = false
                sendPrefs()
                val todo = ArrayList(pending)
                pending.clear()
                todo.forEach { it() }
            }
            "denied" -> {
                wantConnected = false
                error = j.optString("reason", "Not allowed")
                if (prefs.getString("token", null) != null && error?.contains("code") == true) {
                    // token no longer valid on the PC (unpaired there)
                    prefs.edit().remove("token").apply()
                    paired = false
                }
                status = "Not connected"
            }
            "history" -> {
                chat.clear()
                val arr = j.getJSONArray("items")
                for (i in 0 until arr.length()) chat.add(item(arr.getJSONObject(i)))
            }
            "chat" -> chat.add(item(j.getJSONObject("item")))
            "state" -> pcState = j.optString("text")
            "ask" -> ask = j.optString("q")
            "asked_done" -> ask = null
            "wake" -> {
                ListenService.wakeTone()
                runCatching {
                    val v = appContext.getSystemService(Context.VIBRATOR_SERVICE) as android.os.Vibrator
                    if (Build.VERSION.SDK_INT >= 26) v.vibrate(android.os.VibrationEffect.createOneShot(60, 120))
                    else @Suppress("DEPRECATION") v.vibrate(60)
                }
            }
            "speak" -> runCatching {
                Player.play(android.util.Base64.decode(j.getString("pcm"), android.util.Base64.DEFAULT), j.optInt("rate", 22050))
            }
            "volume" -> { volume = j.optInt("value", -1); muted = j.optBoolean("muted") }
            "image" -> { waitingShot = false; screenshot = android.util.Base64.decode(j.getString("data"), android.util.Base64.DEFAULT) }
            "clip" -> {
                val cm = appContext.getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                cm.setPrimaryClip(android.content.ClipData.newPlainText("PC clipboard", j.optString("text")))
                toast = if (j.optString("text").isEmpty()) "PC clipboard is empty" else "Copied PC clipboard to phone"
            }
            "toast" -> toast = j.optString("text")
            "usage" -> {
                val m = HashMap<String, Int?>()
                for (k in j.keys()) if (k != "type") m[k] = if (j.isNull(k)) null else j.optInt(k)
                usage = m
            }
            "memory" -> {
                memory.clear()
                val arr = j.getJSONArray("items")
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    val al = o.optJSONArray("aliases")
                    val aliases = if (al == null) "" else (0 until al.length()).joinToString(", ") { al.optString(it) }
                    memory.add(MemItem(o.optString("name"), aliases, o.optString("type", "link"), o.optString("value")))
                }
                memoryLoaded = true
            }
        }
    }

    private fun item(o: JSONObject): ChatItem {
        val meta = buildList {
            o.optString("lang").takeIf { it.isNotEmpty() }?.let { add(it) }
            if (o.has("stt_ms")) add("heard ${o.optInt("stt_ms")} ms")
            if (o.has("gemini_ms")) add("Gemini ${o.optInt("gemini_ms")} ms")
            o.optString("via").takeIf { it.isNotEmpty() }?.let { add(it) }
        }.joinToString(" · ")
        val t = o.optString("t")
        return ChatItem(if (t.length >= 16) t.substring(11, 16) else t, o.optString("who"), o.optString("text"), meta)
    }

    // ---------------- sending
    fun sendText(text: String) {
        ws?.send(JSONObject().put("type", "text").put("text", text).toString())
    }

    fun audioStart(mode: String) {
        ws?.send(JSONObject().put("type", "audio_start").put("mode", mode).toString())
    }

    fun audioChunk(bytes: ByteArray, len: Int) {
        ws?.send(bytes.toByteString(0, len))
    }

    fun audioEnd(spoke: Boolean) {
        ws?.send(JSONObject().put("type", if (spoke) "audio_end" else "audio_cancel").toString())
    }

    private fun send(obj: JSONObject) = ws?.send(obj.toString()) ?: false

    fun setSpeak(mode: String) {
        speakMode = mode
        prefs.edit().putString("speak", mode).apply()
        sendPrefs()
    }

    private fun sendPrefs() { send(JSONObject().put("type", "prefs").put("speak", speakMode)) }

    fun action(name: String, value: Any? = null) {
        val o = JSONObject().put("type", "action").put("name", name)
        if (value != null) o.put("value", value)
        if (name == "screenshot") waitingShot = true
        send(o)
    }

    fun streamStart() {
        if (send(JSONObject().put("type", "stream_start"))) streamAnnounced = true
    }

    fun streamStop() {
        send(JSONObject().put("type", "stream_stop"))
        streamAnnounced = false
    }

    /** Mic button while always-listening: the next thing you say is a command (no "Jarvis" needed). */
    fun wakeNow() { send(JSONObject().put("type", "wake")) }

    fun stopTask() { send(JSONObject().put("type", "stop")) }

    fun getPcClipboard() { send(JSONObject().put("type", "clip_get")) }

    /** target: "auto" (a link opens in the PC browser) or "clipboard". Waits for the connection if needed. */
    fun shareText(text: String, target: String = "auto") {
        val job = { send(JSONObject().put("type", "share_text").put("text", text).put("target", target)); Unit }
        if (connected) job() else { pending.add(job); toast = "Will send when connected to the PC" }
    }

    fun sendFile(uri: android.net.Uri) {
        val job = { startFileSend(uri) }
        if (connected) job() else { pending.add(job); toast = "Will send when connected to the PC" }
    }

    private fun startFileSend(uri: android.net.Uri) {
        Thread {
            val cr = appContext.contentResolver
            var name = "file"
            var size = -1L
            runCatching {
                cr.query(uri, null, null, null, null)?.use { c ->
                    if (c.moveToFirst()) {
                        val ni = c.getColumnIndex(android.provider.OpenableColumns.DISPLAY_NAME)
                        val si = c.getColumnIndex(android.provider.OpenableColumns.SIZE)
                        if (ni >= 0) name = c.getString(ni) ?: name
                        if (si >= 0) size = c.getLong(si)
                    }
                }
            }
            ui { sending = name }
            val w = ws
            try {
                if (w == null) throw IllegalStateException("not connected")
                w.send(JSONObject().put("type", "file_start").put("name", name).put("size", size).toString())
                cr.openInputStream(uri)?.use { input ->
                    val buf = ByteArray(256 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        while (w.queueSize() > 4L * 1024 * 1024) Thread.sleep(30) // don't flood memory
                        w.send(buf.toByteString(0, n))
                    }
                }
                w.send(JSONObject().put("type", "file_end").toString())
            } catch (e: Exception) {
                runCatching { w?.send(JSONObject().put("type", "file_cancel").toString()) }
                ui { toast = "File not sent: ${e.message}" }
            } finally {
                ui { sending = null }
            }
        }.start()
    }

    fun loadMemory() { memoryLoaded = false; send(JSONObject().put("type", "memory_get")) }

    fun saveMemory() {
        val arr = org.json.JSONArray()
        memory.forEach { m ->
            val al = org.json.JSONArray()
            m.aliases.split(",").map { it.trim() }.filter { it.isNotEmpty() }.forEach { al.put(it) }
            arr.put(JSONObject().put("name", m.name).put("aliases", al).put("type", m.type).put("value", m.value))
        }
        send(JSONObject().put("type", "memory_save").put("items", arr))
    }

    fun answer(ok: Boolean) {
        ws?.send(JSONObject().put("type", "answer").put("ok", ok).toString())
        ask = null
    }
}
