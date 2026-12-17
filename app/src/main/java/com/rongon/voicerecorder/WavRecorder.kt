package com.rongon.voicerecorder

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AudioEffect
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import java.io.BufferedOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import kotlin.math.abs
import kotlin.math.log10
import kotlin.math.sqrt

/**
 * Records raw 16-bit mono PCM at 44.1 kHz with the phone's voice filters turned off,
 * then writes a WAV file. Also measures loudness, clipping and background noise.
 */
class WavRecorder(private val ctx: Context) {

    data class Result(
        val seconds: Double,
        val peak: Int,
        val clippedSamples: Long,
        val rmsDb: Double,
        val noiseDb: Double,
    )

    @Volatile var level: Float = 0f
        private set
    @Volatile var running: Boolean = false
        private set

    private var thread: Thread? = null
    private var rawFile: File? = null
    private val effects = mutableListOf<AudioEffect>()
    @Volatile private var error: Throwable? = null

    private var peak = 0
    private var clipped = 0L
    private var samples = 0L
    private var sumSq = 0.0
    private var headSumSq = 0.0
    private var headCount = 0L

    private fun pickSource(): Int {
        val am = ctx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val unprocessed = am.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED)
        return if (unprocessed == "true") MediaRecorder.AudioSource.UNPROCESSED
        else MediaRecorder.AudioSource.VOICE_RECOGNITION
    }

    private fun disableEffects(session: Int) {
        try {
            if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(session)?.let { it.setEnabled(false); effects.add(it) }
            if (AutomaticGainControl.isAvailable()) AutomaticGainControl.create(session)?.let { it.setEnabled(false); effects.add(it) }
            if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(session)?.let { it.setEnabled(false); effects.add(it) }
        } catch (_: Exception) {
            // Some phones do not allow changing effects. Recording still works.
        }
    }

    @SuppressLint("MissingPermission")
    fun start(raw: File) {
        if (running) return
        val minBuf = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val bufBytes = maxOf(minBuf, 8192)
        val rec = AudioRecord(pickSource(), RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, bufBytes * 2)
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            throw IllegalStateException("Microphone is not available")
        }
        disableEffects(rec.audioSessionId)

        peak = 0; clipped = 0; samples = 0; sumSq = 0.0; headSumSq = 0.0; headCount = 0; error = null
        rawFile = raw
        running = true
        rec.startRecording()

        val headLimit = (RATE * 0.3).toLong() // first 0.3 s should be silence
        thread = Thread {
            val buf = ShortArray(bufBytes / 2)
            val bytes = ByteArray(buf.size * 2)
            try {
                BufferedOutputStream(FileOutputStream(raw)).use { out ->
                    while (running) {
                        val n = rec.read(buf, 0, buf.size)
                        if (n <= 0) continue
                        var p = 0
                        for (i in 0 until n) {
                            val v = buf[i].toInt()
                            val a = abs(v)
                            if (a > p) p = a
                            if (a >= 32600) clipped++
                            val sq = v.toDouble() * v
                            sumSq += sq
                            if (samples + i < headLimit) { headSumSq += sq; headCount++ }
                            bytes[2 * i] = (v and 0xff).toByte()
                            bytes[2 * i + 1] = ((v shr 8) and 0xff).toByte()
                        }
                        samples += n
                        if (p > peak) peak = p
                        level = p / 32768f
                        out.write(bytes, 0, n * 2)
                    }
                }
            } catch (t: Throwable) {
                error = t
            } finally {
                try { rec.stop() } catch (_: Exception) {}
                rec.release()
            }
        }.also { it.start() }
    }

    /** Stops recording. Writes a WAV to [wavOut], or discards the audio when [wavOut] is null. */
    fun stop(wavOut: File?): Result? {
        if (!running && thread == null) return null
        running = false
        thread?.join(3000)
        thread = null
        level = 0f
        effects.forEach { try { it.release() } catch (_: Exception) {} }
        effects.clear()
        val raw = rawFile ?: return null
        rawFile = null
        if (error != null) { raw.delete(); throw IllegalStateException("Recording failed: ${error?.message}") }
        if (wavOut != null) writeWav(raw, wavOut)
        raw.delete()
        val rms = if (samples > 0) sqrt(sumSq / samples) else 0.0
        val noise = if (headCount > 0) sqrt(headSumSq / headCount) else 0.0
        return Result(
            seconds = samples.toDouble() / RATE,
            peak = peak,
            clippedSamples = clipped,
            rmsDb = toDb(rms),
            noiseDb = toDb(noise),
        )
    }

    private fun toDb(x: Double) = if (x <= 0.0) -120.0 else 20 * log10(x / 32768.0)

    private fun writeWav(raw: File, out: File) {
        val dataLen = raw.length()
        FileOutputStream(out).use { os ->
            os.write(header(dataLen))
            FileInputStream(raw).use { it.copyTo(os, 64 * 1024) }
        }
    }

    private fun header(dataLen: Long): ByteArray {
        val byteRate = RATE * 2
        val h = ByteArray(44)
        fun str(off: Int, s: String) { s.forEachIndexed { i, c -> h[off + i] = c.code.toByte() } }
        fun int(off: Int, v: Long) { for (i in 0 until 4) h[off + i] = ((v shr (8 * i)) and 0xff).toByte() }
        fun short(off: Int, v: Int) { h[off] = (v and 0xff).toByte(); h[off + 1] = ((v shr 8) and 0xff).toByte() }
        str(0, "RIFF"); int(4, 36 + dataLen); str(8, "WAVE")
        str(12, "fmt "); int(16, 16); short(20, 1); short(22, 1)
        int(24, RATE.toLong()); int(28, byteRate.toLong()); short(32, 2); short(34, 16)
        str(36, "data"); int(40, dataLen)
        return h
    }

    companion object {
        const val RATE = 44100
    }
}
