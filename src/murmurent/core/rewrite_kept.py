"""
Purpose: Check that a rewrite of a text kept what a rewrite must not change.
         A scribe that polishes a passage promises to leave every number,
         citation and reference as it found them; this module is the check
         of that promise. It reads the text before and after, lists the
         numbers, names that hold a digit (BRCA1, p53), citations, links,
         code spans, and LaTeX labels and references in each, and reports
         every one that is in the original and not in the rewrite, and every
         one that is in the rewrite and not in the original. It compares
         what is written, not what is meant: it cannot tell that a sentence
         now says the opposite, only that an item went or appeared.

Author:  Eliseos Mucaki (with Claude Code)
Date:    2026-12-25
Input:   Two text files (``.tex``, ``.md``, ``.txt``, or a ``.pdf`` when
         ``pdftotext`` is installed): the original and the rewrite.
Output:  A :class:`Result`: what is missing, what is new, and how many of
         each kind were kept; as text or JSON through :func:`format_result`.
         Nothing is written and nothing outside the two files is read.
"""

from __future__ import annotations

import bisect
import json
import re
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import integrity_check as _ic

#: The kinds, in the order they are reported, with the words for one and many.
KINDS: dict[str, tuple[str, str]] = {
    "number": ("number", "numbers"),
    "name": ("name with a digit", "names that hold a digit"),
    "citation": ("citation", "citations"),
    "link": ("link", "links"),
    "code": ("code span", "code spans"),
    "label": ("label", "labels"),
    "reference": ("reference", "references"),
}

_TEX_SUFFIXES = {".tex", ".bib", ".sty", ".cls", ".ltx"}
# Word-processor files: packed or marked up, so their bytes are not their text.
_NOT_TEXT_SUFFIXES = {".docx", ".doc", ".docm", ".odt", ".rtf", ".pages"}

# A text longer than this is not read: a manuscript is far shorter. Every step
# below is written to take time that grows with the length and no faster.
SIZE_LIMIT = 5_000_000

_SUPER = str.maketrans("\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207a\u207b", "0123456789+-")
_SUB = str.maketrans("\u2080\u2081\u2082\u2083\u2084\u2085\u2086\u2087\u2088\u2089\u208a\u208b", "0123456789+-")
_SUPER_RUN = re.compile("[\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207a\u207b]+")
_SUB_RUN = re.compile("[\u2080-\u208b]+")
_FRACTION = re.compile("[\u00bc-\u00be\u2150-\u215e]")
_TEX_MINUS = re.compile(r"\$[ \t]*([-\u2212])[ \t]*\$(?=[0-9.])|\\textminus(?:\{\}|[ \t]+)?(?=[0-9.])")

# The places where text that is not prose can start: a LaTeX comment, a
# verbatim block, \verb, a Markdown fence, a run of backticks, an HTML comment.
_TRIGGER = re.compile(r"\\begin\{([A-Za-z]+\*?)\}"
                      r"|\\(?:verb|Verb|lstinline|mintinline|url|nolinkurl|href|path|iffalse)\*?(?![A-Za-z@])|%"
                      r"|^[ \t]*(`{3,}|~{3,})|`+|<!--", re.M)
_VERBATIM = {"verbatim", "verbatim*", "Verbatim", "lstlisting", "minted", "alltt", "comment"}
_BRACES = re.compile(r"\\.|[{}\[\]]", re.S)
_COMMAND = re.compile(r"\\([A-Za-z@]+)\*?")
_CODE_COMMANDS = {"texttt", "lstinline", "code", "path"}
_UNESCAPE = re.compile(r"\\([_#%&~$])")
_URL = re.compile(r"https?://(?:[^\s<>\"'{}\\|^`\[\]]|\\[_#%&~$])+", re.I)
_DOI = re.compile(r"(?<![\w.])(10\.[0-9]{4,9}/(?:[^\s\"'<>{}\[\]|\\,;]|\\[_#%&~$])+)", re.I)
_PMID = re.compile(r"\bPMID:?[ \t]*([0-9]{1,9})\b", re.I)
_PANDOC_CITE = re.compile(r"(?<![^\W_])(?<![@.\\/])@(?:\{([^{}\n]+)\}|([A-Za-z0-9_](?:[\w:.#$%&\-+?<>~/]*[\w/])?))")
# A letter is any letter of any script, a digit any digit: one written in
# another script is listed as it is written, never taken for its Western twin.
_TOKEN = re.compile(
    r"(?<![^\W_])(?P<name>[^\W\d_][^\W_]*\d[^\W_]*(?:\.[^\W_]+)*)"
    r"|(?<![^\W_])(?P<num>\d{1,3}(?:(?:,|\\,|\{,\})\d{3})+(?!\d)(?:\.\d+)?|\d+(?:\.\d+)*|\.\d+)"
    r"(?:(?P<exp>[eE][-+\u2212\u2013]?\d+)(?![^\W_])|(?P<suffix>[^\W\d_][^\W_]*))?")
_THOUSANDS = re.compile(r",|\\,|\{,\}")
# The word that follows a number after a space: the unit of "32 GB".
_NEXT_WORD = re.compile(r"(?:[ \t~\u00a0\u202f\u2009]|\\[, ])+([^\W\d_]+)")
# Letters straight after a number are part of the item, whatever they are:
# "1g" may be one gram or panel g of Figure 1, and no list can tell which. This
# list only decides what the report calls the item: a number when the letters
# are a common unit or ending, a name otherwise (53BP1, 4T1, the 17A of IL-17A).
_UNITS = frozenset("""
    th st nd rd x X k K M bn am pm fold
    g mg kg ug \u00b5g \u03bcg ng pg l L ml mL dl dL ul uL \u00b5l \u00b5L \u03bcl \u03bcL nl nL
    m km cm mm um \u00b5m \u03bcm nm bp kb Mb Gb Da kDa
    s sec ms h hr hrs min mins d wk wks mo yr yrs y
    mol mmol mM uM \u00b5M \u03bcM nM pM Hz kHz MHz V mV W kW Gy cGy mGy Bq rpm pt px em ex
    """.split())
_DASHES = "-\u2212\u2013"          # hyphen, minus sign, en dash
_CLOSES_NUMBER = "%\u00b0'\u2032\u2033\u00d7\u2019\""     # 20%, 5°, 5', 2×: after these a dash is a range
_TRAILING = ".,;:!?)]}'\"\u2019\u201d"

_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
          "eleven", "twelve")
_WORD = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.I)
# Not "one": it is far more often a pronoun ("one can see") than a count.
_WORD_DIGIT = {word: str(n) for n, word in enumerate(_WORDS) if word != "one"}


class KeptError(Exception):
    """A text could not be read, so nothing can be said about it."""


@dataclass(frozen=True)
class Item:
    kind: str
    value: str
    line: int
    col: int = field(default=0, compare=False)        # where on its line, for the report
    number: str = field(default="", compare=False)    # of "32GB": the 32
    unit: str = field(default="", compare=False)      # of "32GB": the GB; of the 32 in "32 GB": the GB too


@dataclass
class Difference:
    kind: str
    value: str
    before: int               # how many times in the original
    after: int                # how many times in the rewrite
    lines: list[int]          # where: in the original when missing, in the rewrite when new
    context: str              # the first of those lines, shortened


@dataclass
class Result:
    before_path: str
    after_path: str
    missing: list[Difference] = field(default_factory=list)
    new: list[Difference] = field(default_factory=list)
    kept: dict[str, int] = field(default_factory=dict)
    respelled: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.missing and not self.new


def _blank(chunk: str) -> str:
    """A piece of text as spaces, line breaks kept, so every later position
    and line number still refers to the text as it was given."""
    return re.sub(r"[^\n]", " ", chunk)


def _squeeze(text: str) -> str:
    return " ".join(text.split())


def _unescape(text: str) -> str:
    """``my\\_repo`` as ``my_repo``: LaTeX's way of writing a character is not part of a link or a key."""
    return _UNESCAPE.sub(r"\1", text)


def _normalise(text: str) -> str:
    """The text with a few spellings made one, none of which adds or removes
    a line break: a raised or lowered digit as ``^2`` or ``_2`` (so ``m²`` and
    ``10⁻⁴`` hold numbers), a fraction sign as ``1/2``, and a minus sign
    written ``$-$`` or ``\\textminus``."""
    text = _SUPER_RUN.sub(lambda m: "^" + m.group(0).translate(_SUPER), text)
    text = _SUB_RUN.sub(lambda m: "_" + m.group(0).translate(_SUB), text)
    text = _FRACTION.sub(lambda m: " " + unicodedata.normalize("NFKC", m.group(0)).replace("\u2044", "/"), text)
    return _TEX_MINUS.sub(lambda m: " " * (len(m.group(0)) - 1) + "-", text)


def _signed(text: str, start: int) -> bool:
    """Whether the dash before the number at ``start`` is its minus sign.

    A dash is a sign unless what stands before it shows it is a hyphen or the
    dash of a range: a letter or digit (``5-10``, ``IL-6``, ``3–7``), a closing
    bracket, a number's own ending (``20%-30%``, ``5'-3'``), or the plus of
    ``+/-``. Two hyphens are one dash, LaTeX's en dash. After the dash of a
    range, a true minus sign or a hyphen is a sign again (``–−0.1``)."""
    if start == 0 or text[start - 1] not in _DASHES:
        return False
    at = start - 1                                   # the dash
    if at >= 1 and text[at - 1] in _DASHES:
        if not (text[at] == "-" and text[at - 1] == "-"):
            return text[at] != "\u2013"
        at -= 1
        if at >= 1 and text[at - 1] in _DASHES:
            return False                             # three or more: a rule or a pause
    if at == 0:
        return True
    before = text[at - 1]
    if before.isalnum() or before in ")]}":
        return False
    if before in _CLOSES_NUMBER:
        k = at - 2
        if k >= 0 and text[k] == "\\":
            k -= 1
        if k >= 0 and text[k].isdigit():
            return False
    return not (before == "/" and at >= 2 and text[at - 2] == "+")


def _closing_brace(text: str, at: int, limit: int) -> int:
    """Where the brace opened at ``at`` closes, before ``limit``; -1 when it does not."""
    depth, i = 0, at
    while i < limit:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


class _Reader:
    """One pass over one text: what is not prose is taken out step by step,
    each item noted with its place, until only prose is left for the numbers
    and names. ``self.text`` keeps its length and its line breaks throughout."""

    def __init__(self, text: str, tex: bool):
        self.text = _normalise(text)
        self.tex = tex
        self.found: list[tuple[int, Item]] = []
        self.starts = [0] + [m.end() for m in re.finditer("\n", self.text)]

    # -- helpers
    def line(self, pos: int) -> int:
        return bisect.bisect_right(self.starts, pos)

    def line_end(self, pos: int) -> int:
        i = bisect.bisect_right(self.starts, pos)
        return self.starts[i] - 1 if i < len(self.starts) else len(self.text)

    def add(self, kind: str, value: str, pos: int, number: str = "", unit: str = "") -> None:
        if value:
            line = self.line(pos)
            self.found.append((pos, Item(kind, value, line, pos - self.starts[line - 1], number, unit)))

    def keys(self, kind: str, start: int, end: int) -> None:
        """The keys of a comma-separated list, each at its own place: a list
        wrapped over several lines gives every key the line it is on."""
        at = start
        for key in self.text[start:end].split(","):
            self.add(kind, _squeeze(key), at + len(key) - len(key.lstrip()))
            at += len(key) + 1

    def blank(self, spans: list[tuple[int, int]]) -> None:
        out, last = [], 0
        for start, end in sorted(spans):
            if start < last:
                continue
            out += [self.text[last:start], _blank(self.text[start:end])]
            last = end
        out.append(self.text[last:])
        self.text = "".join(out)

    def take(self, pattern: re.Pattern, kind: str, values) -> None:
        spans = []
        for m in pattern.finditer(self.text):
            for value in values(m):
                self.add(kind, value, m.start())
            spans.append(m.span())
        self.blank(spans)

    # -- step 1: comments, verbatim blocks, \verb, links, fences, backticks
    def literal(self) -> None:
        text, spans, pos = self.text, [], 0
        # What was looked for once and not found is not looked for again, so
        # that a text full of openers that never close is still read in time
        # that grows with its length: a block's end, a \verb delimiter and a
        # closing brace on their line, a closing run of backticks in its
        # paragraph, the end of a fence, the end of an HTML comment.
        no_end: set[str] = set()
        no_delimiter: dict[str, int] = {}
        no_brace = no_group = -1
        no_ticks: dict[int, int] = {}
        no_fence: dict[str, int] = {}
        html_open = True
        breaks = [m.start() for m in re.finditer(r"\n[ \t]*\n", text)]
        while True:
            m = _TRIGGER.search(text, pos)
            if not m:
                break
            pos = m.end()
            what, fence = m.group(0), m.group(2)
            if what == "%":
                if not self.tex:
                    continue
                back = m.start()
                while back > 0 and text[back - 1] == "\\":
                    back -= 1
                if (m.start() - back) % 2:        # \% is a percent sign; \\% is a line end, then a comment
                    continue
                pos = self.line_end(m.start())
                spans.append((m.start(), pos))
            elif m.group(1):
                env = m.group(1)
                if env not in _VERBATIM or env in no_end:
                    continue
                closing = "\\end{" + env + "}"
                end = text.find(closing, pos)
                if end < 0:
                    no_end.add(env)
                    continue
                if env != "comment":
                    self.add("code", _squeeze(text[pos:end]), m.start())
                pos = end + len(closing)
                spans.append((m.start(), pos))
            elif what.startswith("\\"):
                name = what[1:].rstrip("*")
                limit = self.line_end(pos)
                at = pos
                if name == "iffalse":             # text that is switched off, as a comment is
                    if not self.tex or name in no_end:
                        continue
                    end = text.find("\\fi", pos)
                    if end < 0:
                        no_end.add(name)
                        continue
                    pos = end + 3
                    spans.append((m.start(), pos))
                elif name in ("url", "nolinkurl", "href", "path"):
                    # Read here so that a percent sign inside it is not taken for a comment.
                    while at < limit and text[at] in " \t":
                        at += 1
                    if not self.tex or text[at:at + 1] != "{" or no_brace >= at:
                        continue
                    end = text.find("}", at, limit)
                    if end < 0:
                        no_brace = limit
                        continue
                    inner = text[at + 1:end].strip()
                    if name == "path":
                        self.add("code", _squeeze(inner), m.start())
                    else:
                        self.add("link", _unescape(inner).rstrip(_TRAILING), m.start())
                    pos = end + 1
                    spans.append((m.start(), pos))
                else:                             # \verb, \Verb, \lstinline, \mintinline
                    if name in ("lstinline", "mintinline") and text[at:at + 1] == "[":
                        close = text.find("]", at, limit)
                        at = close + 1 if close >= 0 else at
                    if name == "mintinline":      # its first argument is the language
                        close = text.find("}", at, limit) if text[at:at + 1] == "{" else -1
                        if close < 0:
                            continue
                        at = close + 1
                    d = text[at:at + 1]
                    cap = min(limit, at + 2000)   # a span of code in a line is short; the cap keeps the search cheap
                    if d == "{" and name in ("lstinline", "mintinline"):
                        if no_group >= at:
                            continue
                        end = _closing_brace(text, at, cap)
                        if end < 0:
                            no_group = cap
                            continue
                    else:
                        if not d or d.isspace() or d in "{*" or d.isalpha() or no_delimiter.get(d, -1) >= at:
                            continue
                        end = text.find(d, at + 1, cap)
                        if end < 0:
                            no_delimiter[d] = cap
                            continue
                    self.add("code", _squeeze(text[at + 1:end]), m.start())
                    pos = end + 1
                    spans.append((m.start(), pos))
            elif fence and not (fence[0] == "`" and "`" in text[m.end():self.line_end(m.start())]):
                n = len(fence)
                if self.tex or n > 16 or n >= no_fence.get(fence[0], 99):
                    continue
                opened = self.line_end(m.start())
                closing = re.compile(r"^[ \t]*" + re.escape(fence[0]) + "{" + str(n) + r",}[ \t]*$", re.M)
                c = closing.search(text, min(opened + 1, len(text)))
                if not c:                         # never closed: text, not code (a heading underlined with ~~~~)
                    no_fence[fence[0]] = n
                    continue
                self.add("code", _squeeze(text[opened:c.start()]), m.start())
                # The marks and the block go; what stands after the opening
                # marks stays as text, since a caption there can hold a number.
                spans += [(m.start(), m.end()), (opened, c.end())]
                pos = c.end()
            elif what == "<!--":
                if self.tex or not html_open:
                    continue
                end = text.find("-->", pos)
                if end < 0:
                    html_open = False
                    continue
                pos = end + 3
                spans.append((m.start(), pos))
            else:                                 # a run of backticks
                n = len(fence or what)
                if self.tex or n > 8 or no_ticks.get(n, -1) >= m.start():
                    continue
                i = bisect.bisect_left(breaks, pos)
                limit = breaks[i] if i < len(breaks) else len(text)
                c = re.compile("(?<!`)`{" + str(n) + "}(?!`)").search(text, pos, limit)
                if not c:
                    no_ticks[n] = limit
                    continue
                self.add("code", _squeeze(text[pos:c.start()]), m.start())
                pos = c.end()
                spans.append((m.start(), pos))
        self.blank(spans)

    # -- step 2: LaTeX commands that hold a link, code, a citation, a label or a reference
    def commands(self) -> None:
        text = self.text
        braces: dict[int, int] = {}
        brackets: dict[int, int] = {}
        open_braces: list[int] = []
        open_brackets: list[int] = []
        for m in _BRACES.finditer(text):
            c = m.group(0)
            if c == "{":
                open_braces.append(m.start())
            elif c == "}" and open_braces:
                braces[open_braces.pop()] = m.start()
            elif c == "[":
                open_brackets.append(m.start())
            elif c == "]" and open_brackets:
                brackets[open_brackets.pop()] = m.start()

        def gap(p: int) -> int:
            """Past spaces and at most one line break: an argument may start on the next line."""
            seen = False
            while p < len(text) and (text[p] in " \t" or (text[p] == "\n" and not seen)):
                seen = seen or text[p] == "\n"
                p += 1
            return p

        def group(p: int, table: dict[int, int]) -> tuple[int, int] | None:
            p = gap(p)
            return (p, table[p]) if p in table else None

        def key_list(p: int) -> tuple[int, int] | None:
            """The braces at ``p`` when they hold keys. Braces that hold more
            braces hold no key list (and are left as text, so that commands
            nested many deep are each read once, not once per level)."""
            arg = group(p, braces)
            return arg if arg and text.find("{", arg[0] + 1, arg[1]) < 0 else None

        spans, done = [], 0
        for m in _COMMAND.finditer(text):
            if m.start() < done:                  # inside a link or a code span already taken
                continue
            name, end = m.group(1), m.end()
            lower = name.lower()
            if lower in ("url", "nolinkurl", "href"):
                arg = group(end, braces)
                if arg:
                    self.add("link", _unescape(text[arg[0] + 1:arg[1]].strip()).rstrip(_TRAILING), m.start())
                    done = arg[1] + 1
                    spans.append((m.start(), done))
            elif lower == "hyperref":
                opt = group(end, brackets)
                if opt:
                    self.keys("reference", opt[0] + 1, opt[1])
                    spans.append((m.start(), opt[1] + 1))
            elif lower in _CODE_COMMANDS or lower == "mintinline":
                arg = group(end, braces)
                if arg and lower == "mintinline":
                    arg = group(arg[1] + 1, braces)
                elif not arg and lower == "lstinline":
                    opt = group(end, brackets)
                    arg = group(opt[1] + 1, braces) if opt else None
                if arg:
                    self.add("code", _squeeze(text[arg[0] + 1:arg[1]]), m.start())
                    done = arg[1] + 1
                    spans.append((m.start(), done))
            elif lower == "label":
                arg = key_list(end)
                if arg:
                    self.add("label", _squeeze(text[arg[0] + 1:arg[1]]), arg[0] + 1)
                    spans.append((m.start(), arg[1] + 1))
            elif lower.endswith("ref") or lower.endswith("refrange"):
                at = end
                for _ in range(2 if lower.endswith("refrange") else 1):
                    arg = key_list(at)
                    if not arg:
                        break
                    self.keys("reference", arg[0] + 1, arg[1])
                    at = arg[1] + 1
                    spans.append((arg[0], at))
                spans.append((m.start(), end))
            elif "cite" in lower:
                at, several = end, lower.endswith("s")
                for _ in range(2 if several else 0):          # \cites(before)(after)...: notes for the whole list
                    p = gap(at)
                    close = text.find(")", p, min(len(text), p + 500)) if text[p:p + 1] == "(" else -1
                    if close < 0:
                        break
                    at = close + 1
                while True:
                    # A note in brackets stays as text: its page number is a
                    # number, and a \ref or a second citation inside it is
                    # read in its own turn.
                    opt = group(at, brackets)
                    while opt:
                        at = opt[1] + 1
                        opt = group(at, brackets)
                    arg = key_list(at)
                    if not arg:
                        break
                    self.keys("citation", arg[0] + 1, arg[1])
                    at = arg[1] + 1
                    spans.append((arg[0], at))
                    if not several:
                        break
                spans.append((m.start(), end))
        self.blank(spans)

    # -- step 3: what is left
    def rest(self) -> None:
        self.take(_URL, "link", lambda m: [_unescape(m.group(0)).rstrip(_TRAILING)])
        self.take(_DOI, "citation", lambda m: ["doi:" + _unescape(m.group(1)).rstrip(_TRAILING).lower()])
        self.take(_PMID, "citation", lambda m: ["pmid:" + m.group(1)])
        if not self.tex:
            self.take(_PANDOC_CITE, "citation", lambda m: [(m.group(1) or m.group(2)).strip().rstrip(".:-/_")])
        # A LaTeX command's own name is not text: without this the 10 of
        # ``\times10`` would be read as part of a name, "times10".
        self.blank([m.span() for m in _COMMAND.finditer(self.text)])
        text = self.text
        negative_until = -1                       # where the last negative number ended
        for m in _TOKEN.finditer(text):
            if m.group("name"):
                self.add("name", m.group("name"), m.start())
                continue
            start, exp, suffix = m.start("num"), m.group("exp"), m.group("suffix")
            value = _THOUSANDS.sub("", m.group("num"))
            if value.startswith("."):
                value = "0" + value
            if exp:
                value += "e" + exp[1:].replace("\u2212", "-").replace("\u2013", "-").lstrip("+")
            # ``-0.5--0.1`` in plain text: after a negative lower bound, the second
            # hyphen is the upper bound's sign. In LaTeX ``--`` is the range dash itself.
            signed = _signed(text, start) or (not self.tex and start >= 2 and text[start - 2:start] == "--"
                                              and negative_until == start - 2)
            if signed:
                negative_until = m.end()
                value = "-" + value
            if suffix:
                self.add("number" if suffix in _UNITS else "name", value + suffix, start, number=value, unit=suffix)
            else:
                word = _NEXT_WORD.match(text, m.end())
                self.add("number", value, start, unit=word.group(1) if word else "")
        # A count written as a word is a number too: "three cohorts" made
        # "four cohorts" changed one. Only in the prose that is left, so a
        # word in a comment or in code counts for nothing.
        for m in _WORD.finditer(text):
            word = m.group(1).lower()
            if word in _WORD_DIGIT:               # not "one", and not a look-alike such as a dotless i
                self.add("number", word, m.start())


def items(text: str, *, tex: bool = False) -> list[Item]:
    """Every item of every kind in ``text``, in the order it stands there.

    Each kind is taken out of the text before the next is looked for, so the
    digits of a link, a citation key or a code span are not also counted as
    numbers. Numbers are compared as written, with these exceptions: a
    thousands separator is dropped, a bare leading point is given its zero,
    and the minus sign has one spelling. So 0.50 and 0.5 are two numbers: the
    second claims less precision than the first."""
    reader = _Reader(text, tex)
    reader.literal()
    reader.commands()
    reader.rest()
    reader.found.sort(key=lambda found: found[0])
    return [item for _pos, item in reader.found]


def _context(lines: list[str], line: int, col: int, width: int = 110) -> str:
    """The line an item is on, or the stretch of a long line around the item."""
    raw = lines[line - 1] if 0 < line <= len(lines) else ""
    if len(raw) <= width:
        return _squeeze(raw)
    start, end = max(0, col - width // 3), min(len(raw), col + width - width // 3)
    return ("\u2026" if start else "") + _squeeze(raw[start:end]) + ("\u2026" if end < len(raw) else "")


def _times_over(n: int) -> str:
    return f" ({n} times)" if n > 1 else ""


def compare_texts(before: str, after: str, *, tex: bool = False, after_tex: bool | None = None,
                  before_path: str = "the original", after_path: str = "the rewrite") -> Result:
    """What the rewrite lost and what it added, counting repeats: a number
    written three times in the original and twice in the rewrite is reported
    as missing once. ``tex`` says the original is LaTeX; ``after_tex`` says it
    of the rewrite, and is the same as ``tex`` when not given."""
    for name, text in ((before_path, before), (after_path, after)):
        if len(text) > SIZE_LIMIT:
            raise KeptError(f"{name} is longer than {SIZE_LIMIT:,} characters; that is not a manuscript")
    # One spelling of a line end, so a line number means the same in the report as in an editor.
    before, after = (t.replace("\r\n", "\n").replace("\r", "\n") for t in (before, after))
    a, b = items(before, tex=tex), items(after, tex=tex if after_tex is None else after_tex)
    ca, cb = Counter((i.kind, i.value) for i in a), Counter((i.kind, i.value) for i in b)
    result = Result(before_path=before_path, after_path=after_path)
    same_as: Counter = Counter()                  # of each item, how many the rules below account for

    # A small whole number written as a word on one side and as a digit on the
    # other is the same number: "three patients" and "3 patients".
    for word, n in _WORD_DIGIT.items():
        digit, spelt = ("number", n), ("number", word)
        gone, gained = ca[digit] - cb[digit], cb[spelt] - ca[spelt]
        same = min(gone, gained) if gone > 0 and gained > 0 else -min(-gone, -gained) if gone < 0 and gained < 0 else 0
        if same:
            same_as[digit] += same
            same_as[spelt] -= same
            result.respelled.append(f"{n} and \"{word}\"" + _times_over(abs(same)))

    # A number with its unit written against it on one side and after a space
    # on the other is the same number: "32GB" and "32 GB".
    for mine, theirs, sign in ((a, b, 1), (b, a, -1)):
        loose = Counter((it.value, it.unit) for it in theirs if it.kind == "number" and not it.number and it.unit)
        for kind, value, number, unit in sorted({(it.kind, it.value, it.number, it.unit) for it in mine if it.number}):
            tight, bare = (kind, value), ("number", number)
            same = min(sign * (ca[tight] - cb[tight] - same_as[tight]),       # more of "32GB" on my side
                       -sign * (ca[bare] - cb[bare] - same_as[bare]),         # more of "32" on theirs
                       loose[number, unit])                                   # ...followed there by "GB"
            if same > 0:
                same_as[tight] += sign * same
                same_as[bare] -= sign * same
                loose[number, unit] -= same
                result.respelled.append(f"{value} and \"{number} {unit}\"" + _times_over(same))

    def differences(mine: list[Item], lines: list[str], sign: int) -> list[Difference]:
        where: dict[tuple[str, str], list[Item]] = {}
        for it in mine:
            where.setdefault((it.kind, it.value), []).append(it)
        return [Difference(kind, value, ca[kind, value], cb[kind, value], [it.line for it in at],
                           _context(lines, at[0].line, at[0].col))
                for (kind, value), at in where.items()
                if sign * (ca[kind, value] - cb[kind, value] - same_as[kind, value]) > 0]

    result.missing = differences(a, before.split("\n"), 1)
    result.new = differences(b, after.split("\n"), -1)
    for kind in KINDS:
        result.kept[kind] = sum(min(n, cb[key]) for key, n in ca.items() if key[0] == kind)
    return result


def _shown(path: Path) -> str:
    """A path as it can be printed, whatever bytes its name holds."""
    return str(path).encode("utf-8", "backslashreplace").decode("utf-8")


def _read(path: Path) -> str:
    """The file's text, or a :class:`KeptError` that says why not. A file that
    cannot be read as text is never read as an empty or a garbled one: the
    check would then call it clean."""
    name = _shown(path)
    try:
        if not path.is_file():
            raise KeptError(f"{name} is not a file")
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            text, not_read = _ic.read_source(path)
            if not_read:
                raise KeptError(f"{name} could not be read: {'; '.join(not_read)}")
            if not text.strip():
                raise KeptError(f"{name} holds no text that could be read (a scanned PDF, perhaps)")
            return text
        if path.stat().st_size > 4 * SIZE_LIMIT:
            raise KeptError(f"{name} is longer than {SIZE_LIMIT:,} characters; that is not a manuscript")
        raw = path.read_bytes()
    except OSError as exc:
        raise KeptError(f"{name} could not be read ({exc.strerror or type(exc).__name__})") from exc
    if suffix in _NOT_TEXT_SUFFIXES or raw.startswith(b"PK\x03\x04"):
        raise KeptError(f"{name} is a word-processor or packed file, which this does not read; "
                        "save it as plain text, Markdown, LaTeX or PDF first")
    for mark, encoding in ((b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"),
                           (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(mark):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError as exc:
                raise KeptError(f"{name} could not be read as {encoding.upper()} text") from exc
    if b"\x00" in raw:
        raise KeptError(f"{name} is not a text file this can read (it holds zero bytes: a binary file, "
                        "or text saved as UTF-16 with no mark at its start)")
    for encoding in ("utf-8-sig", "cp1252"):      # then the older Windows encoding, which Word and Excel still write
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")                  # gives every byte a character, so nothing is lost


def compare_files(before: str | Path, after: str | Path) -> Result:
    """Compare two files. Each is read by the rules of its own kind: in a
    ``.tex`` file a percent sign starts a comment and a backtick is a
    quotation mark; in any other file neither is so."""
    a, b = Path(before), Path(after)
    return compare_texts(_read(a), _read(b), tex=a.suffix.lower() in _TEX_SUFFIXES,
                         after_tex=b.suffix.lower() in _TEX_SUFFIXES, before_path=_shown(a), after_path=_shown(b))


def _times(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def _row(d: Difference, path: str) -> str:
    one = KINDS[d.kind][0]
    where = ("line " if len(d.lines) == 1 else "lines ") + ", ".join(map(str, d.lines[:8]))
    if len(d.lines) > 8:
        where += f" and {len(d.lines) - 8} more"
    count = f"{_times(d.before)} in the original, {_times(d.after)} in the rewrite; " if d.before and d.after else ""
    return f"  {one:18} {d.value}\n  {'':18} {count}{where} of {path}: \"{d.context}\""


def format_result(result: Result, *, as_json: bool = False) -> str:
    if as_json:
        data = asdict(result)
        data["clean"] = result.clean
        return json.dumps(data, indent=2, ensure_ascii=False)
    lines = [f"Rewrite check: {result.before_path} against {result.after_path}", ""]
    if result.missing:
        lines.append(f"Missing from the rewrite: {len(result.missing)}")
        lines += [_row(d, result.before_path) for d in result.missing]
    if result.new:
        lines.append(f"New in the rewrite: {len(result.new)}")
        lines += [_row(d, result.after_path) for d in result.new]
    total = sum(result.kept.values())
    if result.clean:
        lines.append("Nothing is missing and nothing is new." if total or result.respelled else
                     "The original holds no number, citation, link, code span, label or reference, "
                     "and the rewrite adds none.")
    kept = [f"{n} {KINDS[k][0] if n == 1 else KINDS[k][1]}" for k, n in result.kept.items() if n]
    if kept:
        lines.append("Kept: " + ", ".join(kept) + ".")
    if result.respelled:
        lines.append("Taken as the same (a word for a digit, a space before a unit): "
                     + ", ".join(result.respelled) + ".")
    if not result.clean:
        lines += ["", "This compares what is written, item by item. It does not say whether an item "
                      "that is still there now sits in a sentence that means something else."]
    return "\n".join(lines)
