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

The same hook keeps the signatures of a lab-in-the-loop project a person's
act (``docs/lab_loop.md``). Those records live under a ``loops/`` folder and
carry the same three stamp lines. Refused, in any folder:

- ``Write`` of a file under a ``loops/`` folder whose text carries a
  filled-in stamp line, the value on the key's line or on the next one.
- ``Edit`` of such a file that would leave it with a stamp line it did not
  have. Where the file can be read the edit is tried on a copy of its text,
  so a new text that is only the end of a line is seen for what it does.
- A ``Bash`` command that names ``loops``, names a stamp line (or the end of
  one, ``_by:``) and looks like it writes a file. Reading one (``grep``, a
  plain ``awk``, with ``2>/dev/null`` or ``2>&1``) is not refused.
- A ``Bash`` command that runs ``murmurent loop approve``, ``murmurent loop
  memo accept`` or ``murmurent loop decide``, or that calls the functions
  behind them from an inline script. The words in a commit message, a
  ``grep`` or a question are not refused: the command must be the thing run.
  The command is read once from left to right, following its quotes, so the
  words between two quoted strings are seen, and so are the words in a
  string handed to something that runs it (``bash -c``, ``ssh``, ``script``,
  ``xargs``, ``find -exec``, ``tmux send-keys``, ``expect``, ``su -c``).

Like the data guards this is a guardrail for an agent's mistake, not a
security perimeter: it sees tool calls made inside a Claude Code session and
nothing else, and it reads the text of a Bash command, so a command that
merely mentions a profile beside a redirect is refused too. That false
refusal is the safe direction. It does not stop a session that sets out to
sign: a script saved to a file and then run, or a command written so that
its words are not there to read, gets past it. Who signed is whoever
``MURMURENT_USER`` or ``~/.murmurent/user`` names on the computer where the
command ran, and a stamp does not prove that to another computer.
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


# ---- lab in the loop: sign-offs under a loops/ folder (docs/lab_loop.md) ----------------
# A self-contained block: it reads _FILLED_STAMP and _STAMP_KEY from above and
# nothing else here depends on it. Its imports are its own, so that another
# block of this file can change without touching this one.

from collections import Counter as _Counter  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

LOOP_WHY = ("a sign-off in a lab-in-the-loop project is a person's signature: the stamp lines "
            "of a record under loops/ are written only by `murmurent loop approve`, "
            "`murmurent loop memo accept` or `murmurent loop decide`, run by that person in "
            "a terminal. An agent may write or edit the rest of the record with those three "
            "lines left empty, and may check it with `murmurent loop check`")

#: A path with a ``loops`` folder in it, or the folder itself (``cd loops``).
_LOOP_PATH = re.compile(r"""(?:^|[\s"'=:/(])loops(?:/|[\s"';&|)]|$)""")
#: A stamp key in a shell command, or the end of one (``_by:``), which is all
#: a ``sed`` needs to name to fill the line.
_LOOP_KEY_PART = re.compile(r"""_(?:by|hash)["']?\s*:""", re.I)
#: The three commands that sign, in text a shell is handed as a string.
_LOOP_SIGNS = re.compile(r"\bmurmurent(?:\.cli)?[\s\"']+(?:-\S+[\s\"']+)*loop[\s\"']+"
                         r"(?:approve|decide|memo[\s\"']+accept)\b", re.I)
#: The functions that sign, named in an inline script. ``accept`` and ``stamp``
#: are ordinary words, so they count only beside the module they live in.
_LOOP_SIGN_CODE = re.compile(
    r"\b(?:approve_loop|approve_design|approve_memo|decide_cycle|finish_decision)\b")
_LOOP_ACCEPT_CODE = re.compile(r"\baccept\b")
_LOOP_STAMP_CODE = re.compile(r"\bstamp\b")
#: A stamp key whose value is on the following, indented line. YAML reads
#: that as the value, and so does murmurent.
_LOOP_STAMP_BELOW = re.compile(
    r"""^[ \t]*["']?approved(?:_by|_hash)?["']?[ \t]*:[ \t]*(?:\#.*)?\n"""
    r"""[ \t]+(?!(?:''|""|~|null)?[ \t]*(?:\#.*)?$)\S""", re.M | re.I)
#: The first line of a new text that ends a stamp line begun in the file:
#: ``_by: '@lead'`` put where ``_by: ''`` stood.
_LOOP_STAMP_TAIL = re.compile(
    r"""\A([A-Za-z_]*)["']?[ \t]*:[ \t]*(?!(?:''|""|~|null)?[ \t]*(?:\#.*)?$)\S""", re.M)
_LOOP_STAMP_KEYS = ("approved_by", "approved", "approved_hash")
#: A command holding none of these cannot sign, and is not read further.
_LOOP_HINTS = ("approve", "decide", "accept", "stamp", "finish_dec", "_by", "_hash")
#: Record files larger than this are judged by the new text alone.
_LOOP_RECORD_LIMIT = 2_000_000

# The marks the reader below leaves in a command's text.
_SENTENCE = "\x00"   # a quoted string with a space in it stood here
_REDIRECT = "\x01"   # a ">" stood here; the next word is where it writes
_DUPLICATE = "\x02"  # ... and it only joined two streams (2>&1)
_INERT = "\x03"      # a quoted or escaped character a shell would not act on
_INERT_TABLE = {ord(c): _INERT for c in ";&|()<>` \t\n"}
_PLAIN_COMMAND = re.compile(r"""[^'"\\$`<>()\n]+""")
_PLAIN_QUOTED = re.compile(r"""[^"\\$`]+""")
_HERE_WORD = re.compile(r"[^\s;&|()<>]+")
_COMMAND_BREAK = re.compile(r"[;&|\n()`]")
_COMMAND_SPLIT = re.compile(r"[;&|\n()]+")
_HAS_SPACE = re.compile(r"\s")
_C_FLAG = re.compile(r"-[A-Za-z]*c\Z")
_I_FLAG = re.compile(r"-[A-Za-z]*i")
_PYTHON = re.compile(r"i?python[0-9.]*\Z")
#: A here-document handed to one of these is text for it to keep or pass on,
#: like a quoted sentence: a file's content, a commit message.
_HERE_DATA = ("cat", "tee", "git", "gh")
_SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
#: Programs that run a string they are handed as a command.
_HANDS_OVER = ("eval", "ssh", "tmux", "screen", "expect", "script", "xargs", "su", "parallel")
_WRITERS = ("mv", "cp", "install", "ln", "dd", "truncate", "tee", "rsync", "touch", "patch",
            "ruby", "node", "ed", "ex", "vi", "vim")


class _Frame:
    """One level of a command being read: the command itself, a ``$( )`` or
    backtick substitution, or a double-quoted string."""

    __slots__ = ("kind", "chunks", "depth")

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.chunks: list[str] = []
        self.depth = 0


def _here_start(command: str, i: int, pending: list[tuple[str, bool, bool]]) -> int:
    """Read the ``<<`` at ``i`` and the word that ends its text; the place
    after them."""
    j = i + 2
    strip = command[j:j + 1] == "-"
    if strip:
        j += 1
    while command[j:j + 1] in (" ", "\t"):
        j += 1
    word = _HERE_WORD.match(command, j)
    if not word:
        return j
    end = word.group().replace("'", "").replace('"', "").replace("\\", "")
    before = _COMMAND_BREAK.split(command[max(0, i - 300):i])[-1].split()
    while before and "=" in before[0] and not before[0].startswith("-"):
        before = before[1:]
    first = before[0].rsplit("/", 1)[-1].lower() if before else ""
    pending.append((end, strip, first in _HERE_DATA))
    return word.end()


def _here_text(command: str, i: int, end: str, strip: bool) -> tuple[str, int]:
    """The text of a here-document that starts at ``i``, and the place after
    its last line."""
    start, n = i, len(command)
    while True:
        stop = command.find("\n", i)
        line = command[i:] if stop == -1 else command[i:stop]
        after = n if stop == -1 else stop + 1
        if (line.lstrip("\t") if strip else line) == end:
            return command[start:i], after
        if stop == -1:
            return command[start:], n
        i = after


def _read_shell(command: str) -> tuple[list[str], list[str], list[str]]:
    """Read a shell command once, left to right, keeping track of single
    quotes, double quotes, backslashes, substitutions and here-documents.

    Returns three lists. ``run``: the text a shell would run as commands, a
    quoted sentence replaced by a mark and a quoted single word left in
    place. ``said``: the quoted sentences, and the here-documents that are
    text for a file or a message. ``fed``: the here-documents handed to
    anything else (an interpreter, a shell). Every character is looked at
    once, so the time taken grows with the length and no faster.
    """
    run: list[str] = []
    said: list[str] = []
    fed: list[str] = []
    pending: list[tuple[str, bool, bool]] = []
    stack = [_Frame("top")]
    i, n = 0, len(command)
    while i < n:
        frame = stack[-1]
        if frame.kind == "quote":
            plain = _PLAIN_QUOTED.match(command, i)
            if plain:
                frame.chunks.append(plain.group())
                i = plain.end()
                continue
            c = command[i]
            if c == '"':
                stack.pop()
                text = "".join(frame.chunks)
                if _HAS_SPACE.search(text):
                    said.append(text)
                    stack[-1].chunks.append(_SENTENCE)
                else:
                    stack[-1].chunks.append(text.translate(_INERT_TABLE))
                i += 1
            elif c == "\\":
                if command[i + 1:i + 2] != "\n":
                    frame.chunks.append(command[i + 1:i + 2])
                i += 2
            elif c == "$" and command[i + 1:i + 2] == "(":
                stack.append(_Frame("sub"))
                i += 2
            elif c == "`":
                stack.append(_Frame("tick"))
                i += 1
            else:
                frame.chunks.append(c)
                i += 1
            continue
        plain = _PLAIN_COMMAND.match(command, i)
        if plain:
            frame.chunks.append(plain.group())
            i = plain.end()
            continue
        c = command[i]
        if c == "'":
            close = command.find("'", i + 1)
            text = command[i + 1:] if close == -1 else command[i + 1:close]
            if close == -1 or _HAS_SPACE.search(text):
                said.append(text)
                frame.chunks.append(_SENTENCE)
            else:
                frame.chunks.append(text.translate(_INERT_TABLE))
            i = n if close == -1 else close + 1
        elif c == '"':
            stack.append(_Frame("quote"))
            i += 1
        elif c == "\\":
            if command[i + 1:i + 2] != "\n":
                frame.chunks.append(command[i + 1:i + 2].translate(_INERT_TABLE))
            i += 2
        elif c == "$":
            if command[i + 1:i + 2] == "(":
                stack.append(_Frame("sub"))
                i += 2
            else:
                frame.chunks.append("$")
                i += 1
        elif c == "`":
            if frame.kind == "tick":
                stack.pop()
                run.append("".join(frame.chunks))
            else:
                stack.append(_Frame("tick"))
            i += 1
        elif c == "(":
            frame.depth += 1
            frame.chunks.append("(")
            i += 1
        elif c == ")":
            if frame.kind == "sub" and frame.depth == 0:
                stack.pop()
                run.append("".join(frame.chunks))
            else:
                frame.depth = max(0, frame.depth - 1)
                frame.chunks.append(")")
            i += 1
        elif c == ">":
            i += 1
            if command[i:i + 1] in (">", "|"):
                i += 1
            if command[i:i + 1] == "&" and command[i + 1:i + 2].isdigit():
                frame.chunks.append(" " + _REDIRECT + " " + _DUPLICATE)
                i += 1
            else:
                if command[i:i + 1] == "&":
                    i += 1
                frame.chunks.append(" " + _REDIRECT + " ")
        elif c == "<":
            if command.startswith("<<<", i):
                frame.chunks.append(" <<< ")
                i += 3
            elif command.startswith("<<", i):
                frame.chunks.append(" << ")
                i = _here_start(command, i, pending)
            else:
                frame.chunks.append(" < ")
                i += 1
        else:  # the end of a line
            frame.chunks.append("\n")
            i += 1
            for end, strip, data in pending:
                text, i = _here_text(command, i, end, strip)
                (said if data else fed).append(text)
            pending.clear()
    for frame in stack:
        (said if frame.kind == "quote" else run).append("".join(frame.chunks))
    return run, said, fed


def _base(word: str) -> str:
    return word.rsplit("/", 1)[-1].lower()


def _after_flags(words: list[str], i: int) -> int:
    while i < len(words) and words[i].startswith("-"):
        i += 1
    return i


def _signs(words: list[str]) -> bool:
    """True when the words of one command run a command that signs."""
    for i, word in enumerate(words):
        if _base(word) not in ("murmurent", "murmurent.cli"):
            continue
        j = _after_flags(words, i + 1)
        if j >= len(words) or words[j].lower() != "loop":
            continue
        j = _after_flags(words, j + 1)
        verb = words[j].lower() if j < len(words) else ""
        if verb in ("approve", "decide"):
            return True
        if verb == "memo":
            j = _after_flags(words, j + 1)
            if j < len(words) and words[j].lower() == "accept":
                return True
    return False


def _hands_over(words: list[str]) -> bool:
    """True when one command hands a string to something that runs it: a
    shell with ``-c`` or reading its input, ``ssh``, ``script``, ``xargs``,
    ``find -exec`` and the like. Then what is in the quotes is a command."""
    runs_each = any(w in ("-exec", "-execdir", "-ok", "-okdir") for w in words)
    for i, word in enumerate(words):
        base = _base(word)
        if base in _HANDS_OVER or (base == "find" and runs_each):
            return True
        if base in _SHELLS:
            rest = words[i + 1:i + 40]
            if any(_C_FLAG.match(w) for w in rest):
                return True
            named = [w for w in rest if not w.startswith("-")]
            if not named or named[0] in ("<", "<<", "<<<", _SENTENCE):
                return True
    return False


def _runs_python(words: list[str]) -> bool:
    """True when one command hands Python its code inline: ``-c``, a
    here-document, or its input."""
    for i, word in enumerate(words):
        if not _PYTHON.match(_base(word)):
            continue
        rest = [w for w in words[i + 1:i + 40] if w not in ("<", "<<", "<<<")]
        if any(_C_FLAG.match(w) for w in rest) or all(w.startswith("-") for w in rest):
            return True
    return False


def _writes(words: list[str], said: list[str]) -> bool:
    """True when one command looks like it writes a file. ``2>/dev/null`` and
    ``2>&1`` are not writes, and neither is ``grep`` or a plain ``awk``."""
    for i, word in enumerate(words):
        base = _base(word)
        rest = words[i + 1:i + 40]
        if word == _REDIRECT:
            where = rest[0] if rest else ""
            if not where.startswith(_DUPLICATE) and where != "/dev/null":
                return True
        elif base in _WRITERS or _PYTHON.match(base):
            return True
        elif base in ("sed", "perl"):
            if any(w.startswith("--in-place") or (_I_FLAG.match(w) and not w.startswith("--"))
                   for w in rest):
                return True
        elif base in ("awk", "gawk", "mawk"):
            if any(w in ("-i", "inplace") for w in rest) or \
                    any(">" in text or "system" in text for text in said):
                return True
        elif base == "git":
            if rest[:1] in (["apply"], ["am"]) or rest[:2] in (["stash", "pop"],
                                                               ["stash", "apply"]):
                return True
    return False


def _loop_command_signs(command: str) -> bool:
    """True when a shell command would sign a loop's record: it runs a
    signing command, calls the code behind one from an inline script, or
    writes a stamp line into a record under ``loops/``."""
    joined = command.replace("\\\n", "")
    low = joined.replace('"', "").replace("'", "").lower()
    if not any(hint in low for hint in _LOOP_HINTS):
        return False
    run, said, fed = _read_shell(command)
    commands = [words for text in run for part in _COMMAND_SPLIT.split(text)
                if (words := part.split())]
    if any(_signs(words) for words in commands):
        return True
    handed = any(_hands_over(words) for words in commands)
    if any(_LOOP_SIGNS.search(text) for text in (fed + said if handed else fed)):
        return True
    if any(_runs_python(words) for words in commands):
        if _LOOP_SIGN_CODE.search(low) or \
                ("loop_return" in low and _LOOP_ACCEPT_CODE.search(low)) or \
                ("loop_ops" in low and _LOOP_STAMP_CODE.search(low)):
            return True
    if _LOOP_PATH.search(joined) and (_STAMP_KEY.search(joined) or _LOOP_KEY_PART.search(joined)):
        if handed or fed or any(_writes(words, said) for words in commands):
            return True
    return False


def _is_loop_record(path: str) -> bool:
    return "loops" in PurePath(str(path or "")).parts[:-1]


def _loop_stamps(text: str) -> _Counter[str]:
    """The filled-in stamp lines of ``text``, each as one line of plain text."""
    found: _Counter[str] = _Counter()
    for pattern in (_FILLED_STAMP, _LOOP_STAMP_BELOW):
        for match in pattern.finditer(text):
            end = text.find("\n", match.end())
            found[" ".join(text[match.start():len(text) if end == -1 else end].split())] += 1
    return found


def _fills_a_stamp(text: str) -> bool:
    """True when ``text``, read alone, holds a filled-in stamp line or could
    be the end of one."""
    if _FILLED_STAMP.search(text) or _LOOP_STAMP_BELOW.search(text):
        return True
    tail = _LOOP_STAMP_TAIL.match(text)
    return bool(tail) and any(key.endswith(tail.group(1).lower()) for key in _LOOP_STAMP_KEYS)


def _loop_record_text(path: str, cwd: str) -> str | None:
    """The record as it is on this computer, or None when it cannot be read."""
    try:
        record = _Path(path)
        if not record.is_absolute():
            record = _Path(cwd or ".") / record
        if not record.is_file() or record.stat().st_size > _LOOP_RECORD_LIMIT:
            return None
        return record.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def _loop_edit_signs(tool: str, args: dict[str, Any], path: str, cwd: str) -> bool:
    """True when an edit would leave a record with a stamp line it did not
    have. Where the record can be read, the edit is made on a copy of its
    text and the stamp lines before and after are compared, so a new text
    that is only the end of a line (``_by: '@lead'``) is seen for what it
    does. Where it cannot be read, the new text is judged alone."""
    listed = args.get("edits")
    edits = [args] if tool == "Edit" else \
        [e for e in listed if isinstance(e, dict)] if isinstance(listed, list) else []
    changes = [(str(e.get("old_string") or ""), str(e.get("new_string") or ""),
                bool(e.get("replace_all"))) for e in edits]
    before = _loop_record_text(path, cwd) if tool != "NotebookEdit" and changes else None
    if before is not None:
        after = before
        for old, new, every in changes:
            if not old or old not in after:
                break
            after = after.replace(old, new) if every else after.replace(old, new, 1)
        else:
            return bool(_loop_stamps(after) - _loop_stamps(before))
    return any(_fills_a_stamp(text)
               for text in [new for _, new, _ in changes] + [str(args.get("new_source") or "")])


def _evaluate_loop(tool: str, args: dict[str, Any], cwd: str = "") -> dict[str, Any] | None:
    """A refusal for a tool call that would sign a loop's record, else None."""
    signs = False
    if tool == "Write":
        content = str(args.get("content") or "")
        signs = _is_loop_record(args.get("file_path") or "") and \
            bool(_FILLED_STAMP.search(content) or _LOOP_STAMP_BELOW.search(content))
    elif tool in ("Edit", "MultiEdit", "NotebookEdit"):
        path = str(args.get("file_path") or args.get("notebook_path") or "")
        signs = _is_loop_record(path) and _loop_edit_signs(tool, args, path, cwd)
    elif tool == "Bash":
        signs = _loop_command_signs(str(args.get("command") or ""))
    return {"decision": DENY, "reason": LOOP_WHY} if signs else None


# ---- end of the lab-in-the-loop block ----------------------------------------------------


def _is_profile(path: str) -> bool:
    return bool(path) and PurePath(str(path)).name.casefold() in PROFILE_FILENAMES


def evaluate(call: dict[str, Any]) -> dict[str, Any]:
    """``{"decision": allow|deny, "reason": ...}`` for one tool call."""
    tool = call.get("tool_name") or call.get("tool") or ""
    args = call.get("tool_input") or call.get("args") or {}
    if not isinstance(args, dict):
        return {"decision": ALLOW}

    loop_refusal = _evaluate_loop(tool, args, str(call.get("cwd") or ""))
    if loop_refusal is not None:
        return loop_refusal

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
