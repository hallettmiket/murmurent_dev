"""
Purpose: The text checks of the shared issue queue (``murmurent queue``).
         An issue's title and text become a task for a session on someone's
         computer, and anyone may have written them. A project member marks an
         issue ready only after seeing exactly what a session will read, so
         this module:
         1. refuses text that holds characters a person cannot see (control
            characters, zero-width and other formatting characters, direction
            overrides, Unicode tag characters, private-use characters), or
            that is too long to read with care;
         2. shows the text as plain characters, marks what the website hides
            (HTML comments, collapsed sections), and lists every link;
         3. computes the fingerprint a ready stamp carries;
         4. checks the short free text a run posts back (what the tests said,
            a question for a person), so that it carries no path, web address,
            ``@``, secret, or the name of this computer or its user.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: Strings: an issue's title and text as GitHub returned them; one line of
       free text typed by a session.
Output: Lists of plain-English problems (empty when there are none); a
        :class:`Shown` with the text to print and its links; a SHA-256
        fingerprint as 64 hexadecimal characters.
Usage: from murmurent.core import queue_text
       queue_text.text_problems(title, text)
       queue_text.show(title, text).text
       queue_text.fingerprint(title, text)
       Guide: docs/issue_queue.md
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
import socket
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

MAX_CHARS = 20_000
FREE_TEXT_MAX = 200
HIDDEN = "[hidden on the website]"
HIDDEN_END = "[end of hidden text]"
LINKS_NOTE = "these are not followed and are not part of what you approve"
#: How many places a refusal names before it says "and N more".
_SHOWN = 5

_DIRECTION = frozenset([0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)])
#: Characters that print as nothing although Unicode does not class them as
#: formatting: the combining grapheme joiner, the Hangul fillers, two Khmer
#: vowels, and the blank Braille pattern.
_BLANK = frozenset([0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0])
_EMOJI_SELECTOR = 0xFE0F
#: Unicode's own list of code points a display shows as nothing
#: (Default_Ignorable_Code_Point, DerivedCoreProperties.txt). Python's
#: ``unicodedata`` does not carry the property, so its ranges are given here
#: whole. Many are unassigned and reserved for exactly this use.
_IGNORABLE: tuple[tuple[int, int], ...] = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160),
    (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
    (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF))


def _ignorable(cp: int) -> bool:
    return any(low <= cp <= high for low, high in _IGNORABLE)


def normalise(text: object) -> str:
    """Text from GitHub with Windows line ends made plain. The website's form
    sends every line end as a carriage return and a new line; a carriage
    return left on its own is refused by :func:`text_problems`."""
    return str(text or "").replace("\r\n", "\n")


def _selector(cp: int) -> bool:
    return (0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF
            or cp in (0x180B, 0x180C, 0x180D, 0x180F))


def unseen(ch: str, before: str = "") -> str:
    """Why ``ch`` is refused, or "" when it is an ordinary character.

    ``before`` is the character in front of it: the one selector that turns a
    symbol into its emoji form is allowed directly after a visible character,
    and nowhere else, because a run of selectors can carry hidden data.
    """
    if ch in "\n\t":
        return ""
    cp = ord(ch)
    kind = unicodedata.category(ch)
    if kind == "Cc":
        return "control character"
    if 0xE0000 <= cp <= 0xE007F:
        return "Unicode tag character"
    if cp in _DIRECTION:
        return "direction override"
    if kind == "Cf":
        return "zero-width or formatting character"
    if kind == "Co":
        return "private-use character"
    if kind == "Cs":
        return "broken character"
    if kind in ("Zl", "Zp"):
        return "line separator character"
    if cp in _BLANK:
        return "invisible character"
    if _selector(cp):
        visible = bool(before) and not before.isspace() and not _selector(ord(before))
        if cp == _EMOJI_SELECTOR and visible and not unseen(before):
            return ""
        return "variation selector"
    if 0xFDD0 <= cp <= 0xFDEF or (cp & 0xFFFE) == 0xFFFE:
        return "character that is not a character"
    if _ignorable(cp):
        return "invisible character"
    if kind == "Cn":
        # Not assigned in the Unicode this Python knows. A character that new
        # is refused too: the person reading may see nothing where it stands.
        return "character Unicode has not assigned"
    return ""


def plain(text: object) -> str:
    """Text made safe to print on a terminal: every character a person
    cannot see is replaced by its number in angle brackets, so that text
    from GitHub cannot move the cursor, change colours or hide a line."""
    out, before = [], ""
    for ch in str(text if text is not None else ""):
        out.append(f"<U+{ord(ch):04X}>" if unseen(ch, before) else ch)
        before = ch
    return "".join(out)


def _places(text: str, what: str) -> list[str]:
    out: list[str] = []
    line, column, before = 1, 0, ""
    for ch in text:
        column += 1
        why = unseen(ch, before)
        if why:
            out.append(f"{what}, line {line}, column {column}: {why} U+{ord(ch):04X}")
        if ch == "\n":
            line, column = line + 1, 0
        before = ch
    return out


def text_problems(title: object, text: object, *, long_ok: bool = False) -> list[str]:
    """Why an issue may not be marked ready, in plain words; empty when it may.

    ``long_ok`` lifts the limit on length and nothing else.
    """
    title, text = normalise(title), normalise(text)
    problems: list[str] = []
    if not title.strip():
        problems.append("the issue has no title")
    if "\n" in title or "\t" in title:
        problems.append("the title holds a line break or a tab")
    found = _places(title.replace("\n", " ").replace("\t", " "), "title") + _places(text, "text")
    problems += found[:_SHOWN]
    if len(found) > _SHOWN:
        problems.append(f"and {len(found) - _SHOWN} more characters a person cannot see")
    size = len(title) + len(text)
    if size > MAX_CHARS and not long_ok:
        problems.append(f"the title and text are {size:,} characters long; the limit is "
                        f"{MAX_CHARS:,} (--long lifts it)")
    return problems


def fingerprint(title: object, text: object) -> str:
    """The full SHA-256 of the JSON list ``[title, text]``.

    The list is written in ASCII with no spaces between its parts
    (``json.dumps([title, text], ensure_ascii=True, separators=(",", ":"))``),
    after :func:`normalise`, so that every computer computes the same value
    for the same characters.
    """
    data = json.dumps([normalise(title), normalise(text)], ensure_ascii=True,
                      separators=(",", ":"))
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def short_fingerprint(value: str) -> str:
    value = str(value or "")
    return f"{value[:4]}…{value[-4:]}" if len(value) >= 12 else (value or "none")


# ---- showing an issue ---------------------------------------------------------------------

_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
#: Blocks the website does not show: a collapsed section, and three kinds of
#: block GitHub removes from what it displays.
_BLOCK_TAGS = ("details", "script", "style", "template")
_BLOCK_EDGE = re.compile(r"<(/?)(" + "|".join(_BLOCK_TAGS) + r")\b[^>]*>?", re.I)
#: A link definition on a line of its own. The website shows none of it; the
#: form ``[//]: # (words)`` is a common way to write a hidden remark.
_DEFINITION = re.compile(r"^[ \t>]*\[[^\]\n]+\]:[^\n]*(?:\n[ \t>]+\S[^\n]*)?", re.M)
#: The title of a link (shown only when the pointer rests on it) and the
#: text of an image (shown only when the image does not load).
_LINK_TITLE = re.compile(r"\]\(\s*[^\s)]+\s+(\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\))\s*\)")
_IMAGE_TEXT = re.compile(r"!\[([^\]\n]+)\]\(")
_INLINE_TARGET = re.compile(r"\]\(\s*(?:<([^>\n]*)>|([^)\s]+))")
_LINK_SHAPES = (
    ("link", re.compile(r"^[ \t>]*\[[^\]\n]+\]:[ \t]*(?:\n[ \t>]*)?<?(\S+?)>?(?:[ \t]|$)", re.M)),
    ("image", re.compile(r"\b(?:src|srcset|poster)\s*=\s*[\"']?([^\"'\s>]+)", re.I)),
    ("link", re.compile(r"\b(?:href|action)\s*=\s*[\"']?([^\"'\s>]+)", re.I)),
    ("link", re.compile(r"\b(?:https?|ftp|file)://[^\s<>\"')\]]+", re.I)),
    ("link", re.compile(r"\bwww\.[^\s<>\"')\]]+", re.I)),
    ("link", re.compile(r"\bmailto:[^\s<>\"')\]]+", re.I)),
    ("link", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
)


@dataclass
class Shown:
    """An issue as a person is shown it before marking it ready."""

    text: str
    links: list[tuple[str, str]] = field(default_factory=list)
    hidden: int = 0


def _block_spans(text: str) -> list[tuple[int, int]]:
    """From each outermost opening tag to the close that matches it, counting
    the same tag nested inside. A block never closed runs to the end."""
    spans: list[tuple[int, int]] = []
    start, tag, depth = -1, "", 0
    for edge in _BLOCK_EDGE.finditer(text):
        closing, name = bool(edge.group(1)), edge.group(2).lower()
        if depth == 0:
            if not closing:
                start, tag, depth = edge.start(), name, 1
        elif name == tag:
            depth += -1 if closing else 1
            if depth == 0:
                spans.append((start, edge.end()))
    if depth:
        spans.append((start, len(text)))
    return spans


def _hidden_spans(text: str) -> list[tuple[int, int]]:
    spans = [(m.start(), m.end()) for m in _COMMENT.finditer(text)]
    spans += _block_spans(text)
    spans += [(m.start(), m.end()) for m in _DEFINITION.finditer(text)]
    spans += [m.span(1) for shape in (_LINK_TITLE, _IMAGE_TEXT) for m in shape.finditer(text)]
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _is_image(text: str, close: int) -> bool:
    """Whether the ``]`` at ``close`` ends the text of an image: its opening
    bracket, found by counting back over nested and escaped brackets, has an
    exclamation mark in front."""
    depth, at = 0, close - 1
    while at >= 0 and close - at < 2000:
        ch = text[at]
        escaped = at > 0 and text[at - 1] == "\\"
        if ch == "]" and not escaped:
            depth += 1
        elif ch == "[" and not escaped:
            if depth == 0:
                return at > 0 and text[at - 1] == "!"
            depth -= 1
        at -= 1
    return False


def links(text: object) -> list[tuple[str, str]]:
    """Every link and image address in ``text``, each once, in order of first
    appearance, as ``(kind, address)``."""
    text = normalise(text)
    found: list[tuple[int, str, str]] = []
    for m in _INLINE_TARGET.finditer(text):
        address = m.group(1) if m.group(1) is not None else m.group(2).rstrip(".,;:")
        if address:
            found.append((m.start(), "image" if _is_image(text, m.start()) else "link", address))
    for kind, shape in _LINK_SHAPES:
        for m in shape.finditer(text):
            address = (m.group(1) if shape.groups else m.group(0)).rstrip(".,;:")
            if address:
                found.append((m.start(), kind, address))
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for _, kind, address in sorted(found, key=lambda row: row[0]):
        if address not in seen:
            seen.add(address)
            out.append((kind, address))
    return out


def show(title: object, text: object) -> Shown:
    """The title and text as plain characters. What the website hides is
    printed and marked: HTML comments, collapsed sections, script, style and
    template blocks, link definitions on their own line, the title of a
    link and the text of an image. Every link and image is listed."""
    title, text = normalise(title), normalise(text)
    spans = _hidden_spans(text)
    parts: list[str] = []
    at = 0
    for start, end in spans:
        parts += [text[at:start], f"{HIDDEN} ", text[start:end], f" {HIDDEN_END}"]
        at = end
    parts.append(text[at:])
    body = "".join(parts).strip("\n") or "(the issue has no description)"
    return Shown(text=f"Title: {title}\n\n{body}", links=links(f"{title}\n{text}"),
                 hidden=len(spans))


# ---- this computer's own names ------------------------------------------------------------

def local_words(env: dict[str, str] | None = None) -> dict[str, list[str]]:
    """What must never be published from this computer: its user's home
    folder and the data root (as folders), and the login name, the host name
    and the murmurent handle (as words). ``hosts`` repeats the host names on
    their own, for the check on the names commits are signed with."""
    env = dict(os.environ) if env is None else env
    folders: list[str] = []
    words: list[str] = []
    try:
        folders.append(str(Path(env.get("HOME") or Path.home()).expanduser()))
    except (OSError, RuntimeError):
        pass
    for key in ("MURMURENT_DATA_ROOT", "MURMURENT_LAB_VM_ROOT"):
        if env.get(key):
            folders.append(str(Path(env[key]).expanduser()))
    try:        # the data root as murmurent itself finds it, also with no variable set
        from . import lab_vm
        folders.append(str(lab_vm.data_root(env)))
    except Exception:  # noqa: BLE001 - no data root on this computer
        pass
    try:        # the data roots of the servers this computer declares
        from ..hooks import remote_paths
        folders += [str(root) for root in remote_paths.remote_roots().values() if root]
    except Exception:  # noqa: BLE001 - none declared
        pass
    try:
        words.append(env.get("USER") or env.get("LOGNAME") or getpass.getuser())
    except (OSError, KeyError):
        pass
    hosts: list[str] = []
    try:
        host = env.get("HOSTNAME") or socket.gethostname()
        hosts = [host, host.split(".")[0]]
    except OSError:
        pass
    words += hosts
    handle = (env.get("MURMURENT_USER") or "").strip().lstrip("@")
    if not handle:
        try:
            from .project_unit import local_handle
            handle = local_handle()
        except Exception:  # noqa: BLE001 - no handle is a normal answer
            handle = ""
    words.append(handle)
    return {
        "folders": sorted({f.rstrip("/") for f in folders if len(f.rstrip("/")) >= 4}),
        "words": sorted({w for w in words if w and len(w) >= 3}),
        "hosts": sorted({h for h in hosts if h and len(h) >= 3}),
    }


def local_found(text: str, local: dict[str, list[str]]) -> list[str]:
    """Which kinds of this computer's own names ``text`` holds, never the
    names themselves."""
    out: list[str] = []
    for folder in local.get("folders", []):
        if re.search(re.escape(folder) + r"(?![\w.-])", text):
            out.append("a folder of this computer (the home folder or the data root)")
            break
    for word in local.get("words", []):
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(word) + r"(?![A-Za-z0-9_])", text, re.I):
            out.append("this computer's login, host name or murmurent handle")
            break
    return out


# ---- the free text a run posts ------------------------------------------------------------

_PATH = re.compile(r"""[/\\]            # any slash: a path, however it is wrapped
                      | ~[\w.-]             # ~name
                      | \$[A-Za-z_{(]       # a path from a variable
                   """, re.X)
_WEB = re.compile(
    r"""://|\bwww\.|\bmailto:
      | \b[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b      # a.example, bit.ly, x.py
      | \b\d{1,3}(?:\.\d{1,3}){3}\b                              # an address by number
      | \b[A-Za-z][\w.-]*:\d{2,5}\b                               # host:port
    """, re.X)
_ISSUE_REF = re.compile(r"#(\d+)")
_GH_REF = re.compile(r"\bGH-(\d+)", re.I)
REMOVED = "[removed]"


def free_text_problems(text: object, *, what: str = "the text",
                       local: dict[str, list[str]] | None = None) -> list[str]:
    """Why a line of free text may not be posted; empty when it may.

    One line, at most :data:`FREE_TEXT_MAX` characters, holding no path, web
    address, ``@``, character a person cannot see, secret, or name of this
    computer or its user. Everything the queue posts is public on a public
    repository and reaches everyone who watches it.
    """
    text = str(text or "")
    problems: list[str] = []
    if "\n" in text or "\r" in text:
        problems.append(f"{what} must be one line")
    if len(text) > FREE_TEXT_MAX:
        problems.append(f"{what} is {len(text)} characters; the limit is {FREE_TEXT_MAX}")
    before = ""
    for ch in text:
        if ch not in "\n\r" and (ch == "\t" or unseen(ch, before)):
            problems.append(f"{what} holds a character a person cannot see (U+{ord(ch):04X})")
            break
        before = ch
    if "@" in text:
        problems.append(f"{what} holds an @, which would notify someone on GitHub")
    if _PATH.search(text):
        problems.append(f"{what} holds a file path, or a slash that reads as one")
    if _WEB.search(text):
        problems.append(f"{what} holds a web address, or a name with a dot that reads as one")
    from . import secret_scan
    if any(secret_scan.scan_line(line, "free text", 1) for line in text.splitlines() or [""]):
        problems.append(f"{what} holds something that looks like a secret")
    for found in local_found(text, local_words() if local is None else local):
        problems.append(f"{what} holds {found}")
    return problems



def scrub(text: object, *, title: str = "", names: tuple[str, ...] | list[str] = (),
          local: dict[str, list[str]] | None = None, limit: int = 4000) -> str:
    """Longer text a session wrote (a design note), made fit to post: what
    :func:`free_text_problems` would refuse is taken out, and
    :data:`REMOVED` stands where it was. Taken out: every word that holds a
    slash, an ``@``, a web address of any kind, a path from a variable; the
    issue's title; each name in ``names`` (the projects'); this computer's
    own names; a whole line the secret scan finds something in. Characters a
    person cannot see are dropped. An issue number loses its ``#`` or
    ``GH-`` so that no other issue is linked or closed, and no HTML or link
    survives as more than its words.
    """
    from . import secret_scan

    local = local_words() if local is None else local
    kept, before = [], ""
    for ch in normalise(text).replace("\r", "\n"):
        if not unseen(ch, before):
            kept.append(ch)
        before = ch
    text = "".join(kept)
    wanted = " ".join(str(title or "").split())
    if len(wanted) >= 4:
        text = re.sub(r"\s+".join(re.escape(w) for w in wanted.split()), REMOVED, text,
                      flags=re.I)
    for name in sorted({n.strip() for n in names if n and len(n.strip()) >= 2}, key=len,
                       reverse=True):
        text = re.sub(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", REMOVED,
                      text, flags=re.I)
    lines: list[str] = []
    for line in text.split("\n"):
        if secret_scan._ALLOWLIST_RE.search(line) or secret_scan.scan_line(line, "note", 1):
            lines.append(REMOVED)
            continue
        for folder in local.get("folders", []):
            line = line.replace(folder, REMOVED)
        for word in local.get("words", []):
            line = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(word) + r"(?![A-Za-z0-9_])",
                          REMOVED, line, flags=re.I)
        parts = re.split(r"(\s+)", line)
        for n, part in enumerate(parts):
            if part and not part.isspace() and part != REMOVED and (
                    "@" in part or _PATH.search(part) or _WEB.search(part)):
                parts[n] = REMOVED
        line = _GH_REF.sub(r"issue \1", _ISSUE_REF.sub(r"issue \1", "".join(parts)))
        lines.append(line.replace("](", "] (").replace("<", "&lt;"))
    text = "\n".join(lines).strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + "\n(cut here; the rest is in the commit message)"
    return text
