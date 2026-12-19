package com.rongon.remote

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.ToneGenerator
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat

/** Keeps the phone mic on and streams it to the PC, which listens for "Jarvis". Works with the screen off. */
class ListenService : Service() {
    companion object {
        var running by mutableStateOf(false)
        private const val CH = "listen"
        private const val ID = 7

        fun start(ctx: Context) {
            val i = Intent(ctx, ListenService::class.java)
            if (Build.VERSION.SDK_INT >= 26) ctx.startForegroundService(i) else ctx.startService(i)
        }

        fun stop(ctx: Context) { ctx.stopService(Intent(ctx, ListenService::class.java)) }

        private val tone by lazy { runCatching { ToneGenerator(AudioManager.STREAM_NOTIFICATION, 70) }.getOrNull() }
        fun wakeTone() { runCatching { tone?.startTone(ToneGenerator.TONE_PROP_BEEP, 120) } }
    }

    @Volatile private var loop = false
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (loop) return START_STICKY
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(NotificationChannel(CH, "Listening for Jarvis", NotificationManager.IMPORTANCE_LOW))
        }
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n: Notification = NotificationCompat.Builder(this, CH)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("Listening for “Jarvis”")
            .setContentText("Your phone mic is on for Jarvis on your PC")
            .setOngoing(true)
            .setContentIntent(open)
            .build()
        try {
            ServiceCompat.startForeground(this, ID, n,
                if (Build.VERSION.SDK_INT >= 30) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0)
        } catch (e: Exception) {
            Link.error = "Could not start listening: ${e.message}"
            stopSelf()
            return START_NOT_STICKY
        }
        wakeLock = (getSystemService(POWER_SERVICE) as PowerManager)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "rongon:listen").apply { acquire() }
        loop = true
        running = true
        Thread { record() }.start()
        return START_STICKY
    }

    @SuppressLint("MissingPermission")
    private fun record() {
        val rate = 16000
        val chunk = 1600
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, rate, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, maxOf(min, chunk * 8))
        } catch (e: Exception) {
            Link.error = "Mic error: ${e.message}"
            stopSelf()
            return
        }
        val buf = ShortArray(chunk)
        val bytes = ByteArray(chunk * 2)
        try {
            rec.startRecording()
            while (loop) {
                val n = rec.read(buf, 0, chunk)
                if (n <= 0) continue
                if (!Link.connected) { Link.streamAnnounced = false; continue }
                if (!Link.streamAnnounced) Link.streamStart()
                for (i in 0 until n) {
                    val v = buf[i].toInt()
                    bytes[2 * i] = (v and 0xFF).toByte()
                    bytes[2 * i + 1] = (v shr 8 and 0xFF).toByte()
                }
                Link.audioChunk(bytes, n * 2)
            }
        } catch (e: Exception) {
            Link.error = "Mic error: ${e.message}"
        } finally {
            runCatching { rec.stop() }
            rec.release()
        }
    }

    override fun onDestroy() {
        loop = false
        running = false
        Link.streamStop()
        runCatching { wakeLock?.release() }
        super.onDestroy()
    }
}
