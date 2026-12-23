package com.niefeng.groqvoice

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

class GroqApiException(message: String) : IOException(message)

class GroqClient {
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(35, TimeUnit.SECONDS)
        .writeTimeout(35, TimeUnit.SECONDS)
        .build()

    fun testApiKey(apiKey: String): Int {
        val key = apiKey.trim()
        if (key.isEmpty()) throw GroqApiException("请先输入 Groq API Key。")

        val req = Request.Builder()
            .url("https://api.groq.com/openai/v1/models")
            .header("Authorization", "Bearer $key")
            .get()
            .build()

        http.newCall(req).execute().use { resp ->
            val body = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                throw GroqApiException(mapError(resp.code, body, "验证 API Key"))
            }
            return try {
                JSONObject(body).optJSONArray("data")?.length() ?: 0
            } catch (_: Exception) {
                0
            }
        }
    }

    fun transcribeAudio(
        wavBytes: ByteArray,
        apiKey: String,
        model: String,
        language: String = "zh"
    ): String {
        val key = apiKey.trim()
        if (key.isEmpty()) throw GroqApiException("尚未配置 Groq API Key，请在设置中填写。")
        if (wavBytes.isEmpty()) throw GroqApiException("录音数据为空，请重新录制。")

        val multipart = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("model", model.ifBlank { AppConfig.DEFAULT_WHISPER_MODEL })
            .addFormDataPart("language", language)
            .addFormDataPart("response_format", "json")
            .addFormDataPart("temperature", "0")
            .addFormDataPart(
                "file",
                "audio.wav",
                wavBytes.toRequestBody("audio/wav".toMediaType())
            )
            .build()

        val req = Request.Builder()
            .url("https://api.groq.com/openai/v1/audio/transcriptions")
            .header("Authorization", "Bearer $key")
            .post(multipart)
            .build()

        http.newCall(req).execute().use { resp ->
            val body = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                throw GroqApiException(mapError(resp.code, body, "语音识别"))
            }
            val text = try {
                JSONObject(body).optString("text", "").trim()
            } catch (_: Exception) {
                throw GroqApiException("语音识别接口返回格式异常。")
            }
            if (text.isEmpty()) {
                throw GroqApiException("未识别到有效语音内容，请靠近麦克风重试或直接输入文字。")
            }
            return text
        }
    }

    fun translateBatch(
        text: String,
        languages: List<LanguageItem>,
        apiKey: String,
        model: String
    ): Map<String, String> {
        val key = apiKey.trim()
        if (key.isEmpty()) throw GroqApiException("尚未配置 Groq API Key，请在设置中填写。")
        val source = text.trim()
        if (source.isEmpty()) throw GroqApiException("请输入或录制需要翻译的中文内容。")

        val enabled = languages.filter { it.enabled && it.code.isNotBlank() }
        if (enabled.isEmpty()) throw GroqApiException("请在设置中至少启用一种目标语言。")

        val codesArray = JSONArray()
        val langDesc = enabled.joinToString(", ") {
            codesArray.put(it.code)
            "\"${it.code}\": ${it.name} (${it.nativeName})"
        }

        val systemPrompt =
            "You are a fast, accurate multilingual translator for mobile chat and input. " +
                "Translate the user's Chinese text naturally into every requested target language. " +
                "Preserve tone, formatting, URLs, and code snippets. " +
                "Return ONLY a flat JSON object whose keys are the exact target language codes " +
                "and whose values are the translated strings."

        val userPrompt =
            "Target languages: {$langDesc}\n\nChinese text to translate:\n$source\n\n" +
                "Return JSON with exact keys: $codesArray"

        val messages = JSONArray()
            .put(JSONObject().put("role", "system").put("content", systemPrompt))
            .put(JSONObject().put("role", "user").put("content", userPrompt))

        val payload = JSONObject()
            .put("model", model.ifBlank { AppConfig.DEFAULT_TRANSLATION_MODEL })
            .put("messages", messages)
            .put("response_format", JSONObject().put("type", "json_object"))
            .put("temperature", 0.2)

        val req = Request.Builder()
            .url("https://api.groq.com/openai/v1/chat/completions")
            .header("Authorization", "Bearer $key")
            .header("Content-Type", "application/json")
            .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()

        http.newCall(req).execute().use { resp ->
            val body = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                throw GroqApiException(mapError(resp.code, body, "多语言翻译"))
            }
            val content = try {
                JSONObject(body)
                    .getJSONArray("choices")
                    .getJSONObject(0)
                    .getJSONObject("message")
                    .optString("content", "")
            } catch (_: Exception) {
                throw GroqApiException("翻译接口返回格式异常。")
            }
            return parseTranslations(content, enabled.map { it.code })
        }
    }

    private fun parseTranslations(rawContent: String, expectedCodes: List<String>): Map<String, String> {
        var cleaned = rawContent
            .replace(Regex("<think>.*?</think>", setOf(RegexOption.DOT_MATCHES_ALL, RegexOption.IGNORE_CASE)), "")
            .trim()

        val fenceMatch = Regex("```(?:json)?\\s*(\\{.*?\\})\\s*```", setOf(RegexOption.DOT_MATCHES_ALL, RegexOption.IGNORE_CASE))
            .find(cleaned)
        if (fenceMatch != null) {
            cleaned = fenceMatch.groupValues[1].trim()
        }

        var obj = try {
            JSONObject(cleaned)
        } catch (_: Exception) {
            val start = cleaned.indexOf('{')
            val end = cleaned.lastIndexOf('}')
            if (start != -1 && end > start) {
                try {
                    JSONObject(cleaned.substring(start, end + 1))
                } catch (_: Exception) {
                    throw GroqApiException("无法解析翻译模型返回的 JSON。")
                }
            } else {
                throw GroqApiException("翻译模型未返回有效的 JSON 对象。")
            }
        }

        val nested = obj.optJSONObject("translations")
        if (nested != null && expectedCodes.none { obj.has(it) }) {
            obj = nested
        }

        val result = linkedMapOf<String, String>()
        for (code in expectedCodes) {
            val value = obj.optString(code, "").trim()
            if (value.isNotEmpty()) {
                result[code] = value
            }
        }
        if (result.isEmpty()) {
            throw GroqApiException("翻译结果中未包含任何目标语言。")
        }
        return result
    }

    private fun mapError(code: Int, body: String, context: String): String {
        val detail = try {
            JSONObject(body).optJSONObject("error")?.optString("message", "").orEmpty()
        } catch (_: Exception) {
            ""
        }.ifBlank { "HTTP $code" }

        return when (code) {
            401 -> "Groq API Key 无效或已过期，请在设置中检查。"
            403 -> "Groq 接口拒绝访问（403）：$detail"
            404 -> "$context 失败：所选模型不可用（$detail）。"
            429 -> "Groq 请求过于频繁（429），请稍后再试。"
            in 500..599 -> "Groq 服务暂时异常（HTTP $code），请稍后重试。"
            else -> "$context 失败（HTTP $code）：$detail"
        }
    }
}
