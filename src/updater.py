"""In-app update checker and self-replacer for Windows EXE releases (exe-v*).

Strictly filters GitHub Releases by the 'exe-v' tag prefix so Android APK
releases ('apk-v*') never interfere with Windows EXE updates.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

DEFAULT_GITHUB_REPO = "niefeng712/groq-voice-multilang"
EXE_TAG_PREFIX = "exe-v"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


@dataclass
class ReleaseInfo:
    tag: str
    version: str
    name: str
    body: str
    html_url: str
    asset_name: str
    asset_url: str
    asset_size: int
    sha256_url: str | None = None


def parse_exe_version(raw: str) -> tuple[int, int, int] | None:
    text = raw.strip()
    if text.startswith(EXE_TAG_PREFIX):
        text = text[len(EXE_TAG_PREFIX) :]
    elif text.startswith("v"):
        text = text[1:]
    match = VERSION_RE.match(text)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def is_newer_version(candidate: str, current: str) -> bool:
    cand = parse_exe_version(candidate)
    curr = parse_exe_version(current)
    if cand is None or curr is None:
        return False
    return cand > curr


def find_latest_exe_release(
    releases: list[dict],
    current_version: str,
) -> ReleaseInfo | None:
    """Select the newest exe-v* release containing a Windows .exe asset."""
    best: tuple[tuple[int, int, int], ReleaseInfo] | None = None

    for rel in releases:
        if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
            continue
        tag = str(rel.get("tag_name", "")).strip()
        if not tag.startswith(EXE_TAG_PREFIX):
            continue
        parsed = parse_exe_version(tag)
        if parsed is None:
            continue

        assets = rel.get("assets") or []
        exe_asset = None
        sha_url = None
        for asset in assets:
            name = str(asset.get("name", ""))
            lower = name.lower()
            if lower.endswith(".exe") and exe_asset is None:
                exe_asset = asset
            elif "sha256" in lower and lower.endswith(".txt"):
                sha_url = str(asset.get("browser_download_url", "")).strip() or None

        if exe_asset is None:
            continue

        download_url = str(exe_asset.get("browser_download_url", "")).strip()
        if not download_url:
            continue

        info = ReleaseInfo(
            tag=tag,
            version=f"{parsed[0]}.{parsed[1]}.{parsed[2]}",
            name=str(rel.get("name", tag)),
            body=str(rel.get("body", "")),
            html_url=str(rel.get("html_url", "")),
            asset_name=str(exe_asset.get("name", "groq-voice-multilang.exe")),
            asset_url=download_url,
            asset_size=int(exe_asset.get("size", 0) or 0),
            sha256_url=sha_url,
        )
        if best is None or parsed > best[0]:
            best = (parsed, info)

    if best is None:
        return None
    if is_newer_version(best[1].version, current_version):
        return best[1]
    return None


class UpdateError(RuntimeError):
    """Raised when checking or applying an EXE update fails."""


class WindowsUpdater:
    """Checks GitHub Releases (exe-v*) and updates the running single-file EXE."""

    def __init__(self, repo: str = DEFAULT_GITHUB_REPO, session: requests.Session | None = None) -> None:
        self.repo = repo.strip() or DEFAULT_GITHUB_REPO
        self._session = session or requests.Session()

    def check_for_update(self, current_version: str, timeout: int = 15) -> ReleaseInfo | None:
        url = f"https://api.github.com/repos/{self.repo}/releases?per_page=30"
        try:
            resp = self._session.get(
                url,
                headers={"Accept": "application/vnd.github+json"},
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise UpdateError(f"检查更新失败，无法连接 GitHub：{exc}") from exc

        if resp.status_code == 404:
            raise UpdateError("未找到仓库或尚无 Release（如为私有仓库，请前往 GitHub 下载）。")
        if resp.status_code >= 400:
            raise UpdateError(f"检查更新失败（HTTP {resp.status_code}）。")

        try:
            releases = resp.json()
        except ValueError as exc:
            raise UpdateError("GitHub Release 返回数据格式异常。") from exc

        if not isinstance(releases, list):
            return None
        return find_latest_exe_release(releases, current_version)

    def _fetch_expected_sha256(self, sha_url: str, asset_name: str, timeout: int = 15) -> str | None:
        try:
            resp = self._session.get(sha_url, timeout=timeout)
            if resp.status_code != 200:
                return None
            for line in resp.text.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[1].strip("*").lower() == asset_name.lower():
                    return parts[0].lower()
            # Fallback to first valid 64-hex hash if filename differs.
            for line in resp.text.splitlines():
                token = line.strip().split()[0] if line.strip() else ""
                if len(token) == 64 and all(c in "0123456789abcdefABCDEF" for c in token):
                    return token.lower()
        except Exception:
            return None
        return None

    def download_update(
        self,
        release: ReleaseInfo,
        on_progress: Callable[[int, int], None] | None = None,
        timeout: int = 120,
    ) -> Path:
        """Download new EXE to temp directory and verify PE header (+ SHA256 if available)."""
        tmp_dir = Path(tempfile.mkdtemp(prefix="groq_voice_update_"))
        target = tmp_dir / release.asset_name
        hasher = hashlib.sha256()

        try:
            with self._session.get(release.asset_url, stream=True, timeout=timeout) as resp:
                if resp.status_code >= 400:
                    raise UpdateError(f"下载更新失败（HTTP {resp.status_code}）。")
                total = int(resp.headers.get("Content-Length", release.asset_size) or 0)
                downloaded = 0
                with open(target, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=131072):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if on_progress is not None:
                            on_progress(downloaded, total)
        except UpdateError:
            raise
        except requests.RequestException as exc:
            raise UpdateError(f"下载更新中断：{exc}") from exc

        if target.stat().st_size < 1024:
            raise UpdateError("下载的文件异常过小，已中止更新。")

        with open(target, "rb") as fh:
            if fh.read(2) != b"MZ":
                raise UpdateError("下载的文件不是有效的 Windows 可执行程序（.exe）。")

        if release.sha256_url:
            expected = self._fetch_expected_sha256(release.sha256_url, release.asset_name)
            actual = hasher.hexdigest().lower()
            if expected and actual != expected:
                raise UpdateError("下载文件 SHA256 校验不匹配，已中止更新。")

        return target

    @staticmethod
    def is_frozen_windows_exe() -> bool:
        return sys.platform == "win32" and bool(getattr(sys, "frozen", False))

    @staticmethod
    def apply_exe_update(new_exe_path: Path) -> None:
        """Spawn a detached batch script that replaces the running EXE and relaunches it."""
        if not WindowsUpdater.is_frozen_windows_exe():
            raise UpdateError("当前处于源码运行模式，请在 GitHub Release 页面手动更新或 git pull。")

        current_exe = Path(sys.executable).resolve()
        pid = os.getpid()
        bat_path = new_exe_path.parent / "apply_update.bat"

        # Wait until this PID exits so Windows unlocks the running .exe file.
        script = "\r\n".join(
            [
                "@echo off",
                "chcp 65001 >nul",
                f"set PID={pid}",
                f'set "NEW_EXE={new_exe_path}"',
                f'set "CUR_EXE={current_exe}"',
                ":wait_loop",
                'tasklist /FI "PID eq %PID%" 2>NUL | find /I "%PID%" >NUL',
                "if not errorlevel 1 (",
                "  timeout /t 1 /nobreak >NUL",
                "  goto wait_loop",
                ")",
                "timeout /t 1 /nobreak >NUL",
                'copy /Y "%NEW_EXE%" "%CUR_EXE%" >NUL',
                'if errorlevel 1 (',
                '  move /Y "%NEW_EXE%" "%CUR_EXE%" >NUL',
                ")",
                'start "" "%CUR_EXE%"',
                'del /f /q "%NEW_EXE%" >NUL 2>&1',
                'del /f /q "%~f0" >NUL 2>&1',
            ]
        ) + "\r\n"

        bat_path.write_text(script, encoding="utf-8")

        creation_flags = 0
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            creation_flags |= subprocess.CREATE_NO_WINDOW
        if hasattr(subprocess, "DETACHED_PROCESS"):
            creation_flags |= subprocess.DETACHED_PROCESS

        subprocess.Popen(
            ["cmd.exe", "/c", str(bat_path)],
            creationflags=creation_flags,
            close_fds=True,
        )
