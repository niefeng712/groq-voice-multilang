"""Unit tests for non-GUI core modules (config, groq_client, hotkey, recorder)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import MagicMock

from src.config import AppConfig, ConfigManager, DEFAULT_LANGUAGES, LanguageItem
from src.groq_client import GroqAPIError, GroqClient, parse_translation_json
from src.hotkey import format_hotkey_display, parse_hotkey
from src.recorder import encode_pcm16_wav


class ConfigTests(unittest.TestCase):
    def test_defaults_include_12_languages_and_safe_flags(self) -> None:
        cfg = AppConfig.from_dict(None)
        self.assertEqual(cfg.translation_provider, "google_free")
        self.assertEqual(cfg.gemini_model, "gemini-2.5-flash")
        self.assertTrue(cfg.popup_near_cursor)
        self.assertFalse(cfg.active_provider_needs_key())
        self.assertEqual(cfg.asr_provider, "auto")
        self.assertEqual(cfg.local_model_dir, "")
        self.assertEqual(cfg.local_model_name, "")
        self.assertEqual(cfg.whisper_model, "whisper-large-v3-turbo")
        self.assertEqual(cfg.whisper_language, "zh")
        self.assertEqual(cfg.translation_model, "openai/gpt-oss-20b")
        self.assertEqual(cfg.hotkey, "Alt+Space")
        self.assertEqual(cfg.hotkey_mode, "toggle")
        self.assertFalse(cfg.hotkey_auto_record)
        self.assertTrue(cfg.hotkey_auto_capture)
        self.assertFalse(cfg.auto_enter)
        self.assertTrue(cfg.include_original)
        self.assertTrue(cfg.restore_clipboard)
        self.assertEqual(cfg.restore_clipboard_delay_ms, 600)
        self.assertEqual(len(cfg.languages), 12)
        expected_codes = {"en", "ja", "ko", "fr", "de", "es", "pt", "ru", "ar", "it", "th", "vi"}
        self.assertEqual({lang.code for lang in cfg.languages}, expected_codes)

    def test_save_and_reload_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            mgr = ConfigManager(path=path)
            cfg = mgr.config
            cfg.groq_api_key = "gsk_test_placeholder"
            cfg.asr_provider = "local"
            cfg.local_model_dir = "E:/文本翻译/models"
            cfg.local_model_name = "sensevoice"
            cfg.hotkey = "Ctrl+Shift+Space"
            cfg.auto_enter = True
            cfg.languages.append(LanguageItem(code="nl", name="荷兰语", native_name="Nederlands"))
            mgr.save(cfg)

            reloaded = ConfigManager(path=path).config
            self.assertEqual(reloaded.groq_api_key, "gsk_test_placeholder")
            self.assertEqual(reloaded.asr_provider, "local")
            self.assertEqual(reloaded.local_model_dir, "E:/文本翻译/models")
            self.assertEqual(reloaded.local_model_name, "sensevoice")
            self.assertEqual(reloaded.hotkey, "Ctrl+Shift+Space")
            self.assertTrue(reloaded.auto_enter)
            self.assertEqual(len(reloaded.languages), 13)
            self.assertEqual(reloaded.languages[-1].code, "nl")

    def test_corrupted_json_falls_back_to_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{invalid json", encoding="utf-8")
            mgr = ConfigManager(path=path)
            self.assertEqual(len(mgr.config.languages), len(DEFAULT_LANGUAGES))
            self.assertEqual(mgr.config.groq_api_key, "")


class GroqClientTests(unittest.TestCase):
    def test_parse_plain_json_response(self) -> None:
        raw = json.dumps({"en": "Hello", "ja": "こんにちは", "ko": "안녕하세요"})
        res = parse_translation_json(raw, ["en", "ja", "ko"])
        self.assertEqual(res, {"en": "Hello", "ja": "こんにちは", "ko": "안녕하세요"})

    def test_parse_strips_think_block_and_markdown_fence(self) -> None:
        raw = '<think>planning translation...</think>\n```json\n{"en": "Hi there", "fr": "Salut"}\n```'
        res = parse_translation_json(raw, ["en", "fr"])
        self.assertEqual(res, {"en": "Hi there", "fr": "Salut"})

    def test_parse_unwraps_translations_object(self) -> None:
        raw = json.dumps({"translations": {"en": "Good morning", "de": "Guten Morgen"}})
        res = parse_translation_json(raw, ["en", "de"])
        self.assertEqual(res, {"en": "Good morning", "de": "Guten Morgen"})

    def test_parse_invalid_json_raises(self) -> None:
        with self.assertRaises(GroqAPIError):
            parse_translation_json("not valid json at all", ["en"])

    def test_transcribe_audio_request_and_401_error(self) -> None:
        session = MagicMock()
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {"text": "你好世界"}
        session.post.return_value = ok_resp

        client = GroqClient(session=session)
        text = client.transcribe_audio(b"RIFFfake", api_key="gsk_demo")
        self.assertEqual(text, "你好世界")

        err_resp = MagicMock(status_code=401, text='{"error":{"message":"Invalid API Key"}}')
        err_resp.json.return_value = {"error": {"message": "Invalid API Key"}}
        session.post.return_value = err_resp
        with self.assertRaises(GroqAPIError) as ctx:
            client.transcribe_audio(b"RIFFfake", api_key="gsk_bad")
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertIn("无效", ctx.exception.message)

    def test_translate_batch_uses_json_object_format(self) -> None:
        session = MagicMock()
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {
            "choices": [
                {"message": {"content": json.dumps({"en": "Good job", "ja": "よくやった"})}}
            ]
        }
        session.post.return_value = ok_resp

        client = GroqClient(session=session)
        langs = [
            LanguageItem(code="en", name="英语", native_name="English", enabled=True),
            LanguageItem(code="ja", name="日语", native_name="日本語", enabled=True),
        ]
        result = client.translate_batch(
            text="干得漂亮",
            languages=langs,
            api_key="gsk_demo",
            model="openai/gpt-oss-20b",
        )
        self.assertEqual(result, {"en": "Good job", "ja": "よくやった"})
        _, kwargs = session.post.call_args
        self.assertEqual(kwargs["json"]["response_format"], {"type": "json_object"})
        self.assertEqual(kwargs["json"]["model"], "openai/gpt-oss-20b")


class HotkeyTests(unittest.TestCase):
    def test_parse_and_format_hotkeys(self) -> None:
        mods, trigger = parse_hotkey("alt+space")
        self.assertEqual(mods, frozenset({"alt"}))
        self.assertEqual(trigger, "space")
        self.assertEqual(format_hotkey_display("alt+space"), "Alt+Space")
        self.assertEqual(format_hotkey_display("shift+ctrl+v"), "Ctrl+Shift+V")
        self.assertEqual(format_hotkey_display("f9"), "F9")

    def test_invalid_hotkey_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_hotkey("")
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+Alt")
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+A+B")
        with self.assertRaises(ValueError):
            parse_hotkey("q")
        with self.assertRaises(ValueError):
            parse_hotkey("space")
        with self.assertRaises(ValueError):
            parse_hotkey("1")

    def test_hotkey_to_win32_mapping(self) -> None:
        from src.hotkey import hotkey_to_win32

        mods, vk = hotkey_to_win32("Alt+Space")
        self.assertEqual(mods & 0x0001, 0x0001)  # MOD_ALT
        self.assertEqual(mods & 0x4000, 0x4000)  # MOD_NOREPEAT
        self.assertEqual(vk, 0x20)

        mods_q, vk_q = hotkey_to_win32("Alt+Q")
        self.assertEqual(mods_q & 0x0001, 0x0001)
        self.assertEqual(vk_q, ord("Q"))

        mods_f9, vk_f9 = hotkey_to_win32("F9")
        self.assertEqual(mods_f9 & 0x000F, 0)
        self.assertEqual(vk_f9, 0x78)


class RecorderTests(unittest.TestCase):
    def test_encode_pcm16_wav_header(self) -> None:
        pcm = b"\x00\x00" * 1600  # 0.1s @ 16kHz mono
        wav_bytes = encode_pcm16_wav(pcm, sample_rate=16000, channels=1)
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getnframes(), 1600)


class VersionRolloverAndIsolationTests(unittest.TestCase):
    def test_base10_rollover_rules(self) -> None:
        from scripts.next_version import bump_base10, compute_next_version, compute_version_code

        self.assertEqual(compute_next_version([], prefix="exe-v"), ("0.0.1", "exe-v0.0.1"))
        self.assertEqual(bump_base10((0, 0, 1)), (0, 0, 2))
        self.assertEqual(bump_base10((0, 0, 8)), (0, 0, 9))
        self.assertEqual(bump_base10((0, 0, 9)), (0, 1, 0))
        self.assertEqual(bump_base10((0, 1, 9)), (0, 2, 0))
        self.assertEqual(bump_base10((0, 9, 9)), (1, 0, 0))
        self.assertEqual(bump_base10((1, 9, 9)), (2, 0, 0))
        self.assertEqual(compute_version_code((0, 0, 1)), 1)
        self.assertEqual(compute_version_code((0, 0, 9)), 9)
        self.assertEqual(compute_version_code((0, 1, 0)), 10)
        self.assertEqual(compute_version_code((0, 9, 9)), 99)
        self.assertEqual(compute_version_code((1, 0, 0)), 100)

    def test_exe_and_apk_versions_are_independent(self) -> None:
        from scripts.next_version import compute_next_version

        mixed_tags = ["exe-v0.0.9", "apk-v0.0.2", "v1.2.3", "exe-v0.0.3"]
        self.assertEqual(compute_next_version(mixed_tags, prefix="exe-v"), ("0.1.0", "exe-v0.1.0"))
        self.assertEqual(compute_next_version(mixed_tags, prefix="apk-v"), ("0.0.3", "apk-v0.0.3"))

        only_exe = ["exe-v0.9.9"]
        self.assertEqual(compute_next_version(only_exe, prefix="exe-v"), ("1.0.0", "exe-v1.0.0"))
        self.assertEqual(compute_next_version(only_exe, prefix="apk-v"), ("0.0.1", "apk-v0.0.1"))

    def test_updater_ignores_apk_releases(self) -> None:
        from src.updater import find_latest_exe_release

        releases = [
            {
                "tag_name": "apk-v1.0.0",
                "name": "Android APK v1.0.0",
                "draft": False,
                "prerelease": False,
                "assets": [{"name": "app.apk", "browser_download_url": "https://example.com/a.apk", "size": 100}],
            },
            {
                "tag_name": "exe-v0.1.0",
                "name": "Windows EXE v0.1.0",
                "draft": False,
                "prerelease": False,
                "assets": [
                    {
                        "name": "text-voice-multilang-v0.1.0-windows.exe",
                        "browser_download_url": "https://example.com/app.exe",
                        "size": 2000,
                    },
                    {
                        "name": "SHA256SUMS.txt",
                        "browser_download_url": "https://example.com/SHA256SUMS.txt",
                        "size": 100,
                    },
                ],
            },
        ]
        found = find_latest_exe_release(releases, current_version="0.0.9")
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(found.tag, "exe-v0.1.0")
        self.assertEqual(found.version, "0.1.0")
        self.assertIsNone(find_latest_exe_release(releases, current_version="0.1.0"))

    def test_updater_script_is_hidden_and_safe(self) -> None:
        from src.updater import build_ps_update_script, build_vbs_launcher

        cur_exe = Path("C:/工具 目录/app's.exe")
        new_exe = Path("C:/Temp/groq_voice_update_1/new.exe")
        log_path = Path("C:/工具 目录/update.log")
        vbs_path = Path("C:/Temp/groq_voice_update_1/apply_update.vbs")
        ps_path = Path("C:/Temp/groq_voice_update_1/apply_update.ps1")

        ps = build_ps_update_script(cur_exe, new_exe, log_path, vbs_path, ps_path)
        self.assertNotIn("tasklist", ps.lower())
        self.assertNotIn("timeout /t", ps.lower())
        self.assertIn("FileShare]::None", ps)
        self.assertIn("_MEIPASS*", ps)
        self.assertIn("app''s.exe", ps)
        self.assertIn("Start-Process -FilePath $curExe -ArgumentList '--updated'", ps)

        vbs = build_vbs_launcher(ps_path)
        self.assertIn("WScript.Shell", vbs)
        self.assertIn("-WindowStyle Hidden", vbs)
        self.assertIn(", 0, False", vbs)


class MultiTranslatorTests(unittest.TestCase):
    def _sample_langs(self) -> list[LanguageItem]:
        return [
            LanguageItem(code="en", name="英语", native_name="English", enabled=True),
            LanguageItem(code="ja", name="日语", native_name="日本語", enabled=True),
        ]

    def test_google_free_batch_translation(self) -> None:
        from src.translator import MultiTranslatorClient

        session = MagicMock()

        def _fake_get(url, params=None, headers=None, timeout=None):  # type: ignore[no-untyped-def]
            del url, headers, timeout
            resp = MagicMock(status_code=200)
            if params and params.get("tl") == "en":
                resp.json.return_value = [[["Hello", "你好", None, None]]]
            else:
                resp.json.return_value = [[["こんにちは", "你好", None, None]]]
            return resp

        session.get.side_effect = _fake_get
        client = MultiTranslatorClient(session=session)
        out = client.translate_batch("google_free", "你好", self._sample_langs())
        self.assertEqual(out, {"en": "Hello", "ja": "こんにちは"})

    def test_microsoft_free_batch_translation(self) -> None:
        from src.translator import MultiTranslatorClient

        session = MagicMock()
        tok_resp = MagicMock(status_code=200, text="mock_jwt_token")
        session.get.return_value = tok_resp
        post_resp = MagicMock(status_code=200)
        post_resp.json.return_value = [
            {
                "translations": [
                    {"to": "en", "text": "Please help me edit"},
                    {"to": "ja", "text": "修正を手伝ってください"},
                ]
            }
        ]
        session.post.return_value = post_resp
        client = MultiTranslatorClient(session=session)
        out = client.translate_batch("microsoft_free", "请帮我修改", self._sample_langs())
        self.assertEqual(out, {"en": "Please help me edit", "ja": "修正を手伝ってください"})

    def test_gemini_requires_key_and_parses_json(self) -> None:
        from src.translator import MultiTranslatorClient, TranslationError

        session = MagicMock()
        client = MultiTranslatorClient(session=session)
        with self.assertRaises(TranslationError) as ctx:
            client.translate_batch("gemini", "你好", self._sample_langs(), gemini_api_key="")
        self.assertTrue(ctx.exception.open_settings)

        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": json.dumps({"en": "Hello", "ja": "こんにちは"})}
                        ]
                    }
                }
            ]
        }
        session.post.return_value = ok_resp
        out = client.translate_batch("gemini", "你好", self._sample_langs(), gemini_api_key="test_key")
        self.assertEqual(out, {"en": "Hello", "ja": "こんにちは"})

    def test_groq_provider_dispatch(self) -> None:
        from src.translator import MultiTranslatorClient

        session = MagicMock()
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {
            "choices": [
                {"message": {"content": json.dumps({"en": "Hi", "ja": "やあ"})}}
            ]
        }
        session.post.return_value = ok_resp
        client = MultiTranslatorClient(session=session)
        out = client.translate_batch("groq", "嗨", self._sample_langs(), groq_api_key="gsk_demo")
        self.assertEqual(out, {"en": "Hi", "ja": "やあ"})


class LocalASRTests(unittest.TestCase):
    def test_discover_and_pick_models(self) -> None:
        from src.local_asr import discover_local_models, pick_preferred_model

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "models"
            # SenseVoice ONNX inside a nested extracted subfolder
            sv_dir = root / "sensevoice" / "nested"
            sv_dir.mkdir(parents=True)
            (sv_dir / "model.int8.onnx").write_bytes(b"onnx")
            (sv_dir / "tokens.txt").write_text("tok\n", encoding="utf-8")

            # Whisper small as faster-whisper CTranslate2
            ws_dir = root / "whisper-small"
            ws_dir.mkdir(parents=True)
            (ws_dir / "model.bin").write_bytes(b"bin")
            (ws_dir / "config.json").write_text("{}", encoding="utf-8")

            # Whisper base as Whisper ONNX
            wb_dir = root / "whisper-base"
            wb_dir.mkdir(parents=True)
            (wb_dir / "tiny-encoder.int8.onnx").write_bytes(b"enc")
            (wb_dir / "tiny-decoder.int8.onnx").write_bytes(b"dec")
            (wb_dir / "tiny-tokens.txt").write_text("tok\n", encoding="utf-8")

            # Unsupported PyTorch & empty folders
            pt_dir = root / "legacy-pt"
            pt_dir.mkdir(parents=True)
            (pt_dir / "model.pt").write_bytes(b"pt")
            (root / "empty-dir").mkdir(parents=True)

            models = discover_local_models(root)
            by_name = {m.name: m for m in models}
            self.assertEqual(by_name["sensevoice"].kind, "sensevoice_onnx")
            self.assertTrue(by_name["sensevoice"].supported)
            self.assertEqual(by_name["whisper-small"].kind, "whisper_ct2")
            self.assertTrue(by_name["whisper-small"].supported)
            self.assertEqual(by_name["whisper-base"].kind, "whisper_onnx")
            self.assertTrue(by_name["whisper-base"].supported)
            self.assertEqual(by_name["legacy-pt"].kind, "whisper_pt")
            self.assertFalse(by_name["legacy-pt"].supported)
            self.assertEqual(by_name["empty-dir"].kind, "unknown")
            self.assertFalse(by_name["empty-dir"].supported)

            # Auto-pick prefers sensevoice
            picked = pick_preferred_model(models)
            self.assertIsNotNone(picked)
            assert picked is not None
            self.assertEqual(picked.name, "sensevoice")

            # Explicit preference selects whisper-small
            picked_ws = pick_preferred_model(models, "whisper-small")
            self.assertIsNotNone(picked_ws)
            assert picked_ws is not None
            self.assertEqual(picked_ws.name, "whisper-small")

            # Missing or unsupported preference falls back to best supported model
            picked_fb = pick_preferred_model(models, "legacy-pt")
            self.assertIsNotNone(picked_fb)
            assert picked_fb is not None
            self.assertEqual(picked_fb.name, "sensevoice")

            # Pointing directly at a single model folder also works
            direct = discover_local_models(ws_dir)
            self.assertEqual(len(direct), 1)
            self.assertEqual(direct[0].kind, "whisper_ct2")

    def test_discover_missing_dir_returns_empty(self) -> None:
        from src.local_asr import discover_local_models

        self.assertEqual(discover_local_models("/nonexistent/path/to/models"), [])
        self.assertEqual(discover_local_models(""), [])


if __name__ == "__main__":
    unittest.main()
