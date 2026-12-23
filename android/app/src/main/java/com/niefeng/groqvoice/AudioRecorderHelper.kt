package com.niefeng.groqvoice

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.atomic.AtomicBoolean

class AudioRecorderHelper {
    private val sampleRate = 16000
    private val channelConfig = AudioFormat.CHANNEL_IN_MONO
    private val audioFormat = AudioFormat.ENCODING_PCM_16BIT

    private val recording = AtomicBoolean(false)
    private var recorder: AudioRecord? = null
    private var recordThread: Thread? = null
    private var pcmStream = ByteArrayOutputStream()
    private var startTimeMs = 0L

    val isRecording: Boolean
        get() = recording.get()

    @SuppressLint("MissingPermission")
    fun start(): Boolean {
        if (recording.get()) return true

        val minBuf = AudioRecord.getMinBufferSize(sampleRate, channelConfig, audioFormat)
        if (minBuf <= 0) return false

        val rec = AudioRecord(
            MediaRecorder.AudioSource.MIC,
            sampleRate,
            channelConfig,
            audioFormat,
            minBuf * 2
        )
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            return false
        }

        pcmStream = ByteArrayOutputStream()
        recorder = rec
        recording.set(true)
        startTimeMs = System.currentTimeMillis()
        rec.startRecording()

        recordThread = Thread {
            val buffer = ByteArray(minBuf)
            while (recording.get()) {
                val read = rec.read(buffer, 0, buffer.size)
                if (read > 0) {
                    pcmStream.write(buffer, 0, read)
                }
            }
        }.apply {
            isDaemon = true
            start()
        }
        return true
    }

    fun stop(): Pair<ByteArray, Long> {
        if (!recording.getAndSet(false)) {
            return ByteArray(0) to 0L
        }
        val durationMs = (System.currentTimeMillis() - startTimeMs).coerceAtLeast(0L)
        try {
            recorder?.stop()
        } catch (_: Exception) {
        }
        try {
            recordThread?.join(600)
        } catch (_: Exception) {
        }
        try {
            recorder?.release()
        } catch (_: Exception) {
        }
        recorder = null
        recordThread = null

        val pcm = pcmStream.toByteArray()
        if (pcm.isEmpty()) return ByteArray(0) to durationMs
        return wrapPcm16Wav(pcm, sampleRate, 1) to durationMs
    }

    fun cancel() {
        stop()
    }

    private fun wrapPcm16Wav(pcmData: ByteArray, sampleRate: Int, channels: Int): ByteArray {
        val byteRate = sampleRate * channels * 2
        val totalDataLen = pcmData.size + 36
        val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)

        header.put("RIFF".toByteArray(Charsets.US_ASCII))
        header.putInt(totalDataLen)
        header.put("WAVE".toByteArray(Charsets.US_ASCII))
        header.put("fmt ".toByteArray(Charsets.US_ASCII))
        header.putInt(16)
        header.putShort(1.toShort()) // PCM
        header.putShort(channels.toShort())
        header.putInt(sampleRate)
        header.putInt(byteRate)
        header.putShort((channels * 2).toShort())
        header.putShort(16.toShort())
        header.put("data".toByteArray(Charsets.US_ASCII))
        header.putInt(pcmData.size)

        return header.array() + pcmData
    }
}
