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

The same hook keeps two acts of the shared issue queue (``murmurent queue``,
docs/issue_queue.md) a person's or the program's, with its own message:

- A ``Bash`` command that holds the words of ``murmurent queue ready``, the
  command with which a project member marks an issue ready for a session to
  work on, anywhere in it. A quoted sentence that only mentions the words (a
  commit message, a search pattern) is set aside first, unless the command
  hands its quoted text to something that runs it: a shell given a command
  as text, ``ssh``, ``script``, ``expect``, ``tmux``, ``xargs``, ``eval``,
  inline Python, a pipe into a shell.
- Any ``Bash``, ``Write`` or ``Edit`` whose text holds the queue's marker
  word followed by a colon. That is the start of the hidden line by which the
  queue recognises a stamp, a claim and a result on GitHub, so a session
  cannot write one by mistake. Murmurent's own commands write it from
  Python, which this hook does not see.

Both stop a mistake and nothing more. A command spelt so that its text does
not hold the words (a variable, a pair of empty quotes, an encoding), a
marker put together from two pieces, and a comment posted through a
connector's own tool all pass, because no reading of text can see them. What
keeps a forged stamp from reaching the default branch is the review rule on
that branch, not this hook (docs/issue_queue.md, "What the guard hook does
not stop").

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

WHY_QUEUE = ("in the shared issue queue, marking an issue ready is a person's act: a "
             "project member runs `murmurent queue ready <issue>` in a terminal, after "
             "reading the text a session will be given. The hidden marker lines on GitHub "
             "(a ready stamp, a claim, a release, a result) are written only by the "
             "`murmurent queue` commands, never by hand. Stop and tell the member; do not "
             "make the same change another way. If the command only mentions the words, put "
             "them inside a quoted sentence, or write the text to a file with the Write tool")

# ---- the shared issue queue (docs/issue_queue.md) ----------------------------------------
# A self-contained block: nothing else in this file reads these names. Every
# pattern here starts at a fixed word and reads a bounded stretch after it, so
# a command of any length is judged in time that grows in step with it.

#: The queue's marker word. A plain test for it comes before any pattern.
_QUEUE_WORD = "murmurent-" + "queue"
#: The start of a queue marker line. Written so that this file does not itself
#: hold the joined form, and stays editable inside a session.
_QUEUE_MARKER = re.compile(re.escape(_QUEUE_WORD) + r"[ \t]*:", re.I)
#: What may stand between two words of a command: blanks, a line continued
#: with a backslash, quote marks around a single word, and the brackets and
#: commas of a list of words in inline code.
_QUEUE_GAP = r"""[\s"'\\),\[\]]+"""
_QUEUE_READY_WORDS = (r"murmurent(?:\.cli|/cli\.py)?" + _QUEUE_GAP + "queue" + _QUEUE_GAP
                      + r"""(?:-[^\s"']{0,40}""" + _QUEUE_GAP + r")*ready\b")
#: The ready command's words, anywhere.
_QUEUE_READY = re.compile(_QUEUE_READY_WORDS, re.I)
#: The same as the first words of a command substitution, which runs even
#: inside double quotes. It does not look past the end of the line, so a
#: message handed over through ``$(cat <<'EOF' ...)`` is still a mention.
_QUEUE_READY_SUBSTITUTED = re.compile(
    r"""(?:\$\(|`)[ \t]*(?:[^\s`$()'"]{1,80}[ \t]+){0,6}?""" + _QUEUE_READY_WORDS, re.I)
#: The next character that starts a quoted string or escapes one.
_QUEUE_QUOTE_OR_ESCAPE = re.compile(r"""[\\'"]""")
#: A double-quoted string from its opening mark to its closing one.
_QUEUE_DOUBLE = re.compile(r'''"[^"\\]*(?:\\.[^"\\]*)*"''', re.S)
#: Something that runs the text it is handed, so that its quoted text is a
#: command and not a mention. Looked for outside the quoted sentences.
_QUEUE_RUNS_TEXT = re.compile(
    r"""(?:^|[\s;&|(/])(?:
            (?:ba|z|da|k|fi|c|tc)?sh\b[^|;&\n]{0,200}?\s-[A-Za-z]*c\b      # a shell handed a string
          | (?:python[0-9.]*|perl|ruby|node)\b[^|;&\n]{0,200}?\s-[A-Za-z]*[ce]\b   # inline code
          | (?:su|runuser|script|expect|ssh|tmux|screen|xargs|parallel|eval|alias|trap|flock)\s
        )
      | \s-(?:exec|execdir|ok)\s                                       # find ... -exec
      | <<<                                                           # a here-string
      | \|[ \t]*&?[ \t]*(?:sudo[ \t]+)?(?:ba|z|da|k|fi|c|tc)?sh\b        # a pipe into a shell
    """, re.X | re.I)
#: The Python behind the ready command, named in a command that runs Python.
_QUEUE_STAMP_CODE = re.compile(r"\b(?:post_stamp|ready_view)\b")


def _queue_outside_sentences(command: str) -> str:
    """``command`` with every quoted sentence replaced by a blank. A quoted
    string with a blank in it is a sentence: a message, a pattern, a line of
    text. A quoted single word is kept, and so is everything after a quote
    mark that is never closed. Read in one pass from left to right, so the
    time grows in step with the length whatever the text holds."""
    out: list[str] = []
    at, end = 0, len(command)
    while at < end:
        found = _QUEUE_QUOTE_OR_ESCAPE.search(command, at)
        if found is None:
            break
        start = found.start()
        out.append(command[at:start])
        if command[start] == "\\":                 # an escaped character, outside quotes
            out.append(command[start:start + 2])
            at = start + 2
            continue
        if command[start] == "'":
            close = command.find("'", start + 1)
            stop = close + 1 if close >= 0 else -1
        else:
            closed = _QUEUE_DOUBLE.match(command, start)
            stop = closed.end() if closed else -1
        if stop < 0:                               # never closed: keep the rest as it is
            at = start
            break
        piece = command[start:stop]
        out.append(" " if any(ch.isspace() for ch in piece) else piece)
        at = stop
    out.append(command[at:])
    return "".join(out)


def _runs_queue_ready(command: str) -> bool:
    """True when ``command`` holds the ready command's words where a shell
    would run them. The words inside a quoted sentence are a mention, unless
    the command hands its quoted text to something that runs it."""
    low = command.casefold()
    if "murmurent" not in low or "queue" not in low or "ready" not in low:
        return False
    if _QUEUE_READY_SUBSTITUTED.search(command):
        return True
    outside = _queue_outside_sentences(command)
    return bool(_QUEUE_READY.search(command if _QUEUE_RUNS_TEXT.search(outside) else outside))


def _holds_queue_marker(text: object) -> bool:
    if not isinstance(text, str) or _QUEUE_WORD not in text.casefold():
        return False
    return bool(_QUEUE_MARKER.search(text))


def _queue_refusal(tool: str, args: dict[str, Any]) -> dict[str, Any] | None:
    """The refusal for the shared issue queue, or None when the call is not
    its business."""
    if tool == "Bash":
        command = args.get("command")
        if not isinstance(command, str):
            return None
        if _holds_queue_marker(command) or _runs_queue_ready(command):
            return {"decision": DENY, "reason": WHY_QUEUE}
        if "python" in command.casefold() and _QUEUE_STAMP_CODE.search(command):
            return {"decision": DENY, "reason": WHY_QUEUE}
        return None
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        texts = [args.get(key) for key in ("content", "new_string", "new_source")]
        edits = args.get("edits")
        for e in edits if isinstance(edits, (list, tuple)) else ():
            if isinstance(e, dict):
                texts.append(e.get("new_string"))
        if any(_holds_queue_marker(text) for text in texts):
            return {"decision": DENY, "reason": WHY_QUEUE}
    return None


# ---- end of the shared issue queue block --------------------------------------------------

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

    queue = _queue_refusal(tool, args)
    if queue is not None:
        return queue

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
        edits = args.get("edits")
        for e in edits if isinstance(edits, (list, tuple, str)) else ():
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
