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
    private val groqClient = GroqClient()
    private val updater = AppUpdater()
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    private lateinit var etApiKey: EditText
    private lateinit var tvTestResult: TextView
    private lateinit var spWhisperModel: Spinner
    private lateinit var spTranslationModel: Spinner
    private lateinit var cbIncludeOriginal: CheckBox
    private val langCheckboxes = linkedMapOf<String, CheckBox>()
    private var keyVisible = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)

        config = AppConfig(this)
        etApiKey = findViewById(R.id.etApiKey)
        tvTestResult = findViewById(R.id.tvTestResult)
        spWhisperModel = findViewById(R.id.spWhisperModel)
        spTranslationModel = findViewById(R.id.spTranslationModel)
        cbIncludeOriginal = findViewById(R.id.cbIncludeOriginal)

        etApiKey.setText(config.apiKey)
        cbIncludeOriginal.isChecked = config.includeOriginal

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
            etApiKey.inputType = if (keyVisible) {
                InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
            } else {
                InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            etApiKey.setSelection(etApiKey.text.length)
            btnToggleKey.text = if (keyVisible) "隐藏密钥" else "显示密钥"
        }

        findViewById<Button>(R.id.btnTestKey).setOnClickListener { testConnection() }
        findViewById<Button>(R.id.btnSave).setOnClickListener { saveSettings() }
        findViewById<Button>(R.id.btnCheckUpdate).setOnClickListener { checkApkUpdate() }
    }

    private fun testConnection() {
        val key = etApiKey.text.toString().trim()
        if (key.isEmpty()) {
            tvTestResult.text = "请先填入 Groq API Key。"
            return
        }
        tvTestResult.text = "正在验证连接…"
        executor.execute {
            try {
                val count = groqClient.testApiKey(key)
                mainHandler.post {
                    tvTestResult.text = "连接成功！可用模型数：$count"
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
        config.apiKey = etApiKey.text.toString().trim()
        config.whisperModel = spWhisperModel.selectedItem.toString()
        config.translationModel = spTranslationModel.selectedItem.toString()
        config.includeOriginal = cbIncludeOriginal.isChecked
        config.setEnabledCodes(enabled)
        Toast.makeText(this, "设置已保存", Toast.LENGTH_SHORT).show()
        finish()
    }

    private fun checkApkUpdate() {
        Toast.makeText(this, "正在检查 apk-v* 最新版本…", Toast.LENGTH_SHORT).show()
        executor.execute {
            try {
                val info = updater.checkLatestApkRelease(BuildConfig.VERSION_NAME)
                mainHandler.post {
                    if (info == null) {
                        Toast.makeText(
                            this,
                            "当前 v${BuildConfig.VERSION_NAME} 已是最新 APK 版本",
                            Toast.LENGTH_SHORT
                        ).show()
                    } else {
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
                    Toast.makeText(this, exc.message ?: "检查更新失败", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun downloadAndInstall(info: ApkReleaseInfo) {
        Toast.makeText(this, "正在下载 v${info.version}…", Toast.LENGTH_SHORT).show()
        executor.execute {
            try {
                val file = updater.downloadApk(this, info)
                mainHandler.post {
                    try {
                        updater.installApk(this, file)
                    } catch (exc: Exception) {
                        Toast.makeText(this, "无法调起安装器：${exc.message}", Toast.LENGTH_LONG).show()
                    }
                }
            } catch (exc: Exception) {
                mainHandler.post {
                    Toast.makeText(this, exc.message ?: "下载失败", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    override fun onDestroy() {
        executor.shutdownNow()
        super.onDestroy()
    }
}
