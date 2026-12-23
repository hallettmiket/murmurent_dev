"""
Purpose: ``PostToolUse`` hook that appends one jsonl row per tool call to
         ``~/.claude/murmurent-audit/YYYY-MM-DD.log``, or to the same folder
         under the settings folder ``CLAUDE_CONFIG_DIR`` names.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-07
Input: PostToolUse payload JSON on stdin.
Output: ``{"decision": "allow"}`` (the hook is observation-only).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import IO, Any

from ..core.identity import resolve as resolve_identity
from ..core.repo import find_project_repo

#: Where the rows go when nothing moves Claude Code's settings folder. The
#: folder in use is ``_log_dir()``.
DEFAULT_LOG_DIR = Path("~/.claude/murmurent-audit").expanduser()
ENV_LOG_DIR = "MURMURENT_AUDIT_LOG_DIR"
MAX_ARGS_SUMMARY = 200


def _claude_folder() -> Path:
    """The settings folder Claude Code reads, found without starting a
    program: this hook runs after every tool call and cannot stop to ask
    Claude Code, as the install does. A hook is started by Claude Code and
    so has the variable ``CLAUDE_CONFIG_DIR`` that Claude Code was started
    with, and here the variable is the answer. The same order as
    ``harness_claude_code.config_folder`` with the asking left out: the
    test override, the variable, the variable in ``~/.claude/settings.json``,
    then ``~/.claude``; a value that is not a full path names no one folder,
    and ``~/.claude`` is used."""
    default = Path.home() / ".claude"
    override = os.environ.get("MURMURENT_CC_DIR", "")
    if override:
        try:
            path = Path(override).expanduser()
        except (RuntimeError, ValueError):
            path = Path(override)
        if path.is_absolute():
            return path
    named = os.environ.get("CLAUDE_CONFIG_DIR", "")
    if not named.strip():
        try:
            held = json.loads((default / "settings.json").read_text(encoding="utf-8"))
            named = held["env"]["CLAUDE_CONFIG_DIR"]
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            named = ""
    if isinstance(named, str) and named.strip() and "\0" not in named and os.path.isabs(named):
        return Path(named)
    return default


def _log_dir() -> Path:
    """Where the audit rows are kept: ``murmurent-audit`` in Claude Code's
    settings folder, unless ``MURMURENT_AUDIT_LOG_DIR`` names another place.
    The commands that read the rows call this too, so that the reader and
    the hook that writes always agree."""
    if os.environ.get(ENV_LOG_DIR):
        return Path(os.environ[ENV_LOG_DIR]).expanduser()
    return _claude_folder() / "murmurent-audit"


def log_dirs() -> list[Path]:
    """Every folder that may hold audit rows, the one in use first. With a
    moved settings folder that is two: the moved one, and ``~/.claude``,
    which holds the rows from before the move and takes a row the moved
    folder could not (a folder that cannot be written must not lose the
    record without a word). A reader lists both."""
    if os.environ.get(ENV_LOG_DIR):
        return [_log_dir()]
    in_use, usual = _log_dir(), Path.home() / ".claude" / "murmurent-audit"
    # One folder under two spellings (a link to ~/.claude, a path with ..
    # in it) is one folder: listed twice, every row would be read twice.
    return [in_use] if os.path.realpath(in_use) == os.path.realpath(usual) else [in_use, usual]


def _append(log_dir: Path, name: str, line: str) -> Path:
    """Add ``line`` to ``log_dir/name``. A new folder and a new file are the
    member's alone (the rows hold the text of commands), and a link standing
    where the file should be is not followed."""
    log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    log_path = log_dir / name
    fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(line)
    return log_path


def _summarise_args(args: Any) -> str:
    if args is None:
        return ""
    if isinstance(args, str):
        s = args
    else:
        try:
            s = json.dumps(args, default=str)
        except (TypeError, ValueError):
            s = str(args)
    if len(s) > MAX_ARGS_SUMMARY:
        s = s[: MAX_ARGS_SUMMARY - 1] + "…"
    return s


def _project_name(start: str | None = None) -> str | None:
    repo = find_project_repo(start or os.getcwd())
    return repo.name if repo is not None else None


def write_entry(payload: dict[str, Any], *, log_dir: Path | None = None,
                harness: str = "claude_code", model: str = "", place: str = "anthropic_cloud",
                decision: str = "", hook: str = "", session: str = "") -> Path:
    """Write the audit row for ``payload``. Returns the log path.

    ``harness``, ``model`` and ``place`` say which program made the call and
    where its model ran (docs/harnesses_plan.md: one record for every
    harness); the Claude Code hook leaves the defaults, the adapter for
    another harness fills them in. ``decision`` and ``hook`` record a refusal
    and the guard that made it."""
    today = _dt.date.today().isoformat()
    identity = resolve_identity(allow_unknown=True)
    entry = {
        "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "member": identity.at_handle,
        "project": _project_name(),
        "tool": payload.get("tool_name") or payload.get("tool"),
        "args_summary": _summarise_args(payload.get("tool_input") or payload.get("args")),
        "outcome": str(payload.get("outcome") or payload.get("status") or "ok"),
        "duration_ms": payload.get("duration_ms"),
        "session": session or str(payload.get("session_id") or ""),
        "harness": harness,
        "model": model,
        "place": place,
        "decision": decision,
        "hook": hook,
    }
    line = json.dumps(entry) + "\n"
    folders = [log_dir] if log_dir else log_dirs()
    for folder in folders[:-1]:
        try:
            return _append(folder, f"{today}.log", line)
        except OSError:
            continue        # the next folder takes the row
    return _append(folders[-1], f"{today}.log", line)


def main(stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    """Audit is read-only — never blocks. CC's modern hook protocol
    treats empty stdout + exit 0 as 'no opinion, proceed normally',
    so we emit nothing and avoid the legacy ``{"decision": "allow"}``
    shape that CC's schema validator rejects.
    """
    src = stdin or sys.stdin
    try:
        raw = src.read()
        if not raw.strip():
            return 0
        payload = json.loads(raw)
    except (ValueError, RecursionError):    # not text, not JSON, or nested too deep to read
        return 0
    if isinstance(payload, dict):
        try:
            write_entry(payload)
        except Exception:
            # Audit must never block the call; log silently and continue.
            pass
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
