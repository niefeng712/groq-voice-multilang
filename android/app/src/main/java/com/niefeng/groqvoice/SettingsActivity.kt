package com.niefeng.groqvoice

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import java.util.concurrent.Executors

class SettingsActivity : AppCompatActivity() {

    private lateinit var config: AppConfig
    private val translatorClient = TranslatorClient()
    private val updater = AppUpdater()
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    private lateinit var spProviderSetting: Spinner
    private lateinit var etGeminiKey: EditText
    private lateinit var spGeminiModel: Spinner
    private lateinit var etApiKey: EditText
    private lateinit var tvTestResult: TextView
    private lateinit var tvUpdateStatus: TextView
    private lateinit var spAsrProvider: Spinner
    private lateinit var tvAsrStatus: TextView
    private lateinit var spWhisperModel: Spinner
    private lateinit var spTranslationModel: Spinner
    private lateinit var cbIncludeOriginal: CheckBox
    private val langCheckboxes = linkedMapOf<String, CheckBox>()
    private var keyVisible = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)

        config = AppConfig(this)
        spProviderSetting = findViewById(R.id.spProviderSetting)
        etGeminiKey = findViewById(R.id.etGeminiKey)
        spGeminiModel = findViewById(R.id.spGeminiModel)
        etApiKey = findViewById(R.id.etApiKey)
        tvTestResult = findViewById(R.id.tvTestResult)
        tvUpdateStatus = findViewById(R.id.tvUpdateStatus)
        spAsrProvider = findViewById(R.id.spAsrProvider)
        tvAsrStatus = findViewById(R.id.tvAsrStatus)
        spWhisperModel = findViewById(R.id.spWhisperModel)
        spTranslationModel = findViewById(R.id.spTranslationModel)
        cbIncludeOriginal = findViewById(R.id.cbIncludeOriginal)

        val providerAdapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            AppConfig.PROVIDER_LABELS
        )
        spProviderSetting.adapter = providerAdapter
        val pIdx = AppConfig.PROVIDER_ORDER.indexOf(config.translationProvider).coerceAtLeast(0)
        spProviderSetting.setSelection(pIdx)

        etGeminiKey.setText(config.geminiApiKey)
        etApiKey.setText(config.apiKey)
        cbIncludeOriginal.isChecked = config.includeOriginal

        val geminiAdapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            AppConfig.GEMINI_MODELS
        )
        spGeminiModel.adapter = geminiAdapter
        val gIdx = AppConfig.GEMINI_MODELS.indexOf(config.geminiModel)
        if (gIdx >= 0) spGeminiModel.setSelection(gIdx)

        val asrAdapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            AppConfig.ASR_PROVIDER_LABELS
        )
        spAsrProvider.adapter = asrAdapter
        val asrIdx = AppConfig.ASR_PROVIDER_ORDER.indexOf(config.asrProvider).coerceAtLeast(0)
        spAsrProvider.setSelection(asrIdx)

        val bundled = LocalSenseVoiceRecognizer(applicationContext).isModelBundled()
        tvAsrStatus.text = if (bundled) {
            "状态：已内置 SenseVoice INT8 离线模型，无需 Groq Key 即可本地语音转写。"
        } else {
            "状态：当前包未内置离线模型，将回退至 Groq Whisper。"
        }

        val whisperAdapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            AppConfig.WHISPER_MODELS
        )
        spWhisperModel.adapter = whisperAdapter
        val wIdx = AppConfig.WHISPER_MODELS.indexOf(config.whisperModel)
        if (wIdx >= 0) spWhisperModel.setSelection(wIdx)

        val transAdapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            AppConfig.TRANSLATION_MODELS
        )
        spTranslationModel.adapter = transAdapter
        val tIdx = AppConfig.TRANSLATION_MODELS.indexOf(config.translationModel)
        if (tIdx >= 0) spTranslationModel.setSelection(tIdx)

        val container = findViewById<LinearLayout>(R.id.llLanguages)
        for (lang in config.getLanguages()) {
            val cb = CheckBox(this).apply {
                text = "${lang.name} (${lang.code}) · ${lang.nativeName}"
                isChecked = lang.enabled
                setTextColor(getColor(R.color.text_primary))
            }
            container.addView(cb)
            langCheckboxes[lang.code] = cb
        }

        findViewById<TextView>(R.id.tvApkVersion).text =
            "当前 Android APK 版本：v${BuildConfig.VERSION_NAME}（build ${BuildConfig.VERSION_CODE}）"

        findViewById<Button>(R.id.btnBack).setOnClickListener { finish() }

        val btnToggleKey = findViewById<Button>(R.id.btnToggleKey)
        btnToggleKey.setOnClickListener {
            keyVisible = !keyVisible
            val inputType = if (keyVisible) {
                InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
            } else {
                InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            etApiKey.inputType = inputType
            etGeminiKey.inputType = inputType
            etApiKey.setSelection(etApiKey.text.length)
            btnToggleKey.text = if (keyVisible) "隐藏密钥" else "显示密钥"
        }

        findViewById<Button>(R.id.btnTestKey).setOnClickListener { testConnection() }
        findViewById<Button>(R.id.btnSave).setOnClickListener { saveSettings() }
        findViewById<Button>(R.id.btnCheckUpdate).setOnClickListener { checkApkUpdate() }
    }

    private fun testConnection() {
        val provider = AppConfig.PROVIDER_ORDER.getOrElse(spProviderSetting.selectedItemPosition) {
            AppConfig.PROVIDER_GOOGLE_FREE
        }
        val geminiKey = etGeminiKey.text.toString().trim()
        val geminiModel = spGeminiModel.selectedItem.toString()
        val groqKey = etApiKey.text.toString().trim()
        val groqModel = spTranslationModel.selectedItem.toString()

        tvTestResult.text = "正在测试当前翻译服务…"
        executor.execute {
            try {
                val msg = translatorClient.testProvider(
                    provider = provider,
                    geminiApiKey = geminiKey,
                    geminiModel = geminiModel,
                    groqApiKey = groqKey,
                    groqModel = groqModel
                )
                mainHandler.post {
                    tvTestResult.text = msg
                }
            } catch (exc: Exception) {
                mainHandler.post {
                    tvTestResult.text = exc.message ?: "测试失败"
                }
            }
        }
    }

    private fun saveSettings() {
        val enabled = langCheckboxes.filterValues { it.isChecked }.keys.toSet()
        if (enabled.isEmpty()) {
            Toast.makeText(this, "请至少启用一种目标语言", Toast.LENGTH_SHORT).show()
            return
        }
        config.translationProvider = AppConfig.PROVIDER_ORDER.getOrElse(spProviderSetting.selectedItemPosition) {
            AppConfig.PROVIDER_GOOGLE_FREE
        }
        config.geminiApiKey = etGeminiKey.text.toString().trim()
        config.geminiModel = spGeminiModel.selectedItem.toString()
        config.apiKey = etApiKey.text.toString().trim()
        config.asrProvider = AppConfig.ASR_PROVIDER_ORDER.getOrElse(spAsrProvider.selectedItemPosition) {
            AppConfig.ASR_PROVIDER_AUTO
        }
        config.whisperModel = spWhisperModel.selectedItem.toString()
        config.translationModel = spTranslationModel.selectedItem.toString()
        config.includeOriginal = cbIncludeOriginal.isChecked
        config.setEnabledCodes(enabled)
        Toast.makeText(this, "设置已保存", Toast.LENGTH_SHORT).show()
        finish()
    }

    private fun checkApkUpdate() {
        tvUpdateStatus.text = "正在检查 apk-v* 最新版本…"
        executor.execute {
            try {
                val info = updater.checkLatestApkRelease(BuildConfig.VERSION_NAME)
                mainHandler.post {
                    if (info == null) {
                        tvUpdateStatus.text = "当前 v${BuildConfig.VERSION_NAME} 已是最新 APK 版本。"
                    } else {
                        tvUpdateStatus.text = "发现新版本 v${info.version}：${info.assetName}"
                        AlertDialog.Builder(this)
                            .setTitle("发现新版本 v${info.version}")
                            .setMessage("文件：${info.assetName}\n是否立即下载并安装更新？")
                            .setPositiveButton("下载更新") { _, _ -> downloadAndInstall(info) }
                            .setNegativeButton("稍后", null)
                            .show()
                    }
                }
            } catch (exc: Exception) {
                mainHandler.post {
                    tvUpdateStatus.text = exc.message ?: "检查更新失败"
                }
            }
        }
    }

    private fun downloadAndInstall(info: ApkReleaseInfo) {
        tvUpdateStatus.text = "正在下载 v${info.version}…"
        executor.execute {
            try {
                val file = updater.downloadApk(this, info)
                mainHandler.post {
                    try {
                        tvUpdateStatus.text = "下载完成，正在调起安装器…"
                        updater.installApk(this, file)
                    } catch (exc: Exception) {
                        tvUpdateStatus.text = "无法调起安装器：${exc.message}"
                    }
                }
            } catch (exc: Exception) {
                mainHandler.post {
                    tvUpdateStatus.text = exc.message ?: "下载失败"
                }
            }
        }
    }

    override fun onDestroy() {
        executor.shutdownNow()
        super.onDestroy()
    }
}
