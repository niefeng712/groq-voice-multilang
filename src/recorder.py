"""Microphone audio recorder outputting mono 16-bit PCM WAV bytes in memory."""

from __future__ import annotations

import io
import threading
import time
import wave
from typing import Callable

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - handle missing PortAudio cleanly
    sd = None  # type: ignore[assignment]


class RecorderError(RuntimeError):
    """Raised when microphone access or recording fails."""


def list_input_devices() -> list[str]:
    """Return friendly names of available microphone input devices."""
    if sd is None:
        return []
    try:
        devices = sd.query_devices()
    except Exception:
        return []
    names: list[str] = []
    seen: set[str] = set()
    for dev in devices:
        if dev.get("max_input_channels", 0) > 0:
            name = str(dev.get("name", "")).strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return names


def _resolve_device_index(device_name: str | None) -> int | None:
    if not device_name or sd is None:
        return None
    try:
        devices = sd.query_devices()
    except Exception:
        return None
    target = device_name.strip().lower()
    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) > 0:
            name = str(dev.get("name", "")).strip().lower()
            if name == target:
                return idx
    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) > 0:
            name = str(dev.get("name", "")).strip().lower()
            if target in name:
                return idx
    return None


class AudioRecorder:
    """Thread-safe microphone recorder writing PCM16 WAV into memory."""

    def __init__(
        self,
        on_level: Callable[[float], None] | None = None,
        on_max_duration: Callable[[], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._stream = None
        self._chunks: list = []
        self._recording = False
        self._start_time = 0.0
        self._sample_rate = 16000
        self._max_seconds = 120
        self._on_level = on_level
        self._on_max_duration = on_max_duration
        self._max_triggered = False

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    @property
    def elapsed_seconds(self) -> float:
        with self._lock:
            if not self._recording:
                return 0.0
            return max(0.0, time.monotonic() - self._start_time)

    def start(
        self,
        sample_rate: int = 16000,
        device_name: str | None = None,
        max_seconds: int = 120,
    ) -> None:
        if sd is None or np is None:
            raise RecorderError("未检测到录音组件（sounddevice / numpy），请确认依赖已正确安装。")

        with self._lock:
            if self._recording:
                return
            self._chunks = []
            self._sample_rate = int(sample_rate) if sample_rate else 16000
            self._max_seconds = max(5, int(max_seconds))
            self._start_time = time.monotonic()
            self._max_triggered = False

        device_index = _resolve_device_index(device_name)

        def _callback(indata, frames, time_info, status) -> None:  # type: ignore[no-untyped-def]
            del frames, time_info, status
            chunk = indata.copy()
            should_stop = False
            with self._lock:
                if not self._recording:
                    return
                self._chunks.append(chunk)
                elapsed = time.monotonic() - self._start_time
                if elapsed >= self._max_seconds and not self._max_triggered:
                    self._max_triggered = True
                    should_stop = True

            if self._on_level is not None and np is not None:
                try:
                    samples = chunk.astype(np.float32) / 32768.0
                    rms = float(np.sqrt(np.mean(samples * samples)))
                    level = min(1.0, rms * 8.0)
                    self._on_level(level)
                except Exception:
                    pass

            if should_stop and self._on_max_duration is not None:
                self._on_max_duration()

        try:
            stream = sd.InputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype="int16",
                device=device_index,
                blocksize=1024,
                callback=_callback,
            )
            stream.start()
        except Exception as exc:
            err_msg = str(exc)
            if "Invalid device" in err_msg or "No Default Input Device" in err_msg or "-9996" in err_msg:
                raise RecorderError("未检测到可用麦克风设备，请检查连接或在设置中选择输入设备。") from exc
            if "Unanticipated host error" in err_msg or "denied" in err_msg.lower():
                raise RecorderError("无法访问麦克风，请检查 Windows 隐私设置中的麦克风权限。") from exc
            raise RecorderError(f"启动麦克风失败：{err_msg}") from exc

        with self._lock:
            self._stream = stream
            self._recording = True

    def stop(self) -> tuple[bytes, float]:
        """Stop recording and return (wav_bytes, duration_seconds)."""
        with self._lock:
            if not self._recording:
                return b"", 0.0
            stream = self._stream
            self._stream = None
            self._recording = False
            chunks = self._chunks
            self._chunks = []
            sample_rate = self._sample_rate
            duration = max(0.0, time.monotonic() - self._start_time)

        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

        if self._on_level is not None:
            try:
                self._on_level(0.0)
            except Exception:
                pass

        if not chunks or np is None:
            return b"", duration

        pcm = np.concatenate(chunks, axis=0)
        if pcm.size == 0:
            return b"", duration

        actual_duration = float(pcm.shape[0]) / float(sample_rate)
        wav_bytes = encode_pcm16_wav(pcm.tobytes(), sample_rate=sample_rate, channels=1)
        return wav_bytes, actual_duration

    def cancel(self) -> None:
        """Abort current recording and discard captured audio."""
        self.stop()


def encode_pcm16_wav(pcm_bytes: bytes, sample_rate: int = 16000, channels: int = 1) -> bytes:
    """Wrap raw int16 PCM samples in a valid WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()
