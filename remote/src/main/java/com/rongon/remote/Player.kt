package com.rongon.remote

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import java.util.concurrent.LinkedBlockingQueue

/** Plays Jarvis's replies (16-bit mono PCM from the PC) one after another. */
object Player {
    private val queue = LinkedBlockingQueue<Pair<ByteArray, Int>>()
    private var started = false

    @Synchronized
    fun play(pcm: ByteArray, rate: Int) {
        queue.put(pcm to rate)
        if (!started) {
            started = true
            Thread { loop() }.apply { isDaemon = true }.start()
        }
    }

    private fun loop() {
        while (true) {
            val (pcm, rate) = queue.take()
            runCatching {
                val track = AudioTrack.Builder()
                    .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setTransferMode(AudioTrack.MODE_STATIC)
                    .setBufferSizeInBytes(maxOf(pcm.size, 4096))
                    .build()
                track.write(pcm, 0, pcm.size)
                track.play()
                Thread.sleep(pcm.size * 1000L / (2L * rate) + 150)
                track.stop()
                track.release()
            }
        }
    }
}
