"""
Purpose: The Windows around murmurent, when murmurent runs in WSL (Windows
         Subsystem for Linux, an Ubuntu inside Windows): whether that is so,
         how much memory the PC has, and an icon on the Windows desktop.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-27
Input:   Windows' own PowerShell, which WSL can start.
Output:  A shortcut on the desktop and in the Start menu, and its picture in
         ``%LOCALAPPDATA%\\murmurent``.
"""

from __future__ import annotations

import base64
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"


class WslError(Exception):
    """Why something could not be done on the Windows side, for a person."""


def in_wsl() -> bool:
    return sys.platform.startswith("linux") and "microsoft" in platform.release().lower()


def is_version_one() -> bool:
    """WSL 1 has no graphics card. Its kernel is named ``4.4.0-19041-Microsoft``;
    WSL 2's is ``6.6.87.2-microsoft-standard-WSL2``."""
    return in_wsl() and platform.release().endswith("-Microsoft")


def quoted(text: str) -> str:
    """``text`` as PowerShell reads it literally. It takes the curly quotes
    for quotes as well, so those are doubled too."""
    return "'" + re.sub(r"(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def powershell(script: str, timeout: float = 60.0) -> str:
    """What Windows' PowerShell prints for ``script``."""
    program = shutil.which("powershell.exe") or (POWERSHELL if os.access(POWERSHELL, os.X_OK) else None)
    if program is None:
        raise WslError("Windows' PowerShell was not found from inside WSL")
    whole = ("$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'\n"
             "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n" + script)
    try:
        # Encoded, so that no shell on the way changes a character. Started in
        # a Windows folder: from a Linux one some versions print a warning.
        done = subprocess.run([program, "-NoProfile", "-NonInteractive", "-EncodedCommand",
                               base64.b64encode(whole.encode("utf-16-le")).decode()],
                              capture_output=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL,
                              cwd=str(Path(program).parent))
    except (OSError, subprocess.SubprocessError) as exc:
        raise WslError(f"Windows' PowerShell did not run ({exc.__class__.__name__})") from exc
    if done.returncode != 0:
        raise WslError(f"Windows' PowerShell stopped with code {done.returncode}")
    return done.stdout.decode("utf-8", errors="replace").strip()


def pc_memory() -> int:
    """The whole PC's memory in bytes, or 0 when Windows does not say. WSL
    itself sees only the part Windows gives it, half unless told otherwise."""
    try:
        # The modules' own size: the total leaves out what the graphics chip keeps.
        return int(powershell("$all = (Get-CimInstance Win32_PhysicalMemory | Measure-Object Capacity -Sum).Sum\n"
                              "if (-not $all) { $all = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory }\n"
                              "[string]$all", timeout=30))
    except (WslError, ValueError):
        return 0


def _windows_path(path: Path) -> str:
    try:
        done = subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, timeout=20, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise WslError(f"Windows has no name for {path}") from exc
    return done.stdout.rstrip("\r\n")


def create_shortcut(name: str, program: Path, picture: Path | None, about: str) -> None:
    """A shortcut called ``name`` on the Windows desktop and in the Start
    menu, which runs ``program`` of this Ubuntu in a terminal window."""
    ubuntu = os.environ.get("WSL_DISTRO_NAME", "")
    if not ubuntu:
        raise WslError("this session does not know which WSL Ubuntu it is in. Open Ubuntu from the Start menu and "
                       "run the setup again there")
    import pwd

    # Named in full: another Ubuntu, or another account, may be the usual one.
    arguments = subprocess.list2cmdline(["-d", ubuntu, "-u", pwd.getpwuid(os.getuid()).pw_name, "--exec", str(program)])
    lines = ["$icon = ''"]
    if picture:
        lines += ["$folder = Join-Path $env:LOCALAPPDATA 'murmurent'",
                  "New-Item -ItemType Directory -Force -Path $folder | Out-Null",
                  f"$icon = Join-Path $folder {quoted(picture.name)}",
                  f"Copy-Item -LiteralPath {quoted(_windows_path(picture))} -Destination $icon -Force"]
    lines += ["$shell = New-Object -ComObject WScript.Shell",
              "foreach ($place in 'Desktop', 'Programs') {",
              f"  $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath($place)) {quoted(name + '.lnk')}))",
              "  $link.TargetPath = Join-Path $env:SystemRoot 'System32\\wsl.exe'",
              f"  $link.Arguments = {quoted(arguments)}",
              "  $link.WorkingDirectory = $env:USERPROFILE",
              f"  $link.Description = {quoted(about)}",
              "  if ($icon) { $link.IconLocation = \"$icon,0\" }",
              "  $link.Save()",
              "}"]
    powershell("\n".join(lines))


def remove_shortcut(name: str) -> bool:
    """Delete what :func:`create_shortcut` made. Whether there was any."""
    said = powershell("foreach ($place in 'Desktop', 'Programs') {\n"
                      f"  $link = Join-Path ([Environment]::GetFolderPath($place)) {quoted(name + '.lnk')}\n"
                      "  if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link; 'removed' }\n}\n"
                      "$folder = Join-Path $env:LOCALAPPDATA 'murmurent'\n"
                      "if (Test-Path -LiteralPath $folder) {\n"
                      "  Get-ChildItem -LiteralPath $folder -Filter 'murmurent_*_icon.ico' | Remove-Item\n}")
    return "removed" in said
