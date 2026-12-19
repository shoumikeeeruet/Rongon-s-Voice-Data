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
        }
    }

    private fun item(o: JSONObject): ChatItem {
        val meta = buildList {
            o.optString("lang").takeIf { it.isNotEmpty() }?.let { add(it) }
            if (o.has("stt_ms")) add("heard ${o.optInt("stt_ms")} ms")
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

    fun answer(ok: Boolean) {
        ws?.send(JSONObject().put("type", "answer").put("ok", ok).toString())
        ask = null
    }
}
