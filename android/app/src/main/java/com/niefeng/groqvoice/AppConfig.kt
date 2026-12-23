package com.niefeng.groqvoice

import android.content.Context

data class LanguageItem(
    val code: String,
    val name: String,
    val nativeName: String,
    var enabled: Boolean = true
)

class AppConfig(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var translationProvider: String
        get() = prefs.getString(KEY_PROVIDER, PROVIDER_GOOGLE_FREE)?.trim()
            ?.takeIf { it in PROVIDER_ORDER } ?: PROVIDER_GOOGLE_FREE
        set(value) = prefs.edit().putString(KEY_PROVIDER, value.trim()).apply()

    var geminiApiKey: String
        get() = prefs.getString(KEY_GEMINI_KEY, "")?.trim().orEmpty()
        set(value) = prefs.edit().putString(KEY_GEMINI_KEY, value.trim()).apply()

    var geminiModel: String
        get() = prefs.getString(KEY_GEMINI_MODEL, DEFAULT_GEMINI_MODEL)?.trim()
            ?.ifEmpty { DEFAULT_GEMINI_MODEL } ?: DEFAULT_GEMINI_MODEL
        set(value) = prefs.edit().putString(KEY_GEMINI_MODEL, value.trim()).apply()

    var apiKey: String
        get() = prefs.getString(KEY_API_KEY, "")?.trim().orEmpty()
        set(value) = prefs.edit().putString(KEY_API_KEY, value.trim()).apply()

    var asrProvider: String
        get() = prefs.getString(KEY_ASR_PROVIDER, ASR_PROVIDER_AUTO)?.trim()
            ?.takeIf { it in ASR_PROVIDER_ORDER } ?: ASR_PROVIDER_AUTO
        set(value) = prefs.edit().putString(KEY_ASR_PROVIDER, value.trim()).apply()

    var whisperModel: String
        get() = prefs.getString(KEY_WHISPER_MODEL, DEFAULT_WHISPER_MODEL)?.trim()
            ?.ifEmpty { DEFAULT_WHISPER_MODEL } ?: DEFAULT_WHISPER_MODEL
        set(value) = prefs.edit().putString(KEY_WHISPER_MODEL, value.trim()).apply()

    var translationModel: String
        get() = prefs.getString(KEY_TRANSLATION_MODEL, DEFAULT_TRANSLATION_MODEL)?.trim()
            ?.ifEmpty { DEFAULT_TRANSLATION_MODEL } ?: DEFAULT_TRANSLATION_MODEL
        set(value) = prefs.edit().putString(KEY_TRANSLATION_MODEL, value.trim()).apply()

    var includeOriginal: Boolean
        get() = prefs.getBoolean(KEY_INCLUDE_ORIGINAL, true)
        set(value) = prefs.edit().putBoolean(KEY_INCLUDE_ORIGINAL, value).apply()

    fun getEnabledCodes(): Set<String> {
        val saved = prefs.getStringSet(KEY_ENABLED_LANGS, null)
        return saved ?: DEFAULT_LANGUAGES.map { it.code }.toSet()
    }

    fun setEnabledCodes(codes: Set<String>) {
        prefs.edit().putStringSet(KEY_ENABLED_LANGS, codes).apply()
    }

    fun getLanguages(): List<LanguageItem> {
        val enabled = getEnabledCodes()
        return DEFAULT_LANGUAGES.map {
            it.copy(enabled = enabled.contains(it.code))
        }
    }

    fun hasApiKey(): Boolean = apiKey.isNotBlank()

    fun hasGeminiKey(): Boolean = geminiApiKey.isNotBlank()

    fun activeProviderNeedsKey(): Boolean = when (translationProvider) {
        PROVIDER_GEMINI -> !hasGeminiKey()
        PROVIDER_GROQ -> !hasApiKey()
        else -> false
    }

    companion object {
        private const val PREFS_NAME = "groq_voice_prefs"
        private const val KEY_PROVIDER = "translation_provider"
        private const val KEY_GEMINI_KEY = "gemini_api_key"
        private const val KEY_GEMINI_MODEL = "gemini_model"
        private const val KEY_API_KEY = "groq_api_key"
        private const val KEY_ASR_PROVIDER = "asr_provider"
        private const val KEY_WHISPER_MODEL = "whisper_model"
        private const val KEY_TRANSLATION_MODEL = "translation_model"
        private const val KEY_INCLUDE_ORIGINAL = "include_original"
        private const val KEY_ENABLED_LANGS = "enabled_langs"

        const val ASR_PROVIDER_AUTO = "auto"
        const val ASR_PROVIDER_LOCAL = "local"
        const val ASR_PROVIDER_GROQ = "groq"

        val ASR_PROVIDER_ORDER = listOf(
            ASR_PROVIDER_AUTO,
            ASR_PROVIDER_LOCAL,
            ASR_PROVIDER_GROQ
        )

        val ASR_PROVIDER_LABELS = listOf(
            "自动（优先内置 SenseVoice 离线）",
            "仅内置 SenseVoice 离线（免 Key）",
            "仅 Groq Whisper（云端）"
        )

        const val PROVIDER_GOOGLE_FREE = "google_free"
        const val PROVIDER_MICROSOFT_FREE = "microsoft_free"
        const val PROVIDER_GEMINI = "gemini"
        const val PROVIDER_GROQ = "groq"

        val PROVIDER_ORDER = listOf(
            PROVIDER_GOOGLE_FREE,
            PROVIDER_MICROSOFT_FREE,
            PROVIDER_GEMINI,
            PROVIDER_GROQ
        )

        val PROVIDER_LABELS = listOf(
            "Google 免费（免 Key）",
            "微软免费（免 Key）",
            "Gemini API",
            "Groq API"
        )

        const val DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
        const val DEFAULT_WHISPER_MODEL = "whisper-large-v3-turbo"
        const val DEFAULT_TRANSLATION_MODEL = "openai/gpt-oss-20b"

        val GEMINI_MODELS = listOf(
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-2.0-flash"
        )

        val WHISPER_MODELS = listOf(
            "whisper-large-v3-turbo",
            "whisper-large-v3"
        )

        val TRANSLATION_MODELS = listOf(
            "openai/gpt-oss-20b",
            "openai/gpt-oss-120b",
            "qwen/qwen3.8-27b"
        )

        val DEFAULT_LANGUAGES = listOf(
            LanguageItem("en", "英语", "English", true),
            LanguageItem("ja", "日语", "日本語", true),
            LanguageItem("ko", "韩语", "한국어", true),
            LanguageItem("fr", "法语", "Français", true),
            LanguageItem("de", "德语", "Deutsch", true),
            LanguageItem("es", "西班牙语", "Español", true),
            LanguageItem("pt", "葡萄牙语", "Português", true),
            LanguageItem("ru", "俄语", "Русский", true),
            LanguageItem("ar", "阿拉伯语", "العربية", true),
            LanguageItem("it", "意大利语", "Italiano", true),
            LanguageItem("th", "泰语", "ไทย", true),
            LanguageItem("vi", "越南语", "Tiếng Việt", true)
        )
    }
}
