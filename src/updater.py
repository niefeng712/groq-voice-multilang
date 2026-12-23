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
            asset_name=str(exe_asset.get("name", "text-voice-multilang.exe")),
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


def _ps_quote(value: str) -> str:
    """Escape a string safely for single-quoted PowerShell literals."""
    return "'" + value.replace("'", "''") + "'"


def _vbs_quote(value: str) -> str:
    """Escape a string safely for double-quoted VBScript literals."""
    return '"' + value.replace('"', '""') + '"'


def build_ps_update_script(
    current_exe: Path,
    new_exe: Path,
    log_path: Path,
    vbs_path: Path,
    ps_path: Path,
) -> str:
    """Build a silent PowerShell self-updater script safe for Chinese paths and PyInstaller --onefile."""
    cur_q = _ps_quote(str(current_exe))
    new_q = _ps_quote(str(new_exe))
    bak_q = _ps_quote(str(current_exe) + ".bak")
    log_q = _ps_quote(str(log_path))
    vbs_q = _ps_quote(str(vbs_path))
    ps_q = _ps_quote(str(ps_path))
    work_dir_q = _ps_quote(str(current_exe.parent))

    return "\r\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            f"$curExe = {cur_q}",
            f"$newExe = {new_q}",
            f"$bakExe = {bak_q}",
            f"$logFile = {log_q}",
            f"$vbsFile = {vbs_q}",
            f"$psFile = {ps_q}",
            f"$workDir = {work_dir_q}",
            "function Write-Log([string]$msg) {",
            "  try {",
            "    $line = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $msg",
            "    Add-Content -Path $logFile -Value $line -Encoding UTF8",
            "  } catch {}",
            "}",
            "Write-Log ('Start update: ' + $newExe + ' -> ' + $curExe)",
            "if (-not (Test-Path -LiteralPath $newExe)) {",
            "  Write-Log 'ERROR: downloaded EXE missing'",
            "  exit 1",
            "}",
            "# Poll the actual exclusive file lock until the exiting EXE releases it.",
            "$unlocked = $false",
            "for ($i = 0; $i -lt 60; $i++) {",
            "  Start-Sleep -Milliseconds 500",
            "  try {",
            "    $fs = [System.IO.File]::Open($curExe, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)",
            "    $fs.Close()",
            "    $fs.Dispose()",
            "    $unlocked = $true",
            "    break",
            "  } catch {",
            "    # Still locked by exiting EXE or antivirus scan",
            "  }",
            "}",
            "Write-Log ('Lock released: ' + $unlocked)",
            "$replaced = $false",
            "for ($j = 0; $j -lt 20; $j++) {",
            "  try {",
            "    if (Test-Path -LiteralPath $bakExe) { Remove-Item -LiteralPath $bakExe -Force -ErrorAction SilentlyContinue }",
            "    if (Test-Path -LiteralPath $curExe) { Move-Item -LiteralPath $curExe -Destination $bakExe -Force }",
            "    Copy-Item -LiteralPath $newExe -Destination $curExe -Force",
            "    if ((Test-Path -LiteralPath $curExe) -and ((Get-Item -LiteralPath $curExe).Length -gt 1024)) {",
            "      $replaced = $true",
            "      break",
            "    }",
            "  } catch {",
            "    Write-Log ('Retry ' + $j + ' failed: ' + $_.Exception.Message)",
            "    if ((-not (Test-Path -LiteralPath $curExe)) -and (Test-Path -LiteralPath $bakExe)) {",
            "      Move-Item -LiteralPath $bakExe -Destination $curExe -Force -ErrorAction SilentlyContinue",
            "    }",
            "    Start-Sleep -Milliseconds 500",
            "  }",
            "}",
            "if ($replaced) {",
            "  Write-Log 'Replace succeeded, removing backup and launching new EXE'",
            "  if (Test-Path -LiteralPath $bakExe) { Remove-Item -LiteralPath $bakExe -Force -ErrorAction SilentlyContinue }",
            "  # Strip PyInstaller onefile env vars so the new EXE unpacks its own bundle cleanly.",
            "  Get-ChildItem Env: | Where-Object { $_.Name -like '_MEIPASS*' -or $_.Name -like '_PYI*' } | ForEach-Object {",
            "    Remove-Item ('Env:' + $_.Name) -ErrorAction SilentlyContinue",
            "  }",
            "  Start-Process -FilePath $curExe -ArgumentList '--updated' -WorkingDirectory $workDir",
            "} else {",
            "  Write-Log 'ERROR: replace failed after retries; attempting rollback'",
            "  if ((-not (Test-Path -LiteralPath $curExe)) -and (Test-Path -LiteralPath $bakExe)) {",
            "    Move-Item -LiteralPath $bakExe -Destination $curExe -Force -ErrorAction SilentlyContinue",
            "  }",
            "  if (Test-Path -LiteralPath $curExe) {",
            "    Start-Process -FilePath $curExe -WorkingDirectory $workDir",
            "  }",
            "}",
            "Remove-Item -LiteralPath $newExe -Force -ErrorAction SilentlyContinue",
            "Remove-Item -LiteralPath $vbsFile -Force -ErrorAction SilentlyContinue",
            "Remove-Item -LiteralPath $psFile -Force -ErrorAction SilentlyContinue",
        ]
    ) + "\r\n"


def build_vbs_launcher(ps_script_path: Path) -> str:
    """Build a GUI-subsystem VBScript wrapper that runs PowerShell with window style 0 (completely hidden)."""
    cmd = f'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "{ps_script_path}"'
    return "\r\n".join(
        [
            'Set sh = CreateObject("WScript.Shell")',
            f"sh.Run {_vbs_quote(cmd)}, 0, False",
        ]
    ) + "\r\n"


class WindowsUpdater:
    """Checks GitHub Releases (exe-v*) and updates the running single-file EXE silently."""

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
        """Launch a completely hidden updater (wscript -> PowerShell) with zero black CMD window."""
        if not WindowsUpdater.is_frozen_windows_exe():
            raise UpdateError("当前处于源码运行模式，请在 GitHub Release 页面手动更新或 git pull。")

        current_exe = Path(sys.executable).resolve()
        work_dir = new_exe_path.parent
        ps_path = work_dir / "apply_update.ps1"
        vbs_path = work_dir / "apply_update.vbs"
        log_path = current_exe.parent / "update.log"

        ps_script = build_ps_update_script(current_exe, new_exe_path, log_path, vbs_path, ps_path)
        vbs_script = build_vbs_launcher(ps_path)

        # UTF-8 with BOM ensures Windows PowerShell 5.1 reads Chinese paths accurately.
        ps_path.write_text(ps_script, encoding="utf-8-sig")
        # UTF-16 LE handles Unicode/Chinese paths safely in wscript.exe.
        vbs_path.write_text(vbs_script, encoding="utf-16")

        # Build a clean env without PyInstaller's _MEIPASS* markers so the child starts cleanly.
        clean_env = {
            k: v for k, v in os.environ.items() if not k.startswith("_MEIPASS") and not k.startswith("_PYI")
        }

        creation_flags = 0
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            # Do NOT combine with DETACHED_PROCESS (Windows ignores CREATE_NO_WINDOW when both are set).
            creation_flags |= subprocess.CREATE_NO_WINDOW

        startupinfo = None
        if hasattr(subprocess, "STARTUPINFO"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0  # SW_HIDE

        subprocess.Popen(
            ["wscript.exe", "//B", "//Nologo", str(vbs_path)],
            env=clean_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
            startupinfo=startupinfo,
            close_fds=True,
        )
