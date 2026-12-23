package com.niefeng.groqvoice

import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

data class ApkReleaseInfo(
    val tag: String,
    val version: String,
    val assetName: String,
    val downloadUrl: String
)

/**
 * Checks GitHub Releases filtered strictly by 'apk-v*' tags so Windows EXE
 * releases ('exe-v*') never affect Android updates.
 */
class AppUpdater {
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(180, TimeUnit.SECONDS)
        .build()

    fun checkLatestApkRelease(currentVersion: String): ApkReleaseInfo? {
        val req = Request.Builder()
            .url("https://api.github.com/repos/$GITHUB_REPO/releases?per_page=30")
            .header("Accept", "application/vnd.github+json")
            .get()
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IOException("检查更新失败（HTTP ${resp.code}）")
            }
            val body = resp.body?.string().orEmpty()
            val array = JSONArray(body)
            var bestVer: Triple<Int, Int, Int>? = null
            var bestInfo: ApkReleaseInfo? = null

            for (i in 0 until array.length()) {
                val rel = array.optJSONObject(i) ?: continue
                if (rel.optBoolean("draft") || rel.optBoolean("prerelease")) continue
                val tag = rel.optString("tag_name", "").trim()
                if (!tag.startsWith(APK_TAG_PREFIX)) continue

                val parsed = parseVersion(tag) ?: continue
                val assets = rel.optJSONArray("assets") ?: continue
                for (j in 0 until assets.length()) {
                    val asset = assets.optJSONObject(j) ?: continue
                    val name = asset.optString("name", "")
                    if (name.lowercase().endsWith(".apk")) {
                        val url = asset.optString("browser_download_url", "").trim()
                        if (url.isNotEmpty() && (bestVer == null || compare(parsed, bestVer) > 0)) {
                            bestVer = parsed
                            bestInfo = ApkReleaseInfo(
                                tag = tag,
                                version = "${parsed.first}.${parsed.second}.${parsed.third}",
                                assetName = name,
                                downloadUrl = url
                            )
                        }
                        break
                    }
                }
            }

            val current = parseVersion(currentVersion) ?: Triple(0, 0, 1)
            return if (bestVer != null && bestInfo != null && compare(bestVer, current) > 0) {
                bestInfo
            } else {
                null
            }
        }
    }

    fun downloadApk(context: Context, release: ApkReleaseInfo): File {
        val dir = File(context.cacheDir, "updates").apply { mkdirs() }
        val file = File(dir, release.assetName)

        val req = Request.Builder().url(release.downloadUrl).get().build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IOException("下载 APK 失败（HTTP ${resp.code}）")
            }
            val stream = resp.body?.byteStream() ?: throw IOException("下载内容为空")
            file.outputStream().use { out ->
                stream.copyTo(out)
            }
        }
        return file
    }

    fun installApk(context: Context, apkFile: File) {
        val uri = FileProvider.getUriForFile(
            context,
            "${context.packageName}.fileprovider",
            apkFile
        )
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(intent)
    }

    private fun parseVersion(raw: String): Triple<Int, Int, Int>? {
        var text = raw.trim()
        if (text.startsWith(APK_TAG_PREFIX)) {
            text = text.removePrefix(APK_TAG_PREFIX)
        } else if (text.startsWith("v")) {
            text = text.removePrefix("v")
        }
        val match = Regex("^(\\d+)\\.(\\d+)\\.(\\d+)$").matchEntire(text) ?: return null
        return Triple(
            match.groupValues[1].toInt(),
            match.groupValues[2].toInt(),
            match.groupValues[3].toInt()
        )
    }

    private fun compare(a: Triple<Int, Int, Int>, b: Triple<Int, Int, Int>): Int {
        if (a.first != b.first) return a.first.compareTo(b.first)
        if (a.second != b.second) return a.second.compareTo(b.second)
        return a.third.compareTo(b.third)
    }

    companion object {
        const val GITHUB_REPO = "niefeng712/groq-voice-multilang"
        const val APK_TAG_PREFIX = "apk-v"
    }
}
