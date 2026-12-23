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
import android.widget.Button
import android.widget.EditText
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
    private val recorder = AudioRecorderHelper()
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    private lateinit var tvStatus: TextView
    private lateinit var tvTimer: TextView
    private lateinit var tvBanner: TextView
    private lateinit var btnRecord: Button
    private lateinit var btnTranslate: Button
    private lateinit var etSource: EditText
    private lateinit var adapter: TranslationAdapter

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
        tvStatus = findViewById(R.id.tvStatus)
        tvTimer = findViewById(R.id.tvTimer)
        tvBanner = findViewById(R.id.tvBanner)
        btnRecord = findViewById(R.id.btnRecord)
        btnTranslate = findViewById(R.id.btnTranslate)
        etSource = findViewById(R.id.etSource)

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

        if (!config.hasApiKey()) {
            showBanner("首次使用请点击右上角「设置」填入 Groq API Key（gsk_...）。")
        }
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
            if (config.hasApiKey()) {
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

    private fun toggleRecording() {
        if (recorder.isRecording) {
            stopAndTranscribe()
            return
        }
        if (!config.hasApiKey()) {
            showBanner("尚未配置 Groq API Key，请先打开设置填写。")
            startActivity(Intent(this, SettingsActivity::class.java))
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

        tvStatus.text = "正在识别中文语音…"
        btnRecord.isEnabled = false
        btnTranslate.isEnabled = false

        executor.execute {
            try {
                val text = groqClient.transcribeAudio(
                    wavBytes = wavBytes,
                    apiKey = config.apiKey,
                    model = config.whisperModel,
                    language = "zh"
                )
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
        if (!config.hasApiKey()) {
            showBanner("尚未配置 Groq API Key，请在设置中填写。")
            return
        }
        hideBanner()
        tvStatus.text = "正在批量翻译多语言…"
        btnRecord.isEnabled = false
        btnTranslate.isEnabled = false

        val langs = config.getLanguages()
        val includeOrig = config.includeOriginal
        val apiKey = config.apiKey
        val model = config.translationModel

        executor.execute {
            try {
                val map = groqClient.translateBatch(source, langs, apiKey, model)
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
        super.onDestroy()
    }

    companion object {
        const val EXTRA_AUTO_RECORD = "extra_auto_record"
    }
}
