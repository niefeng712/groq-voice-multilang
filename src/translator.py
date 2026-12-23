"""Unified multi-provider translation client.

Supported providers:
- google_free: Google Translate public endpoint (no API key required)
- microsoft_free: Microsoft/Edge Translator free endpoint (no API key required)
- gemini: Google Gemini API (requires Gemini API key, single-shot JSON batch)
- groq: Groq OpenAI-compatible Chat Completions API (requires Groq API key, single-shot JSON batch)
"""

from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Sequence

import requests

from src.config import LanguageItem

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_CHAT_URL = f"{GROQ_BASE_URL}/chat/completions"
GROQ_MODELS_URL = f"{GROQ_BASE_URL}/models"
GOOGLE_FREE_URL = "https://translate.googleapis.com/translate_a/single"
EDGE_AUTH_URL = "https://edge.microsoft.com/translate/auth"
MICROSOFT_TRANSLATE_URL = "https://api-edge.cognitive.microsofttranslator.com/translate"

PROVIDER_LABELS: dict[str, str] = {
    "google_free": "Google 免费（免 Key）",
    "microsoft_free": "微软免费（免 Key）",
    "gemini": "Gemini API",
    "groq": "Groq API",
}

PROVIDER_ORDER: list[str] = ["google_free", "microsoft_free", "gemini", "groq"]

_GOOGLE_CODE_MAP: dict[str, str] = {
    "zh": "zh-CN",
    "zh-cn": "zh-CN",
    "zh-tw": "zh-TW",
    "pt": "pt",
    "en": "en",
    "ja": "ja",
    "ko": "ko",
    "fr": "fr",
    "de": "de",
    "es": "es",
    "ru": "ru",
    "ar": "ar",
    "it": "it",
    "th": "th",
    "vi": "vi",
}

_MS_CODE_MAP: dict[str, str] = {
    "zh": "zh-Hans",
    "zh-cn": "zh-Hans",
    "zh-tw": "zh-Hant",
}


class TranslationError(RuntimeError):
    """User-friendly localized translation error."""

    def __init__(self, message: str, status_code: int | None = None, open_settings: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.open_settings = open_settings


def _strip_reasoning_and_fences(content: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL | re.IGNORECASE).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    return cleaned


def parse_translation_json(content: str, expected_codes: Sequence[str]) -> dict[str, str]:
    if not content or not content.strip():
        raise TranslationError("翻译模型返回内容为空，请重试或切换服务商。")

    cleaned = _strip_reasoning_and_fences(content)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError as exc:
                raise TranslationError(f"无法解析翻译结果 JSON：{exc.msg}") from exc
        else:
            raise TranslationError("翻译模型未返回有效的 JSON 对象，请重试或切换服务商。")

    if not isinstance(parsed, dict):
        raise TranslationError("翻译模型返回的 JSON 格式不正确（应为对象）。")

    if (
        "translations" in parsed
        and isinstance(parsed["translations"], dict)
        and not any(c.lower() in {k.lower() for k in parsed} for c in expected_codes)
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
        raise TranslationError("翻译结果中未包含任何目标语言。")
    return results


def _extract_http_error(response: requests.Response) -> str:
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
    return text[:180] if text else f"HTTP {response.status_code}"


class MultiTranslatorClient:
    """Dispatches batch translation requests to Google Free, Microsoft Free, Gemini, or Groq."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()
        self._edge_token: str = ""
        self._edge_token_ts: float = 0.0
        self._token_lock = threading.Lock()

    def translate_batch(
        self,
        provider: str,
        text: str,
        languages: Sequence[LanguageItem],
        *,
        gemini_api_key: str = "",
        gemini_model: str = "gemini-2.5-flash",
        groq_api_key: str = "",
        groq_model: str = "openai/gpt-oss-20b",
        timeout: int = 25,
    ) -> dict[str, str]:
        source = text.strip()
        if not source:
            raise TranslationError("请输入或抓取需要翻译的中文内容。")

        enabled = [lang for lang in languages if lang.enabled and lang.code.strip()]
        if not enabled:
            raise TranslationError("请至少在设置中启用一种目标语言。", open_settings=True)

        chosen = (provider or "google_free").strip().lower()
        if chosen == "google_free":
            return self._translate_google_free(source, enabled, timeout=timeout)
        if chosen == "microsoft_free":
            return self._translate_microsoft_free(source, enabled, timeout=timeout)
        if chosen == "gemini":
            return self._translate_gemini(source, enabled, gemini_api_key, gemini_model, timeout=timeout)
        if chosen == "groq":
            return self._translate_groq(source, enabled, groq_api_key, groq_model, timeout=timeout)
        return self._translate_google_free(source, enabled, timeout=timeout)

    def _translate_google_single(self, text: str, code: str, timeout: int) -> tuple[str, str]:
        tl = _GOOGLE_CODE_MAP.get(code.lower(), code)
        resp = self._session.get(
            GOOGLE_FREE_URL,
            params={"client": "gtx", "sl": "zh-CN", "tl": tl, "dt": "t", "q": text},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
        )
        if resp.status_code == 429:
            raise TranslationError("Google 免费翻译请求过于频繁（429），可切换「微软免费」或稍后重试。", status_code=429)
        if resp.status_code >= 400:
            raise TranslationError(f"Google 免费翻译失败（HTTP {resp.status_code}）。", status_code=resp.status_code)
        data = resp.json()
        segments = data[0] if isinstance(data, list) and len(data) > 0 and isinstance(data[0], list) else []
        translated = "".join(str(seg[0]) for seg in segments if isinstance(seg, list) and seg and seg[0] is not None)
        return code.lower(), translated.strip()

    def _translate_google_free(
        self,
        source: str,
        enabled: Sequence[LanguageItem],
        timeout: int,
    ) -> dict[str, str]:
        results: dict[str, str] = {}
        first_error: Exception | None = None
        workers = min(6, max(1, len(enabled)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(self._translate_google_single, source, lang.code.strip().lower(), timeout): lang.code.strip().lower()
                for lang in enabled
            }
            for fut in as_completed(futures):
                try:
                    code, translated = fut.result()
                    if translated:
                        results[code] = translated
                except Exception as exc:
                    if first_error is None:
                        first_error = exc

        if not results:
            if isinstance(first_error, TranslationError):
                raise first_error
            raise TranslationError(f"Google 免费翻译连接失败，请检查网络或代理（或切换微软免费）：{first_error}")

        ordered: dict[str, str] = {}
        for lang in enabled:
            c = lang.code.strip().lower()
            if c in results:
                ordered[c] = results[c]
        return ordered

    def _get_edge_token(self, timeout: int, force_refresh: bool = False) -> str:
        with self._token_lock:
            if not force_refresh and self._edge_token and (time.monotonic() - self._edge_token_ts) < 420:
                return self._edge_token
            resp = self._session.get(
                EDGE_AUTH_URL,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=timeout,
            )
            if resp.status_code >= 400:
                raise TranslationError(
                    f"无法获取微软免费翻译令牌（HTTP {resp.status_code}），可切换「Google 免费」。",
                    status_code=resp.status_code,
                )
            token = resp.text.strip()
            if not token:
                raise TranslationError("微软免费翻译令牌为空，请切换「Google 免费」。")
            self._edge_token = token
            self._edge_token_ts = time.monotonic()
            return token

    def _translate_microsoft_free(
        self,
        source: str,
        enabled: Sequence[LanguageItem],
        timeout: int,
    ) -> dict[str, str]:
        codes = [lang.code.strip().lower() for lang in enabled]
        ms_codes = [_MS_CODE_MAP.get(c, c) for c in codes]
        params = [("api-version", "3.0"), ("from", "zh-Hans")]
        for mc in ms_codes:
            params.append(("to", mc))

        last_resp = None
        for attempt in range(2):
            try:
                token = self._get_edge_token(timeout=timeout, force_refresh=(attempt == 1))
                resp = self._session.post(
                    MICROSOFT_TRANSLATE_URL,
                    params=params,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                        "User-Agent": "Mozilla/5.0",
                    },
                    json=[{"Text": source}],
                    timeout=timeout,
                )
            except requests.Timeout as exc:
                raise TranslationError("微软免费翻译超时，请检查网络或切换「Google 免费」。") from exc
            except requests.RequestException as exc:
                raise TranslationError(f"微软免费翻译网络错误：{exc}") from exc

            last_resp = resp
            if resp.status_code == 401 and attempt == 0:
                continue
            break

        assert last_resp is not None
        if last_resp.status_code >= 400:
            raise TranslationError(
                f"微软免费翻译失败（HTTP {last_resp.status_code}），可切换「Google 免费」。",
                status_code=last_resp.status_code,
            )

        try:
            data = last_resp.json()
            translations = data[0]["translations"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise TranslationError("微软免费翻译返回格式异常。") from exc

        by_ms: dict[str, str] = {}
        for item in translations:
            to_code = str(item.get("to", "")).strip().lower()
            text = str(item.get("text", "")).strip()
            if to_code and text:
                by_ms[to_code] = text

        results: dict[str, str] = {}
        for orig_code, ms_code in zip(codes, ms_codes):
            val = by_ms.get(ms_code.lower()) or by_ms.get(orig_code)
            if val:
                results[orig_code] = val

        if not results:
            raise TranslationError("微软免费翻译未返回有效译文。")
        return results

    def _build_json_prompts(self, source: str, enabled: Sequence[LanguageItem]) -> tuple[str, str, list[str]]:
        expected_codes = [lang.code.strip().lower() for lang in enabled]
        lang_desc = ", ".join(
            f'"{lang.code.strip().lower()}": {lang.name} ({lang.native_name})'
            for lang in enabled
        )
        system_prompt = (
            "You are a fast, accurate multilingual translator for desktop input. "
            "Translate the user's Chinese text naturally and idiomatically into every requested target language. "
            "Preserve tone, formatting, URLs, and code snippets. "
            "Return ONLY a flat JSON object whose keys are the exact target language codes "
            "and whose values are the translated strings."
        )
        user_prompt = (
            f"Target languages: {{{lang_desc}}}\n\n"
            f"Chinese text to translate:\n{source}\n\n"
            f"Return JSON with exact keys: {json.dumps(expected_codes, ensure_ascii=False)}"
        )
        return system_prompt, user_prompt, expected_codes

    def _translate_gemini(
        self,
        source: str,
        enabled: Sequence[LanguageItem],
        api_key: str,
        model: str,
        timeout: int,
    ) -> dict[str, str]:
        key = api_key.strip()
        if not key:
            raise TranslationError("尚未配置 Gemini API Key，请在设置中填写或切换「Google 免费」。", open_settings=True)
        chosen_model = model.strip() or "gemini-2.5-flash"
        system_prompt, user_prompt, expected_codes = self._build_json_prompts(source, enabled)

        url = f"{GEMINI_BASE_URL}/{chosen_model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        try:
            resp = self._session.post(
                url,
                params={"key": key},
                headers={"Content-Type": "application/json"},
                json=body,
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise TranslationError("Gemini 翻译超时，请检查网络或切换「Google 免费」。") from exc
        except requests.RequestException as exc:
            raise TranslationError(f"Gemini 连接失败：{exc}") from exc

        if resp.status_code in (400, 401, 403):
            detail = _extract_http_error(resp)
            raise TranslationError(
                f"Gemini API Key 或请求无效（{resp.status_code}）：{detail}",
                status_code=resp.status_code,
                open_settings=True,
            )
        if resp.status_code == 429:
            raise TranslationError("Gemini 请求过于频繁或额度受限（429），可切换「Google 免费」。", status_code=429)
        if resp.status_code >= 400:
            raise TranslationError(f"Gemini 翻译失败（HTTP {resp.status_code}）：{_extract_http_error(resp)}", status_code=resp.status_code)

        try:
            payload = resp.json()
            text = str(payload["candidates"][0]["content"]["parts"][0]["text"])
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise TranslationError("Gemini 返回了无法解析的响应格式。") from exc

        return parse_translation_json(text, expected_codes)

    def _translate_groq(
        self,
        source: str,
        enabled: Sequence[LanguageItem],
        api_key: str,
        model: str,
        timeout: int,
    ) -> dict[str, str]:
        key = api_key.strip()
        if not key:
            raise TranslationError("尚未配置 Groq API Key，请在设置中填写或切换「Google 免费」。", open_settings=True)
        chosen_model = model.strip() or "openai/gpt-oss-20b"
        system_prompt, user_prompt, expected_codes = self._build_json_prompts(source, enabled)

        try:
            resp = self._session.post(
                GROQ_CHAT_URL,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": chosen_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.2,
                },
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise TranslationError("Groq 翻译超时，请检查网络或切换「Google 免费」。") from exc
        except requests.RequestException as exc:
            raise TranslationError(f"Groq 连接失败：{exc}") from exc

        if resp.status_code in (401, 403, 404):
            raise TranslationError(
                f"Groq 接口报错（HTTP {resp.status_code}）：{_extract_http_error(resp)}",
                status_code=resp.status_code,
                open_settings=True,
            )
        if resp.status_code == 429:
            raise TranslationError("Groq 请求过于频繁（429），可切换「Google 免费」。", status_code=429)
        if resp.status_code >= 400:
            raise TranslationError(f"Groq 翻译失败（HTTP {resp.status_code}）：{_extract_http_error(resp)}", status_code=resp.status_code)

        try:
            content = str(resp.json()["choices"][0]["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise TranslationError("Groq 返回了无法解析的响应格式。") from exc

        return parse_translation_json(content, expected_codes)

    def test_provider(
        self,
        provider: str,
        *,
        gemini_api_key: str = "",
        gemini_model: str = "gemini-2.5-flash",
        groq_api_key: str = "",
        groq_model: str = "openai/gpt-oss-20b",
        timeout: int = 15,
    ) -> str:
        sample = [LanguageItem(code="en", name="英语", native_name="English", enabled=True)]
        res = self.translate_batch(
            provider,
            "你好",
            sample,
            gemini_api_key=gemini_api_key,
            gemini_model=gemini_model,
            groq_api_key=groq_api_key,
            groq_model=groq_model,
            timeout=timeout,
        )
        en = res.get("en", "")
        if not en:
            raise TranslationError("测试未返回有效译文。")
        return f"连接成功！测试「你好」→ {en}"
