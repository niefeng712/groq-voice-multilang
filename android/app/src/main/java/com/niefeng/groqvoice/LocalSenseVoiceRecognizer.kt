package com.niefeng.groqvoice

import android.content.Context
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import com.k2fsa.sherpa.onnx.OfflineSenseVoiceModelConfig
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * On-device offline speech recognizer backed by bundled sherpa-onnx SenseVoice INT8 assets.
 *
 * Expected asset layout (populated automatically by .github/workflows/build-android.yml):
 *   assets/sensevoice/model.int8.onnx
 *   assets/sensevoice/tokens.txt
 */
class LocalSenseVoiceRecognizer(private val appContext: Context) {

    private val lock = Any()
    private var recognizer: OfflineRecognizer? = null

    fun isModelBundled(): Boolean {
        return try {
            val files = appContext.assets.list(ASSET_DIR)?.toSet().orEmpty()
            files.contains(MODEL_FILE) && files.contains(TOKENS_FILE)
        } catch (_: IOException) {
            false
        }
    }

    private fun getOrCreateRecognizer(): OfflineRecognizer {
        synchronized(lock) {
            recognizer?.let { return it }
            if (!isModelBundled()) {
                throw IllegalStateException("安装包未内置 SenseVoice 离线模型文件。")
            }
            val senseVoiceConfig = OfflineSenseVoiceModelConfig(
                model = "$ASSET_DIR/$MODEL_FILE",
                language = "zh",
                useInverseTextNormalization = true
            )
            val modelConfig = OfflineModelConfig(
                senseVoice = senseVoiceConfig,
                tokens = "$ASSET_DIR/$TOKENS_FILE",
                numThreads = Runtime.getRuntime().availableProcessors().coerceIn(2, 4),
                provider = "cpu",
                debug = false
            )
            val config = OfflineRecognizerConfig(
                modelConfig = modelConfig,
                decodingMethod = "greedy_search"
            )
            val created = OfflineRecognizer(
                assetManager = appContext.assets,
                config = config
            )
            recognizer = created
            return created
        }
    }

    fun transcribeWavBytes(wavBytes: ByteArray): String {
        val (samples, sampleRate) = decodePcm16Wav(wavBytes)
        if (samples.isEmpty()) {
            throw IllegalStateException("未采集到有效音频，请重试。")
        }
        val engine = getOrCreateRecognizer()
        val rawText = synchronized(lock) {
            val stream = engine.createStream()
            try {
                stream.acceptWaveform(samples, sampleRate = sampleRate)
                engine.decode(stream)
                engine.getResult(stream).text
            } finally {
                stream.release()
            }
        }
        val cleaned = TAG_REGEX.replace(rawText, "").replace(Regex("\\s+"), " ").trim()
        if (cleaned.isEmpty()) {
            throw IllegalStateException("未识别到清晰语音，请靠近麦克风再试一次。")
        }
        return cleaned
    }

    fun release() {
        synchronized(lock) {
            try {
                recognizer?.release()
            } catch (_: Exception) {
            }
            recognizer = null
        }
    }

    private fun decodePcm16Wav(wavBytes: ByteArray): Pair<FloatArray, Int> {
        if (wavBytes.size <= 44) {
            return FloatArray(0) to 16000
        }
        val header = ByteBuffer.wrap(wavBytes, 0, 44).order(ByteOrder.LITTLE_ENDIAN)
        val channels = header.getShort(22).toInt().coerceAtLeast(1)
        val sampleRate = header.getInt(24).takeIf { it > 0 } ?: 16000
        val bitsPerSample = header.getShort(34).toInt()
        if (bitsPerSample != 16) {
            throw IllegalStateException("暂不支持的音频位深：${bitsPerSample}bit")
        }

        val dataOffset = 44
        val frameCount = (wavBytes.size - dataOffset) / (2 * channels)
        if (frameCount <= 0) {
            return FloatArray(0) to sampleRate
        }
        val dataBuf = ByteBuffer.wrap(wavBytes, dataOffset, frameCount * 2 * channels)
            .order(ByteOrder.LITTLE_ENDIAN)
        val out = FloatArray(frameCount)
        for (i in 0 until frameCount) {
            if (channels == 1) {
                out[i] = dataBuf.short / 32768.0f
            } else {
                var sum = 0f
                for (ch in 0 until channels) {
                    sum += dataBuf.short / 32768.0f
                }
                out[i] = sum / channels
            }
        }
        return out to sampleRate
    }

    companion object {
        private const val ASSET_DIR = "sensevoice"
        private const val MODEL_FILE = "model.int8.onnx"
        private const val TOKENS_FILE = "tokens.txt"
        private val TAG_REGEX = Regex("<\\|[^|>]*\\|>")
    }
}
