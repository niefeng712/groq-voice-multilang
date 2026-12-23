package com.niefeng.groqvoice

import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class TranslatorClient {
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(35, TimeUnit.SECONDS)
        .writeTimeout(35, TimeUnit.SECONDS)
        .build()

    private val groqClient = GroqClient()

    @Volatile
    private var edgeToken: String = ""

    @Volatile
    private var edgeTokenTsMs: Long = 0L

    fun translateBatch(
        provider: String,
        sourceText: String,
        languages: List<LanguageItem>,
        geminiApiKey: String,
        geminiModel: String,
        groqApiKey: String,
        groqModel: String
    ): Map<String, String> {
        val enabled = languages.filter { it.enabled && it.code.isNotBlank() }
        if (enabled.isEmpty()) {
            throw IllegalStateException("请至少在设置中启用一种目标语言。")
        }
        return when (provider) {
            AppConfig.PROVIDER_GOOGLE_FREE -> translateGoogleFree(sourceText.trim(), enabled)
            AppConfig.PROVIDER_MICROSOFT_FREE -> translateMicrosoftFree(sourceText.trim(), enabled)
            AppConfig.PROVIDER_GEMINI -> translateGemini(sourceText.trim(), enabled, geminiApiKey, geminiModel)
            AppConfig.PROVIDER_GROQ -> groqClient.translateBatch(sourceText.trim(), enabled, groqApiKey, groqModel)
            else -> translateGoogleFree(sourceText.trim(), enabled)
        }
    }

    fun testProvider(
        provider: String,
        geminiApiKey: String,
        geminiModel: String,
        groqApiKey: String,
        groqModel: String
    ): String {
        val sample = listOf(LanguageItem("en", "英语", "English", true))
        val res = translateBatch(provider, "你好", sample, geminiApiKey, geminiModel, groqApiKey, groqModel)
        val en = res["en"].orEmpty()
        if (en.isBlank()) throw IllegalStateException("测试未返回有效译文。")
        return "连接成功！测试「你好」→ $en"
    }

    private fun translateGoogleFree(source: String, enabled: List<LanguageItem>): Map<String, String> {
        val out = linkedMapOf<String, String>()
        var firstError: Exception? = null
        for (lang in enabled) {
            try {
                val tl = when (lang.code.lowercase()) {
                    "zh", "zh-cn" -> "zh-CN"
                    "zh-tw" -> "zh-TW"
                    else -> lang.code.lowercase()
                }
                val url = GOOGLE_FREE_URL.toHttpUrl().newBuilder()
                    .addQueryParameter("client", "gtx")
                    .addQueryParameter("sl", "zh-CN")
                    .addQueryParameter("tl", tl)
                    .addQueryParameter("dt", "t")
                    .addQueryParameter("q", source)
                    .build()
                val req = Request.Builder()
                    .url(url)
                    .header("User-Agent", "Mozilla/5.0")
                    .get()
                    .build()
                client.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) {
                        throw IllegalStateException("Google 免费翻译失败（HTTP ${resp.code}），可切换微软免费。")
                    }
                    val body = resp.body?.string().orEmpty()
                    val arr = JSONArray(body)
                    val segs = arr.optJSONArray(0) ?: JSONArray()
                    val sb = StringBuilder()
                    for (i in 0 until segs.length()) {
                        val item = segs.optJSONArray(i) ?: continue
                        val part = item.optString(0, "")
                        if (part.isNotEmpty() && part != "null") sb.append(part)
                    }
                    val translated = sb.toString().trim()
                    if (translated.isNotEmpty()) {
                        out[lang.code.lowercase()] = translated
                    }
                }
            } catch (exc: Exception) {
                if (firstError == null) firstError = exc
            }
        }
        if (out.isEmpty()) {
            throw firstError ?: IllegalStateException("Google 免费翻译连接失败，请切换微软免费或检查网络。")
        }
        return out
    }

    private fun getEdgeToken(forceRefresh: Boolean): String {
        val now = System.currentTimeMillis()
        if (!forceRefresh && edgeToken.isNotBlank() && now - edgeTokenTsMs < 420_000L) {
            return edgeToken
        }
        val req = Request.Builder()
            .url(EDGE_AUTH_URL)
            .header("User-Agent", "Mozilla/5.0")
            .get()
            .build()
        client.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("无法获取微软免费翻译令牌（HTTP ${resp.code}）。")
            }
            val token = resp.body?.string()?.trim().orEmpty()
            if (token.isEmpty()) {
                throw IllegalStateException("微软免费翻译令牌为空。")
            }
            edgeToken = token
            edgeTokenTsMs = now
            return token
        }
    }

    private fun translateMicrosoftFree(source: String, enabled: List<LanguageItem>): Map<String, String> {
        val codes = enabled.map { it.code.lowercase() }
        val msCodes = codes.map {
            when (it) {
                "zh", "zh-cn" -> "zh-Hans"
                "zh-tw" -> "zh-Hant"
                else -> it
            }
        }
        val urlBuilder = MICROSOFT_TRANSLATE_URL.toHttpUrl().newBuilder()
            .addQueryParameter("api-version", "3.0")
            .addQueryParameter("from", "zh-Hans")
        for (mc in msCodes) {
            urlBuilder.addQueryParameter("to", mc)
        }
        val payload = JSONArray().put(JSONObject().put("Text", source)).toString()
        val mediaType = "application/json; charset=utf-8".toMediaType()

        for (attempt in 0..1) {
            val token = getEdgeToken(forceRefresh = attempt == 1)
            val req = Request.Builder()
                .url(urlBuilder.build())
                .header("Authorization", "Bearer $token")
                .header("User-Agent", "Mozilla/5.0")
                .post(payload.toRequestBody(mediaType))
                .build()
            client.newCall(req).execute().use { resp ->
                if (resp.code == 401 && attempt == 0) return@use
                if (!resp.isSuccessful) {
                    throw IllegalStateException("微软免费翻译失败（HTTP ${resp.code}），可切换 Google 免费。")
                }
                val body = resp.body?.string().orEmpty()
                val arr = JSONArray(body)
                val translations = arr.getJSONObject(0).getJSONArray("translations")
                val byMs = mutableMapOf<String, String>()
                for (i in 0 until translations.length()) {
                    val obj = translations.getJSONObject(i)
                    val toCode = obj.optString("to", "").lowercase()
                    val txt = obj.optString("text", "").trim()
                    if (toCode.isNotEmpty() && txt.isNotEmpty()) {
                        byMs[toCode] = txt
                    }
                }
                val out = linkedMapOf<String, String>()
                codes.zip(msCodes).forEach { (orig, mc) ->
                    val valTxt = byMs[mc.lowercase()] ?: byMs[orig]
                    if (!valTxt.isNullOrBlank()) out[orig] = valTxt
                }
                if (out.isEmpty()) throw IllegalStateException("微软免费翻译未返回有效译文。")
                return out
            }
        }
        throw IllegalStateException("微软免费翻译鉴权失败，请切换 Google 免费。")
    }

    private fun translateGemini(
        source: String,
        enabled: List<LanguageItem>,
        apiKey: String,
        model: String
    ): Map<String, String> {
        val key = apiKey.trim()
        if (key.isEmpty()) {
            throw IllegalStateException("尚未配置 Gemini API Key，请在设置中填写或切换 Google 免费。")
        }
        val chosenModel = model.trim().ifEmpty { AppConfig.DEFAULT_GEMINI_MODEL }
        val expectedCodes = enabled.map { it.code.lowercase() }
        val langDesc = enabled.joinToString(", ") {
            "\"${it.code.lowercase()}\": ${it.name} (${it.nativeName})"
        }
        val sysPrompt = "You are a fast, accurate multilingual translator. Translate the user's Chinese text naturally into every requested target language. Return ONLY a flat JSON object whose keys are the exact target language codes and values are the translated strings."
        val userPrompt = "Target languages: {$langDesc}\n\nChinese text:\n$source\n\nReturn JSON with exact keys: ${JSONArray(expectedCodes)}"

        val jsonBody = JSONObject()
            .put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", sysPrompt))))
            .put("contents", JSONArray().put(JSONObject().put("role", "user").put("parts", JSONArray().put(JSONObject().put("text", userPrompt)))))
            .put("generationConfig", JSONObject().put("temperature", 0.2).put("responseMimeType", "application/json"))

        val url = "https://generativelanguage.googleapis.com/v1beta/models/$chosenModel:generateContent"
            .toHttpUrl().newBuilder()
            .addQueryParameter("key", key)
            .build()

        val req = Request.Builder()
            .url(url)
            .post(jsonBody.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()

        client.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                throw IllegalStateException("Gemini 翻译失败（HTTP ${resp.code}），请检查 Key 或切换免费服务。")
            }
            val text = JSONObject(raw)
                .getJSONArray("candidates")
                .getJSONObject(0)
                .getJSONObject("content")
                .getJSONArray("parts")
                .getJSONObject(0)
                .getString("text")
            val cleaned = text.replace(Regex("<think>[\\s\\S]*?</think>", RegexOption.IGNORE_CASE), "").trim()
            val obj = try {
                JSONObject(cleaned)
            } catch (_: Exception) {
                val s = cleaned.indexOf('{')
                val e = cleaned.lastIndexOf('}')
                if (s >= 0 && e > s) JSONObject(cleaned.substring(s, e + 1))
                else throw IllegalStateException("Gemini 返回的 JSON 格式无法解析。")
            }
            val out = linkedMapOf<String, String>()
            for (code in expectedCodes) {
                val valTxt = obj.optString(code, "").trim()
                if (valTxt.isNotEmpty()) out[code] = valTxt
            }
            if (out.isEmpty()) throw IllegalStateException("Gemini 翻译结果未包含目标语言。")
            return out
        }
    }

    companion object {
        private const val GOOGLE_FREE_URL = "https://translate.googleapis.com/translate_a/single"
        private const val EDGE_AUTH_URL = "https://edge.microsoft.com/translate/auth"
        private const val MICROSOFT_TRANSLATE_URL = "https://api-edge.cognitive.microsofttranslator.com/translate"
    }
}
