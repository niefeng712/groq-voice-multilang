"""Local offline speech recognition (ASR) discovery and inference helpers.

Supports models placed next to the portable EXE (default `<exe_dir>/models/`)
or in a custom directory selected by the user, such as:
- `sensevoice` (sherpa-onnx SenseVoice ONNX + tokens.txt)
- `whisper-small` / `whisper-base` (faster-whisper CTranslate2 `model.bin` + `config.json`)
- `whisper-*` (sherpa-onnx Whisper ONNX `*encoder*.onnx` + `*decoder*.onnx` + `*tokens*.txt`)

Heavy inference packages (`sherpa_onnx`, `faster_whisper`, `numpy`) are imported
lazily only when transcribing so startup stays fast and core tests work without them.
"""

from __future__ import annotations

import io
import os
import re
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

SUPPORTED_KINDS = ("sensevoice_onnx", "whisper_onnx", "whisper_ct2")

KIND_LABELS: dict[str, str] = {
    "sensevoice_onnx": "SenseVoice ONNX",
    "whisper_onnx": "Whisper ONNX",
    "whisper_ct2": "faster-whisper",
    "whisper_pt": "PyTorch 权重（暂不支持）",
    "unknown": "未识别格式",
}

ASR_PROVIDER_ORDER: tuple[str, ...] = ("auto", "local", "groq")
ASR_PROVIDER_LABELS: dict[str, str] = {
    "auto": "自动（优先本地模型，无模型用 Groq）",
    "local": "仅本地离线模型（免 API Key）",
    "groq": "仅 Groq Whisper（云端）",
}

_TAG_RE = re.compile(r"<\|[^|>]*\|>")


class LocalASRError(RuntimeError):
    """Raised when local offline ASR discovery or transcription fails."""


@dataclass(frozen=True)
class LocalModelInfo:
    name: str
    path: Path
    kind: str  # "sensevoice_onnx" | "whisper_onnx" | "whisper_ct2" | "whisper_pt" | "unknown"
    detail: str = ""
    model_file: str = ""
    encoder_file: str = ""
    decoder_file: str = ""
    tokens_file: str = ""

    @property
    def supported(self) -> bool:
        return self.kind in SUPPORTED_KINDS

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    def display_label(self) -> str:
        return f"{self.name} [{self.kind_label}]"


def _pick_preferred_onnx(candidates: Sequence[Path]) -> Path | None:
    if not candidates:
        return None
    # Prefer int8 quantized model for faster CPU inference and lower RAM use.
    ranked = sorted(
        candidates,
        key=lambda p: (
            0 if "int8" in p.name.lower() else 1,
            len(p.name),
            p.name.lower(),
        ),
    )
    return ranked[0]


def _pick_tokens_file(files: Sequence[Path]) -> Path | None:
    tokens = [p for p in files if p.name.lower().endswith(".txt") and "token" in p.name.lower()]
    if not tokens:
        return None
    return sorted(tokens, key=lambda p: (0 if p.name.lower() == "tokens.txt" else 1, p.name.lower()))[0]


def _inspect_single_dir(display_name: str, directory: Path) -> LocalModelInfo | None:
    try:
        files = [p for p in directory.iterdir() if p.is_file()]
    except OSError:
        return None
    if not files:
        return None

    lower_map = {p.name.lower(): p for p in files}
    onnx_files = [p for p in files if p.name.lower().endswith(".onnx")]
    tokens_file = _pick_tokens_file(files)

    # 1. Whisper ONNX (sherpa-onnx): encoder + decoder + tokens
    encoders = [p for p in onnx_files if "encoder" in p.name.lower()]
    decoders = [p for p in onnx_files if "decoder" in p.name.lower()]
    if encoders and decoders and tokens_file is not None:
        enc = _pick_preferred_onnx(encoders)
        dec = _pick_preferred_onnx(decoders)
        if enc and dec:
            return LocalModelInfo(
                name=display_name,
                path=directory,
                kind="whisper_onnx",
                detail=f"{enc.name} + {dec.name}",
                encoder_file=str(enc),
                decoder_file=str(dec),
                tokens_file=str(tokens_file),
            )

    # 2. SenseVoice ONNX (sherpa-onnx): model(.int8).onnx + tokens.txt
    if onnx_files and tokens_file is not None:
        model_file = _pick_preferred_onnx(onnx_files)
        if model_file is not None:
            is_sensevoice = (
                "sense" in display_name.lower()
                or "sense" in model_file.name.lower()
                or len(onnx_files) <= 2
            )
            if is_sensevoice:
                return LocalModelInfo(
                    name=display_name,
                    path=directory,
                    kind="sensevoice_onnx",
                    detail=model_file.name,
                    model_file=str(model_file),
                    tokens_file=str(tokens_file),
                )

    # 3. CTranslate2 / faster-whisper: model.bin + config.json
    if "model.bin" in lower_map and "config.json" in lower_map:
        return LocalModelInfo(
            name=display_name,
            path=directory,
            kind="whisper_ct2",
            detail="model.bin + config.json",
            model_file=str(lower_map["model.bin"]),
        )

    # 4. Raw PyTorch / Transformers / Safetensors fallback notice
    pt_files = [
        p
        for p in files
        if p.name.lower().endswith((".pt", ".pth", ".safetensors"))
    ]
    if pt_files:
        return LocalModelInfo(
            name=display_name,
            path=directory,
            kind="whisper_pt",
            detail=pt_files[0].name,
            model_file=str(pt_files[0]),
        )

    return None


def inspect_model_dir(display_name: str, directory: Path) -> LocalModelInfo:
    """Inspect a model folder (including up to 2 nested wrapper folders from archive extraction)."""
    direct = _inspect_single_dir(display_name, directory)
    if direct is not None and direct.supported:
        return direct

    best_unsupported = direct
    try:
        sub_dirs = sorted(p for p in directory.iterdir() if p.is_dir())
    except OSError:
        sub_dirs = []

    for sub in sub_dirs:
        found = _inspect_single_dir(display_name, sub)
        if found is not None and found.supported:
            return found
        if best_unsupported is None and found is not None:
            best_unsupported = found
        try:
            grand_dirs = sorted(p for p in sub.iterdir() if p.is_dir())
        except OSError:
            grand_dirs = []
        for gsub in grand_dirs:
            gfound = _inspect_single_dir(display_name, gsub)
            if gfound is not None and gfound.supported:
                return gfound
            if best_unsupported is None and gfound is not None:
                best_unsupported = gfound

    if best_unsupported is not None:
        return best_unsupported
    return LocalModelInfo(name=display_name, path=directory, kind="unknown", detail="未找到 ONNX 或 model.bin 模型文件")


def discover_local_models(models_dir: Path | str | None) -> list[LocalModelInfo]:
    """Discover local model folders inside `models_dir` (and handle pointing directly at a model folder)."""
    if not models_dir:
        return []
    root = Path(models_dir).expanduser()
    if not root.exists() or not root.is_dir():
        return []

    # If user pointed directly at a single model folder (e.g. .../models/sensevoice), include it.
    self_check = _inspect_single_dir(root.name, root)
    if self_check is not None and self_check.supported:
        return [self_check]

    results: list[LocalModelInfo] = []
    try:
        children = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
    except OSError:
        return []

    for child in children:
        if child.name.startswith("."):
            continue
        results.append(inspect_model_dir(child.name, child))

    # Put supported models first, sorted with SenseVoice prioritized.
    results.sort(key=lambda m: (0 if m.supported else 1, _model_priority(m), m.name.lower()))
    return results


def _model_priority(info: LocalModelInfo) -> int:
    name = info.name.lower()
    if "sensevoice" in name or info.kind == "sensevoice_onnx":
        return 0
    if "small" in name:
        return 1
    if "base" in name:
        return 2
    if "medium" in name:
        return 3
    if "large" in name:
        return 4
    return 5


def pick_preferred_model(
    models: Sequence[LocalModelInfo],
    preferred_name: str = "",
) -> LocalModelInfo | None:
    """Select the best supported local model, honoring `preferred_name` if present."""
    supported = [m for m in models if m.supported]
    if not supported:
        return None
    target = preferred_name.strip().lower()
    if target:
        for model in supported:
            if model.name.lower() == target:
                return model
    return sorted(supported, key=lambda m: (_model_priority(m), m.name.lower()))[0]


def _decode_wav_to_float32(wav_bytes: bytes) -> tuple[Any, int]:
    """Decode PCM16 WAV bytes into a mono float32 numpy array in [-1, 1] plus sample rate."""
    try:
        import numpy as np  # type: ignore[import-not-found]
    except ImportError as exc:
        raise LocalASRError("缺少 numpy 依赖，无法解码本地音频。") from exc

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())

    if sampwidth != 2:
        raise LocalASRError(f"暂不支持的音频位深：{sampwidth * 8}bit（需要 16bit PCM WAV）。")
    if not frames:
        return np.zeros((0,), dtype=np.float32), sample_rate

    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, sample_rate


def _clean_asr_text(raw: str) -> str:
    cleaned = _TAG_RE.sub("", raw or "")
    return " ".join(cleaned.split()).strip()


class LocalASRManager:
    """Thread-safe lazy loader and runner for local offline ASR engines."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache_key: tuple[str, str, str] | None = None
        self._engine: Any = None

    def clear_cache(self) -> None:
        with self._lock:
            self._cache_key = None
            self._engine = None

    def _get_engine(self, model_info: LocalModelInfo, language: str) -> Any:
        lang_norm = (language or "zh").strip().lower()
        key = (str(model_info.path), model_info.kind, lang_norm)
        with self._lock:
            if self._cache_key == key and self._engine is not None:
                return self._engine

            engine: Any
            if model_info.kind == "sensevoice_onnx":
                engine = self._load_sensevoice_onnx(model_info, lang_norm)
            elif model_info.kind == "whisper_onnx":
                engine = self._load_whisper_onnx(model_info, lang_norm)
            elif model_info.kind == "whisper_ct2":
                engine = self._load_whisper_ct2(model_info)
            elif model_info.kind == "whisper_pt":
                raise LocalASRError(
                    f"模型「{model_info.name}」为 PyTorch 权重（{model_info.detail}），"
                    "当前精简 CPU 运行环境仅直接支持 sherpa-onnx（ONNX）或 faster-whisper（model.bin）。"
                )
            else:
                raise LocalASRError(f"无法识别的本地模型格式：{model_info.name}")

            self._cache_key = key
            self._engine = engine
            return engine

    @staticmethod
    def _load_sensevoice_onnx(model_info: LocalModelInfo, language: str) -> Any:
        try:
            import sherpa_onnx  # type: ignore[import-not-found]
        except ImportError as exc:
            raise LocalASRError(
                "未安装 sherpa-onnx 运行库，无法加载 SenseVoice ONNX 模型；"
                "请使用最新版 EXE 或执行 pip install sherpa-onnx。"
            ) from exc

        num_threads = max(1, min(4, (os.cpu_count() or 2)))
        try:
            return sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=model_info.model_file,
                tokens=model_info.tokens_file,
                language=language if language else "auto",
                use_itn=True,
                num_threads=num_threads,
                provider="cpu",
            )
        except Exception as exc:
            raise LocalASRError(f"加载 SenseVoice 模型「{model_info.name}」失败：{exc}") from exc

    @staticmethod
    def _load_whisper_onnx(model_info: LocalModelInfo, language: str) -> Any:
        try:
            import sherpa_onnx  # type: ignore[import-not-found]
        except ImportError as exc:
            raise LocalASRError(
                "未安装 sherpa-onnx 运行库，无法加载 Whisper ONNX 模型；"
                "请使用最新版 EXE 或执行 pip install sherpa-onnx。"
            ) from exc

        num_threads = max(1, min(4, (os.cpu_count() or 2)))
        try:
            return sherpa_onnx.OfflineRecognizer.from_whisper(
                encoder=model_info.encoder_file,
                decoder=model_info.decoder_file,
                tokens=model_info.tokens_file,
                language=language if language else "zh",
                task="transcribe",
                num_threads=num_threads,
                provider="cpu",
            )
        except Exception as exc:
            raise LocalASRError(f"加载 Whisper ONNX 模型「{model_info.name}」失败：{exc}") from exc

    @staticmethod
    def _load_whisper_ct2(model_info: LocalModelInfo) -> Any:
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as exc:
            raise LocalASRError(
                "未安装 faster-whisper 运行库，无法加载 CTranslate2 Whisper 模型；"
                "请使用最新版 EXE 或执行 pip install faster-whisper。"
            ) from exc

        try:
            return WhisperModel(str(model_info.path), device="cpu", compute_type="int8")
        except Exception as exc:
            raise LocalASRError(f"加载 faster-whisper 模型「{model_info.name}」失败：{exc}") from exc

    def transcribe_wav_bytes(
        self,
        wav_bytes: bytes,
        model_info: LocalModelInfo,
        language: str = "zh",
    ) -> str:
        """Transcribe WAV bytes offline using the selected LocalModelInfo."""
        if not wav_bytes:
            raise LocalASRError("录音内容为空，请重试。")
        engine = self._get_engine(model_info, language)

        if model_info.kind in ("sensevoice_onnx", "whisper_onnx"):
            samples, sample_rate = _decode_wav_to_float32(wav_bytes)
            if len(samples) == 0:
                raise LocalASRError("未采集到有效音频，请重试。")
            try:
                stream = engine.create_stream()
                stream.accept_waveform(sample_rate, samples)
                engine.decode_stream(stream)
                text = _clean_asr_text(getattr(stream.result, "text", ""))
            except Exception as exc:
                raise LocalASRError(f"本地模型「{model_info.name}」识别失败：{exc}") from exc
            if not text:
                raise LocalASRError("未识别到清晰语音，请靠近麦克风再试一次。")
            return text

        if model_info.kind == "whisper_ct2":
            tmp_path = ""
            try:
                fd, tmp_path = tempfile.mkstemp(prefix="tv_asr_", suffix=".wav")
                with os.fdopen(fd, "wb") as tmp_file:
                    tmp_file.write(wav_bytes)
                try:
                    segments, _ = engine.transcribe(
                        tmp_path,
                        language=language or "zh",
                        vad_filter=True,
                        beam_size=1,
                    )
                except Exception:
                    segments, _ = engine.transcribe(
                        tmp_path,
                        language=language or "zh",
                        vad_filter=False,
                        beam_size=1,
                    )
                text = _clean_asr_text("".join(seg.text for seg in segments))
            except Exception as exc:
                raise LocalASRError(f"本地模型「{model_info.name}」识别失败：{exc}") from exc
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
            if not text:
                raise LocalASRError("未识别到清晰语音，请靠近麦克风再试一次。")
            return text

        raise LocalASRError(f"暂不支持的模型格式：{model_info.kind_label}")
