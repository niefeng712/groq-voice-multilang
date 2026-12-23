"""Groq API client for Whisper transcription and single-shot batch translation."""

from __future__ import annotations

import json
import re
from typing import Sequence

import requests

from src.config import LanguageItem

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
TRANSCRIPTIONS_URL = f"{GROQ_BASE_URL}/audio/transcriptions"
CHAT_COMPLETIONS_URL = f"{GROQ_BASE_URL}/chat/completions"
MODELS_URL = f"{GROQ_BASE_URL}/models"


class GroqAPIError(RuntimeError):
    """User-friendly API error with localized message."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _extract_error_detail(response: requests.Response) -> str:
    try:
        payload = response.json()
        err = payload.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message", "")).strip()
            if msg:
                return msg
        elif isinstance(err, str) and err.strip():
            return err.strip()
    except ValueError:
        pass
    text = response.text.strip()
    return text[:200] if text else f"HTTP {response.status_code}"


def _raise_for_status(response: requests.Response, context: str) -> None:
    code = response.status_code
    if 200 <= code < 300:
        return

    detail = _extract_error_detail(response)
    if code == 401:
        raise GroqAPIError(
            "Groq API Key 无效或已过期，请在设置中检查并重新填写。", status_code=code
        )
    if code == 403:
        raise GroqAPIError(
            f"Groq 接口拒绝访问（403）：{detail}", status_code=code
        )
    if code == 404:
        raise GroqAPIError(
            f"{context} 失败：所选模型不可用或不存在（{detail}）。请在设置中切换模型。",
            status_code=code,
        )
    if code == 413:
        raise GroqAPIError(
            "录音文件过大，请缩短单次录音时长后重试。", status_code=code
        )
    if code == 429:
        raise GroqAPIError(
            "Groq 请求过于频繁或额度受限（429），请稍后再试。", status_code=code
        )
    if code >= 500:
        raise GroqAPIError(
            f"Groq 服务暂时异常（HTTP {code}），请稍后重试。", status_code=code
        )
    raise GroqAPIError(f"{context}失败（HTTP {code}）：{detail}", status_code=code)


def _strip_reasoning_and_fences(content: str) -> str:
    """Remove optional <think> blocks or markdown fences emitted by reasoning LLMs."""
    cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL | re.IGNORECASE).strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


def parse_translation_json(content: str, expected_codes: Sequence[str]) -> dict[str, str]:
    """Parse LLM JSON response into {lang_code: translated_text}."""
    if not content or not content.strip():
        raise GroqAPIError("翻译模型返回内容为空，请重试或切换模型。")

    cleaned = _strip_reasoning_and_fences(content)
    parsed = None
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Fallback: extract outermost JSON object if extra prose crept in.
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError as exc:
                raise GroqAPIError(f"无法解析翻译结果 JSON：{exc.msg}") from exc
        else:
            raise GroqAPIError("翻译模型未返回有效的 JSON 对象，请重试或切换模型。")

    if not isinstance(parsed, dict):
        raise GroqAPIError("翻译模型返回的 JSON 格式不正确（应为对象）。")

    # Handle case where model wraps results in a nested "translations" object.
    if (
        "translations" in parsed
        and isinstance(parsed["translations"], dict)
        and not any(code in parsed for code in expected_codes)
    ):
        parsed = parsed["translations"]

    lower_map = {str(k).strip().lower(): v for k, v in parsed.items()}
    results: dict[str, str] = {}
    for raw_code in expected_codes:
        code = raw_code.strip().lower()
        val = lower_map.get(code)
        if val is None:
            continue
        text = str(val).strip()
        if text:
            results[code] = text

    if not results:
        raise GroqAPIError("翻译结果中未包含任何目标语言，请检查语言代码设置。")

    return results


class GroqClient:
    """Thin wrapper over Groq REST API endpoints using requests."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()

    def test_api_key(self, api_key: str, timeout: int = 15) -> list[str]:
        """Verify API key by listing available models."""
        key = api_key.strip()
        if not key:
            raise GroqAPIError("请先输入 Groq API Key。")
        try:
            resp = self._session.get(
                MODELS_URL,
                headers={"Authorization": f"Bearer {key}"},
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise GroqAPIError("连接 Groq 超时，请检查网络或代理设置。") from exc
        except requests.ConnectionError as exc:
            raise GroqAPIError("无法连接到 api.groq.com，请检查网络连接。") from exc
        except requests.RequestException as exc:
            raise GroqAPIError(f"网络请求失败：{exc}") from exc

        _raise_for_status(resp, "验证 API Key")
        try:
            data = resp.json().get("data", [])
            return sorted(str(item.get("id", "")) for item in data if item.get("id"))
        except ValueError:
            return []

    def transcribe_audio(
        self,
        wav_bytes: bytes,
        api_key: str,
        model: str = "whisper-large-v3-turbo",
        language: str = "zh",
        timeout: int = 30,
    ) -> str:
        """Transcribe WAV audio bytes to Chinese text using Groq Whisper."""
        key = api_key.strip()
        if not key:
            raise GroqAPIError("尚未配置 Groq API Key，请先在设置中填写。")
        if not wav_bytes:
            raise GroqAPIError("录音数据为空，请重新录制。")

        data = {
            "model": model.strip() or "whisper-large-v3-turbo",
            "response_format": "json",
            "temperature": "0",
        }
        if language and language.strip():
            data["language"] = language.strip()

        files = {
            "file": ("audio.wav", wav_bytes, "audio/wav"),
        }

        try:
            resp = self._session.post(
                TRANSCRIPTIONS_URL,
                headers={"Authorization": f"Bearer {key}"},
                data=data,
                files=files,
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise GroqAPIError("语音识别超时，请检查网络或缩短录音时长。") from exc
        except requests.ConnectionError as exc:
            raise GroqAPIError("无法连接 Groq 语音服务，请检查网络或代理。") from exc
        except requests.RequestException as exc:
            raise GroqAPIError(f"语音识别请求异常：{exc}") from exc

        _raise_for_status(resp, "语音识别")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise GroqAPIError("语音识别接口返回了无效数据。") from exc

        text = str(payload.get("text", "")).strip()
        if not text:
            raise GroqAPIError("未识别到有效语音内容，请靠近麦克风重试或直接输入文字。")
        return text

    def translate_batch(
        self,
        text: str,
        languages: Sequence[LanguageItem],
        api_key: str,
        model: str = "openai/gpt-oss-20b",
        timeout: int = 30,
    ) -> dict[str, str]:
        """Translate source Chinese text into all enabled languages in one LLM call."""
        key = api_key.strip()
        if not key:
            raise GroqAPIError("尚未配置 Groq API Key，请先在设置中填写。")

        source = text.strip()
        if not source:
            raise GroqAPIError("请输入或录制需要翻译的中文内容。")

        enabled = [lang for lang in languages if lang.enabled and lang.code.strip()]
        if not enabled:
            raise GroqAPIError("请至少在设置中启用一种目标语言。")

        expected_codes = [lang.code.strip().lower() for lang in enabled]
        lang_desc = ", ".join(
            f'"{lang.code.strip().lower()}": {lang.name} ({lang.native_name})'
            for lang in enabled
        )

        system_prompt = (
            "You are a fast, accurate multilingual translator for desktop input. "
            "Translate the user's Chinese text naturally and idiomatically into every requested target language. "
            "Preserve the user's tone, intent, formatting, code snippets, URLs, and placeholders. "
            "Return ONLY a flat JSON object whose keys are the exact target language codes "
            "and whose values are the translated strings. Do not include explanations or extra keys."
        )
        user_prompt = (
            f"Target languages: {{{lang_desc}}}\n\n"
            f"Chinese text to translate:\n{source}\n\n"
            f"Return JSON with exact keys: {json.dumps(expected_codes, ensure_ascii=False)}"
        )

        chosen_model = model.strip() or "openai/gpt-oss-20b"
        body: dict[str, object] = {
            "model": chosen_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }

        try:
            resp = self._session.post(
                CHAT_COMPLETIONS_URL,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise GroqAPIError("多语言翻译超时，请检查网络或切换更快的模型。") from exc
        except requests.ConnectionError as exc:
            raise GroqAPIError("无法连接 Groq 翻译服务，请检查网络或代理。") from exc
        except requests.RequestException as exc:
            raise GroqAPIError(f"翻译请求异常：{exc}") from exc

        _raise_for_status(resp, "多语言翻译")
        try:
            payload = resp.json()
            choices = payload.get("choices") or []
            if not choices:
                raise GroqAPIError("翻译接口未返回结果 choices。")
            content = str(choices[0].get("message", {}).get("content", ""))
        except (ValueError, KeyError, TypeError) as exc:
            raise GroqAPIError("翻译接口返回了无法识别的响应格式。") from exc

        return parse_translation_json(content, expected_codes)
