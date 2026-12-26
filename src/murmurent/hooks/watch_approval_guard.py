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
act (``docs/lab_loop.md``). A loop's records are the files named
``loop.md``, ``design.md``, ``decision.md`` and ``analysis.md``, and every
``.md`` in a ``memos`` or ``returns`` folder, below a ``loops/<name>/``
folder. They carry the same three stamp lines. Any other file under a folder
that happens to be called ``loops`` is not this hook's business. Refused, in
any folder:

- ``Write`` of a record whose text, read with the reader murmurent uses for
  records, has a stamp line with a value the record did not have before.
  Whatever spelling that reader accepts is seen (a value on the next line, a
  quoted key, the one-line form in braces).
- ``Edit`` of a record that would leave it with such a value. The edit is
  tried on a copy of the record's text and the result is read the same way.
- A ``Write`` or ``Edit`` whose result names a stamp line and has a top part
  that cannot be read, or is larger than 1 MB, since the hook cannot tell
  what it would do.
- A ``Bash`` command that names a stamp line (or the end of one, ``_by:``)
  and writes a record: a redirect into it, ``sed -i``, ``tee``, ``cp``, an
  inline script and the like. The folder the session is in counts, so a
  command run from inside the loop's folder is seen too. Reading a record
  is not refused, wherever the output goes.
- A ``Bash`` command that runs ``murmurent loop approve``, ``murmurent loop
  memo accept`` or ``murmurent loop decide``, or that calls the functions
  behind them from an inline script. The words in a commit message, a
  ``grep``, a comment or a question are not refused: the command must be the
  thing run. A string handed to something that runs it is read as well
  (``bash -c``, ``ssh``, ``python -c``, ``Rscript -e``, ``watch``, ``sbatch
  --wrap``, ``docker exec``, ``xargs``, ``find -exec``, a here-document and
  the like); there the three words anywhere in the string are enough.

Like the data guards this is a guardrail for an agent's mistake, not a
security perimeter: it sees tool calls made inside a Claude Code session and
nothing else, and it reads the text of a Bash command, so a command that
merely mentions a profile beside a redirect is refused too. That false
refusal is the safe direction. It does not stop a session that sets out to
sign: a script saved to a file and then run, the program's name held in a
variable, the words given to a script apart from the code that runs them, or
a command written so that its words are not there to read, gets past it. Who
signed is whoever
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


# ---- lab in the loop: sign-offs in the records of a loop (docs/lab_loop.md) -------------
# A self-contained block: it uses ``re`` and ``DENY`` from above and nothing
# else, and nothing outside it depends on how it works. Its imports are its
# own, so that another block of this file can change without touching this one.
#
# How it is built, so that no input can make it slow. A shell command is read
# once from left to right by ``_read_shell``, which follows quotes, comments,
# substitutions and here-documents. What it returns is cut into simple
# commands and words with ``str.split``, and the signing words, the stamp keys
# and the paths of records are then looked for with plain loops over those
# words. Each regular expression left here is one class of characters,
# repeated or not, which cannot backtrack. A record that is written or edited
# is read with the reader murmurent itself uses for records, and judged by
# what that reader finds in it.

from pathlib import Path as _Path  # noqa: E402

LOOP_WHY = ("a sign-off in a lab-in-the-loop project is a person's signature: the stamp lines "
            "of a record under loops/ are written only by `murmurent loop approve`, "
            "`murmurent loop memo accept` or `murmurent loop decide`, run by that person in "
            "a terminal. An agent may write or edit the rest of the record with those three "
            "lines left empty, and may check it with `murmurent loop check`")
LOOP_UNREADABLE_WHY = ("this record under loops/ names a sign-off line, and the hook cannot "
                       "tell whether the change would fill it in: the top part of the record "
                       "(between the two `---` lines) cannot be read, or the text is very "
                       "large. Mend the top part first, with the three sign-off lines left "
                       "out or empty. For the rest: " + LOOP_WHY)

_LOOP_STAMP_KEYS = ("approved_by", "approved", "approved_hash")
#: A loop's records: these four names, and every ``.md`` in these two folders,
#: below a ``loops/<name>/`` folder. Nothing else under a folder named
#: ``loops`` is this block's business.
_LOOP_RECORD_NAMES = ("loop.md", "design.md", "decision.md", "analysis.md")
_LOOP_RECORD_FOLDERS = ("memos", "returns")
#: A command holding none of these cannot sign, and is not read further.
_LOOP_HINTS = ("approve", "decide", "accept", "stamp", "finish_dec", "_by", "_hash")
#: A text or a file larger than this is not read; it is refused when it
#: names a stamp key.
_LOOP_TEXT_LIMIT = 1_000_000
#: The top part of a record (its front matter) is far smaller than this. A
#: larger one is not handed to the YAML reader, which is slow on large texts.
_LOOP_FRONT_LIMIT = 32_000
_LOOP_EMPTY = ("''", '""', "~", "null")
#: The functions that sign, named in an inline script. ``accept`` and ``stamp``
#: are ordinary words, so they count only beside the module they live in.
_LOOP_SIGN_CODE = re.compile(
    r"\b(?:approve_loop|approve_design|approve_memo|decide_cycle|finish_decision)\b")
_LOOP_ACCEPT_CODE = re.compile(r"\baccept\b")
_LOOP_STAMP_CODE = re.compile(r"\bstamp\b")

# The marks the reader below leaves in a command's text.
_SENTENCE = "\x00"   # a quoted string with a space in it stood here
_REDIRECT = "\x01"   # a ">" stood here; the next word is where it writes
_DUPLICATE = "\x02"  # ... and it only joined two streams (2>&1)
_INERT = "\x03"      # a quoted or escaped character a shell would not act on
_INERT_TABLE = {ord(c): _INERT for c in ";&|()<>` \t\n#"}
_PLAIN_COMMAND = re.compile(r"""[^'"\\$`<>()\n#]+""")
_PLAIN_QUOTED = re.compile(r"""[^"\\$`]+""")
_HERE_WORD = re.compile(r"[^\s;&|()<>]+")
_COMMAND_BREAK = re.compile(r"[;&|\n()`]")
_COMMAND_SPLIT = re.compile(r"[;&|\n()]+")
_HAS_SPACE = re.compile(r"\s")
_WORD_SPLIT = re.compile(r"[^a-z0-9_]+")
_TOKEN_SPLIT = re.compile(r"""[\s"'=:;&|()<>`,]+""")
#: An unquoted ``#`` after one of these begins a comment.
_WORD_STARTS = " \t\n;&|()<>`"
_GLOB = "*?[{"
#: A here-document handed to one of these is text for it to keep or pass on,
#: like a quoted sentence: a file's content, a commit message.
_HERE_DATA = ("cat", "tee", "git", "gh")
_SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish")
#: Programs that run a string they are handed as a command.
_HANDS_OVER = ("eval", "ssh", "tmux", "screen", "expect", "script", "xargs", "su", "parallel",
               "watch", "sbatch", "srun", "salloc", "at", "batch", "sg", "flock")
_CONTAINERS = ("docker", "podman", "nerdctl", "kubectl", "singularity", "apptainer")
#: Other interpreters, and the option that hands each its code as a string.
_INLINE = {"rscript": ("-e",), "r": ("-e",), "perl": ("-e", "-E"), "ruby": ("-e",),
           "node": ("-e", "-p", "--eval", "--print"), "php": ("-r",), "julia": ("-e",),
           "lua": ("-e",)}
_TAKE_A_STRING = frozenset(_SHELLS) | frozenset(_CONTAINERS) | frozenset(_INLINE) | {
    "sudo", "doas", "env"}
_COPIERS = ("mv", "cp", "install", "ln", "rsync")
_EDITORS = ("truncate", "touch", "patch", "ed", "ex", "vi", "vim")
_MAY_WRITE = frozenset(_COPIERS) | frozenset(_EDITORS) | {
    "tee", "dd", "sed", "perl", "awk", "gawk", "mawk", "git"}
#: In a string handed to a shell or an interpreter, what makes it a write.
_WRITE_WORDS = frozenset((
    "sed", "perl", "tee", "mv", "cp", "dd", "install", "ln", "rsync", "patch", "truncate",
    "touch", "ed", "ex", "vi", "vim", "write", "write_text", "write_bytes", "writelines",
    "dump", "safe_dump", "rename", "shutil", "fileinput", "inplace", "writefile",
    "writefilesync", "appendfile"))
_WRITE_MODES = tuple(q + mode + q for q in "'\"" for mode in (
    "w", "a", "x", "wb", "ab", "xb", "wt", "at", "w+", "a+", "r+", "rb+", "r+b", "wb+", "w+b"))


class _Frame:
    """One level of a command being read: the command itself, a ``$( )`` or
    backtick substitution, or a double-quoted string."""

    __slots__ = ("kind", "chunks", "depth", "sums")

    def __init__(self, kind: str, sums: bool = False) -> None:
        self.kind = kind
        self.chunks: list[str] = []
        self.depth = 0
        self.sums = sums   # a ``$(( ))``: a ``<<`` inside it shifts a number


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
    quotes, double quotes, backslashes, comments, substitutions and
    here-documents.

    Returns three lists. ``run``: the text a shell would run as commands, a
    quoted sentence replaced by a mark, a quoted single word left in place
    and a comment left out. ``said``: the quoted sentences, and the
    here-documents that are text for a file or a message. ``fed``: the
    here-documents handed to anything else (an interpreter, a shell). Every
    character is looked at once, so the time taken grows with the length and
    no faster.
    """
    run: list[str] = []
    said: list[str] = []
    fed: list[str] = []
    pending: list[tuple[str, bool, bool]] = []
    stack = [_Frame("top")]
    i, n = 0, len(command)
    escaped_to = -1   # the place after the last character a backslash escaped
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
                stack.append(_Frame("sub", command[i + 2:i + 3] == "("))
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
            escaped_to = i
        elif c == "#":
            if i != escaped_to and (i == 0 or command[i - 1] in _WORD_STARTS):
                stop = command.find("\n", i)   # a comment: to the end of the line
                i = n if stop == -1 else stop
            else:
                frame.chunks.append("#")
                i += 1
        elif c == "$":
            if command[i + 1:i + 2] == "(":
                stack.append(_Frame("sub", command[i + 2:i + 3] == "("))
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
                i = i + 2 if frame.sums else _here_start(command, i, pending)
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


def _flag_has(word: str, letter: str) -> bool:
    """True when ``word`` is a run of one-letter options (``-lc``) with
    ``letter`` among them."""
    if not word.startswith("-") or word.startswith("--"):
        return False
    for char in word[1:]:
        if char == letter:
            return True
        if not char.isalpha():
            return False
    return False


def _is_assignment(word: str) -> bool:
    name, equals, _ = word.partition("=")
    return bool(equals) and name.replace("_", "a").isalnum() and not name[:1].isdigit()


def _after_options(words: list[str], i: int) -> int:
    """The place of the next word that is neither an option nor ``NAME=value``."""
    while i < len(words) and (words[i].startswith("-") or _is_assignment(words[i])):
        i += 1
    return i


def _signs(words: list[str]) -> bool:
    """True when the words of one simple command run a command that signs:
    the program, then ``loop``, then the verb, in that order, with nothing
    between them but options."""
    for i, word in enumerate(words):
        if _base(word) not in ("murmurent", "murmurent.cli"):
            continue
        j = _after_options(words, i + 1)
        if j >= len(words) or words[j].lower() != "loop":
            continue
        j = _after_options(words, j + 1)
        verb = words[j].lower() if j < len(words) else ""
        if verb in ("approve", "decide"):
            return True
        if verb == "memo":
            j = _after_options(words, j + 1)
            if j < len(words) and words[j].lower() == "accept":
                return True
    return False


def _names_signing(text: str) -> bool:
    """True when a text handed to something that runs it holds the words of
    a signing command, anywhere in it and in any order. A mention is refused
    too, which is the safe direction."""
    low = text.replace("\\\n", "").lower()
    if "murmurent" not in low or "loop" not in low:
        return False
    words = set(_WORD_SPLIT.split(low))
    return "murmurent" in words and "loop" in words and (
        "approve" in words or "decide" in words or ("memo" in words and "accept" in words))


def _is_python(base: str) -> bool:
    for start in ("ipython", "python"):
        if base.startswith(start):
            return all(char.isdigit() or char == "." for char in base[len(start):])
    return False


def _runs_python(words: list[str]) -> bool:
    """True when one command hands Python its code inline: ``-c``, a
    here-document, or its input."""
    for i, word in enumerate(words):
        if not _is_python(_base(word)):
            continue
        rest = [w for w in words[i + 1:i + 40] if w not in ("<", "<<", "<<<")]
        if any(_flag_has(w, "c") for w in rest) or all(w.startswith("-") for w in rest):
            return True
    return False


def _hands_over(words: list[str]) -> bool:
    """True when one command hands a string to something that runs it: a
    shell with ``-c`` or reading its input, an interpreter given its code
    inline, ``ssh``, ``script``, ``xargs``, ``find -exec``, ``watch``,
    ``sbatch --wrap``, ``sudo -i``, ``docker exec`` and the like. Then what
    is in the quotes is a command."""
    runs_each = any(w in ("-exec", "-execdir", "-ok", "-okdir") for w in words)
    for i, word in enumerate(words):
        base = _base(word)
        if base in _HANDS_OVER or (base == "find" and runs_each):
            return True
        if base not in _TAKE_A_STRING:
            continue
        rest = words[i + 1:i + 40]
        if base in _SHELLS:
            if any(_flag_has(w, "c") for w in rest):
                return True
            named = [w for w in rest if not w.startswith("-")]
            if not named or named[0] in ("<", "<<", "<<<", _SENTENCE):
                return True
        elif base in ("sudo", "doas"):
            if any(_flag_has(w, "i") or _flag_has(w, "s") or w in ("--login", "--shell")
                   for w in rest):
                return True
        elif base == "env":
            if any(_flag_has(w, "S") or w.startswith("--split-string") for w in rest):
                return True
        elif base in _CONTAINERS:
            if "exec" in rest or "run" in rest:
                return True
        elif base in _INLINE:
            if any(w in _INLINE[base] for w in rest):
                return True
    return _runs_python(words)


def _names_stamp_key(low: str) -> bool:
    """True when a lower-cased command names a stamp key: one of the three
    whole, or the end of one (``_by:``), which is all a ``sed`` needs to name
    to fill the line. ``group_by:`` and ``order_by:`` are other keys."""
    if "approved_by" in low or "approved_hash" in low:
        return True
    at = low.find(":")
    while at != -1:
        j = at - 1
        while j >= 0 and low[j] in " \t":
            j -= 1
        if j >= 0 and low[j] in "\"'":
            j -= 1
        end = j + 1
        while j >= 0 and end - j <= 16 and (low[j].isalnum() or low[j] == "_"):
            j -= 1
        word = low[j + 1:end]
        if end - j <= 16 and (word == "approved" or (
                word.endswith(("_by", "_hash"))
                and any(key.endswith(word) for key in _LOOP_STAMP_KEYS))):
            return True
        at = low.find(":", at + 1)
    return False


def _path_parts(path: str, cwd: str = "") -> list[str]:
    """The folders and the file name of ``path``, read from ``cwd`` when it
    does not start at the top of the disk."""
    text = str(path or "").replace("\\", "/")
    parts = text.split("/")
    if cwd and not text.startswith("/"):
        parts = str(cwd).replace("\\", "/").split("/") + parts
    out: list[str] = []
    for part in parts:
        if part == "..":
            if out:
                out.pop()
        elif part not in ("", "."):
            out.append(part)
    return out


def _record_parts(parts: list[str]) -> bool:
    if len(parts) < 3 or "loops" not in parts[:-2]:
        return False
    name = parts[-1].lower()
    return name in _LOOP_RECORD_NAMES or (
        name.endswith(".md") and parts[-2] in _LOOP_RECORD_FOLDERS)


def _is_loop_record(path: str, cwd: str = "") -> bool:
    """True for a loop's record: ``loop.md``, ``design.md``, ``decision.md``
    or ``analysis.md``, or a ``.md`` in ``memos/`` or ``returns/``, below a
    ``loops/<name>/`` folder."""
    return _record_parts(_path_parts(path, cwd))


def _names_record(text: str, cwd: str) -> bool:
    """True when a command names a loop's record: a ``loops`` folder, in the
    command or as the folder the session is in, and the name of a record (or
    a pattern that could match one)."""
    here = _path_parts(cwd)
    in_loops = "loops" in here
    in_folder = any(part in _LOOP_RECORD_FOLDERS for part in here)
    named = False
    for token in _TOKEN_SPLIT.split(text):
        if "/" not in token and "." not in token and token != "loops":
            continue   # neither a path nor a file's name
        parts = token.split("/")
        if "loops" in parts:
            in_loops = True
        last = parts[-1].lower()
        pattern = any(char in last for char in _GLOB)
        if last in _LOOP_RECORD_NAMES:
            named = True
        elif last.endswith(".md") and (pattern or in_folder or
                                       any(part in _LOOP_RECORD_FOLDERS for part in parts)):
            named = True
        elif pattern and "loops" in parts:
            named = True
        if in_loops and named:
            return True
    return False


def _under_loops(word: str, inside: bool) -> bool:
    """True when ``word``, where a command writes, may be under a ``loops``
    folder. ``inside``: the session is in such a folder, or the command went
    into one with ``cd``. A place that cannot be told (a variable, a quoted
    name with a space) counts as one."""
    if not word or _SENTENCE in word or "$" in word:
        return True
    if "loops" in word.split("/"):
        return True
    return inside and not word.startswith(("/", "~"))


def _writes_record(words: list[str], said: list[str], inside: bool) -> bool:
    """True when one simple command, in a command that names a record and a
    stamp key, looks like it writes under ``loops/``. A redirect to a file
    elsewhere, ``2>/dev/null``, ``2>&1``, ``grep``, a plain ``awk`` and a
    copy out of the folder are reads."""
    for i, word in enumerate(words):
        base = _base(word)
        if word != _REDIRECT and base not in _MAY_WRITE:
            continue
        rest = words[i + 1:i + 40]
        if word == _REDIRECT:
            where = rest[0] if rest else ""
            if not where.startswith(_DUPLICATE) and where != "/dev/null" \
                    and _under_loops(where, inside):
                return True
        elif base == "tee":
            if any(_under_loops(w, inside) for w in rest if not w.startswith("-")):
                return True
        elif base in _COPIERS:
            named = []
            for w in rest:
                if w == _REDIRECT:
                    break
                if not w.startswith("-"):
                    named.append(w)
            if named and _under_loops(named[-1], inside):
                return True
        elif base == "dd":
            if any(w.startswith("of=") and _under_loops(w[3:], inside) for w in rest):
                return True
        elif base in _EDITORS:
            return True
        elif base in ("sed", "perl"):
            if any(w.startswith("--in-place") or _flag_has(w, "i") for w in rest):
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


def _text_writes(text: str) -> bool:
    """True when a text handed to a shell or an interpreter looks like it
    writes a file."""
    if ">" in text:
        return True
    low = text.lower()
    if any(mode in low for mode in _WRITE_MODES):
        return True
    return not _WRITE_WORDS.isdisjoint(_WORD_SPLIT.split(low))


def _loop_command_signs(command: str, cwd: str = "") -> bool:
    """True when a shell command would sign a loop's record: it runs a
    signing command, hands one to something that runs it, calls the code
    behind one from an inline script, or writes a stamp line into a record."""
    joined = command.replace("\\\n", "")
    lowered = joined.lower()
    bare = lowered.replace('"', "").replace("'", "")
    if not any(hint in bare for hint in _LOOP_HINTS):
        return False
    run, said, fed = _read_shell(command)
    commands = [words for text in run for part in _COMMAND_SPLIT.split(text)
                if (words := part.split())]
    if any(_signs(words) for words in commands):
        return True
    handed = fed + said if any(_hands_over(words) for words in commands) else fed
    if any(_names_signing(text) for text in handed):
        return True
    if any(_runs_python(words) for words in commands):
        if _LOOP_SIGN_CODE.search(bare) or \
                ("loop_return" in bare and _LOOP_ACCEPT_CODE.search(bare)) or \
                ("loop_ops" in bare and _LOOP_STAMP_CODE.search(bare)):
            return True
    if _names_stamp_key(lowered) and _names_record(joined, cwd):
        inside = "loops" in _path_parts(cwd) or any(
            len(words) > 1 and words[0] in ("cd", "pushd") and "loops" in words[1].split("/")
            for words in commands)
        if any(_writes_record(words, said, inside) for words in commands):
            return True
        if any(_text_writes(text) for text in handed):
            return True
    return False


def _loop_stamps(text: str) -> tuple[dict[str, str], str]:
    """The filled-in stamp lines of a record's text, as murmurent's own
    reader of records finds them, and how the reading went: ``read``,
    ``none`` (the text has no top part between ``---`` lines, so murmurent
    reads no stamp from it) or ``unreadable``."""
    try:
        from ..core.frontmatter import parse_text, split_frontmatter
        if text.startswith("\ufeff"):
            text = text[1:]
        front, _ = split_frontmatter(text)
        if front is None:
            return {}, "none"
        if len(front) > _LOOP_FRONT_LIMIT:
            return {}, "unreadable"
        meta = parse_text(text).meta
    except Exception:  # noqa: BLE001 - whatever the reader cannot read
        return {}, "unreadable"
    found: dict[str, str] = {}
    for key in _LOOP_STAMP_KEYS:
        value = meta.get(key) if isinstance(meta, dict) else None
        if value and str(value).strip():
            found[key] = str(value)
    return found, "read"


def _value_state(rest: str) -> str:
    """What stands after a key's colon on its line: ``filled``, ``empty``
    (``''``, ``~``, ``null``) or ``blank`` (nothing, or only a comment)."""
    value = rest.strip(" \t\r")
    if not value or value.startswith("#"):
        return "blank"
    low = value.lower()
    for empty in _LOOP_EMPTY:
        if low.startswith(empty):
            after = value[len(empty):].strip(" \t")
            if not after or after.startswith("#"):
                return "empty"
    return "filled"


def _key_tail(before_colon: str) -> bool:
    """True when what stands before the first colon of a new text could be
    the end of a stamp key begun in the file: ``_by`` where ``_by: ''`` stood."""
    part = before_colon.rstrip(" \t")
    if part[-1:] in ("'", '"'):
        part = part[:-1]
    if len(part) > 13 or not all(char.isalpha() or char == "_" for char in part):
        return False
    return any(key.endswith(part.lower()) for key in _LOOP_STAMP_KEYS)


def _piece_fills(text: str, first_may_be_tail: bool = False) -> bool:
    """True when a piece of a record, read alone and line by line, holds a
    filled-in stamp line: the value on the key's line, or below it on an
    indented line. For a new text whose file cannot be read."""
    lines = text.split("\n")
    for n, line in enumerate(lines):
        colon = line.find(":")
        if colon == -1:
            continue
        name = line[:colon].strip(" \t\r").strip("\"'").lower()
        if name not in _LOOP_STAMP_KEYS and not (
                first_may_be_tail and n == 0 and _key_tail(line[:colon])):
            continue
        state = _value_state(line[colon + 1:])
        if state == "filled":
            return True
        m = n + 1
        while state == "blank" and m < len(lines):
            below = lines[m].strip(" \t\r")
            if below and not below.startswith("#"):
                if lines[m][:1] in (" ", "\t") and _value_state(below) == "filled":
                    return True
                break
            m += 1
    return False


def _loop_record_text(path: str, cwd: str) -> tuple[str | None, bool]:
    """The record as it is on this computer, or None when it is not there or
    cannot be read; and whether it is too large to read."""
    try:
        record = _Path(path)
        if not record.is_absolute():
            record = _Path(cwd or ".") / record
        if not record.is_file():
            return None, False
        if record.stat().st_size > _LOOP_TEXT_LIMIT:
            return None, True
        return record.read_text(encoding="utf-8-sig"), False
    except (OSError, ValueError, RuntimeError):
        return None, False


def _loop_text_signs(after: str, had: dict[str, str]) -> str:
    """``signs`` when a record's text holds a stamp value that ``had`` does
    not, ``unreadable`` when that cannot be told and the text names a stamp
    key, else ""."""
    stamps, state = ({}, "unreadable") if len(after) > _LOOP_TEXT_LIMIT else _loop_stamps(after)
    if state == "unreadable":
        return "unreadable" if "approved" in after.lower() else ""
    return "signs" if any(value != had.get(key) for key, value in stamps.items()) else ""


def _loop_write_signs(args: dict[str, Any], path: str, cwd: str) -> str:
    content = str(args.get("content") or "")
    before, _ = _loop_record_text(path, cwd)
    return _loop_text_signs(content, _loop_stamps(before)[0] if before is not None else {})


def _loop_edit_signs(tool: str, args: dict[str, Any], path: str, cwd: str) -> str:
    """Whether an edit would sign a record. Where the record can be read the
    edit is made on a copy of its text, and the stamps murmurent would read
    before and after are compared: any spelling YAML accepts is seen, and so
    is a new text that is only the end of a line (``_by: '@lead'``). Where it
    cannot be read, each new text is judged alone, line by line."""
    listed = args.get("edits")
    edits = [args] if tool == "Edit" else \
        [e for e in listed if isinstance(e, dict)] if isinstance(listed, list) else []
    changes = [(str(e.get("old_string") or ""), str(e.get("new_string") or ""),
                bool(e.get("replace_all"))) for e in edits]
    new = [text for _, text, _ in changes] + [str(args.get("new_source") or "")]
    before, large = (None, False) if tool == "NotebookEdit" or not changes \
        else _loop_record_text(path, cwd)
    if large:
        return "unreadable" if any("approved" in text.lower() for text in new) else ""
    if before is not None:
        had, state = _loop_stamps(before)
        after = before
        for old, text, every in changes:
            if not old or old not in after:
                break
            after = after.replace(old, text) if every else after.replace(old, text, 1)
        else:
            if state != "unreadable":
                return _loop_text_signs(after, had)
    return "signs" if any(_piece_fills(text, True) for text in new) else ""


def _evaluate_loop(tool: str, args: dict[str, Any], cwd: str = "") -> dict[str, Any] | None:
    """A refusal for a tool call that would sign a loop's record, else None."""
    signs = ""
    if tool == "Write":
        path = str(args.get("file_path") or "")
        if _is_loop_record(path, cwd):
            signs = _loop_write_signs(args, path, cwd)
    elif tool in ("Edit", "MultiEdit", "NotebookEdit"):
        path = str(args.get("file_path") or args.get("notebook_path") or "")
        if _is_loop_record(path, cwd):
            signs = _loop_edit_signs(tool, args, path, cwd)
    elif tool == "Bash":
        signs = "signs" if _loop_command_signs(str(args.get("command") or ""), cwd) else ""
    if not signs:
        return None
    return {"decision": DENY, "reason": LOOP_UNREADABLE_WHY if signs == "unreadable" else LOOP_WHY}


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
