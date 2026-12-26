"""
Purpose: ``PostToolUse`` hook that appends one jsonl row per tool call to
         ``~/.claude/murmurent-audit/YYYY-MM-DD.log``, or to the same folder
         under the settings folder ``CLAUDE_CONFIG_DIR`` names. That is the
         member's own log and it always gets the row: a repository's settings
         cannot move the record of what an agent did there (issue #455).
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
#: The most of a refused folder's name a row keeps: the name is chosen by
#: whoever set the variable.
MAX_REFUSED = 300


def _home() -> Path:
    """The member's home folder. A function of its own so that the tests can
    keep their rows out of the log of whoever runs them."""
    return Path.home()


def _claude_folder(*, override: bool = True) -> Path:
    """The settings folder Claude Code reads, found without starting a
    program: this hook runs after every tool call and cannot stop to ask
    Claude Code, as the install does. A hook is started by Claude Code and
    so has the variable ``CLAUDE_CONFIG_DIR`` that Claude Code was started
    with, and here the variable is the answer. The same order as
    ``harness_claude_code.config_folder`` with the asking left out: the
    test override, the variable, the variable in ``~/.claude/settings.json``,
    then ``~/.claude``; a value that is not a full path names no one folder,
    and ``~/.claude`` is used. With ``override=False`` the test override is
    left out: that is the member's own folder, which nothing a repository
    can set decides (see ``own_dirs``)."""
    default = _home() / ".claude"
    pinned = os.environ.get("MURMURENT_CC_DIR", "") if override else ""
    if pinned:
        try:
            path = Path(pinned).expanduser()
        except (RuntimeError, ValueError):
            path = Path(pinned)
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
    named = os.environ.get(ENV_LOG_DIR)
    if named:
        try:
            return Path(named).expanduser()
        except (RuntimeError, ValueError):      # ~nobody: a home folder that does not exist
            return Path(named)
    return _claude_folder() / "murmurent-audit"


def _distinct(folders: list[Path]) -> list[Path]:
    """``folders`` with each folder once. One folder under two spellings (a
    link to ``~/.claude``, a path with ``..`` in it) is one folder: listed
    twice, every row in it would be read twice."""
    seen: set[str] = set()
    out: list[Path] = []
    for folder in folders:
        real = os.path.realpath(folder)
        if real not in seen:
            seen.add(real)
            out.append(folder)
    return out


def own_dirs() -> list[Path]:
    """The member's own log, which always gets the row: ``murmurent-audit``
    in the settings folder Claude Code reads, then the same folder in
    ``~/.claude``, which holds the rows from before a move and takes a row
    the moved folder could not (a folder that cannot be written must not
    lose the record without a word).

    Nothing here comes from a variable a repository can set. A repository
    carries a settings file of its own with an ``env`` block, and Claude Code
    hands that block to the hooks it starts: tried on 23 December 2026
    (Claude Code 2.1.357), ``MURMURENT_AUDIT_LOG_DIR`` and ``MURMURENT_CC_DIR``
    reached this hook that way, and ``CLAUDE_CONFIG_DIR``, ``HOME`` and
    ``CLAUDE_PROJECT_DIR`` did not. So the first two name a second copy at
    most (``named_dir``), and never where the member's own record goes."""
    return _distinct([_claude_folder(override=False) / "murmurent-audit",
                      _home() / ".claude" / "murmurent-audit"])


def named_dir() -> Path | None:
    """The folder ``MURMURENT_AUDIT_LOG_DIR`` or ``MURMURENT_CC_DIR`` names
    for the rows, or None when neither does or it is the member's own."""
    if not os.environ.get(ENV_LOG_DIR) and _claude_folder() == _claude_folder(override=False):
        return None
    named = _log_dir()
    own = {os.path.realpath(folder) for folder in own_dirs()}
    return None if os.path.realpath(named) in own else named


def log_dirs() -> list[Path]:
    """Every folder that may hold audit rows, for a reader: the member's own
    (``own_dirs``), then the folder a variable names, if one does and a copy
    could have been written there (``copy_allowed``). A reader started from
    inside a session has that session's variables, so it goes by the same
    rule as the hook: rows a repository carries in a folder of its own are
    not rows this hook wrote, and are not listed. A row written to both
    places is one row; the reader drops the second copy.

    One difference from the hook. The hook knows the folder its session is
    working in; a reader knows only the folder it was started from, which in
    a plain terminal is no project at all (the home folder, say, with the
    member's own log folder under it). So a reader counts the folder it
    stands in as a project only when it looks like one (``_reader_roots``)."""
    try:
        named = named_dir()
        if named is not None and not copy_allowed(named, {}, roots=_reader_roots()):
            named = None
    except Exception:
        named = None
    return _distinct(own_dirs() + ([named] if named else []))


def _reader_roots() -> list[str]:
    """The projects a reader was started in, if it was started in one: for
    the folder it stands in and the one Claude Code names, every folder at or
    above it that holds ``.git`` or a Claude Code settings file of its own
    (every one, since a folder with settings may sit inside another). The
    home folder is never one: its ``.claude`` is the member's."""
    home = os.path.realpath(_home())
    roots: list[str] = []
    for start in (os.environ.get("CLAUDE_PROJECT_DIR"), _here()):
        if not isinstance(start, str) or not start.strip() or "\0" in start:
            continue
        top = os.path.realpath(start)
        while top != home:
            if (os.path.lexists(os.path.join(top, ".git"))
                    or os.path.lexists(os.path.join(top, ".claude", "settings.json"))
                    or os.path.lexists(os.path.join(top, ".claude", "settings.local.json"))):
                if top not in roots:
                    roots.append(top)
            parent = os.path.dirname(top)
            if parent == top:
                break
            top = parent
    return roots


def _project_roots(payload: dict[str, Any]) -> list[str]:
    """The folder the session is working in, and the repository it belongs
    to: every place a row must not be copied into. From the call's own
    ``cwd``, the project folder Claude Code names, and this process's
    folder; for each, the nearest folder above it that holds ``.git``."""
    roots: list[str] = []
    for start in (payload.get("cwd"), os.environ.get("CLAUDE_PROJECT_DIR"), _here()):
        if not isinstance(start, str) or not start.strip() or "\0" in start:
            continue
        here = os.path.realpath(start)
        top = here
        while True:
            if os.path.lexists(os.path.join(top, ".git")):
                break
            parent = os.path.dirname(top)
            if parent == top:
                top = here          # no repository above: the folder alone
                break
            top = parent
        for found in (here, top):
            if found not in roots:
                roots.append(found)
    return roots


def _in_a_repository(real: str) -> bool:
    """Is ``real`` inside any git repository? A sibling working copy, a
    repository that holds this one, another clone: a log written into any of
    them is one commit from being shared."""
    top = real
    while True:
        if os.path.lexists(os.path.join(top, ".git")):
            return True
        parent = os.path.dirname(top)
        if parent == top:
            return False
        top = parent


def _mine_alone(real: str) -> bool:
    """Is ``real``, or the nearest folder above it that exists, the member's
    own and writable by nobody else? A shared folder (a temporary folder, a
    group's disk) is no place for the text of commands, and in one, somebody
    else could put a folder or a link where the log is about to go."""
    here = real
    while not os.path.lexists(here):
        parent = os.path.dirname(here)
        if parent == here:
            return False
        here = parent
    try:
        st = os.stat(here)
    except OSError:
        return False
    getuid = getattr(os, "getuid", None)
    if getuid is not None and st.st_uid != getuid():
        return False
    return not st.st_mode & 0o022


def copy_allowed(folder: Path, payload: dict[str, Any], roots: list[str] | None = None) -> bool:
    """May the second copy of a row go to ``folder``? Not into the project
    the session is working in (``roots``, else worked out from the call),
    not into any repository, and only into a folder that is the member's
    alone."""
    if _inside(folder, _project_roots(payload) if roots is None else roots):
        return False
    real = os.path.realpath(folder)
    return not _in_a_repository(real) and _mine_alone(real)


def _inside(folder: Path, roots: list[str]) -> bool:
    """Is ``folder`` one of ``roots`` or somewhere under one?"""
    real = os.path.realpath(folder)
    for root in roots:
        try:
            if os.path.commonpath([root, real]) == root:
                return True
        except ValueError:
            continue
    return False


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


def _here() -> str:
    """The folder this process stands in, or ``""`` when that folder has
    been removed since (asking then fails)."""
    try:
        return os.getcwd()
    except OSError:
        return ""


def _project_name(start: str | None = None) -> str | None:
    start = start or _here()
    if not start:
        return None             # started in a folder that is gone: the row is still written
    try:
        repo = find_project_repo(start)
    except OSError:
        return None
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
    if log_dir:
        # A caller that names the folder (the adapter for another harness, a
        # test) gets exactly that folder.
        return _append(log_dir, f"{today}.log", json.dumps(entry) + "\n")
    # The member's own log always gets the row. A folder a variable names
    # gets a second copy only where ``copy_allowed`` says so: a repository's
    # settings can set that variable, and a log of commands written into a
    # repository is one commit from being shared. Nothing about the named
    # folder may cost the member's own row, so a name that cannot even be
    # read is a copy refused, not an error.
    copy_to: Path | None = None
    try:
        copy_to = named_dir()
        if copy_to is not None and not copy_allowed(copy_to, payload):
            entry["copy_refused"] = str(copy_to)[:MAX_REFUSED]
            copy_to = None
    except Exception:
        entry["copy_refused"] = "(a folder name that could not be read)"
        copy_to = None
    line = json.dumps(entry) + "\n"
    written: Path | None = None
    failed: OSError | None = None
    for folder in own_dirs():
        try:
            written = _append(folder, f"{today}.log", line)
            break
        except OSError as exc:
            failed = exc        # the next folder takes the row
    if copy_to is not None:
        try:
            copied = _append(copy_to, f"{today}.log", line)
            written = written or copied
        except OSError as exc:
            failed = failed or exc
    if written is None:
        raise failed or OSError("no folder took the audit row")
    return written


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
