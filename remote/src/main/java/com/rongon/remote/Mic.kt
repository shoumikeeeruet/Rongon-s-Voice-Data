package com.rongon.remote

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlin.math.sqrt

/**
 * Records 16 kHz mono and streams it to the PC while you speak.
 * Stops by itself after you stop talking (or when you tap the button again).
 */
object Mic {
    var recording by mutableStateOf(false)
    var level by mutableFloatStateOf(0f)

    private const val RATE = 16000
    private const val CHUNK = 1600 // 100 ms
    @Volatile private var stopRequested = false
    private val main = Handler(Looper.getMainLooper())

    fun toggle(mode: String) {
        if (ListenService.running && mode == "command" && !recording) { Link.wakeNow(); return }
        if (recording) stopRequested = true else start(mode)
    }

    @SuppressLint("MissingPermission")
    private fun start(mode: String) {
        if (!Link.connected) return
        stopRequested = false
        recording = true
        Thread {
            val minBuf = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            val rec = try {
                AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuf, CHUNK * 4))
            } catch (e: Exception) {
                main.post { recording = false; Link.error = "Mic error: ${e.message}" }
                return@Thread
            }
            val dictating = mode.startsWith("dictate")
            val silenceStop = if (dictating) 1200 else 900       // ms of quiet after speech
            val maxMs = if (dictating) 30000 else 15000
            val buf = ShortArray(CHUNK)
            val bytes = ByteArray(CHUNK * 2)
            val noise = ArrayList<Double>()
            var started = false
            var quietMs = 0
            var totalMs = 0
            try {
                rec.startRecording()
                Link.audioStart(mode)
                while (!stopRequested) {
                    val n = rec.read(buf, 0, CHUNK)
                    if (n <= 0) continue
                    var sum = 0.0
                    for (i in 0 until n) {
                        val v = buf[i].toInt()
                        sum += (v * v).toDouble()
                        bytes[2 * i] = (v and 0xFF).toByte()
                        bytes[2 * i + 1] = (v shr 8 and 0xFF).toByte()
                    }
                    Link.audioChunk(bytes, n * 2)
                    val rms = sqrt(sum / n)
                    val ms = n * 1000 / RATE
                    totalMs += ms
                    main.post { level = (rms / 4000.0).coerceIn(0.0, 1.0).toFloat() }
                    if (noise.size < 3) { noise.add(rms); continue }
                    val floor = maxOf(noise.sorted()[1], 120.0)
                    if (rms > floor * 3) { started = true; quietMs = 0 } else if (started) quietMs += ms
                    if (started && quietMs >= silenceStop) break
                    if (!started && totalMs > 8000) break
                    if (totalMs > maxMs) break
                }
                Link.audioEnd(started || stopRequested)
            } catch (e: Exception) {
                Link.audioEnd(false)
                main.post { Link.error = "Mic error: ${e.message}" }
            } finally {
                runCatching { rec.stop() }
                rec.release()
                main.post { recording = false; level = 0f }
            }
        }.start()
    }
}
