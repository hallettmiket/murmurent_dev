"""
Purpose: Claude Code ``PreToolUse`` hook that keeps the approval of a watch
         profile a person's act. A watch profile is one of two files: the
         bookworm's ``bookworm_watch.md`` (or the older
         ``lookout_profile.md``), which lists the searches its literature
         watch may send outside, and the lookout's ``lookout_watch.md``,
         which lists the pages, video channels and searches a run may read.
         They are the only text about a project that leaves the machine. A
         person approves them in a terminal (``murmurent bookworm watch
         approve``, ``murmurent lookout approve``), which stamps three
         lines: ``approved_by``, ``approved`` and ``approved_hash``. The
         hash is a plain fingerprint of the searches, so anything that can
         write the file could compute it. This hook refuses a tool call that
         would write those lines, so an agent that is confused, or misled by
         text in a page it read, cannot approve its own searches.

Author:  Mike Hallett (with Claude Code)
Date:    2026-12-05
Input:   Tool-call JSON on stdin in the CC hook contract.
Output:  Nothing for allow; ``hookSpecificOutput`` with ``permissionDecision``
         ``deny`` and a reason otherwise.

What is refused, in any folder:

- ``Write`` to a profile whose content carries a filled-in stamp line.
- ``Edit`` of a profile whose new text carries a filled-in stamp line.
- A ``Bash`` command that names a profile and either names a stamp line or
  looks like it writes a file (a redirect, ``mv``, ``cp``, ``tee``, ``sed
  -i``, an inline script and the like).
- A ``Bash`` command that runs the approve command, or names the functions
  that compute or write the stamp.

What is allowed: reading a profile, saving a draft whose stamp lines are
empty, editing a goal or a search (which undoes an approval, by design),
``git add``, ``git commit`` and ``git mv`` of the file.

Like the data guards this is a guardrail for an agent's mistake, not a
security perimeter: it sees tool calls made inside a Claude Code session and
nothing else, and it reads the text of a Bash command, so a command that
merely mentions a profile beside a redirect is refused too. That false
refusal is the safe direction.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import PurePath
from typing import IO, Any

from . import _event

ALLOW, DENY = "allow", "deny"

#: Kept in step with ``murmurent.core.watch.GUARDED_FILENAMES`` (a test checks
#: it). Not imported, so the hook starts fast and cannot fail on an import.
PROFILE_FILENAMES: tuple[str, ...] = ("bookworm_watch.md", "lookout_profile.md",
                                      "lookout_watch.md")

WHY = ("the approval lines of a watch profile are written only by a person, with "
       "`murmurent bookworm watch approve` or `murmurent lookout approve` in a terminal; "
       "an agent may draft or edit the rest with the Write or Edit tool, those three "
       "lines left empty")

#: A stamp line with something in it. ``approved_by: ''`` (a draft) passes.
_FILLED_STAMP = re.compile(
    r"""^[ \t]*["']?approved(?:_by|_hash)?["']?[ \t]*:[ \t]*(?!(?:''|""|~|null)?[ \t]*(?:\#.*)?$)\S""",
    re.M | re.I)
#: Any mention of a stamp key, for a shell command (where the value may be
#: built in pieces).
_STAMP_KEY = re.compile(r"approved_by|approved_hash|\bapproved\s*:", re.I)
_PROFILE = re.compile("|".join(re.escape(n) for n in PROFILE_FILENAMES), re.I)
#: What makes a shell command look like it writes a file.
_WRITES = re.compile(
    r""">|                                   # a redirect, anywhere
        (?:^|[;&|(]\s*|\bsudo\s+|\bxargs\s+)(?:mv|cp|install|ln|dd|truncate|tee|rsync|touch|patch)\b|
        \|\s*tee\b|
        \bsed\b[^|;&]*\s-[a-zA-Z]*i|\bsed\b[^|;&]*--in-place|
        \bperl\b[^|;&]*\s-[a-zA-Z]*i|
        \b(?:python[0-9.]*|ruby|node|awk|ed|ex|vim?)\b|
        \bgit\s+(?:apply|am|stash\s+(?:pop|apply))\b|
        <<                                   # a here-document feeding something
    """, re.X | re.I)
#: Running the approval, or the code behind it, from a tool call.
_APPROVES = re.compile(
    r"""\bwatch\W+approve\b|\blookout\W+approve\b|approve_profile|searches_hash|"""
    r"approve_list|list_hash|stamp_approval", re.I)


def _is_profile(path: str) -> bool:
    return bool(path) and PurePath(str(path)).name.casefold() in PROFILE_FILENAMES


def evaluate(call: dict[str, Any]) -> dict[str, Any]:
    """``{"decision": allow|deny, "reason": ...}`` for one tool call."""
    tool = call.get("tool_name") or call.get("tool") or ""
    args = call.get("tool_input") or call.get("args") or {}
    if not isinstance(args, dict):
        return {"decision": ALLOW}

    if tool == "Write":
        if _is_profile(args.get("file_path") or "") and \
                _FILLED_STAMP.search(str(args.get("content") or "")):
            return {"decision": DENY, "reason": WHY}
        return {"decision": ALLOW}

    if tool in ("Edit", "MultiEdit", "NotebookEdit"):
        target = args.get("file_path") or args.get("notebook_path") or ""
        if not _is_profile(target):
            return {"decision": ALLOW}
        new = [str(args.get("new_string") or ""), str(args.get("new_source") or "")]
        for e in args.get("edits") or []:
            if isinstance(e, dict):
                new.append(str(e.get("new_string") or ""))
        if any(_FILLED_STAMP.search(text) for text in new):
            return {"decision": DENY, "reason": WHY}
        return {"decision": ALLOW}

    if tool == "Bash":
        command = str(args.get("command") or "")
        if _APPROVES.search(command):
            return {"decision": DENY, "reason": WHY}
        if _PROFILE.search(command) and (_STAMP_KEY.search(command)
                                         or _WRITES.search(command)):
            return {"decision": DENY, "reason": WHY}
        return {"decision": ALLOW}

    return {"decision": ALLOW}


def main(stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    src = stdin or sys.stdin
    dst = stdout or sys.stdout
    raw_text = src.read()
    if not raw_text.strip():
        return 0
    try:
        call = json.loads(raw_text)
    except json.JSONDecodeError:
        return 0
    decision = evaluate(call if isinstance(call, dict) else {})
    if decision["decision"] == DENY:
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": _event.event_name(call),
                "permissionDecision": DENY,
                "permissionDecisionReason": decision.get("reason", ""),
            },
        }))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
