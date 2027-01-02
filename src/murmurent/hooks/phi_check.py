"""
Purpose: PHI pattern detection hook for Claude Code. Active *only* when the
         current project is ``sensitivity: protected`` (or the former name
         ``clinical``). Pre-call: refuses
         outbound prompts containing PHI-shaped patterns, and a write of
         the blank into a file. Post-call: blanks
         identifiers in what the tool returned, before the model reads it
         (see "What a tool returned" below). Prompt: refuses a prompt that
         carries an attached document, or an attached image that holds a
         PHI-shaped pattern or cannot be checked.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-07
Input: Tool-call (PreToolUse), tool-result (PostToolUse) or prompt
       (UserPromptSubmit) JSON on stdin.
Output: For a call: nothing (it goes ahead) or a refusal, in Claude Code's
        ``hookSpecificOutput`` form. For a result: nothing, or a note with the
        blanked result beside it as ``updatedToolOutput``. For a prompt:
        nothing (the prompt goes ahead) or
        ``{"decision": "block", "reason": ...}``.

Run as ``python -m murmurent.hooks.phi_check``. The phase-4 ``murmurent install --hooks``
registers it under ``PreToolUse``, ``PostToolUse`` and ``UserPromptSubmit``
matchers in ``~/.claude/settings.json``.

The prompt check (lookout discussion #426, item 9). Claude Code 2.1.348 or
later tells a ``UserPromptSubmit`` hook what was attached to a prompt: an
``attachments`` list whose entries have a ``type`` of ``image`` or
``document``, and can have a ``media_type`` and, for a saved image, a
``file_path``. A document has no file a hook can read. A file named by its
path in the prompt (with ``@``) is not listed, so this check never sees it.
An older Claude Code sends no ``attachments`` key, and the check then does
nothing, as before.

Files handed to a connector (lookout report #460, item 4). A connector is an
MCP server other than murmurent's own four, which run on this computer.
Claude Code 2.1.354 can send a local file to one, and some connectors hand
back an address the file is then uploaded to with ``curl``. Two rules:

- A file under the data root, in the folder of a protected project, is
  refused whatever repository the session is in: when a connector call names
  it, and when a shell line on which ``curl``, ``wget`` or ``http`` sends
  something names it anywhere (written in full, relative to the session's
  folder or to a ``cd`` on the line, through a link, inside ``$(...)``),
  other than as a file the line writes. Sending something means a file, the
  command's standard input, or a request body that only exists when the line
  runs. A project whose record cannot be read counts as protected.
- Inside a protected project, text in a connector call or on a line that
  runs one of those commands is checked for PHI-shaped patterns, and a local
  file named in a connector call, or uploaded by one of those commands, is
  read first and refused when it holds a pattern or cannot be checked: not
  plain text, too large, unreadable, or, for an upload, a folder, standard
  input that is not typed on the line, a name or a request body that only
  exists when the line runs (a variable, a pattern, ``$(...)``, ``xargs``,
  ``find -exec``), or a file that is not found.

If the check itself fails on a call that could send a file, the call is
refused. A check that cannot start, or is stopped for taking too long, is
not: this hook is not one Claude Code is told to refuse on.

Claude Code's pages do not say what a file transfer looks like to a hook.
The connector tools that take files name each one as a string in their
input (a ``path`` field, usually), so every string in the input that names a
file is treated as one. A transfer that names no file in its input is not
seen here.

What a tool returned (lookout report #506, item 1). Claude Code lets a
``PostToolUse`` hook replace what the model reads of a tool's result
(``updatedToolOutput``, for every tool since 2.1.121). The replacement must
have the tool's own output shape; given any other, Claude Code hands the
model the original and says nothing (tried on 2.1.358). So the identifiers
are blanked inside the result as it came, string by string, and every field
and every other value is sent back as it was: the shape is the tool's own
for any tool, with no list of shapes to keep. Tried on 2.1.358 with Bash,
Read, Grep, Glob and two connectors, and with an output long enough for
Claude Code to save it to a file and show a preview (the preview is the
blanked one). The hook cannot know that Claude Code took the replacement, so
its note says what was sent back, not what the model read.

What is blanked is narrower than what the patterns find, because a blank
changes what the model reads where a note did not: a health-card or social
insurance number only when its check digit holds (the Luhn test, which
every social insurance number and every Ontario health number passes, and
one number in ten written at random), and a
record number only when it has a digit in it. A health number of another
province that is checked another way fails the test and is left. So ``101 102 103`` in a table
of numbers and ``mrn_lookup`` in a program are left as they are, nine times
in ten for the first. What fails the test is counted in the note.

A blank must not reach a file. The model holds only the blank, so a file it
writes back from what it read would lose the number for good. Before a
call, in a protected project, a ``Write``, ``Edit``, ``MultiEdit`` or
``NotebookEdit`` that would add the blank to a file is refused. An edit
that keeps a blank already in the text it replaces is allowed: that one is
in the file. A shell line that carries the blank at all is refused, as
written or behind backslashes, and so is a connector's tool whose input
carries it, since what either does with the text cannot be known. A file
of commands the model writes without the blank in it (a script that
copies one file's text into another, say) is not seen, as for the data
guards.

What this does not reach:

- A call that ends in an error (a command that exits with a failure, say).
  Claude Code sends that to another hook point, which may add a note and may
  not replace anything, so the model reads the error text as it is.
- A date near a name. It is flagged in the note and is not blanked.
- Anything that is not text: a picture, a PDF file. They arrive as encoded
  data, in which the patterns find nothing.
- The name of a field in the result. A number there is flagged in the note
  and is not blanked, since a result with another field name no longer has
  the tool's shape.
- A number the patterns do not find, here as before a call: one written
  with no spaces or hyphens (``1234567897``), as data files often store
  them, or straight after a letter or an underscore (``pt_1234-567-897``). A
  terminal colour code or a written-out line end (``\\n`` in JSON text)
  before a number does not hide it: see ``_plain``.
- Text that reaches the model without a tool call: the output of a command
  the member runs with ``!``, for one.
- What Claude Code itself recorded of the call, and the file it saves an
  output to when it is too long to show. That file is checked again when a
  tool reads it. Whether the terminal shows the original was not tried.
- A check that fails. If this hook crashes, cannot start or takes too long,
  Claude Code goes on with the original result and no note: the entry is
  not one Claude Code is told to refuse on.
"""

from __future__ import annotations

import bisect
import fnmatch
import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import IO, Any, Iterator, Sequence
from urllib.parse import unquote

from ..core import sensitivity as _sens
from ..core.frontmatter import parse_file
from ..core.repo import find_project_repo
from . import _event, _shell
from .data_root_guard import data_root

REDACTION = "[REDACTED-PHI]"

# Patterns kept conservative — favour false-positives over silent leakage.
PHI_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OHIP", re.compile(r"\b\d{4}[ -]\d{3}[ -]\d{3}(?:[ -]?[A-Z]{1,2})?\b")),
    ("MRN", re.compile(r"\bMRN[-_ ]\w{4,}\b", re.IGNORECASE)),
    ("SIN", re.compile(r"\b\d{3}[ -]\d{3}[ -]\d{3}\b")),
]
NAME_LIKE = re.compile(r"\b[A-Z][a-z]{2,}\b")


def _check_digit_holds(digits: str) -> bool:
    """Does the last digit of ``digits`` agree with the others (the Luhn
    test)? Every social insurance number and every Ontario health number
    passes it; of numbers written at random, one in ten does. A health
    number of another province may be checked another way and fail it."""
    total = 0
    for place, ch in enumerate(reversed(digits)):
        digit = int(ch)
        if place % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return bool(digits) and total % 10 == 0


def _is_an_identifier(label: str, matched: str) -> bool:
    """Is ``matched``, which a pattern found, sure enough to blank in what a
    tool returned? The patterns are loose on purpose: a refusal before a
    call, or a note, costs little when they are wrong. A blank changes what
    the model reads, so it is kept for what passes one more test:

    - a health-card or social insurance number whose check digit holds, so
      that three columns of a table of numbers are left alone nine times in
      ten (``101 102 103``);
    - a record number with a digit in it, so that a name in a program or a
      heading is left alone (``mrn_lookup``, ``MRN column``).

    What fails the test is counted in the note and left as it is."""
    if label == "MRN":
        return any(ch.isdigit() for ch in matched[len("MRN") + 1:])
    return _check_digit_holds("".join(ch for ch in matched if ch.isdigit()))
DATE_LIKE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
DOB_NEAR_NAME_WINDOW = 50

OUTBOUND_TOOLS: frozenset[str] = frozenset({"WebFetch", "WebSearch", "Bash"})
OUTBOUND_BASH_HEADS: frozenset[str] = frozenset(
    {"curl", "wget", "ssh", "scp", "rsync", "http", "httpie"}
)

#: Murmurent's own MCP servers. They run on this computer and send nothing
#: on, so a call to one is not outbound. A test keeps this equal to the names
#: in ``harness_claude_code.MCP_REGISTRATIONS``; that module is not imported
#: here because a hook should start fast.
LOCAL_SERVERS: frozenset[str] = frozenset(
    {"murmurent-inventory", "murmurent-oracle", "murmurent-core-data", "murmurent-data"}
)
#: The folders of the data root whose subfolders are named after projects
#: (rules/data-storage.md, the lab folder protocol), with the two former names.
PROJECT_FOLDERS: frozenset[str] = frozenset(
    {"immutable", "raw", "append_only", "refined", "modifiable", "mothballed", "release"}
)
#: Commands that send a file to an address when told to.
UPLOAD_HEADS: frozenset[str] = frozenset({"curl", "wget", "http", "https", "httpie"})
HTTPIE_HEADS: frozenset[str] = frozenset({"http", "https", "httpie"})
#: Long options whose value is a file to send (curl, wget).
FILE_OPTIONS: frozenset[str] = frozenset({"--upload-file", "--post-file", "--body-file"})
#: curl's long options whose value may name a file to send (``@file``).
DATA_OPTIONS: frozenset[str] = frozenset(
    {"--data", "--data-binary", "--data-ascii", "--data-urlencode", "--json", "--form",
     "--data-raw", "--form-string",
     "--post-data", "--body-data", "--header", "--proxy-header", "--cookie", "--url-query"})
#: Options whose value is a file the command writes, not one it sends.
WRITE_OPTIONS: frozenset[str] = frozenset(
    {"--output", "--output-dir", "--dump-header", "--cookie-jar", "--trace", "--trace-ascii",
     "--stderr", "--etag-save", "--libcurl", "--output-document", "--directory-prefix",
     "--output-file", "--append-output", "--save-cookies", "--download"})
#: HTTPie's options that take a value, which is not an item of the request.
HTTPIE_VALUE_OPTIONS: frozenset[str] = frozenset(
    {"-a", "--auth", "-A", "--auth-type", "--proxy", "--session", "--session-read-only",
     "--cert", "--cert-key", "--cert-key-pass", "--verify", "--timeout", "--max-redirects",
     "--max-headers", "--pretty", "-p", "--print", "-s", "--style", "--format-options",
     "--response-charset", "--response-mime", "--boundary", "--ssl", "--ciphers"})
#: The same as one-letter options, for each command.
WRITE_LETTERS: dict[str, str] = {"curl": "oDc", "wget": "OPoa", "http": "o", "https": "o", "httpie": "o"}
#: curl's one-letter options that take a value. In a run of letters
#: (``-sSfT file``) the first of these ends the run and takes what follows.
CURL_VALUE_LETTERS: frozenset[str] = frozenset("AbcCdDeEFhHKmoPQrtTuUwxXyYz")
#: Characters that mean a name is not yet a name: a variable, a command
#: whose output is used, a pattern the shell expands.
UNRESOLVED = re.compile(r"[$`*?\[\]{}]")
#: What a file option stands for when its value only exists once the line
#: runs (``xargs curl -T``, where xargs adds the name).
AT_RUN_TIME = "{}"
#: Commands whose words are the text they hand on: what follows them in a
#: pipe is text typed on the line, which the pattern check has read.
TYPES_TEXT: frozenset[str] = frozenset({"echo", "printf"})
#: The most relative names on one shell line that are looked up on disk.
LOOKUP_LIMIT = 2000
#: The most of a file that is read to look for a pattern. A larger file is
#: not read and counts as one that cannot be checked.
FILE_CHECK_LIMIT = 5 * 1024 * 1024
#: A string longer than this is text, not the name of a file.
PATH_LENGTH_LIMIT = 4096


def _project_name(repo) -> str:
    """Resolve the project name for ``repo`` — from a legacy CHARTER's
    ``project`` field if one is still on disk, else the repo directory name
    (which is the cert-project registry key, per the project-structure rule)."""
    try:
        if repo.charter_path.is_file():
            name = (parse_file(repo.charter_path).meta or {}).get("project")
            if name:
                return str(name)
    except Exception:  # noqa: BLE001
        pass
    return repo.name


def _lab_mgmt_records_readable() -> bool:
    """True only when this machine can actually read the cert-project registry.

    A dangling or absent lab-mgmt root means we CANNOT confirm a project's
    sensitivity — and PHI enforcement must never silently weaken, so callers
    treat "records unreadable" as protected (fail closed)."""
    try:
        from ..core import cert_projects as _cp
        root = _cp.registry_dir().parent
    except Exception:  # noqa: BLE001
        return False
    try:
        if root.is_symlink() and not root.exists():
            return False
        return root.exists()
    except OSError:
        return False


def _is_protected_project(start: str | None = None) -> bool:
    """Whether the project rooted at ``start`` is protected-tier.

    A record that still says ``clinical`` (the former name) counts as protected.

    Sensitivity now comes from the authoritative cert-project registry
    (repo-name → ``cert_projects/<name>`` → ``sensitivity``), NOT a CHARTER.
    The lookup FAILS CLOSED — treats the project as protected / most-restrictive —
    whenever the lab-mgmt records can't be read (registry access raises, or the
    lab-mgmt root is dangling/absent). That way a broken records path can never
    downgrade a protected project to "not protected" and leak PHI.
    """
    repo = find_project_repo(start or os.getcwd())
    if repo is None:
        return False  # not inside a project repo → no PHI context to guard
    name = _project_name(repo)

    # 1. Authoritative: the cert-project registry.
    try:
        from ..core import cert_projects as _cp
        rec = _cp.get(name)
    except Exception:  # noqa: BLE001 — records unreadable → fail closed
        return True
    if rec is not None:
        return _sens.is_protected(rec.sensitivity)

    # 2. No cert record. Legacy fallback: a CHARTER still on disk (pre-migration).
    charter = repo.charter_path
    if charter.is_file():
        try:
            meta = parse_file(charter).meta or {}
        except Exception:  # noqa: BLE001 — charter present but unreadable → fail closed
            return True
        return _sens.is_protected(meta.get("sensitivity"))

    # 3. No record and no charter. If the registry itself isn't readable we
    #    cannot rule out protected → fail closed; otherwise there is genuinely
    #    no protected signal for this repo.
    return not _lab_mgmt_records_readable()


#: Former name, kept so existing callers keep working.
_is_clinical_project = _is_protected_project


def _bash_is_outbound(command: str) -> bool:
    if not command:
        return False
    head = command.strip().split()[0] if command.strip() else ""
    if "/" in head:
        head = head.rsplit("/", 1)[-1]
    return head in OUTBOUND_BASH_HEADS


def _pattern_hits(text: str) -> list[tuple[str, str]]:
    """Return (label, match_text) for every PHI hit in ``text``."""
    hits: list[tuple[str, str]] = []
    if not text:
        return hits
    for label, pattern in PHI_PATTERNS:
        for m in pattern.finditer(text):
            hits.append((label, m.group(0)))
    # DOB-near-name: a date and a name-shape within 50 chars.
    for date_match in DATE_LIKE.finditer(text):
        start, end = date_match.span()
        window_start = max(0, start - DOB_NEAR_NAME_WINDOW)
        window_end = min(len(text), end + DOB_NEAR_NAME_WINDOW)
        window = text[window_start:window_end]
        if NAME_LIKE.search(window):
            hits.append(("DOB-near-name", date_match.group(0)))
    return hits


def _flatten(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(_flatten(v) for v in value)
    if isinstance(value, dict):
        return "\n".join(_flatten(v) for v in value.values())
    return str(value)


#: How a result is written can hide the start of an identifier from the
#: patterns, which want a word boundary before the first digit: a terminal
#: colour code ends in a letter, and a connector's answer is often JSON text,
#: where a line end is the two characters ``\\n``. ``_plain`` puts spaces
#: over these, one for each character, so positions in its result are
#: positions in the original.
_WRITTEN_AS = re.compile(
    r"(?:\x1b|\\u001[bB]|\\x1[bB]|\\033|\\e)\[[0-9;?]*[A-Za-z]"     # a colour code, as it is or as JSON writes it
    r"|\\u[0-9a-fA-F]{4}|\\[nrtfvb]"                                    # a character written as an escape
)


def _plain(text: str) -> str:
    """``text`` with colour codes and written-out escapes covered by spaces,
    character for character."""
    return _WRITTEN_AS.sub(lambda m: " " * len(m.group(0)), text)


def _grouped(found: list[tuple[int, int, str]]) -> list[tuple[int, int, list[str]]]:
    """``(start, end, kinds)`` for each run of matches that overlap or
    touch. ``kinds`` has one entry for each identifier in the run: as many
    matches as fit in it side by side without sharing a character. A run
    that holds one identifier two patterns claim is named for both."""
    groups: list[list[tuple[int, int, str]]] = []
    end = -1
    for match in sorted(found):
        if groups and match[0] <= end:
            groups[-1].append(match)
            end = max(end, match[1])
        else:
            groups.append([match])
            end = match[1]
    spans: list[tuple[int, int, list[str]]] = []
    for group in groups:
        side_by_side: list[str] = []
        free_from = -1
        for start, stop, label in sorted(group, key=lambda m: (m[1], m[0])):
            if start >= free_from:
                side_by_side.append(label)
                free_from = stop
        if len(side_by_side) == 1:
            side_by_side = ["/".join(sorted({label for _s, _e, label in group}))]
        spans.append((group[0][0], max(stop for _s, stop, _l in group), side_by_side))
    return spans


def _found_in(text: str) -> tuple[list[tuple[int, int, list[str]]], list[str]]:
    """What the patterns find in ``text``: the spans to blank, as
    ``(start, end, kinds)`` in order, and the kinds of what is shaped like
    an identifier and is left as it is (see ``_is_an_identifier``), one
    entry for each.

    Every match of every pattern is looked for on the text as it came, from
    every position, so that a number one pattern takes part of is still
    found whole by another: in ``2023 123 456 782`` the health-card pattern
    takes the first ten digits and the social insurance pattern the last
    nine, and the nine are the number whose check digit holds. Matches to
    blank that overlap or touch are joined into one span, and ``kinds``
    names the identifiers in it, so two insurance numbers a space apart are
    one span and two identifiers. What is left as it is counts only where
    it shares no character with a span that is blanked."""
    # Read both ways, the text as it came and with its colour codes covered:
    # covering shows a number that a code hid, and must never hide one that
    # was in plain sight (``\x1b[MRN-98765``, where the M would pass for the
    # end of a code).
    plain = _plain(text)
    sure: list[tuple[int, int, str]] = []
    unsure: list[tuple[int, int, str]] = []
    for view in ((text, plain) if plain != text else (text,)):
        for label, pattern in PHI_PATTERNS:
            at = 0
            while (m := pattern.search(view, at)) is not None:
                (sure if _is_an_identifier(label, m.group(0)) else unsure).append((m.start(), m.end(), label))
                at = m.start() + 1
    spans = _grouped(sure)
    starts = [start for start, _end, _kinds in spans]
    clear: list[tuple[int, int, str]] = []
    for start, end, label in unsure:
        i = bisect.bisect_right(starts, start)
        behind = i > 0 and spans[i - 1][1] > start
        ahead = i < len(spans) and spans[i][0] < end
        if not behind and not ahead:
            clear.append((start, end, label))
    return spans, [kind for _s, _e, kinds in _grouped(clear) for kind in kinds]


def _identifier_spans(text: str) -> list[tuple[int, int, list[str]]]:
    """Where the identifiers to blank are in ``text``: see ``_found_in``."""
    return _found_in(text)[0]


def _blanked(value: Any, found: dict[str, int], left: dict[str, int] | None = None) -> Any:
    """A copy of ``value`` with every identifier in every string blanked.

    Lists and tables keep their length, their order and their keys, and
    anything that is not a string is returned as it was, so the copy has the
    shape of the original whatever tool it came from. ``found`` counts the
    identifiers blanked, by kind, and ``left`` what was shaped like one and
    is left as it is: see ``_found_in``."""
    if isinstance(value, str):
        spans, unsure = _found_in(value)
        if left is not None:
            for kind in unsure:
                left[kind] = left.get(kind, 0) + 1
        if not spans:
            return value
        out, at = [], 0
        for start, end, kinds in spans:
            out += [value[at:start], REDACTION]
            at = end
            for kind in kinds:
                found[kind] = found.get(kind, 0) + 1
        return "".join(out) + value[at:]
    if isinstance(value, list):
        return [_blanked(item, found, left) for item in value]
    if isinstance(value, tuple):
        return tuple(_blanked(item, found, left) for item in value)
    if isinstance(value, dict):
        return {key: _blanked(item, found, left) for key, item in value.items()}
    return value


def _texts(value: Any) -> Iterator[str]:
    """Every string that is a value in ``value``, at any depth, as it is."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _texts(item)


def _keys(value: Any) -> Iterator[str]:
    """The name of every field in ``value``, at any depth."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _keys(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _keys(item)


# ---------------------------------------------------------------------------
# Files a call would send
# ---------------------------------------------------------------------------


def _is_connector(tool: str) -> bool:
    """Is ``tool`` a tool of an MCP server other than murmurent's own."""
    if not tool.startswith("mcp__"):
        return False
    return tool[len("mcp__"):].split("__", 1)[0] not in LOCAL_SERVERS


def _strings(value: Any, depth: int = 0) -> Iterator[str]:
    """Every string inside ``value``, however deep. A string that is itself
    a JSON list or table (a list of files handed over as text) is opened."""
    if isinstance(value, str):
        yield value
        text = value.strip()
        if depth < 3 and text[:1] in "[{" and len(text) <= 1_000_000:
            try:
                inner = json.loads(text)
            except ValueError:
                return
            yield from _strings(inner, depth + 1)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v, depth)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v, depth)


def _is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except (OSError, ValueError):   # a name too long for the file system, say
        return False


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


_FILE_ADDRESS = re.compile(r"(?i)^file:(?://[^/]*)?")


def _clean_name(text: str) -> str:
    """``text`` as the name of a file: variables filled in from the
    environment, a ``file:`` address (with or without a host) or a leading
    ``@`` taken off."""
    name = text.strip()
    if name.startswith("@"):
        name = name[1:]
    address = _FILE_ADDRESS.match(name)
    if address:
        name = unquote(name[address.end():])
    return os.path.expanduser(os.path.expandvars(name))


def _usable(name: str) -> bool:
    """Can ``name`` be asked of the file system at all?"""
    if not name or len(name) > PATH_LENGTH_LIMIT or "\0" in name or "\n" in name:
        return False
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:      # half of a character: no file has this name
        return False
    return True


def _as_path(text: str, cwd: str) -> Path | None:
    """The file or folder ``text`` names, or None when it names none.

    A full path (also one written with ``~``, a variable or as a ``file:``
    address) always counts, whether or not anything is there, so a path into
    the data root is judged by where it points. Any other string counts only
    when a file of that name exists in ``cwd``, or, written with a ``/``, a
    folder: most strings in a call are words.
    """
    if not text.strip() or len(text) > PATH_LENGTH_LIMIT:
        return None
    name = _clean_name(text)
    if not _usable(name):
        return None
    path = Path(name)
    if path.is_absolute():
        return path
    path = Path(cwd) / path
    if _is_file(path) or ("/" in name and _is_dir(path)):
        return path
    return None


def _named_files(args: Any, cwd: str) -> list[Path]:
    """The files and folders a connector call names in its input, each once."""
    found: dict[str, Path] = {}
    for text in _strings(args):
        path = _as_path(text, cwd)
        if path is not None:
            found.setdefault(str(path), path)
    return list(found.values())


def _at_run_time(value: str) -> bool:
    """Is ``value`` made by another command when the line runs?"""
    return "$(" in value or "`" in value


_VARIABLE = re.compile(r"\$[A-Za-z_{]")
class _Cookies(str):
    """The name of a file of cookies (``curl -b file``). One that does not
    exist yet sends nothing."""


class _Content(str):
    """What an upload command sends as its body when that only exists once
    the line runs: the output of another command, or a variable (which an
    earlier command on the line may have filled from a file)."""


class _Unread(_Content):
    """Stands for a line, or part of one, that was not read: too long, or
    with more commands inside ``$( )`` than are opened."""


#: A shell line longer than this that names an upload program is not read
#: word by word: reading one takes seconds per megabyte, and a check that is
#: stopped for taking too long lets the call through.
LINE_LIMIT = 200_000


def _content(value: str) -> list[str]:
    """``value`` as content made when the line runs, or nothing when it is
    text typed on the line. A ``$`` inside single quotes is typed text to
    the shell, and counts as a variable here all the same: by the time a
    word reaches this function its quotes are gone, and telling the two
    apart again (a string handed to a second shell, ``$'...'``, quotes
    inside ``$( )``) let real content through when it was tried."""
    return [_Content(value)] if _at_run_time(value) or _VARIABLE.search(value) else []


def _value_files(value: str, *, form: bool, urlencode: bool = False) -> list[str]:
    """The files the value of one of curl's data or form options names:
    ``@file``; ``name=@file;type=...``, ``name=<file`` and ``name=@a,b`` for
    a form, the name in double quotes when it holds a space; ``name@file``
    for ``--data-urlencode``. A value made when the line runs (``-d "$(cat
    file)"``, ``-d "$body"``) is returned as :class:`_Content`: it cannot be
    read."""
    if form:
        _, found, rest = value.partition("=")
        if not found or rest[:1] not in ("@", "<"):
            return _content(value)
        rest = rest[1:]
        if rest.startswith('"'):
            return [rest[1:].split('"', 1)[0]]
        return [name for name in rest.split(";", 1)[0].split(",") if name]
    if value.startswith("@"):
        return [value[1:]] if len(value) > 1 else []
    if urlencode and "@" in value and "=" not in value.split("@", 1)[0]:
        return [value.split("@", 1)[1]]
    return _content(value)


def _braces(name: str) -> list[str]:
    """curl sends each file of ``{a,b}``."""
    if name.startswith("{") and name.endswith("}") and len(name) > 2:
        return [part for part in name[1:-1].split(",") if part]
    return [name]


def _other_files(option: str, value: str) -> list[str]:
    """The file that one of curl's lesser options reads and sends: headers
    from ``-H @file``, cookies from ``-b file`` (a value with ``=`` is the
    cookie itself), a query from ``--url-query name@file``. A header or a
    cookie made as the line runs (a token read from a file) is not the body
    of the request, and is left to the first rule."""
    if _at_run_time(value):
        return []
    if option in ("--header", "--proxy-header"):
        return [value[1:]] if value.startswith("@") and len(value) > 1 else []
    if option == "--cookie":
        return [_Cookies(value)] if value and "=" not in value else []
    name = value.lstrip("+")
    if "@" in name and "=" not in name.split("@", 1)[0]:
        return [name.split("@", 1)[1]]
    return []


#: An HTTPie item that is a field of the body (``name=value``, ``name:=json``),
#: not a header (``Name:value``), a query (``name==value``) or an address.
_HTTPIE_FIELD = re.compile(r"[\w.\-\[\]]+:?=(?!=)")


def _sent_by(head: str, words: list[str]) -> tuple[list[str], list[str]]:
    """What one ``curl``, ``wget`` or ``http`` command would send, and what
    it would write: two lists of names. In the first, ``-`` is its standard
    input and :data:`AT_RUN_TIME` a file whose name is not on the line."""
    sent: list[str] = []
    written: list[str] = []
    given = False               # standard input is a file or text named on the line
    write_letters = WRITE_LETTERS.get(head, "")
    i = 0
    while i < len(words):
        word = words[i]
        following = words[i + 1] if i + 1 < len(words) else None
        i += 1

        def value_of(joined: str) -> str:
            """The value of the option at hand: joined to it, or the next word."""
            nonlocal i
            if joined:
                return joined
            if following is None:
                return AT_RUN_TIME   # the option ends the line: xargs adds the name
            i += 1
            return following

        if word in ("<<", "<<-", "<<<"):
            given = True                                    # typed on the line
            if word == "<<<" and following is not None:
                sent.extend(_content(following))
            i += 1
        elif word == "<" and following is not None:
            sent.append(following)          # what is read is what ``-`` sends
            given = True
            i += 1
        elif word.startswith("<") and not word.startswith("<<") and len(word) > 1:
            sent.append(word[1:])
            given = True
        elif head in HTTPIE_HEADS and word.partition("=")[0] == "--raw":
            sent.extend(_content(value_of(word.partition("=")[2])))     # the body itself
        elif head in HTTPIE_HEADS and word in HTTPIE_VALUE_OPTIONS:
            i += 1                                          # ``-a user@example.org:secret``
        elif word.startswith("--"):
            option, _, joined = word.partition("=")
            if head == "wget" and option.startswith(("--post-f", "--body-f")):
                option = "--post-file"      # wget takes any unmistakable beginning
            if option in FILE_OPTIONS:
                sent.extend(_braces(value_of(joined)))
            elif option in DATA_OPTIONS:
                value = value_of(joined)
                if option in ("--post-data", "--body-data", "--data-raw", "--form-string"):
                    sent.extend(_content(value))    # never a file: the value is the body
                elif option in ("--header", "--proxy-header", "--cookie", "--url-query"):
                    sent.extend(_other_files(option, value) if value != AT_RUN_TIME else [])
                elif value != AT_RUN_TIME:
                    sent.extend(_value_files(value, form=option == "--form",
                                             urlencode=option == "--data-urlencode"))
            elif option in WRITE_OPTIONS:
                written.append(value_of(joined))
        elif word.startswith("-") and len(word) > 1 and head in ("curl", "wget"):
            for at, letter in enumerate(word[1:], 1):
                if head == "wget" and letter not in write_letters:
                    continue
                if head == "curl" and letter not in CURL_VALUE_LETTERS:
                    continue
                value = value_of(word[at + 1:])
                if letter in write_letters:
                    written.append(value)
                elif letter == "T":
                    sent.extend(_braces(value))
                elif letter in "dF" and value != AT_RUN_TIME:
                    sent.extend(_value_files(value, form=letter == "F"))
                elif letter in "Hb" and value != AT_RUN_TIME:
                    sent.extend(_other_files("--header" if letter == "H" else "--cookie", value))
                break
        elif head in HTTPIE_HEADS and word in ("-o", "--output") and following is not None:
            written.append(following)
            i += 1
        elif head in HTTPIE_HEADS and "@" in word:
            # ``field@file`` and ``@file``; not ``https://user@host`` or
            # ``email=someone@example.org``, where a value comes first.
            before, _, after = word.partition("@")
            if after and not word.startswith("-") and not re.search(
                    r"[:/=]", before.removesuffix(":=").removesuffix("=").removesuffix(":")):
                sent.append(after)
            elif _HTTPIE_FIELD.match(word):
                sent.extend(_content(word))
        elif head in HTTPIE_HEADS and _HTTPIE_FIELD.match(word):
            sent.extend(_content(word))     # ``note="$X"``: a field of the body
    # With its input given on the line, ``-`` is that input, already judged.
    return [name for name in sent if name and not (given and name == "-")], [n for n in written if n]


def _is_assignment(word: str) -> bool:
    return bool(re.match(r"[A-Za-z_]\w*=", word))


def _command(words: list[str], known: frozenset[str] | set[str]) -> tuple[str, list[str]]:
    """``(name, arguments)`` of the command ``words`` starts, when it is one
    of ``known``; ``("", [])`` otherwise. The command may sit behind a
    variable set in front of it, ``nice -n 19``, ``sudo -u someone``,
    ``xargs -I% ``, ``do`` or ``then``. A word that is only an argument of
    another command is not one: ``echo see http docs`` runs ``echo``."""
    after_option = False
    for k, word in enumerate(words):
        name = _shell._name(word)
        if word.startswith("-"):
            after_option = True
            continue
        if name in known:
            return name, words[k + 1:]
        if (name in _shell._WRAPPERS or name in _shell._GROUP_LEADERS or name in _shell.FEEDERS
                or _shell._NUMBER.fullmatch(word) or _is_assignment(word)):
            after_option = False
            continue
        if after_option:            # the value of the option before it
            after_option = False
            continue
        break
    return "", []


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")


def _without_typed_documents(command: str) -> tuple[str, list[str], bool]:
    """``command`` without the bodies of its here-documents, which are text
    and not commands (``cat > notes.md <<EOF``), unless the document is
    handed to a shell, which runs it. Also the words of the bodies left
    out, except a body that only goes into a file and is not filled in when
    the line runs (the end word is not quoted and the body holds a variable
    or ``$(...)``), and whether an upload command reads a filled one. The pattern
    check reads the bodies all the same: it reads the whole command."""
    lines = command.split("\n")
    out: list[str] = []
    words: list[str] = []
    filled = False
    where: dict[bool, dict[str, list[int]]] = {}    # each line's places, as written and without tabs

    def end_of(word: str, start: int, strip_tabs: bool) -> int | None:
        if strip_tabs not in where:
            places: dict[str, list[int]] = {}
            for k, text in enumerate(lines):
                places.setdefault(text.lstrip("\t") if strip_tabs else text, []).append(k)
            where[strip_tabs] = places
        found = where[strip_tabs].get(word, [])
        at = bisect.bisect_left(found, start)
        return found[at] if at < len(found) else None

    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for mark in _HEREDOC.finditer(line):
            ahead = line[:mark.start()]
            if ahead.endswith("<"):
                continue                                    # ``<<<``: a here-string
            if (ahead.count("'") - ahead.count("\\'")) % 2 or (ahead.count('"') - ahead.count('\\"')) % 2:
                continue                                    # inside quotes: ``grep '<<EOF' f``
            strip_tabs = line[mark.start():mark.start() + 3] == "<<-"
            end = end_of(mark.group(2), i, strip_tabs)
            if end is None:
                continue                                    # no end: not a here-document
            before = re.split(r"[;&|(]", line[:mark.start()])[-1].split()
            body = lines[i:end]
            if _command(before, _shell._TEXT_SHELLS)[0]:
                out.extend(body)                            # a shell runs these lines
            else:
                # What the body names may reach an upload (``while read f; do curl
                # -T "$f" ...; done <<EOF``), unless the body only goes into a file
                # (``cat > notes.md <<EOF``).
                after = line[mark.end():]
                saved = "|" not in after and re.search(
                    r"(?<![<>&0-9])>>?(?![&>])", ahead.rsplit(";", 1)[-1] + " " + re.split(r"[;|&]", after)[0])
                runs = not mark.group(1) and any(
                    _at_run_time(row) or _VARIABLE.search(row) for row in body)
                if runs or not saved:
                    words.extend(word for row in body for word in row.split())
                filled = filled or (runs and bool(
                    _command(before, UPLOAD_HEADS)[0] or _shell.find_runs(before, UPLOAD_HEADS)))
            i = end + 1
    return "\n".join(out), words, filled


class _Line:
    """What a shell line would do with ``curl``, ``wget`` and ``http``."""

    def __init__(self) -> None:
        self.runs: list[str] = []       # the upload commands it runs
        self.sends = False              # one of them sends a file, its input, or
        #                                 something another command makes as the line runs
        self.sent: list[str] = []       # names of the files they would send
        self.written: list[str] = []    # names of the files the line writes
        self.made: list[str] = []       # names of files another command on the line may
        #                                 make: a redirect, ``tee``, ``cp``, ``mv``, or
        #                                 an ``-o`` option of any command
        self.words: list[str] = []      # every word of the line
        self.folders: list[str] = []    # the arguments of ``cd`` and ``pushd``


def _read_line(command: str, line: _Line | None = None, depth: int = 0) -> _Line:
    """Read ``command`` for upload commands, wherever they sit: behind
    ``nice``, ``sudo`` or a variable, run by ``xargs`` or ``find -exec``, or
    in a string handed to a shell."""
    line = line or _Line()
    if not command or not command.strip():
        return line
    if depth == 0 and len(command) > LINE_LIMIT:
        # Not read as a shell reads it. Every word still counts as named, and
        # the line counts as one that sends something that cannot be checked.
        found = _UPLOAD_WORD.search(command)
        if not found:
            return line     # ``http`` only in an address: no upload program is named
        line.runs.append(found.group(0))
        for word in command.split():
            line.words.append(word)
            if word.startswith("-"):
                line.words.append(re.sub(r"^-+[A-Za-z]*", "", word))   # ``-sT/path``
        line.sent.append(_Unread("line"))
        line.sends = True
        return line
    text, typed, filled = _without_typed_documents(command)
    line.words.extend(typed)
    pipelines = _shell.pipelines(text)
    if pipelines is None:       # a quote that never closes: read the line as words
        try:
            pipelines = [[shlex.split(text)]]
        except ValueError:
            pipelines = [[text.split()]]
    for pipeline in pipelines:
        for at, seg in enumerate(pipeline):
            words = [str(w) for w in seg]
            line.words.extend(words)
            if words and words[0] in ("cd", "pushd"):
                line.folders.extend(w for w in words[1:] if not w.startswith("-"))
            # ``<( )`` and ``>( )`` hold commands of their own: the shell
            # reader leaves the opening as a word and the rest of the
            # segment is that command, not more options of the one in front.
            parts: list[tuple[str, list[str]]] = [("", [])]
            for word in words:
                if word in ("<(", ">("):
                    parts.append((word, []))
                else:
                    parts[-1][1].append(word)
            reads_another = any(opener == "<(" for opener, _ in parts[1:])
            tee = _command(parts[0][1], frozenset({"tee"}))
            if tee[0]:
                line.written.extend(w for w in tee[1] if not w.startswith("-"))
                line.made.extend(w for w in tee[1] if not w.startswith("-"))
            copy = _command(parts[0][1], frozenset({"cp", "mv", "install", "rsync", "ln"}))
            if copy[0]:
                line.made.extend(w for w in copy[1][-1:] if not w.startswith("-"))
            for k, word in enumerate(words[:-1]):
                if word in ("-o", "--output", "--out", "--outfile", "--output-file"):
                    line.made.append(words[k + 1])
                elif word.startswith(("--output=", "--out=", "--outfile=", "--output-file=")):
                    line.made.append(word.partition("=")[2])
            if words and words[-1].startswith(("--output=", "--out=", "--outfile=")):
                line.made.append(words[-1].partition("=")[2])
            for opener, part in parts:
                found = [_command(part, UPLOAD_HEADS)]
                found += _shell.find_runs(part, UPLOAD_HEADS)
                fed = _command(part, _shell.FEEDERS | {"find"})[0] != ""
                piped = bool(at) or opener == ">("
                for name, args in found:
                    if not name:
                        continue
                    line.runs.append(name)
                    sent, written = _sent_by(name, list(args))
                    if not opener and reads_another:
                        sent.append(_Content("<( )"))   # the output of the command inside
                    if (name in HTTPIE_HEADS and piped and "-" not in sent
                            and not {"--ignore-stdin", "-I"} & set(args)):
                        sent.append("-")    # HTTPie sends whatever a pipe hands it
                    if "-" in sent and at and not opener and _command(
                            [str(w) for w in pipeline[at - 1]], TYPES_TEXT)[0] and not any(
                            _at_run_time(str(w)) or "$" in str(w) for w in pipeline[at - 1]):
                        sent = [n for n in sent if n != "-"]    # typed on the line, and read
                    if fed:     # the name xargs or find puts in: not on the line
                        sent = [AT_RUN_TIME if n in ("{}", "%") else n for n in sent]
                    line.sent.extend(sent)
                    line.written.extend(written)
                    line.sends = line.sends or bool(sent) or any(_at_run_time(w) for w in args)
    if filled:
        # An upload command reads a here-document that is filled in as the line runs.
        line.sent.append(_Content("<<"))
        line.sends = True
    if depth == 0:
        redirected = [name for _, name in _shell.redirect_targets(text)]
        line.written.extend(redirected)
        line.made.extend(redirected)
        for inner in _shell.inner_commands(text):
            _read_line(inner, line, depth + 1)
        inside, all_of_them = _substitutions(text)
        for inner in inside:                    # every one on the line, nested ones too
            _read_line(inner, line, depth + 1)
        if not all_of_them:
            # Too many to open: the line may upload in one that was not read.
            found = _UPLOAD_WORD.search(command)
            line.runs.append(found.group(0) if found else "curl")
            line.sent.append(_Unread("$( )"))
            line.sends = True
    return line


#: How many commands inside ``$( )`` or backticks are opened on one line,
#: and how much text they may hold together.
SUBSTITUTION_LIMIT = 400
SUBSTITUTION_TEXT_LIMIT = 400_000


def _substitutions(text: str) -> tuple[list[str], bool]:
    """The commands whose output the line uses: inside ``$( )`` and inside
    backticks. An upload may be one of them (``r=$(curl -T file ...)``).
    Also whether that is all of them: False when there were more, or more
    text in them, than is opened."""
    found: list[str] = []
    budget = SUBSTITUTION_TEXT_LIMIT
    at = text.find("$(")
    while at >= 0:
        depth, k = 1, at + 2
        while k < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[k], 0)
            k += 1
        inner = text[at + 2:k - 1] if not depth else text[at + 2:]
        budget -= len(inner)
        if len(found) >= SUBSTITUTION_LIMIT or budget < 0:
            return found, False
        found.append(inner)
        at = text.find("$(", at + 2)
    ticks = text.split("`")
    for inner in (ticks[1:len(ticks) - 1:2] if len(ticks) > 2 else []):
        budget -= len(inner)
        if len(found) >= SUBSTITUTION_LIMIT or budget < 0:
            return found, False
        found.append(inner)
    return [inner for inner in found if inner.strip()], True


_PIECES = re.compile(r"[=@<>,;\"'`(){}\s]+")


def _bases(cwd: str, folders: list[str]) -> list[str]:
    """The folders a name on the line may be relative to: the session's, and
    each folder the line moves to with ``cd`` or ``pushd``."""
    bases = [cwd]
    for folder in folders[:6]:
        name = os.path.expanduser(os.path.expandvars(folder))
        if not _usable(name):
            continue
        for base in list(bases):
            target = os.path.normpath(os.path.join(base, name))
            if target not in bases:
                bases.append(target)
    return bases[:12]


def _places(name: str, bases: list[str], cwd: str) -> set[str]:
    """Where ``name`` may be on disk: under each folder the line could be in
    when it is used. Two names that share a place may be the same file."""
    if not name or isinstance(name, _Content):
        return set()
    # The session's folder, not whatever PWD is in this program's environment.
    name = _clean_name(name.replace("${PWD}", cwd).replace("$PWD", cwd))
    name = os.path.expanduser(os.path.expandvars(name))
    if not _usable(name):
        return set()
    return {os.path.normpath(os.path.join(base, name)) for base in bases}


def _paths_in(words: list[str], bases: list[str], written: list[str]) -> list[str]:
    """Every path written anywhere in the words of a shell line: a whole
    word, or the part of one after ``=``, ``@``, ``<``, a comma, a bracket
    or a quote. A full path always counts. Any other name counts when it is
    written with a ``/`` or when something of that name exists in one of
    ``bases``. A file the line writes is left out."""
    skip = {os.path.expanduser(os.path.expandvars(name)) for name in written}
    found: dict[str, None] = {}
    lookups = 0
    for word in words:
        for piece in _PIECES.split(os.path.expandvars(word)):
            name = os.path.expanduser(piece)
            if not _usable(name) or name in skip or "://" in name:
                continue
            if name.startswith("/"):
                found[name] = None
                continue
            for base in bases:
                candidate = os.path.join(base, name)
                if "/" in name or name == "..":
                    found[candidate] = None
                elif lookups < LOOKUP_LIMIT and name not in (".", ""):
                    lookups += 1
                    if os.path.lexists(candidate):
                        found[candidate] = None
    return list(found)


def _project_folders() -> frozenset[str]:
    """The data root's folders whose subfolders are projects: the lab's own
    list where it has written one (``policy/lab_folders.yaml``), and always
    the default ones."""
    try:
        from ..core import lab_layout as _layout
        known, _ = _layout.folders()
        return PROJECT_FOLDERS | {n for n, f in known.items() if f.kind == _layout.PER_PROJECT}
    except Exception:  # noqa: BLE001 (the lab's file unreadable: the defaults)
        return PROJECT_FOLDERS


def _subfolders(folder: Path) -> list[str]:
    try:
        return sorted(p.name for p in folder.iterdir() if p.is_dir())
    except OSError:
        return []


@functools.lru_cache(maxsize=4)
def _root_spellings(root: str) -> frozenset[str]:
    """The data root as it is named, and where it really is."""
    return frozenset({os.path.normpath(root), os.path.realpath(root)})


def _governed_projects(path: Path | str, folders: frozenset[str] | None = None,
                       follow: bool = True, root: Path | None = None) -> list[str]:
    """The projects whose folders under the data root ``path`` reaches: the
    one it lies in; every one a pattern in the project's place matches; and,
    for the data root itself or one of its project folders, every project
    there. Read from the path as written and again with links followed, so
    a link that leads into the data root is judged by where it leads
    (``follow`` False: as written only, which asks nothing of the disk)."""
    root = root or data_root()
    if root is None:
        return []
    if folders is None:
        folders = _project_folders()
    found: dict[str, None] = {}
    bases = _root_spellings(str(root))
    written = os.path.normpath(str(path))
    for candidate in ({written, os.path.realpath(path)} if follow else {written}):
        for base in bases:
            if candidate == base:
                parts: tuple[str, ...] = ()
            elif candidate.startswith(base.rstrip("/") + "/"):
                parts = tuple(part for part in candidate[len(base):].split("/") if part)
            else:
                continue
            if not parts:
                for folder in _subfolders(Path(base)):
                    if folder.lower() in folders:
                        found.update(dict.fromkeys(_subfolders(Path(base) / folder)))
                continue
            first = parts[0].lower()
            if UNRESOLVED.search(first):        # a pattern in the folder's place
                matched = [name for name in _subfolders(Path(base))
                           if name.lower() in folders and fnmatch.fnmatchcase(name.lower(), first)]
            else:
                matched = [parts[0]] if first in folders else []
            for folder in matched:
                if len(parts) == 1:
                    found.update(dict.fromkeys(_subfolders(Path(base) / folder)))
                elif UNRESOLVED.search(parts[1]):
                    found.update(dict.fromkeys(
                        name for name in _subfolders(Path(base) / folder)
                        if fnmatch.fnmatchcase(name, parts[1])))
                else:
                    found[parts[1]] = None
    return list(found)


def _named_project_tier(name: str) -> str:
    """``"protected"``, ``"unknown"`` (its record cannot be read, which is
    treated as protected) or ``""`` for the project called ``name``."""
    try:
        from ..core import cert_projects as _cp
        rec = _cp.get(name)
    except Exception:  # noqa: BLE001 (records unreadable: fail closed)
        return "unknown"
    if rec is not None:
        return "protected" if _sens.is_protected(rec.sensitivity) else ""
    # No record. A project from before the registry may still say what it is
    # in a CHARTER in its repository on this computer.
    try:
        from ..core.projects import find_project
        repo = find_project(name)
        if repo is not None and repo.charter_path.is_file():
            meta = parse_file(repo.charter_path).meta or {}
            return "protected" if _sens.is_protected(meta.get("sensitivity")) else ""
    except Exception:  # noqa: BLE001 (a charter that cannot be read: fail closed)
        return "unknown"
    return "" if _lab_mgmt_records_readable() else "unknown"


def _protected_data(paths: Sequence[Path | str]) -> tuple[Path | str, str, str] | None:
    """The first of ``paths`` that reaches a protected project's data
    folder, with the project and its tier; None when none does."""
    root = data_root()                  # asked once: this is called for every path
    if not paths or root is None:
        return None
    folders = _project_folders()        # read once: it opens the lab's records
    tiers: dict[str, str] = {}
    roots = tuple(_root_spellings(str(root)))
    for at, path in enumerate(paths):
        # Links are followed for the first paths of a line only: following one
        # asks the disk, and a line of 200,000 paths must not outlast the hook.
        follow = at < LOOKUP_LIMIT
        if not follow:
            text = str(path)
            if ".." not in text and not text.startswith(roots):
                continue    # as written, it is nowhere near the data root
        for project in _governed_projects(path, folders, follow=follow, root=root):
            if project not in tiers:
                tiers[project] = _named_project_tier(project)
            if tiers[project]:
                return path, project, tiers[project]
    return None


def _file_problem(path: Path) -> str:
    """Why the file at ``path`` may not leave a protected project, or ``""``
    when it was read and holds no PHI-shaped pattern."""
    try:
        with path.open("rb") as handle:
            data = handle.read(FILE_CHECK_LIMIT + 1)
    except (OSError, ValueError) as exc:
        return f"could not be read ({exc.__class__.__name__})"
    if len(data) > FILE_CHECK_LIMIT:
        return f"is larger than {FILE_CHECK_LIMIT // (1024 * 1024)} MB and was not checked"
    if b"\0" in data or data.startswith((b"%PDF-", b"{\\rtf")):
        return "is not a plain text file and cannot be checked"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "is not a plain text file and cannot be checked"
    labels = sorted({h[0] for h in _pattern_hits(text)})
    if labels:
        return f"holds {', '.join(labels)} pattern(s)"
    return ""


def _path_problem(path: Path) -> str:
    """The same for a path a connector call names. A folder, and a full path
    with nothing there, is not a file being sent."""
    if not _is_file(path):
        return ""
    return _file_problem(path)


def _upload_problem(name: str, bases: list[str]) -> tuple[str, str]:
    """(what to call the file, why it may not go) for one name an upload
    command gives; the reason is ``""`` when the file was read and is clean."""
    if name == "-":
        return "its standard input", "cannot be checked"
    if isinstance(name, _Unread):
        return "this line", ("is too long, or holds too many commands inside $( ), to be read, "
                             "so what it sends cannot be checked")
    if isinstance(name, _Content) or _at_run_time(name):
        return "what it sends", ("is made when the line runs (by another command, or held in a "
                                 "variable) and cannot be checked")
    if name == AT_RUN_TIME:
        return "the file it sends", "is named only when the line runs and cannot be checked"
    cleaned = _clean_name(name)
    if cleaned == "/dev/null":
        return "the file /dev/null", ""
    if UNRESOLVED.search(cleaned) or not _usable(cleaned):
        return f"the file {name}", "is named through a variable or a pattern and cannot be checked"
    candidates = [Path(cleaned)] if os.path.isabs(cleaned) else [
        Path(base) / cleaned for base in reversed(bases)]
    for path in candidates:
        if _is_file(path):
            return f"the file {path}", _file_problem(path)
    for path in candidates:
        if _is_dir(path):
            return f"the file {path}", "is a folder, and the files in it cannot be checked"
    return f"the file {name}", "was not found from the session's folder and cannot be checked"


_UPLOAD_WORD = re.compile(r"(?<![\w.-])(?:curl|wget|httpie|https?)(?![\w.:-])")


def _can_send_a_file(call: Any) -> bool:
    """Is ``call`` one that could carry a file out: a connector call, or a
    shell line that names an upload command. Used when the check itself
    fails, to decide whether to refuse."""
    if not isinstance(call, dict):
        return False
    tool = call.get("tool_name") or call.get("tool") or ""
    if not isinstance(tool, str):
        return False
    if _is_connector(tool):
        return True
    args = call.get("tool_input") or call.get("args") or {}
    command = args.get("command") if isinstance(args, dict) else None
    return tool == "Bash" and isinstance(command, str) and bool(_UPLOAD_WORD.search(command))


# ---------------------------------------------------------------------------
# The blank on its way to a file
# ---------------------------------------------------------------------------

#: The tools that put text in a file, and where each carries the new text.
FILE_WRITERS: frozenset[str] = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})


def _blanks_added(tool: str, args: dict[str, Any]) -> int:
    """How many blanks (``REDACTION``) a file-writing call would add to a
    file. For an edit, a blank in the text being replaced is already in the
    file and does not count. A ``Write`` replaces the whole file, so every
    blank in it counts."""
    def count(value: Any) -> int:
        # Also one written behind backslashes, as Markdown may spell it.
        return value.replace("\\", "").count(REDACTION) if isinstance(value, str) else 0

    if tool == "Write":
        return count(args.get("content"))
    if tool == "NotebookEdit":
        return count(args.get("new_source"))
    edits = args.get("edits") if tool == "MultiEdit" else [args]
    if not isinstance(edits, list):
        return 0
    return sum(max(0, count(e.get("new_string")) - count(e.get("old_string")))
               for e in edits if isinstance(e, dict))


def _holds_the_blank(text: str) -> bool:
    """Is the blank written in ``text``, as it is or behind backslashes
    (``\\[REDACTED-PHI\\]``, as a ``sed`` line writes it)?"""
    return REDACTION in text or REDACTION in text.replace("\\", "")


def _blank_bound_for_a_file(tool: str, args: dict[str, Any], command: str) -> bool:
    """Could this call put a blank in a file? In a protected project a blank
    stands where the model was not shown an identifier, so a file written
    from what the model read would lose the number for good.

    A file-writing tool is judged by the blanks it would add. A shell line
    and a connector's tool are judged by whether they carry the blank at
    all: the ways a line can write a file cannot be listed (a redirect, a
    one-line program, ``dd``, ``patch``, a second shell), and which of a
    connector's tools write a file is not known here."""
    if tool in FILE_WRITERS:
        return _blanks_added(tool, args) > 0
    if tool == "Bash":
        return _holds_the_blank(command)
    if tool.startswith("mcp__"):
        try:
            return any(_holds_the_blank(text) for text in (*_strings(args), *_field_names(args)))
        except RecursionError:
            return True         # input too deep to read through counts as carrying it
    return False


def _field_names(value: Any) -> Iterator[str]:
    """The name of every field inside ``value``, however deep."""
    if isinstance(value, dict):
        for name, inner in value.items():
            if isinstance(name, str):
                yield name
            yield from _field_names(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _field_names(inner)


BLANK_TO_A_FILE = (
    f"PHI hook: refusing this call: it would write {REDACTION} into a file. In a protected project that text "
    "stands where an identifier was blanked in what you read, so writing it back would replace the real "
    "number in the file. Change only the lines that hold no blank, or leave this file to the member."
)
BLANK_IN_A_CALL = (
    f"PHI hook: refusing this call: it carries {REDACTION}. In a protected project that text stands where an "
    "identifier was blanked in what you read, and a command or a connector that writes it to a file would "
    "replace the real number. To look for the text, use the Grep tool. To change a file that holds an "
    "identifier, leave it to the member."
)


# ---------------------------------------------------------------------------
# Pre / Post evaluators
# ---------------------------------------------------------------------------


def evaluate_pre(call: dict[str, Any]) -> dict[str, Any]:
    """Decide on a PreToolUse call: deny a file from a protected project's
    data folder on its way out, and, inside a protected project, anything
    outbound that is PHI-shaped or cannot be checked, and a write of the
    blank (``REDACTION``) into a file.

    If the check itself fails on a call that could carry a file out, the
    call is refused: this hook is not one of those Claude Code is told to
    stop on (``onFailure``), so an error here would otherwise let it through.
    """
    try:
        return _evaluate_pre(call)
    except Exception as exc:  # noqa: BLE001
        if not _can_send_a_file(call):
            raise
        return {
            "decision": "deny",
            "reason": (
                f"PHI hook: the check failed ({exc.__class__.__name__}) on a call that could send "
                f"a file out, so the call is refused. Run: murmurent doctor"
            ),
        }


def _evaluate_pre(call: dict[str, Any]) -> dict[str, Any]:
    tool = call.get("tool_name") or call.get("tool") or ""
    if not isinstance(tool, str):
        tool = ""
    args = call.get("tool_input") or call.get("args") or {}
    if not isinstance(args, dict):
        args = {"input": args}
    cwd = call.get("cwd")
    cwd = cwd if isinstance(cwd, str) and cwd else os.getcwd()
    command = args.get("command", "") if tool == "Bash" else ""
    if not isinstance(command, str):
        command = ""

    # A file-writing tool sends nothing out. It is here for one thing, a
    # blank on its way to a file, and is let go at once when it carries none:
    # this runs for every write of every session.
    if tool in FILE_WRITERS:
        if not _blank_bound_for_a_file(tool, args, command):
            return {"decision": "allow"}
        try:
            protected = _is_protected_project()
        except Exception:  # noqa: BLE001
            protected = True        # a project that cannot be looked up counts as protected
        return {"decision": "deny", "reason": BLANK_TO_A_FILE} if protected else {"decision": "allow"}

    connector = _is_connector(tool)
    named = _named_files(args, cwd) if connector else []
    # A line on which none of these is written runs no upload command, and
    # is not read at all: this runs for every shell line of every session.
    line = _read_line(command) if any(w in command for w in ("curl", "wget", "http")) else _Line()
    bases = _bases(cwd, line.folders)

    # 1. A protected project's data, whatever repository the session is in.
    #    For a shell line on which an upload command sends anything (a file,
    #    its standard input, something another command makes), every path on
    #    the line is looked at, since the file may reach the upload through
    #    ``cd``, a loop, a pipe, a variable or ``$(...)``. A file the line
    #    writes is not one it sends.
    reached = named
    if line.sends:
        reached = _paths_in(line.words + line.sent, bases, line.written)
    hit = _protected_data(reached)
    if hit:
        path, project, tier = hit
        why = ("is protected" if tier == "protected"
               else "has no record that can be read here, so it is treated as protected")
        what = (f"this line sends something with {line.runs[0]} and names {path}, which"
                if line.sends else f"{path}")
        return {
            "decision": "deny",
            "reason": (
                f"PHI hook: refusing {tool}: {what} is in the data folder of project "
                f"{project!r}, which {why}. A protected project's data is not sent to a "
                f"connector, and a line that can upload does not also reach into it."
            ),
        }

    try:
        protected = _is_protected_project()
    except Exception:  # noqa: BLE001
        # A project that cannot be looked up counts as protected for a call
        # that carries a blank, as it does for a file-writing tool.
        if _blank_bound_for_a_file(tool, args, command):
            return {"decision": "deny", "reason": BLANK_IN_A_CALL}
        raise
    if not protected:
        return {"decision": "allow"}

    # 2. Inside a protected project: a blank that could be on its way to a file.
    if _blank_bound_for_a_file(tool, args, command):
        return {"decision": "deny", "reason": BLANK_IN_A_CALL}

    # 3. Inside a protected project: outbound text, then outbound files.
    is_outbound = tool in OUTBOUND_TOOLS or connector
    if tool == "Bash":
        is_outbound = _bash_is_outbound(command) or bool(line.runs)
    if not is_outbound:
        return {"decision": "allow"}

    labels = sorted({h[0] for h in _pattern_hits(_flatten(args))})
    if labels:
        return {
            "decision": "deny",
            "reason": (
                f"PHI hook: refusing outbound {tool} with {', '.join(labels)} pattern(s). "
                f"Active project is protected-tier; de-identify before retrying."
            ),
        }
    problems = [(f"the file {path}", _path_problem(path)) for path in named]
    made_here = {place for name in line.written + line.made for place in _places(name, bases, cwd)}
    made_by_others = {place for name in line.made for place in _places(name, bases, cwd)}
    for cookies, name in dict.fromkeys((isinstance(name, _Cookies), str(name) if isinstance(
            name, _Cookies) else name) for name in line.sent):
        what, why = _upload_problem(name, bases)
        plain = not isinstance(name, _Content) and name not in ("-", AT_RUN_TIME, "/dev/null")
        if cookies and not made_by_others.intersection(_places(name, bases, cwd)):
            if "was not found" in why:
                continue    # ``-b jar -c jar`` before the jar exists: nothing to send yet
        elif plain and made_here.intersection(_places(name, bases, cwd)):
            # ``make > f && curl -T f``: what is in f now is not what will be sent.
            why = "is written by this same line, so what is sent cannot be checked"
        problems.append((what, why))
    for what, problem in problems:
        if problem:
            return {
                "decision": "deny",
                "reason": (
                    f"PHI hook: refusing outbound {tool}: {what} {problem}. "
                    f"Active project is protected-tier; de-identify before retrying."
                ),
            }
    return {"decision": "allow"}


#: The kind of hit that is flagged and never blanked: see ``evaluate_post``.
DATE_NEAR_NAME = "DOB-near-name"
#: The notes for a result that could not be checked, or not sent back.
TOO_DEEP_TO_CHECK = ("PHI hook: this result is nested too deep to be checked, and nothing in it was blanked. "
                     "Do not repeat a patient identifier you see in it.")
UNREADABLE = ("PHI hook: this result could not be read by the check, and nothing in it was blanked. "
              "Do not repeat a patient identifier you see in it.")
NOT_SENT_BACK = ("PHI hook: patient identifiers were found in this result and the blanked result could not be "
                 "sent back, so you are reading the original. Do not repeat them.")


def _post_note(dst: IO[str], text: str) -> None:
    """Write ``text`` as the note beside a result, in a protected project
    only. A project that cannot be looked up counts as protected."""
    try:
        protected = _is_protected_project()
    except Exception:  # noqa: BLE001
        protected = True
    if protected:
        dst.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))


def evaluate_post(payload: dict[str, Any]) -> dict[str, Any]:
    """Decide on a PostToolUse result: blank the identifiers in it.

    The answer is ``{"decision": "allow"}`` when nothing was found. Otherwise
    ``{"decision": "modify", "reason": ..., "blanked": n}``, and when ``n`` is
    above zero ``"tool_response"``: the result with its identifiers blanked,
    in the shape it came in. A date near a name is named in the reason and is
    left as it is: the pattern takes any capitalised word near a date for a
    name, and blanking on it would take most dates out of what the model
    reads. An identifier in the name of a field is named in the reason and
    left too: a result with another field name no longer has the tool's
    shape, and Claude Code would hand the model the original."""
    if not _is_protected_project():
        return {"decision": "allow"}
    # The result under the name Claude Code gives it; the two older names
    # only when that one is absent, never because it is empty.
    response = next((payload[key] for key in ("tool_response", "response", "result") if key in payload), None)
    found: dict[str, int] = {}
    left: dict[str, int] = {}
    blanked = _blanked(response, found, left)
    count = sum(found.values())
    # On the result's own texts, one after another, so that a name in one
    # field and a date in the next are seen together. The names of fields
    # and the values that are not text are left out: read in, the ``False``
    # of a Bash result would pass for a name beside any date in its output.
    joined = "\n".join(_texts(response))
    dates = any(h[0] == DATE_NEAR_NAME for view in {joined, _plain(joined)} for h in _pattern_hits(view))
    in_names = 0
    for key in _keys(response):
        spans, unsure = _found_in(key)
        in_names += sum(len(kinds) for _s, _e, kinds in spans)
        for kind in unsure:
            left[kind] = left.get(kind, 0) + 1
    if not count and not dates and not in_names and not left:
        return {"decision": "allow"}
    parts: list[str] = []
    if count:
        kinds = ", ".join(f"{found[k]} {k}" for k in sorted(found))
        parts.append(f"PHI hook: this result was sent back with {count} identifier(s) blanked ({kinds}), "
                     f"shown as {REDACTION}; numbers that touch share one. If you can still see one, do not repeat it.")
    if in_names:
        parts.append(f"PHI hook: {in_names} identifier(s) in the names of fields in this result could not be "
                     "blanked. Do not repeat them.")
    if left:
        kinds = ", ".join(f"{left[k]} {k}" for k in sorted(left))
        parts.append(f"PHI hook: {sum(left.values())} text(s) in this result are shaped like an identifier "
                     f"and were left as they are ({kinds}): a number whose check digit does not hold, or a "
                     "record label with no digit in it. Treat each as possibly a patient's and do not repeat it.")
    if dates:
        parts.append("PHI hook: a date close to a name is in this result and is not blanked. "
                     "Treat it as a possible date of birth and do not repeat it.")
    decision: dict[str, Any] = {"decision": "modify", "reason": " ".join(parts), "blanked": count}
    if count:
        decision["tool_response"] = blanked
    return decision


# ---------------------------------------------------------------------------
# Prompt attachments (UserPromptSubmit)
# ---------------------------------------------------------------------------

PROMPT_EVENT = "UserPromptSubmit"

#: The program that reads the text in an image (optical character
#: recognition). Not a dependency of murmurent: used when it is installed.
TEXT_READER = "tesseract"

#: Claude Code cancels a prompt hook after 30 seconds and then lets the prompt
#: through. The clock starts when the check starts, before the project is
#: looked up, and all images of one prompt are read within this many seconds,
#: well inside that limit. An image not read in time is refused.
IMAGE_READ_BUDGET_SECONDS = 12.0

#: An image larger than this is not handed to the text reader.
IMAGE_MAX_BYTES = 25 * 1024 * 1024


def _text_reader() -> str | None:
    """Full path of the text reader on this machine, or ``None``."""
    return shutil.which(TEXT_READER)


def _read_image_text(path: Path, reader: str, timeout: float) -> str | None:
    """The text ``reader`` finds in the image at ``path``; ``None`` when it
    could not read the image (it failed, or took longer than ``timeout``)."""
    try:
        res = subprocess.run(  # noqa: S603 - fixed program, path passed as one argument
            [reader, str(path), "stdout"],
            capture_output=True, text=True, errors="replace",
            timeout=timeout, check=False, stdin=subprocess.DEVNULL,
            # One thread: the reader must not take every core of a shared server.
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout


def _check_image(entry: dict[str, Any], reader: str | None, deadline: float) -> tuple[str, list[str]]:
    """Judge one attached image.

    Returns ``("clean", [])``, ``("phi", labels)`` or ``("unchecked", [why])``.
    """
    raw_path = entry.get("file_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return "unchecked", ["Claude Code did not save it as a file"]
    if reader is None:
        return "unchecked", [f"the text reader `{TEXT_READER}` is not installed on this machine"]
    try:
        path = Path(raw_path).expanduser().resolve()
        if not path.is_file():
            return "unchecked", ["its saved file could not be found"]
        if path.stat().st_size > IMAGE_MAX_BYTES:
            return "unchecked", ["it is too large to read"]
    except (OSError, RuntimeError, ValueError):
        return "unchecked", ["its saved file could not be opened"]
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "unchecked", ["there was no time left to read it"]
    text = _read_image_text(path, reader, remaining)
    if text is None:
        return "unchecked", ["the text reader could not read it in time"]
    labels = sorted({h[0] for h in _pattern_hits(text)})
    if labels:
        return "phi", labels
    return "clean", []


_SEND_AGAIN = "Remove the attachment, or de-identify the file first, and send the prompt again."


def evaluate_prompt(payload: dict[str, Any]) -> dict[str, Any]:
    """Decide on a submitted prompt by what is attached to it.

    Nothing attached, or no ``attachments`` key at all (Claude Code before
    2.1.348): allow, without looking the project up. Not a protected project:
    allow. In a protected project: refuse a document or anything of an unknown
    kind (neither can be read), and refuse an image that holds a PHI-shaped
    pattern or that could not be read.
    """
    attachments = payload.get("attachments")
    if not attachments:
        return {"decision": "allow"}
    deadline = time.monotonic() + IMAGE_READ_BUDGET_SECONDS
    try:
        return _evaluate_attachments(payload, attachments, deadline)
    except Exception:  # noqa: BLE001 - something is attached and unjudged: refuse
        return {
            "decision": "block",
            "reason": (
                "murmurent stopped this prompt. Something is attached to it, and the check "
                "for patient identifiers failed before it could tell whether this project "
                f"holds patient data. {_SEND_AGAIN}"
            ),
        }


def _evaluate_attachments(payload: dict[str, Any], attachments: Any, deadline: float) -> dict[str, Any]:
    cwd = payload.get("cwd")
    if not _is_protected_project(cwd if isinstance(cwd, str) and cwd else None):
        return {"decision": "allow"}
    entries = attachments if isinstance(attachments, list) else [attachments]

    unreadable = 0          # documents and anything that is not an image
    phi_labels: set[str] = set()
    unchecked: list[str] = []
    reader = _text_reader()
    for entry in entries:
        kind = entry.get("type") if isinstance(entry, dict) else None
        if kind != "image":
            unreadable += 1
            continue
        verdict, detail = _check_image(entry, reader, deadline)
        if verdict == "phi":
            phi_labels.update(detail)
        elif verdict == "unchecked":
            unchecked.extend(d for d in detail if d not in unchecked)

    if not (unreadable or phi_labels or unchecked):
        return {"decision": "allow"}

    why: list[str] = []
    if unreadable:
        why.append(
            "It has an attached document. An attached document goes to the model as it "
            "is, and Claude Code does not at present give murmurent a file to open, so it "
            "cannot be checked for patient identifiers."
        )
    if phi_labels:
        why.append(
            "An attached image holds text shaped like a patient identifier "
            f"({', '.join(sorted(phi_labels))})."
        )
    if unchecked:
        why.append(
            "An attached image could not be checked for patient identifiers: "
            f"{'; '.join(unchecked)}."
        )
    return {
        "decision": "block",
        "reason": (
            "murmurent stopped this prompt because this project is marked as holding "
            f"patient data (sensitivity: protected). {' '.join(why)} {_SEND_AGAIN}"
        ),
    }


def main(
    stdin: IO[str] | None = None, stdout: IO[str] | None = None, mode: str | None = None
) -> int:
    """Read stdin, write the decision JSON to stdout.

    ``mode`` is ``"pre"`` (default), ``"post"`` or ``"prompt"``. Inferred from
    ``$MURMURENT_PHI_HOOK_MODE`` when not passed. The shipped install registers
    one hook entry per mode, each pointing at this same module. An input that
    names itself a ``UserPromptSubmit`` is judged as a prompt whatever the mode.
    """
    src = stdin or sys.stdin
    dst = stdout or sys.stdout
    if mode is None:
        mode = os.environ.get("MURMURENT_PHI_HOOK_MODE", "pre").lower()

    try:
        raw = src.read()
        if not raw.strip():
            return 0
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    except (RecursionError, ValueError) as exc:
        # Nested deeper than Python reads, bytes that are not text, or a
        # number longer than Python reads. Not a call any session sends; one
        # that could not be read is not let through unread.
        deep = isinstance(exc, RecursionError)
        if mode == "post":
            _post_note(dst, TOO_DEEP_TO_CHECK if deep else UNREADABLE)
        if mode == "pre":
            dst.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": ("PHI hook: the call is nested too deep to be checked." if deep
                                             else "PHI hook: the call could not be read, so it was not checked.")}}))
        return 0
    if not isinstance(payload, dict):
        return 0
    if mode == "prompt" or payload.get("hook_event_name") == PROMPT_EVENT:
        decision = evaluate_prompt(payload)
        if decision.get("decision") == "block":
            # The form Claude Code's hooks page gives for refusing a prompt:
            # the reason is shown to the member and is not sent to the model.
            dst.write(json.dumps({"decision": "block", "reason": decision.get("reason", "")}))
        return 0
    if mode == "post":
        try:
            decision = evaluate_post(payload)
        except RecursionError:
            # Read, and then too deep to walk. Nothing is replaced; say so.
            decision = {"decision": "modify", "blanked": 0, "reason": TOO_DEEP_TO_CHECK}
    else:
        decision = evaluate_pre(payload)
    dec = decision.get("decision")
    if dec == "deny":
        event = "PostToolUse" if mode == "post" else _event.event_name(payload)
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": event,
                "permissionDecision": "deny",
                "permissionDecisionReason": decision.get("reason", ""),
            },
        }))
    elif dec == "modify" and mode == "post":
        # The note goes beside the result. When identifiers were blanked the
        # blanked result goes with it and replaces what the model reads.
        answer: dict[str, Any] = {
            "hookEventName": "PostToolUse",
            "additionalContext": decision.get("reason", "PHI hook: identifiers were found in this result."),
        }
        if decision.get("blanked") and "tool_response" in decision:
            answer["updatedToolOutput"] = decision["tool_response"]
        try:
            # Strict JSON: a number such as 1e400 is read as infinity and
            # would be written as a word no other program reads, and Claude
            # Code would then drop the whole answer, note included.
            text = json.dumps({"hookSpecificOutput": answer}, allow_nan=False)
        except ValueError:
            text = json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                      "additionalContext": NOT_SENT_BACK}})
        dst.write(text)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
