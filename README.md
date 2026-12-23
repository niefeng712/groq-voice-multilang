# 文本语音多语言（Windows EXE & Android APK）

系统级桌面与移动端工具：**中文文本 / 语音输入 → 多服务批量翻译选择器 → 一键替换回原输入框**。

兼容所有浏览器网页（Gemini、ChatGPT、Claude、搜索栏等）和任意桌面软件（微信、Discord、VS Code、Office 等），无需安装浏览器插件或逐个域名授权麦克风权限。

## 核心特性

1. **多服务翻译（默认免费免 Key）**：
   - **Google 免费（默认）**：无需任何 API Key，安装即用；
   - **微软免费（Edge）**：无需 API Key，单次批量请求多语种；
   - **Gemini API（可选）**：填写 Gemini API Key，默认 `gemini-2.5-flash` 单次 JSON 批量翻译；
   - **Groq API（可选）**：填写 Groq API Key（`gsk_...`），支持 `openai/gpt-oss-20b` / `openai/gpt-oss-120b` / `qwen/qwen3.8-27b` 批量翻译及 Whisper 语音转写。
   - 主浮窗内自带下拉框，可随时一键切换翻译服务；Windows 与 Android 双端同步支持。
2. **克制无打扰的窗口与通知体验**：
   - **彻底移除所有右下角系统托盘弹窗通知**，状态提示仅在窗口内或设置栏内联显示；
   - **不再强占电脑桌面最前面**：切换浏览器或其他软件时，本软件正常退到后台；仅在本软件内部打开「设置」或提示框时保持在主界面前面，绝不会把弹窗藏到设置窗口后面点不到；
   - **设置内嵌检查更新**：点击「检查更新」直接把结果与「立即下载更新」按钮显示在设置窗口底部状态条里，无需再弹遮挡弹窗。
3. **贴近油猴气泡的操作流程（零扩展）**：
   - 在任意网页或软件输入框打好中文 → 按 `Alt+Space`（默认**不自动开麦克风**）→ 工具自动抓取输入框文字、在鼠标光标附近弹出浮窗并立即翻译 → 直接按 `1`～`9` / `F1`～`F12`（或点击卡片）→ 自动隐藏浮窗并将原输入框中文替换为目标语种。
   - > 技术说明：浏览器安全沙盒会隔离网页输入框 DOM，不装浏览器扩展的情况下，独立 `.exe` 无法像油猴脚本那样在每次敲击键盘时实时镜像网页文本；使用 `Alt+Space` 自动抓取 + 光标旁弹出 + 数字键覆盖替换是目前零扩展最顺滑的方案。
4. **默认内置 12 语种（全部显示真实编号 `1`～`12`）**：
   英语 (`en`)、日语 (`ja`)、韩语 (`ko`)、法语 (`fr`)、德语 (`de`)、西班牙语 (`es`)、葡萄牙语 (`pt`)、俄语 (`ru`)、阿拉伯语 (`ar`)、意大利语 (`it`)、泰语 (`th`)、越南语 (`vi`)。
   支持增删、启用/禁用、调整排序，并保留「填入原中文」（快捷键 `0`）。
5. **本地离线语音识别（免 Groq Key）**：
   - 将已有的 `sensevoice`、`whisper-base`、`whisper-small` 三个模型文件夹放到 **EXE 同目录 `models\`**（例如 `E:\文本翻译\models\`），或在「设置 → 本地模型目录」直接浏览选中原目录，即可免 Groq API Key 离线监听转写；
   - 自动识别 `sherpa-onnx`（`model.int8.onnx` / `model.onnx` + `tokens.txt` 或 Whisper encoder/decoder ONNX）及 `faster-whisper`（`model.bin` + `config.json`）。
6. **便携本地配置**：
   - 打包为 EXE 后，配置与日志默认保存在 **EXE 同目录 `config.json` / `app.log`**（若目录只读则回退到 `%APPDATA%\groq-voice-multilang\`）。
   - 仓库不包含任何 API Key，仅提供 `config.example.json`。

## 目录结构

```text
groq-voice-multilang/
├── .github/workflows/
│   ├── build-windows.yml      # GitHub Actions 自动发布 exe-v*（EXE + 便携 ZIP）
│   └── build-android.yml      # GitHub Actions 自动发布签名版 apk-v*
├── android/                   # 原生 Kotlin Android 客户端（多服务翻译 / 快捷磁贴 / APK 内更新）
├── scripts/
│   ├── generate_icon.py       # 零依赖生成多尺寸 icon.ico
│   └── next_version.py        # 双端独立十进制进位版本号计算
├── src/
│   ├── main.py                # 入口、托盘、单实例锁、信号桥与异步流程编排
│   ├── config.py              # 便携 config.json 读写（多服务 / 本地模型 / 12 语种）
│   ├── local_asr.py           # 本地离线模型扫描与推理（SenseVoice / Whisper ONNX / faster-whisper）
│   ├── translator.py          # 统一翻译客户端（Google 免费 / 微软免费 / Gemini / Groq）
│   ├── groq_client.py         # Groq Whisper 语音转写封装
│   ├── recorder.py            # sounddevice 内存 PCM16 WAV 录音与电平回调
│   ├── hotkey.py              # pynput 全局快捷键（切换模式 & 按住说话）
│   ├── injector.py            # Windows HWND 焦点记录、自动抓取、Ctrl+V 替换回填
│   └── ui/
│       ├── floating_window.py # 光标气泡浮窗（无系统置顶、1-9 / F1-F12 快选）
│       ├── settings_dialog.py # 多服务设置对话框与内嵌检查更新状态栏
│       ├── icon.py            # QPainter 托盘图标渲染
│       └── styles.py          # QSS 深色主题样式
├── tests/
│   └── test_core.py           # 核心模块单元测试
├── config.example.json        # 配置模板（无密钥）
├── requirements.txt           # Python 依赖
├── .gitignore
└── README.md
```

## 配置文件位置与便携版说明

打包为 EXE 后，配置与日志默认直接存放在 **EXE 同目录**（方便整个文件夹或 `.zip` 便携包随身携带；若目录只读如 `C:\Program Files`，会自动回退到 `%APPDATA%\groq-voice-multilang\`）：

```text
<EXE 所在目录>\config.json
<EXE 所在目录>\app.log
```

GitHub Release 会同时发布单文件 `text-voice-multilang-vX.Y.Z-windows.exe` 和便携版 `text-voice-multilang-vX.Y.Z-windows-portable.zip`（内含 `.exe`、`config.example.json` 和 `README.md`）。Android 端发布文件为 `text-voice-multilang-vX.Y.Z-android.apk`。

> **关于 Android APK 内置 SenseVoice 离线模型**：`Build Android APK` 工作流会在打包时自动下载并缓存 `sherpa-onnx` AAR 和 **SenseVoice INT8** 模型（`model.int8.onnx` + `tokens.txt`），直接打包进 `text-voice-multilang-vX.Y.Z-android.apk`（体积约 240～270MB，安装后免 Groq API Key 即可离线识别中文/英文/日语/韩语/粤语，同时保留切换回 Groq Whisper 的选项）。

**获取 Groq API Key**：前往 Groq Console 创建 `gsk_` 开头的密钥。首次启动工具时会自动弹出「设置 → API 与模型」，填入后点击「测试连接」验证通过再保存即可。

> 请勿把真实的 `config.json` 或任何以 `gsk_` 开头的密钥提交到 Git 仓库。

## 快捷键说明

| 操作 | 默认快捷键 | 说明 |
| --- | --- | --- |
| 抓取当前输入框中文并翻译 | `Alt+Space` | 在任意网站/软件输入中文后按一下，自动抓入浮窗并翻译（**不自动开麦**） |
| 文本框内立即翻译 | `Ctrl+Enter` | 修改中文后快速重新批量翻译 |
| 选择第 1～9 种语言替换 | `1`～`9` | 翻译完成后直接按数字键自动替换原输入框中文；编辑框聚焦时可用 `Alt+1`～`Alt+9` / `Ctrl+1`～`Ctrl+9` |
| 选择第 10～12 种语言替换 | `F10`～`F12` | 所有语种均显示真实序号 `1`～`12`，也可直接用 `F1`～`F12` 或鼠标点击 |
| 填入原中文 | `0` | 保留中文原文回填原窗口 |
| 隐藏浮窗 | `Esc` | 取消操作并将焦点归还原窗口 |

## 本地运行与测试（Windows / Python 3.11+）

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 运行核心单元测试
python -m unittest discover -s tests -v

# 启动桌面工具
python src/main.py
```

## 本地打包单文件 `.exe`

```powershell
pip install pyinstaller
python scripts/generate_icon.py

pyinstaller `
  --noconfirm `
  --clean `
  --onefile `
  --noconsole `
  --name text-voice-multilang `
  --icon assets/icon.ico `
  --paths . `
  --collect-all sounddevice `
  --collect-binaries _sounddevice_data `
  --collect-all sherpa_onnx `
  --collect-all faster_whisper `
  --collect-all ctranslate2 `
  --hidden-import src.local_asr `
  --hidden-import pynput.keyboard._win32 `
  --hidden-import pynput.mouse._win32 `
  --hidden-import win32api `
  --hidden-import win32clipboard `
  --hidden-import win32con `
  --hidden-import win32gui `
  --hidden-import win32process `
  --hidden-import pywintypes `
  src/main.py
```

打包完成后，可执行文件位于：`dist/text-voice-multilang.exe`。

## GitHub Actions 自动打包、独立版本递增与 Release 发布

仓库内置两个完全独立的自动化工作流，**无论是手动点击 `Run workflow` 还是推送标签，都会自动创建 GitHub Release 并附带安装包与 `SHA256SUMS.txt`**：

1. **Windows EXE**（`.github/workflows/build-windows.yml`）
   - 标签前缀：`exe-v*`，从 `exe-v0.0.1` 开始；
   - 自动十进制进位递增：`v0.0.1` → … → `v0.0.9` → **`v0.1.0`** → … → `v0.9.9` → **`v1.0.0`**；
   - **客户端内直接更新**：右键托盘「检查更新」或打开「设置 → 检查更新」，只会检测 `exe-v*` 新版本，下载并校验 SHA256 后自动替换重启。
2. **Android APK**（`.github/workflows/build-android.yml`）
   - 标签前缀：`apk-v*`，从 `apk-v0.0.1` 开始；
   - 同样按 `v0.0.1` → … → `v0.0.9` → **`v0.1.0`** → … → `v0.9.9` → **`v1.0.0`** 独立递增，与 EXE **互不影响**；
   - **应用内更新**：在 Android 设置页点击「检查 APK 更新」，仅检测 `apk-v*` 新版本并调起系统安装器更新；
   - 源码位于 `android/`，支持 Groq Whisper 中文语音转写、单次 JSON 多语言翻译、卡片点击复制/分享、下拉快捷磁贴（Quick Settings Tile）及系统选中文字菜单（`PROCESS_TEXT`）。

### 触发发布方式（改哪端只发哪端，互不影响）

两个工作流已配置独立的 **paths 路径过滤**，并支持手动触发：

- **只改 Windows EXE 代码**（`src/*.py`、`src/**/*.py`、`requirements.txt`、`config.example.json`、`scripts/generate_icon.py`、`tests/**/*.py`、`.github/workflows/build-windows.yml`）→ 推送到 `main` 后**仅打包并发布新版 `exe-v*`**，Android APK 保持上一个版本不变。
- **只改 Android APK 代码**（`android/**`、`.github/workflows/build-android.yml`）→ 推送到 `main` 后**仅打包并发布新版 `apk-v*`**，Windows EXE 保持上一个版本不变。
- **只改网页预览或 README**（`src/App.tsx`、`README.md` 等）→ 两个工作流都不会误触发。
- **手动触发**：GitHub 仓库 → `Actions` → 选择对应工作流 → `Run workflow`（`version_override` 留空自动十进制递增，也可手动指定如 `0.1.0`）。

### 开启 GitHub Release 写入权限步骤

1. 打开仓库页面，点击顶部导航栏 **Settings**（设置）。
2. 在左侧菜单找到 **Actions** → 点击展开 → 选择 **General**。
3. 页面滑到最底部 **Workflow permissions** 区域。
4. 勾选 **Read and write permissions**。
5. 点击下方的 **Save** 保存。

### Android 长期免卸载覆盖升级（推荐：仅需 1 个 Secret，无需装 JDK）

1. 打开 GitHub 仓库 → **Settings** → 左侧 **Secrets and variables** → **Actions** → 点击 **New repository secret**。
2. **只添加 1 项**：
   - Name：`ANDROID_KEYSTORE_PASSWORD`
   - Secret：随便设置一个 **16 位以上的强密码**（建议字母+数字+符号，自己记住即可）
3. 下次运行 **Build Android APK** 时，云端会自动生成永久签名证书，用你的密码通过 AES-256-PBKDF2 双重加密后保存为 `android/signing/groqvoice-release.jks.enc` 并提交到仓库；以后每次打包都会自动解密复用**同一份签名**，实现永久免卸载覆盖升级。

> （可选）如果你更希望完全自行保管证书而不放在仓库里，也可以按传统方式提供全部 4 个 Secrets（`ANDROID_KEYSTORE_BASE64`、`ANDROID_KEYSTORE_PASSWORD`、`ANDROID_KEY_ALIAS`、`ANDROID_KEY_PASSWORD`），工作流会优先使用它们。切勿把未加密的 `*.jks` / `*.keystore` 提交到 Git 仓库。

## 常见问题排查

- **提示未检测到可用麦克风**：检查麦克风连接，或在 Windows「设置 → 隐私和安全性 → 麦克风」中允许桌面应用访问，并在工具「设置 → 麦克风设备」中点击刷新重选。
- **快捷键与其他软件冲突**：打开「设置 → 快捷键与回填」，改为 `Ctrl+Shift+Space` 或 `F9`。
- **目标软件以管理员权限运行**：Windows UIPI 机制不允许普通权限程序向管理员权限窗口发送按键；如需回填管理员窗口，请右键以管理员身份运行本工具。
- **某些软件粘贴慢或漏字**：将「剪贴板恢复延时」调大至 `500ms`～`800ms`。
- **API 报错 401 / 429 / 超时**：401 请核对 Groq API Key；429 请稍候重试；超时或地区网络受限时检查系统代理或切换 `openai/gpt-oss-20b`。
