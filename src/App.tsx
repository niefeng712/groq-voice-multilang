import { useEffect, useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Check,
  Copy,
  Download,
  FileCode2,
  FolderGit2,
  Keyboard,
  Mic,
  Plus,
  RotateCcw,
  Trash2,
} from 'lucide-react';

interface LanguageItem {
  code: string;
  name: string;
  native_name: string;
  enabled: boolean;
}

const DEFAULT_LANGUAGES: LanguageItem[] = [
  { code: 'en', name: '英语', native_name: 'English', enabled: true },
  { code: 'ja', name: '日语', native_name: '日本語', enabled: true },
  { code: 'ko', name: '韩语', native_name: '한국어', enabled: true },
  { code: 'fr', name: '法语', native_name: 'Français', enabled: true },
  { code: 'de', name: '德语', native_name: 'Deutsch', enabled: true },
  { code: 'es', name: '西班牙语', native_name: 'Español', enabled: true },
  { code: 'pt', name: '葡萄牙语', native_name: 'Português', enabled: true },
  { code: 'ru', name: '俄语', native_name: 'Русский', enabled: true },
  { code: 'ar', name: '阿拉伯语', native_name: 'العربية', enabled: true },
  { code: 'it', name: '意大利语', native_name: 'Italiano', enabled: true },
  { code: 'th', name: '泰语', native_name: 'ไทย', enabled: true },
  { code: 'vi', name: '越南语', native_name: 'Tiếng Việt', enabled: true },
];

const SAMPLE_TRANSLATIONS: Record<string, string> = {
  en: 'Could you please summarize the key changes in this pull request?',
  ja: 'このプルリクエストの主な変更点を要約していただけますか？',
  ko: '이 풀 리퀘스트의 주요 변경 사항을 요약해 주실 수 있나요?',
  fr: 'Pourriez-vous résumer les principaux changements de cette pull request ?',
  de: 'Könnten Sie die wichtigsten Änderungen in diesem Pull Request zusammenfassen?',
  es: '¿Podrías resumir los cambios principales de este pull request?',
  pt: 'Você poderia resumir as principais alterações deste pull request?',
  ru: 'Не могли бы вы кратко описать основные изменения в этом pull request?',
  ar: 'هل يمكنك تلخيص التغييرات الرئيسية في طلب السحب هذا؟',
  it: 'Potresti riassumere le modifiche principali di questa pull request?',
  th: 'คุณช่วยสรุปการเปลี่ยนแปลงหลักใน pull request นี้ได้ไหม',
  vi: 'Bạn có thể tóm tắt những thay đổi chính trong pull request này không?',
};

const SAMPLE_SOURCE = '你能帮我总结一下这个 PR 的主要改动吗？';

const REPO_FILES = [
  { path: 'src/main.py', desc: '系统托盘、单实例锁、全局信号桥与异步任务编排' },
  { path: 'src/config.py', desc: '便携 config.json 原子读写、默认 12 语种与本地模型配置' },
  { path: 'src/local_asr.py', desc: '本地离线语音识别（SenseVoice ONNX / Whisper ONNX / faster-whisper）' },
  { path: 'src/translator.py', desc: '统一多服务翻译（Google 免费 / 微软免费 / Gemini / Groq）' },
  { path: 'src/groq_client.py', desc: 'Groq Whisper 语音转写与 JSON 批量翻译封装' },
  { path: 'src/recorder.py', desc: 'sounddevice 内存 PCM16 WAV 录音与电平回调' },
  { path: 'src/hotkey.py', desc: 'pynput 全局快捷键（切换模式与按住说话）' },
  { path: 'src/injector.py', desc: 'Windows HWND 焦点恢复、自动抓取输入框与 Ctrl+V 替换回填' },
  { path: 'src/ui/floating_window.py', desc: 'PySide6 光标气泡浮窗（无系统置顶、1-9 / F1-F12 快选）' },
  { path: 'src/ui/settings_dialog.py', desc: '多服务 API 测试、内嵌检查更新状态栏（无弹窗遮挡）' },
  { path: 'src/ui/icon.py', desc: 'QPainter 程序化绘制多尺寸托盘图标（录音中切为红色）' },
  { path: 'src/ui/styles.py', desc: '深色 slate PySide6 QSS 样式表' },
  { path: 'src/updater.py', desc: 'Windows EXE 客户端内检查更新（仅 exe-v*）、SHA256 校验与自动替换重启' },
  { path: 'scripts/generate_icon.py', desc: '纯标准库生成多尺寸 assets/icon.ico' },
  { path: 'scripts/next_version.py', desc: '双端独立十进制进位版本号计算（0.0.9→0.1.0，0.9.9→1.0.0）' },
  { path: '.github/workflows/build-windows.yml', desc: 'windows-latest 自动发布 exe-v* GitHub Release 与 Artifact' },
  { path: '.github/workflows/build-android.yml', desc: 'ubuntu-latest 自动发布签名版 apk-v* GitHub Release 与 Artifact' },
  { path: 'android/', desc: '原生 Kotlin Android 客户端（语音转写/多语言卡片/快捷磁贴/APK 内更新）' },
  { path: 'tests/test_core.py', desc: '核心逻辑单元测试（配置/JSON 解析/快捷键/WAV/版本进位与隔离）' },
  { path: 'config.example.json', desc: '无密钥配置模板' },
  { path: 'requirements.txt', desc: 'Python 3.11+ 依赖清单' },
  { path: 'README.md', desc: '完整中文使用说明、双端发布流程与排查指南' },
];

type SectionId = 'preview' | 'config' | 'workflow';

export default function App() {
  const [activeTab, setActiveTab] = useState<SectionId>('preview');
  const [sourceText, setSourceText] = useState(SAMPLE_SOURCE);
  const [autoEnter, setAutoEnter] = useState(false);
  const [includeOriginal, setIncludeOriginal] = useState(true);
  const [restoreClipboard, setRestoreClipboard] = useState(true);
  const [restoreDelayMs, setRestoreDelayMs] = useState(600);
  const [hotkey, setHotkey] = useState('Alt+Space');
  const [hotkeyMode, setHotkeyMode] = useState<'toggle' | 'hold'>('toggle');
  const [whisperModel, setWhisperModel] = useState('whisper-large-v3-turbo');
  const [translationModel, setTranslationModel] = useState('openai/gpt-oss-20b');
  const [languages, setLanguages] = useState<LanguageItem[]>(DEFAULT_LANGUAGES);
  const [newCode, setNewCode] = useState('');
  const [newName, setNewName] = useState('');
  const [newNative, setNewNative] = useState('');
  const [lastInjected, setLastInjected] = useState<{ code: string; name: string; text: string } | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const enabledLanguages = useMemo(
    () => languages.filter((item) => item.enabled),
    [languages]
  );

  const configJson = useMemo(() => {
    return JSON.stringify(
      {
        translation_provider: 'google_free',
        gemini_api_key: '',
        gemini_model: 'gemini-2.5-flash',
        groq_api_key: '',
        asr_provider: 'auto',
        local_model_dir: '',
        local_model_name: '',
        whisper_model: whisperModel,
        whisper_language: 'zh',
        translation_model: translationModel,
        hotkey,
        hotkey_mode: hotkeyMode,
        hotkey_auto_record: false,
        hotkey_auto_capture: true,
        popup_near_cursor: true,
        include_original: includeOriginal,
        auto_enter: autoEnter,
        restore_clipboard: restoreClipboard,
        restore_clipboard_delay_ms: restoreDelayMs,
        audio_device: null,
        audio_sample_rate: 16000,
        max_record_seconds: 120,
        request_timeout: 30,
        languages,
      },
      null,
      2
    );
  }, [
    autoEnter,
    hotkey,
    hotkeyMode,
    includeOriginal,
    languages,
    restoreClipboard,
    restoreDelayMs,
    translationModel,
    whisperModel,
  ]);

  const handleSelectCard = (code: string, name: string, text: string) => {
    setLastInjected({ code, name, text });
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
  };

  useEffect(() => {
    if (activeTab !== 'preview') return;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'TEXTAREA' || target.tagName === 'INPUT' || target.tagName === 'SELECT')) {
        return;
      }
      if (event.key === '0' && includeOriginal && sourceText.trim()) {
        handleSelectCard('zh', '填入原中文', sourceText.trim());
        return;
      }
      if (event.key >= '1' && event.key <= '9') {
        const idx = Number(event.key) - 1;
        const lang = enabledLanguages[idx];
        if (lang) {
          const text = SAMPLE_TRANSLATIONS[lang.code] ?? `[${lang.name} 译文预览] ${sourceText}`;
          handleSelectCard(lang.code, lang.name, text);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeTab, enabledLanguages, includeOriginal, sourceText]);

  const copyText = (key: string, text: string) => {
    navigator.clipboard?.writeText(text).catch(() => {});
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey(null), 1600);
  };

  const downloadConfig = () => {
    const blob = new Blob([configJson + '\n'], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'config.json';
    link.click();
    URL.revokeObjectURL(url);
  };

  const toggleLanguage = (code: string) => {
    setLanguages((prev) =>
      prev.map((item) => (item.code === code ? { ...item, enabled: !item.enabled } : item))
    );
  };

  const moveLanguage = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= languages.length) return;
    setLanguages((prev) => {
      const next = [...prev];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };

  const removeLanguage = (code: string) => {
    setLanguages((prev) => prev.filter((item) => item.code !== code));
  };

  const addLanguage = () => {
    const code = newCode.trim().toLowerCase();
    const name = newName.trim();
    if (!code || !name) return;
    if (languages.some((item) => item.code === code)) return;
    setLanguages((prev) => [
      ...prev,
      { code, name, native_name: newNative.trim() || name, enabled: true },
    ]);
    setNewCode('');
    setNewName('');
    setNewNative('');
  };

  const releaseCmd = `# 触发 Windows EXE（自动从 exe-v0.0.1 递增）\ngit tag exe-v0.0.1 && git push origin exe-v0.0.1\n\n# 触发 Android APK（独立从 apk-v0.0.1 递增）\ngit tag apk-v0.0.1 && git push origin apk-v0.0.1`;

  return (
    <div className="min-h-screen bg-[#0b0f16] text-slate-200">
      {/* Top Bar Contract: 3 clean zones */}
      <header className="border-b border-slate-800/80 bg-[#0d121b]">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-8 px-6 py-4">
          <button
            type="button"
            onClick={() => setActiveTab('preview')}
            className="text-left text-base font-semibold tracking-tight text-slate-100 whitespace-nowrap shrink-0 cursor-pointer"
          >
            文本语音多语言
          </button>

          <nav className="flex items-center gap-6 text-sm">
            <button
              type="button"
              onClick={() => setActiveTab('preview')}
              className={`whitespace-nowrap shrink-0 pb-1 border-b-2 transition-colors cursor-pointer ${
                activeTab === 'preview'
                  ? 'border-teal-400 text-slate-100 font-medium'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              浮窗交互预览
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('config')}
              className={`whitespace-nowrap shrink-0 pb-1 border-b-2 transition-colors cursor-pointer ${
                activeTab === 'config'
                  ? 'border-teal-400 text-slate-100 font-medium'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              配置与语种生成
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('workflow')}
              className={`whitespace-nowrap shrink-0 pb-1 border-b-2 transition-colors cursor-pointer ${
                activeTab === 'workflow'
                  ? 'border-teal-400 text-slate-100 font-medium'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              仓库与打包流程
            </button>
          </nav>

          <button
            type="button"
            onClick={downloadConfig}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-xs font-medium text-white hover:bg-teal-500 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
          >
            <Download className="h-3.5 w-3.5" />
            导出 config.json
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-10">
        {/* Compact Intro */}
        <section className="mb-10 flex flex-col gap-3 border-b border-slate-800/70 pb-8">
          <h1 className="max-w-3xl text-3xl font-semibold tracking-tight text-slate-50 [text-wrap:balance]">
            文本语音多语言 · 翻译回填工具
          </h1>
          <p className="max-w-3xl text-sm leading-6 text-slate-400">
            默认启用 <strong>Google 免费翻译（免 Key）</strong>，支持一键切换 <strong>微软免费 / Gemini API / Groq API</strong>；已去除右下角弹窗与强行桌面置顶（仅在本软件窗口内保持子对话框靠前）。Windows EXE 与 Android APK 版本号各自独立从 <span className="font-mono text-slate-200">v0.0.1</span> 按 <span className="font-mono text-slate-200">0.0.9 → 0.1.0 → 0.9.9 → 1.0.0</span> 进位。
          </p>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 text-xs text-slate-400">
            <span>Google / 微软免费免 Key</span>
            <span aria-hidden="true">·</span>
            <span>Gemini / Groq 可选</span>
            <span aria-hidden="true">·</span>
            <span>PySide6 光标浮窗（不遮挡其他软件）</span>
            <span aria-hidden="true">·</span>
            <span>本地离线模型 (SenseVoice / Whisper)</span>
            <span aria-hidden="true">·</span>
            <span className="tabular-nums">{enabledLanguages.length} 个启用语种</span>
          </div>
        </section>

        {activeTab === 'preview' && (
          <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-12">
            {/* Left: Interactive Floating Window Simulation */}
            <div className="lg:col-span-7">
              <div className="rounded-xl border border-slate-700/80 bg-[#11161f]">
                {/* Window Header */}
                <div className="flex items-center justify-between border-b border-slate-800 bg-[#151b26] px-4 py-3 rounded-t-xl">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="text-sm font-semibold text-slate-100 whitespace-nowrap">文本语音多语言</span>
                    <span className="text-xs text-slate-400 truncate">· 目标：Google Gemini - Chrome</span>
                  </div>
                  <span className="font-mono text-xs text-slate-400 whitespace-nowrap shrink-0">{hotkey}</span>
                </div>

                <div className="space-y-4 p-4">
                  {/* Mock Record Strip */}
                  <div className="flex items-center justify-between gap-4 rounded-lg border border-slate-700/70 bg-[#1a2230] px-3.5 py-2.5">
                    <div className="flex items-center gap-3">
                      <Mic className="h-4 w-4 text-teal-400 shrink-0" />
                      <span className="text-xs font-medium text-slate-200">
                        {hotkeyMode === 'toggle' ? '切换模式：再按快捷键结束' : '按住模式：松开快捷键结束'}
                      </span>
                    </div>
                    <span className="font-mono text-xs tabular-nums text-slate-400">00:04</span>
                  </div>

                  {/* Editable Chinese input */}
                  <div className="space-y-2">
                    <label htmlFor="preview-zh" className="block text-xs font-medium text-slate-400">
                      识别 / 输入的中文原文（直接修改可同步更新预览）
                    </label>
                    <textarea
                      id="preview-zh"
                      rows={2}
                      value={sourceText}
                      onChange={(e) => setSourceText(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0c1017] px-3 py-2 text-sm text-slate-100 focus:border-teal-400 focus:outline-none"
                    />
                  </div>

                  {/* Scrollable Language Cards */}
                  <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
                    {enabledLanguages.map((lang, idx) => {
                      const num = idx + 1;
                      const shortcut = String(num);
                      const fHint = num >= 10 && num <= 12 ? `F${num}` : '';
                      const text =
                        sourceText.trim() === SAMPLE_SOURCE
                          ? SAMPLE_TRANSLATIONS[lang.code] ?? `[${lang.name} 译文] ${sourceText}`
                          : SAMPLE_TRANSLATIONS[lang.code]
                            ? `${SAMPLE_TRANSLATIONS[lang.code]}（实际运行时由 ${translationModel} 实时生成）`
                            : `${sourceText}`;
                      return (
                        <button
                          key={lang.code}
                          type="button"
                          onClick={() => handleSelectCard(lang.code, lang.name, text)}
                          className="flex w-full items-start gap-3 rounded-lg border border-slate-800 bg-[#171e2b] px-3 py-2.5 text-left transition-colors hover:border-teal-500/80 hover:bg-[#1e2838] cursor-pointer"
                        >
                          <span className="flex h-5 min-w-[26px] shrink-0 items-center justify-center rounded border border-slate-700 bg-[#0d121a] px-1 font-mono text-[11px] font-semibold tabular-nums text-teal-300">
                            {shortcut}
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="mb-1 flex items-center justify-between gap-2 text-[11px]">
                              <span className="flex items-center gap-1.5">
                                <span className="font-medium text-slate-300">{lang.name}</span>
                                <span className="text-slate-500">· {lang.native_name}</span>
                              </span>
                              {fHint && <span className="font-mono text-[10px] text-slate-500">{fHint}</span>}
                            </span>
                            <span
                              dir={lang.code === 'ar' ? 'rtl' : 'ltr'}
                              className="block text-sm leading-5 text-slate-100"
                            >
                              {text}
                            </span>
                          </span>
                        </button>
                      );
                    })}

                    {includeOriginal && sourceText.trim() && (
                      <button
                        type="button"
                        onClick={() => handleSelectCard('zh', '填入原中文', sourceText.trim())}
                        className="flex w-full items-start gap-3 rounded-lg border border-slate-700/80 bg-[#151c27] px-3 py-2.5 text-left transition-colors hover:border-sky-400/80 hover:bg-[#1d2636] cursor-pointer"
                      >
                        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded border border-slate-700 bg-[#0d121a] font-mono text-[11px] font-semibold text-sky-300">
                          0
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="mb-1 block text-[11px] font-medium text-slate-300">
                            填入原中文 · 原文
                          </span>
                          <span className="block text-sm leading-5 text-slate-100">{sourceText}</span>
                        </span>
                      </button>
                    )}
                  </div>
                </div>

                {/* Window Footer */}
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-b-xl border-t border-slate-800 bg-[#151b26] px-4 py-3 text-xs">
                  <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={autoEnter}
                      onChange={(e) => setAutoEnter(e.target.checked)}
                      className="h-4 w-4 accent-teal-500"
                    />
                    <span>填入后自动按回车发送</span>
                  </label>
                  <span className="text-slate-500">按键盘 1–9 或 0 快速模拟回填</span>
                </div>
              </div>
            </div>

            {/* Right: Flow & Selection Readout */}
            <div className="space-y-6 lg:col-span-5">
              <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5">
                <h2 className="mb-3 text-sm font-semibold text-slate-100">模拟回填结果</h2>
                {lastInjected ? (
                  <div className="space-y-2.5 text-sm">
                    <div className="flex items-center gap-2 text-xs text-slate-400">
                      <span>已复制并模拟粘贴</span>
                      <span aria-hidden="true">·</span>
                      <span className="text-teal-300">{lastInjected.name} ({lastInjected.code})</span>
                      {autoEnter && (
                        <>
                          <span aria-hidden="true">·</span>
                          <span>自动发送 Enter</span>
                        </>
                      )}
                    </div>
                    <p
                      dir={lastInjected.code === 'ar' ? 'rtl' : 'ltr'}
                      className="rounded-lg border border-slate-800 bg-[#0c1017] p-3 text-slate-100 leading-6"
                    >
                      {lastInjected.text}
                    </p>
                    <p className="text-xs text-slate-500">
                      {restoreClipboard
                        ? `桌面端将在粘贴完成 ${restoreDelayMs}ms 后自动恢复你原本的剪贴板文本。`
                        : '当前已关闭剪贴板自动恢复，译文将保留在剪贴板中。'}
                    </p>
                  </div>
                ) : (
                  <p className="text-sm text-slate-400 leading-6">
                    点击左侧任意语言卡片，或直接按下键盘数字键 <span className="font-mono text-slate-200">1</span>–<span className="font-mono text-slate-200">9</span> / <span className="font-mono text-slate-200">0</span>，可体验回填行为与剪贴板复制。
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5">
                <h2 className="mb-4 text-sm font-semibold text-slate-100">Windows 端核心执行链路</h2>
                <ol className="space-y-3 text-xs leading-5 text-slate-300">
                  <li className="flex gap-3">
                    <span className="font-mono text-teal-400 tabular-nums">01</span>
                    <span>按下 <span className="font-mono text-slate-100">{hotkey}</span> 前记录原窗口 HWND，支持浏览器网页及微信 / Discord / VS Code / Office。</span>
                  </li>
                  <li className="flex gap-3">
                    <span className="font-mono text-teal-400 tabular-nums">02</span>
                    <span>内存采集 16kHz 单声道 PCM16 WAV，调用 Groq Whisper <span className="font-mono text-slate-100">{whisperModel}</span> 转写为中文。</span>
                  </li>
                  <li className="flex gap-3">
                    <span className="font-mono text-teal-400 tabular-nums">03</span>
                    <span>单次调用 <span className="font-mono text-slate-100">{translationModel}</span>，强制 <span className="font-mono text-slate-100">json_object</span> 一次返回全部启用语种。</span>
                  </li>
                  <li className="flex gap-3">
                    <span className="font-mono text-teal-400 tabular-nums">04</span>
                    <span>选中卡片后先隐藏浮窗，通过 <span className="font-mono text-slate-100">AttachThreadInput</span> 恢复焦点、释放残留 Alt 键，写入剪贴板并发送 Ctrl+V。</span>
                  </li>
                </ol>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'config' && (
          <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-12">
            {/* Form controls */}
            <div className="space-y-6 lg:col-span-7">
              <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5 space-y-4">
                <div className="flex items-center gap-2">
                  <Keyboard className="h-4 w-4 text-teal-400" />
                  <h2 className="text-sm font-semibold text-slate-100">模型、快捷键与回填选项</h2>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <label className="space-y-1.5 text-xs">
                    <span className="text-slate-400">语音识别模型</span>
                    <select
                      value={whisperModel}
                      onChange={(e) => setWhisperModel(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0c1017] px-3 py-2 text-sm text-slate-100"
                    >
                      <option value="whisper-large-v3-turbo">whisper-large-v3-turbo</option>
                      <option value="whisper-large-v3">whisper-large-v3</option>
                    </select>
                  </label>

                  <label className="space-y-1.5 text-xs">
                    <span className="text-slate-400">翻译 LLM 模型</span>
                    <select
                      value={translationModel}
                      onChange={(e) => setTranslationModel(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0c1017] px-3 py-2 text-sm text-slate-100"
                    >
                      <option value="openai/gpt-oss-20b">openai/gpt-oss-20b</option>
                      <option value="openai/gpt-oss-120b">openai/gpt-oss-120b</option>
                      <option value="qwen/qwen3.8-27b">qwen/qwen3.8-27b</option>
                    </select>
                  </label>

                  <label className="space-y-1.5 text-xs">
                    <span className="text-slate-400">全局快捷键</span>
                    <input
                      type="text"
                      value={hotkey}
                      onChange={(e) => setHotkey(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0c1017] px-3 py-2 font-mono text-sm text-slate-100"
                    />
                  </label>

                  <label className="space-y-1.5 text-xs">
                    <span className="text-slate-400">触发模式</span>
                    <select
                      value={hotkeyMode}
                      onChange={(e) => setHotkeyMode(e.target.value as 'toggle' | 'hold')}
                      className="w-full rounded-lg border border-slate-700 bg-[#0c1017] px-3 py-2 text-sm text-slate-100"
                    >
                      <option value="toggle">按一下开始 / 再按结束</option>
                      <option value="hold">按住说话 / 松开结束</option>
                    </select>
                  </label>
                </div>

                <div className="grid grid-cols-1 gap-3 pt-2 text-xs text-slate-300 sm:grid-cols-2">
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={includeOriginal}
                      onChange={(e) => setIncludeOriginal(e.target.checked)}
                      className="h-4 w-4 accent-teal-500"
                    />
                    <span>保留「填入原中文」选项</span>
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={autoEnter}
                      onChange={(e) => setAutoEnter(e.target.checked)}
                      className="h-4 w-4 accent-teal-500"
                    />
                    <span>回填后自动按回车发送</span>
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={restoreClipboard}
                      onChange={(e) => setRestoreClipboard(e.target.checked)}
                      className="h-4 w-4 accent-teal-500"
                    />
                    <span>粘贴后恢复原剪贴板</span>
                  </label>
                  <label className="inline-flex items-center gap-2">
                    <span className="text-slate-400 whitespace-nowrap">恢复延时 (ms)</span>
                    <input
                      type="number"
                      min={50}
                      max={5000}
                      step={50}
                      value={restoreDelayMs}
                      onChange={(e) => setRestoreDelayMs(Number(e.target.value) || 300)}
                      className="w-24 rounded-md border border-slate-700 bg-[#0c1017] px-2 py-1 font-mono text-xs tabular-nums text-slate-100"
                    />
                  </label>
                </div>
              </div>

              {/* Language manager */}
              <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5 space-y-4">
                <div className="flex items-center justify-between gap-4">
                  <h2 className="text-sm font-semibold text-slate-100">
                    目标语言列表（{enabledLanguages.length} / {languages.length} 已启用）
                  </h2>
                  <button
                    type="button"
                    onClick={() => setLanguages(DEFAULT_LANGUAGES)}
                    className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    恢复默认
                  </button>
                </div>

                <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-800">
                  <table className="w-full text-left text-xs">
                    <thead className="sticky top-0 bg-[#151b26] text-slate-400">
                      <tr>
                        <th className="px-3 py-2 font-medium">启用</th>
                        <th className="px-3 py-2 font-medium">代码</th>
                        <th className="px-3 py-2 font-medium">中文名</th>
                        <th className="px-3 py-2 font-medium">母语名</th>
                        <th className="px-3 py-2 text-right font-medium">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/80">
                      {languages.map((lang, idx) => (
                        <tr key={lang.code} className="hover:bg-[#161e2b]">
                          <td className="px-3 py-2">
                            <input
                              type="checkbox"
                              checked={lang.enabled}
                              onChange={() => toggleLanguage(lang.code)}
                              className="h-3.5 w-3.5 accent-teal-500 cursor-pointer"
                            />
                          </td>
                          <td className="px-3 py-2 font-mono text-slate-200">{lang.code}</td>
                          <td className="px-3 py-2 text-slate-200">{lang.name}</td>
                          <td className="px-3 py-2 text-slate-400">{lang.native_name}</td>
                          <td className="px-3 py-2">
                            <div className="flex items-center justify-end gap-1">
                              <button
                                type="button"
                                aria-label="上移"
                                onClick={() => moveLanguage(idx, -1)}
                                className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 cursor-pointer"
                              >
                                <ArrowUp className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                aria-label="下移"
                                onClick={() => moveLanguage(idx, 1)}
                                className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 cursor-pointer"
                              >
                                <ArrowDown className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                aria-label="删除"
                                onClick={() => removeLanguage(lang.code)}
                                className="rounded p-1 text-slate-400 hover:bg-rose-950/60 hover:text-rose-300 cursor-pointer"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    placeholder="代码 如 nl"
                    value={newCode}
                    onChange={(e) => setNewCode(e.target.value)}
                    className="w-24 rounded-lg border border-slate-700 bg-[#0c1017] px-2.5 py-1.5 font-mono text-xs text-slate-100"
                  />
                  <input
                    type="text"
                    placeholder="中文名 如 荷兰语"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    className="flex-1 min-w-[120px] rounded-lg border border-slate-700 bg-[#0c1017] px-2.5 py-1.5 text-xs text-slate-100"
                  />
                  <input
                    type="text"
                    placeholder="母语名 如 Nederlands"
                    value={newNative}
                    onChange={(e) => setNewNative(e.target.value)}
                    className="flex-1 min-w-[120px] rounded-lg border border-slate-700 bg-[#0c1017] px-2.5 py-1.5 text-xs text-slate-100"
                  />
                  <button
                    type="button"
                    onClick={addLanguage}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 whitespace-nowrap cursor-pointer"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    添加
                  </button>
                </div>
              </div>
            </div>

            {/* Generated JSON */}
            <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5 lg:col-span-5">
              <div className="mb-3 flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-slate-100">生成的 config.json</h2>
                <button
                  type="button"
                  onClick={() => copyText('config', configJson)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700 cursor-pointer"
                >
                  {copiedKey === 'config' ? <Check className="h-3.5 w-3.5 text-teal-400" /> : <Copy className="h-3.5 w-3.5" />}
                  {copiedKey === 'config' ? '已复制' : '复制'}
                </button>
              </div>
              <p className="mb-3 text-xs leading-5 text-slate-400">
                为保障安全，<span className="font-mono text-slate-200">groq_api_key</span> 默认留空。请导出后放到 <span className="font-mono text-slate-200">%APPDATA%\groq-voice-multilang\config.json</span>，或在首次启动工具的设置界面填入。
              </p>
              <pre className="max-h-[480px] overflow-auto rounded-lg border border-slate-800 bg-[#0c1017] p-3.5 font-mono text-[11px] leading-5 text-slate-300">
                {configJson}
              </pre>
            </div>
          </div>
        )}

        {activeTab === 'workflow' && (
          <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-12">
            <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5 lg:col-span-7">
              <div className="mb-4 flex items-center gap-2">
                <FolderGit2 className="h-4 w-4 text-teal-400" />
                <h2 className="text-sm font-semibold text-slate-100">已创建的桌面工具源码清单</h2>
              </div>
              <div className="divide-y divide-slate-800/80">
                {REPO_FILES.map((file) => (
                  <div key={file.path} className="flex flex-col gap-1 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                    <span className="inline-flex items-center gap-2 font-mono text-xs text-teal-300 shrink-0">
                      <FileCode2 className="h-3.5 w-3.5 text-slate-500" />
                      {file.path}
                    </span>
                    <span className="text-xs text-slate-400 sm:text-right">{file.desc}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-6 lg:col-span-5">
              <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5 space-y-3">
                <h2 className="text-sm font-semibold text-slate-100">双端独立 Release 与自动更新</h2>
                <ol className="space-y-2.5 text-xs leading-5 text-slate-300">
                  <li>1. 同步至 <span className="font-mono text-slate-100">niefeng712/groq-voice-multilang</span>，并确保 Workflow permissions 为 <span className="font-mono text-slate-100">Read and write permissions</span>。</li>
                  <li>2. 手动在 Actions 运行 <span className="font-mono text-slate-100">Build Windows EXE</span> 或 <span className="font-mono text-slate-100">Build Android APK</span>，产物已重命名为 <span className="font-mono text-slate-100">text-voice-multilang-v*</span>。</li>
                  <li>3. Windows EXE 使用 <span className="font-mono text-slate-100">exe-v*</span>、Android APK 使用 <span className="font-mono text-slate-100">apk-v*</span>，两端均支持在应用内检查更新并兼容旧版覆盖升级。</li>
                </ol>
                <div className="relative">
                  <pre className="overflow-x-auto rounded-lg border border-slate-800 bg-[#0c1017] p-3 font-mono text-xs text-slate-200">
                    {releaseCmd}
                  </pre>
                  <button
                    type="button"
                    onClick={() => copyText('release', releaseCmd)}
                    className="absolute right-2 top-2 inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700 cursor-pointer"
                  >
                    {copiedKey === 'release' ? <Check className="h-3 w-3 text-teal-400" /> : <Copy className="h-3 w-3" />}
                    {copiedKey === 'release' ? '已复制' : '复制'}
                  </button>
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-[#11161f] p-5 space-y-2.5">
                <h2 className="text-sm font-semibold text-slate-100">安全与打包保障</h2>
                <ul className="space-y-2 text-xs leading-5 text-slate-400">
                  <li>• 仓库不含任何 API Key，<span className="font-mono text-slate-200">config.json</span> 与签名密钥已写入 <span className="font-mono text-slate-200">.gitignore</span>。</li>
                  <li>• Windows EXE 托盘内置「检查更新」，下载后验证 PE 头与 SHA256 并通过批处理替换重启。</li>
                  <li>• Android 仅需添加 1 个 Secret（<span className="font-mono text-slate-200">ANDROID_KEYSTORE_PASSWORD</span>），云端自动生成 AES-256 加密签名并永久复用，无需本地装 JDK。</li>
                </ul>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
