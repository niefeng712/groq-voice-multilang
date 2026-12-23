package com.niefeng.groqvoice

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity() {

    private lateinit var config: AppConfig
    private val groqClient = GroqClient()
    private val translatorClient = TranslatorClient()
    private val recorder = AudioRecorderHelper()
    private lateinit var localAsr: LocalSenseVoiceRecognizer
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    private lateinit var tvStatus: TextView
    private lateinit var tvTimer: TextView
    private lateinit var tvBanner: TextView
    private lateinit var spProvider: Spinner
    private lateinit var btnRecord: Button
    private lateinit var btnTranslate: Button
    private lateinit var etSource: EditText
    private lateinit var adapter: TranslationAdapter
    private var suppressProviderEvent = false

    private var recordStartMs = 0L
    private val timerRunnable = object : Runnable {
        override fun run() {
            if (recorder.isRecording) {
                val secs = ((System.currentTimeMillis() - recordStartMs) / 1000L).toInt()
                tvTimer.text = String.format("%02d:%02d", secs / 60, secs % 60)
                mainHandler.postDelayed(this, 250)
            }
        }
    }

    private val micPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            startRecording()
        } else {
            showBanner("需要麦克风权限才能进行语音识别。")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        config = AppConfig(this)
        localAsr = LocalSenseVoiceRecognizer(applicationContext)
        tvStatus = findViewById(R.id.tvStatus)
        tvTimer = findViewById(R.id.tvTimer)
        tvBanner = findViewById(R.id.tvBanner)
        spProvider = findViewById(R.id.spProvider)
        btnRecord = findViewById(R.id.btnRecord)
        btnTranslate = findViewById(R.id.btnTranslate)
        etSource = findViewById(R.id.etSource)

        val providerAdapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            AppConfig.PROVIDER_LABELS
        )
        spProvider.adapter = providerAdapter
        syncProviderSpinner()
        spProvider.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (suppressProviderEvent) return
                val chosen = AppConfig.PROVIDER_ORDER.getOrElse(position) { AppConfig.PROVIDER_GOOGLE_FREE }
                if (chosen != config.translationProvider) {
                    config.translationProvider = chosen
                    val cur = etSource.text.toString().trim()
                    if (cur.isNotEmpty() && !config.activeProviderNeedsKey()) {
                        translateText(cur)
                    }
                }
            }

            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
        }

        findViewById<TextView>(R.id.tvVersion).text = "v${BuildConfig.VERSION_NAME}"
        findViewById<Button>(R.id.btnSettings).setOnClickListener {
            startActivity(Intent(this, SettingsActivity::class.java))
        }
        findViewById<Button>(R.id.btnClear).setOnClickListener {
            etSource.setText("")
            adapter.submit(emptyList())
            hideBanner()
        }

        btnRecord.setOnClickListener { toggleRecording() }
        btnTranslate.setOnClickListener {
            val text = etSource.text.toString().trim()
            if (text.isEmpty()) {
                showBanner("请先输入或录制中文内容。")
            } else {
                translateText(text)
            }
        }

        adapter = TranslationAdapter(
            onCopy = { entry -> copyToClipboard(entry) },
            onShare = { entry -> shareText(entry) }
        )
        val rv = findViewById<RecyclerView>(R.id.rvTranslations)
        rv.layoutManager = LinearLayoutManager(this)
        rv.adapter = adapter

        handleIncomingIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        syncProviderSpinner()
    }

    private fun syncProviderSpinner() {
        val idx = AppConfig.PROVIDER_ORDER.indexOf(config.translationProvider).coerceAtLeast(0)
        suppressProviderEvent = true
        spProvider.setSelection(idx)
        suppressProviderEvent = false
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    private fun handleIncomingIntent(intent: Intent?) {
        if (intent == null) return
        val processText = intent.getCharSequenceExtra(Intent.EXTRA_PROCESS_TEXT)?.toString()
        val sharedText = intent.getStringExtra(Intent.EXTRA_TEXT)
        val incoming = processText ?: sharedText
        if (!incoming.isNullOrBlank()) {
            etSource.setText(incoming.trim())
            if (!config.activeProviderNeedsKey()) {
                translateText(incoming.trim())
            }
            return
        }
        if (intent.getBooleanExtra(EXTRA_AUTO_RECORD, false)) {
            intent.removeExtra(EXTRA_AUTO_RECORD)
            mainHandler.postDelayed({
                if (!recorder.isRecording) toggleRecording()
            }, 250)
        }
    }

    private fun shouldUseLocalSenseVoice(): Boolean {
        if (config.asrProvider == AppConfig.ASR_PROVIDER_GROQ) return false
        return localAsr.isModelBundled()
    }

    private fun toggleRecording() {
        if (recorder.isRecording) {
            stopAndTranscribe()
            return
        }
        val useLocal = shouldUseLocalSenseVoice()
        if (config.asrProvider == AppConfig.ASR_PROVIDER_LOCAL && !useLocal) {
            showBanner("未检测到内置 SenseVoice 离线模型，请升级最新完整版 APK 或在设置中切回 Groq Whisper。")
            return
        }
        if (!useLocal && !config.hasApiKey()) {
            showBanner("语音识别需要 Groq API Key（或安装内置 SenseVoice 离线版）；文字翻译可直接用 Google / 微软免费服务。")
            return
        }
        val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (granted) {
            startRecording()
        } else {
            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    private fun startRecording() {
        hideBanner()
        if (!recorder.start()) {
            showBanner("无法启动麦克风，请检查录音权限或是否有其他应用占用。")
            return
        }
        recordStartMs = System.currentTimeMillis()
        tvTimer.text = "00:00"
        tvStatus.text = "正在录音…"
        btnRecord.text = "结束录音"
        btnRecord.backgroundTintList = ContextCompat.getColorStateList(this, R.color.accent_record)
        btnTranslate.isEnabled = false
        mainHandler.post(timerRunnable)
    }

    private fun stopAndTranscribe() {
        mainHandler.removeCallbacks(timerRunnable)
        val (wavBytes, durationMs) = recorder.stop()
        btnRecord.text = "开始录音"
        btnRecord.backgroundTintList = ContextCompat.getColorStateList(this, R.color.accent_teal)
        btnTranslate.isEnabled = true

        if (durationMs < 250 || wavBytes.isEmpty()) {
            tvStatus.text = "准备就绪"
            showBanner("录音时间过短，请重试或直接输入文字。")
            return
        }

        val useLocal = shouldUseLocalSenseVoice()
        tvStatus.text = if (useLocal) {
            "正在使用内置 SenseVoice 离线识别…"
        } else {
            "正在识别中文语音…"
        }
        btnRecord.isEnabled = false
        btnTranslate.isEnabled = false

        executor.execute {
            try {
                val text = if (useLocal) {
                    localAsr.transcribeWavBytes(wavBytes)
                } else {
                    groqClient.transcribeAudio(
                        wavBytes = wavBytes,
                        apiKey = config.apiKey,
                        model = config.whisperModel,
                        language = "zh"
                    )
                }
                mainHandler.post {
                    etSource.setText(text)
                    translateText(text)
                }
            } catch (exc: Exception) {
                mainHandler.post {
                    setIdleUi()
                    showBanner(exc.message ?: "语音识别失败。")
                }
            }
        }
    }

    private fun translateText(source: String) {
        val provider = config.translationProvider
        if (config.activeProviderNeedsKey()) {
            showBanner("当前所选翻译服务需要 API Key，可在上方切换「Google 免费 / 微软免费」或进入设置填写。")
            return
        }
        hideBanner()
        val label = AppConfig.PROVIDER_LABELS.getOrElse(
            AppConfig.PROVIDER_ORDER.indexOf(provider)
        ) { provider }
        tvStatus.text = "正在通过 $label 翻译…"
        btnRecord.isEnabled = false
        btnTranslate.isEnabled = false

        val langs = config.getLanguages()
        val includeOrig = config.includeOriginal
        val geminiKey = config.geminiApiKey
        val geminiModel = config.geminiModel
        val groqKey = config.apiKey
        val groqModel = config.translationModel

        executor.execute {
            try {
                val map = translatorClient.translateBatch(
                    provider = provider,
                    sourceText = source,
                    languages = langs,
                    geminiApiKey = geminiKey,
                    geminiModel = geminiModel,
                    groqApiKey = groqKey,
                    groqModel = groqModel
                )
                val entries = mutableListOf<TranslationEntry>()
                for (lang in langs) {
                    if (!lang.enabled) continue
                    val value = map[lang.code] ?: continue
                    entries.add(
                        TranslationEntry(
                            code = lang.code,
                            label = "${lang.name} · ${lang.nativeName}",
                            text = value
                        )
                    )
                }
                if (includeOrig) {
                    entries.add(TranslationEntry("zh", "填入原中文 · 原文", source))
                }
                mainHandler.post {
                    setIdleUi()
                    adapter.submit(entries)
                }
            } catch (exc: Exception) {
                mainHandler.post {
                    setIdleUi()
                    showBanner(exc.message ?: "多语言翻译失败。")
                }
            }
        }
    }

    private fun setIdleUi() {
        tvStatus.text = "待机（点「开始录音」才开麦克风）"
        btnRecord.isEnabled = true
        btnTranslate.isEnabled = true
    }

    private fun copyToClipboard(entry: TranslationEntry) {
        val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(ClipData.newPlainText(entry.code, entry.text))
        Toast.makeText(this, "已复制 ${entry.label}，切回输入框粘贴即可", Toast.LENGTH_SHORT).show()
    }

    private fun shareText(entry: TranslationEntry) {
        val sendIntent = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, entry.text)
        }
        startActivity(Intent.createChooser(sendIntent, "发送到应用"))
    }

    private fun showBanner(message: String) {
        tvBanner.text = message
        tvBanner.visibility = View.VISIBLE
    }

    private fun hideBanner() {
        tvBanner.visibility = View.GONE
    }

    override fun onDestroy() {
        mainHandler.removeCallbacks(timerRunnable)
        if (recorder.isRecording) recorder.cancel()
        executor.shutdownNow()
        if (::localAsr.isInitialized) localAsr.release()
        super.onDestroy()
    }

    companion object {
        const val EXTRA_AUTO_RECORD = "extra_auto_record"
    }
}
