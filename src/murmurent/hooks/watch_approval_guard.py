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

- A ``Bash`` command that runs ``murmurent queue ready``, the command with
  which a project member marks an issue ready for a session to work on. The
  command line is read once, the way a shell reads it: comments are taken
  out, quoted text is separated from the rest, and the rest is split into
  single commands and their words. A single command is refused when the
  three words stand in it in that order, options and variable settings
  aside. Text inside ``$(...)`` and backticks is run, so it is always read.
  Quoted text is read as a command only when it is handed to something that
  runs it (a shell given a command as text or fed through a pipe, a
  here-document, ``eval``, ``ssh``, ``xargs``, ``watch``, inline Python and
  the like; the lists sit together in the queue block below). A quoted
  mention handed to ``git commit``, ``gh``, ``grep`` or ``echo`` is left
  alone. A runner is found behind a word that only starts another command
  (``nice``, ``timeout 60``), by the list the data guards use. No pattern in
  that block can be read two ways, so no input makes
  it slow; when the reader cannot follow a command it falls back to
  refusing the three words anywhere in it.
- Any ``Bash``, ``Write`` or ``Edit`` whose text holds the queue's marker
  word followed by a colon. That is the start of the hidden line by which the
  queue recognises a stamp, a claim and a result on GitHub, so a session
  cannot write one by mistake. Murmurent's own commands write it from
  Python, which this hook does not see.

Both stop a mistake and nothing more. A command spelt so that its text does
not hold the words (a variable, an encoding, a pattern the shell fills in),
a marker put together from two pieces, and a comment posted through a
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
# A self-contained block: nothing else in this file reads these names.
#
# The ready command is found by reading the command the way a shell does, not
# by one pattern. One pass separates quoted text from unquoted text, drops
# comments, and splits the unquoted text into simple commands (at ``;``, ``&``,
# ``|``, a new line, a bracket) and each simple command into words (at white
# space). A plain loop then looks for the three words in order inside one
# simple command. Every pattern left in this block is one class of single
# characters, which can be matched in one way only, so no input can make the
# hook slow: the time grows in step with the length of the command.

#: The queue's marker word. A plain test for it comes before anything else.
_QUEUE_WORD = "murmurent-" + "queue"
#: How many commands may sit inside one another before the reader stops
#: reading them apart and looks at the whole text instead.
_QUEUE_DEPTH = 40

#: What ends a stretch of plain characters, in each place the reader can be.
_QUEUE_STOP = re.compile(r"""[ \t\r\f\v\n\\'"`$#;&|()<>]""")       # among commands
_QUEUE_DOUBLE_STOP = re.compile(r'[\\"`$]')                        # inside double quotes
_QUEUE_DOC_STOP = re.compile(r"[\\`$]")                            # inside a here-document
_QUEUE_ANSI_STOP = re.compile(r"[\\']")                            # inside $'...'
_QUEUE_TICK_STOP = re.compile(r"[\\`]")                            # between back quotes
_QUEUE_DELIMITER_END = re.compile(r"[ \t\r\n;&|()<>]")
_QUEUE_BLANK = re.compile(r"\s")
_QUEUE_BRACE_STOP = re.compile(r"""[\\'"`$}]""")                    # inside ${...}
_QUEUE_PIECE = re.compile(r"[|;&\n(){}]")                           # between simple commands
#: What separates two words in text that something will run: white space and
#: the punctuation of a shell and of a list of words in inline code.
_QUEUE_LOOSE = re.compile(r"""[\s"'\\`,;|&()\[\]{}<>=$!]+""")

# The runners: programs that run text they are handed. Kept in one place.
#: A shell. It runs a string it is given and whatever it reads.
_QUEUE_SHELLS = frozenset("sh bash zsh dash ksh mksh ash fish csh tcsh pwsh powershell "
                          "$shell ${shell}".split())
#: A language that runs code given on the command line (``-c``, ``-e``), or
#: what it reads when it is given neither code nor a file. A version number
#: after the name is dropped first.
_QUEUE_LANGUAGES = frozenset("python pypy perl ruby node nodejs deno bun php lua rscript julia "
                             "osascript".split())
#: Other programs that run a quoted argument as a command.
_QUEUE_RUN_ARGUMENTS = frozenset("eval alias trap su runuser script expect tmux screen parallel "
                                 "flock watch sg ssh mosh sbatch nix-shell".split())
#: Of those, the ones that also run what they read.
_QUEUE_RUN_INPUT = frozenset("ssh mosh parallel sbatch expect".split())
#: Runners with a name too ordinary to look for among a command's arguments.
#: They count only as the command itself.
_QUEUE_RUN_AS_COMMAND = frozenset([".", "source", "at", "batch"])
#: Runners that run text only with one of these one-letter options straight
#: after the name (``env -S``, ``sudo -s``).
_QUEUE_RUN_WITH_OPTION = {"env": "s", "sudo": "si", "doas": "s"}
#: Commands that only start another command, and the shell words that may
#: stand in front of one. The same list as ``_WRAPPERS`` in ``_shell.py``,
#: which the data guards use. It is copied, not imported: this hook imports
#: nothing it can do without, so that it starts fast and cannot fail on an
#: import. A test fails when the two lists differ.
_QUEUE_WRAPPERS = frozenset(
    "sudo doas nice ionice env time command builtin exec nohup stdbuf unbuffer timeout "
    "taskset chrt setsid numactl busybox do then else elif if while until { !".split())
#: Words that stand in front of a command without being it.
_QUEUE_LEADERS = _QUEUE_WRAPPERS
#: Commands that never run their arguments, so that a word among them which
#: happens to name a runner (``grep -v bash``) changes nothing. ``git`` and
#: ``gh`` run text in the few forms named in ``_queue_quiet_runs``.
_QUEUE_QUIET = frozenset("git gh grep egrep fgrep rg ag ack echo printf cat sed awk gawk head "
                         "tail wc ls jq less more diff cd test".split())
#: Every name above, for a quick first test of each word.
_QUEUE_RUNNER_NAMES = (_QUEUE_SHELLS | _QUEUE_RUN_ARGUMENTS | _QUEUE_RUN_AS_COMMAND
                       | frozenset(_QUEUE_RUN_WITH_OPTION) | frozenset(["git", "gh", "r"]))
#: Words that close a group of commands, whose output a pipe may carry on.
_QUEUE_CLOSERS = frozenset(["}", "done", "fi", "esac"])
#: Long options by which a language is handed code.
_QUEUE_CODE_OPTIONS = ("--eval", "--command", "--exec", "--execute", "--print", "--run")
#: Options of a language that take a value as the next word (in lower case).
_QUEUE_VALUE_OPTIONS = frozenset(["-w", "-x", "-i", "-r", "--require", "--import", "--loader"])
#: The Python behind the ready command, named in a command that runs Python.
_QUEUE_STAMP_CODE = re.compile(r"\b(?:post_stamp|ready_view)\b")


class _QueueFound(Exception):
    """The ready command was found where something would run it."""


class _QueueTooDeep(Exception):
    """Commands sit inside one another more deeply than the reader follows."""


def _queue_words_in_order(tokens: Any) -> bool:
    """True when the three words of the ready command follow one another in
    ``tokens``: a word that holds the program's name, then the group's name,
    then the command's. Words that begin with a dash and empty words may stand
    between them; ``None`` (a quoted sentence) and any other word may not."""
    state = 0
    for token in tokens:
        if token is None:
            state = 0
            continue
        if not token or token[0] == "-":
            continue
        if state == 2:
            if token == "ready":
                return True
            state = 0
        elif state == 1:
            if token == "queue":
                state = 2
                continue
            state = 0
        if "murmurent" in token:
            state = 1
    return False


def _queue_words_apart(tokens: Any) -> bool:
    """True when ``tokens`` hold the program's name and, somewhere after it,
    the group's name and the command's side by side. That is how code names
    them when it calls the program's own entry point with a list of words."""
    named = queued = False
    for token in tokens:
        if not token or token[0] == "-":
            continue
        if queued and token == "ready":
            return True
        queued = named and token == "queue"
        if "murmurent" in token:
            named = True
    return False


def _queue_loose(text: str) -> bool:
    """The three words in order in text that something runs, whatever quotes
    and brackets stand around them; or the program's name and, later, the
    other two side by side."""
    low = text.casefold()
    if "murmurent" not in low or "queue" not in low or "ready" not in low:
        return False
    tokens = _QUEUE_LOOSE.split(low)
    return _queue_words_in_order(tokens) or _queue_words_apart(tokens)


def _queue_name_at(words: list[str]) -> int:
    """Which of ``words`` is the command's own name: the first that is not an
    option, an assignment, a word that only starts another command, or the
    number such a word takes (``nice -n 5``, ``timeout 60``)."""
    wrapped = False
    for at, word in enumerate(words):
        if not word or word[0] == "-" or _queue_is_assignment(word):
            continue
        if word.rpartition("/")[2] in _QUEUE_LEADERS:
            wrapped = True
            continue
        if wrapped and word[0].isdigit():
            continue
        return at
    return len(words)


def _queue_is_assignment(word: str) -> bool:
    name, equals, _ = word.partition("=")
    return bool(equals) and bool(name) and not name[0].isdigit() \
        and name.replace("_", "a").isalnum()


def _queue_option_follows(words: list[str], at: int, letters: str) -> bool:
    """One of ``letters`` among the one-letter options straight after
    ``words[at]``."""
    at += 1
    while at < len(words):
        word = words[at]
        if word[:1] != "-":
            return False
        if word[:2] != "--" and any(letter in word for letter in letters):
            return True
        at += 1
    return False


def _queue_language(words: list[str], sentences: Any, at: int, name: str) -> int:
    """What the language at ``words[at]`` runs. 1: code given on the command
    line (``-c``, ``-e``); what it reads is then data. 2: what it reads,
    because it is given neither code nor a file. 0: a file or a module, whose
    arguments and input are data."""
    at += 1
    stop = min(len(words), at + 64)
    while at < stop:
        word = words[at]
        if word == "-":
            return 2
        if at in sentences or word[:1] != "-" or word == "-m":
            return 0
        if word[:2] == "--":
            if word.partition("=")[0] in _QUEUE_CODE_OPTIONS:
                return 1
        elif word == "-r":
            if name == "php":
                return 1
        elif "c" in word or "e" in word or word == "-p":
            return 1
        if word in _QUEUE_VALUE_OPTIONS and at + 1 < stop and words[at + 1][:1] != "-":
            at += 1
        at += 1
    return 2


def _queue_quiet_runs(name: str, words: list[str]) -> int:
    """The few forms in which a quiet command runs text after all: a git
    alias, ``git rebase --exec``, ``git bisect run``, ``git submodule
    foreach``, ``git filter-branch``, and an alias or extension of ``gh``."""
    if name == "git":
        for word in words:
            if word.startswith(("alias.", "--exec")) or \
                    word in ("-x", "foreach", "bisect", "filter-branch"):
                return 1
    elif name == "gh" and ("alias" in words or "extension" in words):
        return 1
    return 0


def _queue_runner(words: list[str], sentences: Any) -> int:
    """What a simple command does with text it is handed. 0: nothing. Bit 1:
    it runs quoted text among its arguments. Bit 2: it runs what it reads (a
    pipe, a here-document, a here-string)."""
    runs = 0
    leading = True
    wrapped = False
    for at, word in enumerate(words):
        if at in sentences:
            leading = False
            continue
        if not word or word[0] == "-":
            continue
        if leading and _queue_is_assignment(word):
            continue
        name = word.rpartition("/")[2]
        if leading:
            if name in _QUEUE_LEADERS:
                wrapped = True
                letters = _QUEUE_RUN_WITH_OPTION.get(name)
                if letters and _queue_option_follows(words, at, letters):
                    runs |= 3
                continue
            if wrapped and word[0].isdigit():      # the number a wrapper takes
                continue
            leading = False
            if name in _QUEUE_QUIET:
                return runs | _queue_quiet_runs(name, words)
            if name in _QUEUE_RUN_AS_COMMAND:
                runs |= 3
            elif name == "r":                      # R, which is too short a name to
                runs |= _queue_language(words, sentences, at, name)   # look for elsewhere
        if name in _QUEUE_SHELLS:
            runs |= 3
        elif name in _QUEUE_RUN_ARGUMENTS:
            runs |= 3 if name in _QUEUE_RUN_INPUT else 1
        else:
            language = name.rstrip("0123456789.")
            if language in _QUEUE_LANGUAGES:
                runs |= _queue_language(words, sentences, at, language)
    return runs


class _QueueCommand:
    """One simple command: its words, and where it stands in the text."""

    __slots__ = ("words", "sentences", "start", "end", "docs", "here", "named", "runner",
                 "index", "outputs")

    def __init__(self, start: int) -> None:
        self.words: list[str] = []       # each word without its quote marks, lower case
        self.sentences: set[int] | None = None   # the words that are a quoted sentence
        self.start = start
        self.end = start
        self.docs: list[tuple[int, int]] | None = None   # its here-documents
        self.here = False                # it is handed a here-string
        self.named = False               # a word holds the program's name
        self.runner = False              # a word may name a runner
        self.index = 0                   # its place in its pipeline
        #: ``$(...)`` and back quotes that begin a word outside quotes: (which
        #: word, where from, where to). The output of one that stands where
        #: the command's name goes is itself run.
        self.outputs: list[tuple[int, int, int]] | None = None


class _QueueReader:
    """Reads a shell command once, from left to right, and raises
    ``_QueueFound`` when the ready command stands where something runs it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.spent = 0                   # characters looked at a second time
        self.limit = 8 * len(text) + 4096

    def loose(self, start: int, end: int) -> None:
        """Look for the words in ``text[start:end]``, which something runs."""
        if end <= start:
            return
        self.spent += end - start
        # Text that has to be read again and again is runner inside runner,
        # many times over. That is no ordinary command, and it is refused.
        if self.spent > self.limit or _queue_loose(self.text[start:end]):
            raise _QueueFound

    def judge(self, commands: list[_QueueCommand], fed: bool, start: int, closes: bool,
              first: int) -> None:
        """Judge one pipeline. ``commands`` holds those of its commands that
        may run text or have a here-document; the commands of its level
        began at ``first``. ``fed`` and ``closes`` say that it carries on
        from a group of commands."""
        reader = None
        for command in commands:
            runs = _queue_runner(command.words, command.sentences or ())
            if runs & 1 or (runs and command.here):
                self.loose(command.start, command.end)
            if runs and command.docs:
                for a, b in command.docs:
                    self.loose(a, b)
            if runs & 2:
                reader = command
        if reader is None:
            return
        # Something in this pipeline runs what it reads, so what the commands
        # before it print is run. Their quoted text is read, and so is every
        # command before them at this level: what is piped may have been put
        # in a variable or a function on an earlier line.
        if fed or closes or reader.index > 0:
            self.loose(first, reader.start)
        for command in commands:
            if command is reader:
                break
            for a, b in command.docs or ():
                self.loose(a, b)

    def double(self, at: int, end: int, depth: int, ticked: bool) -> tuple[int, bool, str]:
        """Read a double-quoted string that opened just before ``at``. Returns
        where it ends (-1 when it is never closed), whether its own text holds
        white space, and its text. A command inside ``$(...)`` or back quotes
        runs, so it is read as one."""
        text = self.text
        parts: list[str] = []
        blank = False
        i = at
        while True:
            found = _QUEUE_DOUBLE_STOP.search(text, i, end)
            if found is None:
                return -1, False, ""
            j = found.start()
            if j > i:
                parts.append(text[i:j])
                if not blank and _QUEUE_BLANK.search(text, i, j):
                    blank = True
            c = text[j]
            if c == '"':
                return j + 1, blank, "".join(parts)
            if c == "\\":
                if j + 1 < end and text[j + 1] != "\n":
                    if ticked and text[j + 1] == "`":
                        raise _QueueTooDeep    # back quotes inside back quotes
                    parts.append(text[j + 1])
                    if text[j + 1].isspace():
                        blank = True
                i = j + 2
            elif c == "`":
                i = self.ticks(j, end, depth)
                parts.append(text[j + 1:i])
            elif j + 1 < end and text[j + 1] == "(":
                k = self.inner(j + 2, end, depth, ticked)
                parts.append(text[j + 2:k])
                i = k
            else:
                parts.append("$")
                i = j + 1

    def ticks(self, at: int, end: int, depth: int) -> int:
        """Read the command between the back quote at ``at`` and the next one
        that is not escaped, as a shell does: the text is cut out first, then
        read. Returns where the reading goes on."""
        text = self.text
        i = at + 1
        while True:
            found = _QUEUE_TICK_STOP.search(text, i, end)
            if found is None:
                stop = end
                break
            if text[found.start()] == "`":
                stop = found.start()
                break
            i = found.start() + 2
        if stop > at + 1 and _QUEUE_STOP.search(text, at + 1, stop) is not None:
            self.level(at + 1, stop, "", depth + 1, True)    # more than one plain word
        return min(stop + 1, end)

    def inner(self, at: int, end: int, depth: int, ticked: bool) -> int:
        """Read the commands of a ``$(...)`` that opened just before ``at``.
        Returns where the reading goes on."""
        found = _QUEUE_STOP.search(self.text, at, end)
        if found is not None and self.text[found.start()] == ")":
            return found.start() + 1           # one plain word: nothing to judge
        return self.level(at, end, ")", depth + 1, ticked)

    def braces(self, at: int, end: int, depth: int, ticked: bool) -> int:
        """Read a ``${...}`` that opened just before ``at``. Inside it a blank
        ends no word and a ``#`` begins no comment, and a command in
        ``$(...)`` or back quotes still runs, so it is read as one. Returns
        where the reading goes on, or -1 when it is never closed."""
        if depth > _QUEUE_DEPTH:
            raise _QueueTooDeep
        text = self.text
        i = at
        while True:
            found = _QUEUE_BRACE_STOP.search(text, i, end)
            if found is None:
                return -1
            j = found.start()
            c = text[j]
            if c == "}":
                return j + 1
            if c == "\\":
                if ticked and j + 1 < end and text[j + 1] == "`":
                    raise _QueueTooDeep        # back quotes inside back quotes
                i = j + 2
            elif c == "'":
                k = text.find("'", j + 1, end)
                if k < 0:
                    return -1
                i = k + 1
            elif c == '"':
                k = self.double(j + 1, end, depth, ticked)[0]
                if k < 0:
                    return -1
                i = k
            elif c == "`":
                i = self.ticks(j, end, depth)
            elif j + 1 < end and text[j + 1] == "(":
                i = self.inner(j + 2, end, depth, ticked)
            elif j + 1 < end and text[j + 1] == "{":
                i = self.braces(j + 2, end, depth + 1, ticked)
                if i < 0:
                    return -1
            else:
                i = j + 1

    def reads(self, start: int, stop: int) -> bool:
        """True when a command in ``text[start:stop]``, the inside of a
        ``>(...)``, runs what it reads."""
        self.spent += stop - start
        if self.spent > self.limit:
            raise _QueueFound
        low = self.text[start:stop].casefold().replace("\\", "")
        for piece in _QUEUE_PIECE.split(low.replace("'", "").replace('"', "")):
            words = piece.split()
            if words and _queue_runner(words, ()) & 2:
                return True
        return False

    def ansi(self, at: int, end: int) -> int:
        """The closing mark of a ``$'...'`` string that opened just before
        ``at``, or -1."""
        text = self.text
        i = at
        while True:
            found = _QUEUE_ANSI_STOP.search(text, i, end)
            if found is None:
                return -1
            if text[found.start()] == "'":
                return found.start()
            i = found.start() + 2

    def bodies(self, at: int, end: int, pending: list[tuple[_QueueCommand, str, bool, bool]],
               depth: int, closer: str, ticked: bool) -> int:
        """Read the here-documents named on the line that just ended. Returns
        where the commands go on."""
        text = self.text
        p = at
        for command, delimiter, strip, quoted in pending:
            start, stop = p, end
            size = len(delimiter)
            while True:
                e = text.find("\n", p, end)
                line_end = e if e >= 0 else end
                q = p
                if strip:
                    while q < line_end and text[q] == "\t":
                        q += 1
                if text.startswith(delimiter, q):
                    if line_end - q == size:
                        stop = p
                        p = e + 1 if e >= 0 else end
                        break
                    if closer and text.startswith(closer, q + size):
                        stop = p               # "EOF)" ends it inside $(...), as in bash
                        p = q + size
                        break
                if e < 0:
                    p = end
                    break
                p = e + 1
            if command.docs is None:
                command.docs = []
            command.docs.append((start, stop))
            if not quoted:
                self.substitutions(start, stop, depth, ticked)
        del pending[:]
        return p

    def substitutions(self, start: int, stop: int, depth: int, ticked: bool) -> None:
        """The commands inside ``$(...)`` and back quotes in a here-document
        whose delimiter is not quoted. A shell runs them."""
        text = self.text
        i = start
        while True:
            found = _QUEUE_DOC_STOP.search(text, i, stop)
            if found is None:
                return
            j = found.start()
            c = text[j]
            if c == "\\":
                if ticked and text.startswith("`", j + 1):
                    raise _QueueTooDeep
                i = j + 2
            elif c == "`":
                i = self.ticks(j, stop, depth)
            elif j + 1 < stop and text[j + 1] == "(":
                i = self.inner(j + 2, stop, depth, ticked)
            else:
                i = j + 1

    def level(self, at: int, end: int, closer: str, depth: int,   # noqa: C901
              ticked: bool = False) -> int:
        """Read commands from ``at`` up to ``closer`` (``)``, or empty for
        none) or ``end``, judge them, and return where the reading stopped.
        ``ticked`` says that the text stands between back quotes."""
        if depth > _QUEUE_DEPTH:
            raise _QueueTooDeep
        text = self.text
        pipe: list[_QueueCommand] = []   # the pipeline's commands that may run text
        count = 0              # how many commands the pipeline has so far
        pipe_start = at        # where its first command began
        closes = False         # its first command closes a group ("}", "done")
        fed = False            # it carries on from a group in brackets
        piping = False         # a "|" was read and its command has not begun
        deferred: list[tuple[list[_QueueCommand], bool, int, bool]] = []
        command = _QueueCommand(at)
        word: list[str] | None = None
        sentence = False
        skip = False           # the next word is where a redirection points
        closed = False         # a ")" was the last thing read
        parens = 0
        cases = 0              # "case" read and its "esac" not yet
        pending: list[tuple[_QueueCommand, str, bool, bool]] = []
        i = at

        def end_word() -> None:
            nonlocal word, sentence, skip, cases
            if word is None:
                return
            if skip:
                skip = False
            else:
                value = (word[0] if len(word) == 1 else "".join(word)).casefold()
                words = command.words
                if sentence:
                    if command.sentences is None:
                        command.sentences = set()
                    command.sentences.add(len(words))
                else:
                    if not words:
                        if value == "case":
                            cases += 1
                        elif value == "esac" and cases:
                            cases -= 1
                    name = value.rpartition("/")[2] if "/" in value else value
                    if name in _QUEUE_RUNNER_NAMES or \
                            name.rstrip("0123456789.") in _QUEUE_LANGUAGES:
                        command.runner = True
                if "murmurent" in value:
                    command.named = True
                words.append(value)
            word = None
            sentence = False

        def output(start: int, stop: int) -> None:
            if not skip:
                if command.outputs is None:
                    command.outputs = []
                command.outputs.append((len(command.words), start, stop))

        def redirected() -> None:
            nonlocal word, sentence, skip
            if word is not None and "".join(word).isdigit():
                word = None                    # the number in front of ">" is not a word
                sentence = False
            else:
                end_word()
            skip = True

        def end_command(then: int, here: int) -> None:
            nonlocal command, skip, piping, count, pipe_start, closes
            end_word()
            skip = False
            words = command.words
            if not (words or command.docs is not None or command.here):
                command.start = then
                command.outputs = None
                return
            command.end = here
            if command.outputs is not None:
                n = _queue_name_at(words)
                for which, a, b in command.outputs:
                    if which <= n:
                        self.loose(a, b)
                command.outputs = None
            if command.named:
                sentences = command.sentences or ()
                if _queue_words_in_order(
                        [None if n in sentences
                         else "" if "=" in each and _queue_is_assignment(each) else each
                         for n, each in enumerate(words)]):
                    raise _QueueFound
            if not count:
                pipe_start = command.start
                closes = bool(words) and words[0] in _QUEUE_CLOSERS
            if command.runner or command.docs is not None or command.here:
                command.index = count
                pipe.append(command)
                command = _QueueCommand(then)
            else:                              # nothing to keep: use the object again
                del words[:]
                command.sentences = None
                command.named = False
                command.start = then
            count += 1
            piping = False

        def end_pipe() -> None:
            nonlocal pipe, fed, piping, count
            if pipe:
                if pending:                    # its here-documents are still to be read
                    deferred.append((pipe, fed, pipe_start, closes))
                else:
                    self.judge(pipe, fed, pipe_start, closes, at)
                pipe = []
            count = 0
            fed = False
            piping = False

        def finish(here: int) -> None:
            end_command(here, here)
            end_pipe()
            for late, late_fed, late_start, late_closes in deferred:
                self.judge(late, late_fed, late_start, late_closes, at)

        while i < end:
            found = _QUEUE_STOP.search(text, i, end)
            if found is None:
                if word is None:
                    word = []
                word.append(text[i:end])
                i = end
                break
            j = found.start()
            if j > i:
                if word is None:
                    word = []
                word.append(text[i:j])
                closed = False
            c = text[j]
            if c in " \t\r\f\v":
                end_word()
                i = j + 1
                continue
            was_closed, closed = closed, False
            if c == "\n":
                if piping and word is None and not command.words:
                    i = j + 1                  # a pipeline goes on after the line ends
                else:
                    end_command(j + 1, j)
                    end_pipe()
                    i = j + 1
                if pending:
                    i = self.bodies(j + 1, end, pending, depth, closer, ticked)
                    if word is None and not command.words:
                        command.start = i
                    for late, late_fed, late_start, late_closes in deferred:
                        self.judge(late, late_fed, late_start, late_closes, at)
                    del deferred[:]
            elif c == "\\":
                if j + 1 >= end:
                    i = end
                elif text[j + 1] == "\n":
                    i = j + 2                  # the line goes on; so does the word
                else:
                    if ticked and text[j + 1] == "`":
                        raise _QueueTooDeep    # back quotes inside back quotes
                    if word is None:
                        word = []
                    word.append(text[j + 1])
                    i = j + 2
            elif c == "'":
                k = text.find("'", j + 1, end)
                if k < 0:                      # never closed: a shell would read on, so
                    self.loose(j, end)         # the rest counts as text that runs
                    i = end
                    break
                if word is None:
                    word = []
                if _QUEUE_BLANK.search(text, j + 1, k):
                    sentence = True
                word.append(text[j + 1:k])
                i = k + 1
            elif c == '"':
                k, blank, value = self.double(j + 1, end, depth, ticked)
                if k < 0:
                    self.loose(j, end)
                    i = end
                    break
                if word is None:
                    word = []
                if blank:
                    sentence = True
                word.append(value)
                i = k
            elif c == "$":
                following = text[j + 1] if j + 1 < end else ""
                if following == "(":
                    k = self.inner(j + 2, end, depth, ticked)
                    if word is None:
                        word = []
                        output(j, k)
                    word.append(text[j + 2:k])
                    i = k
                    continue
                if following == '"':           # $"..." is "..." looked up in a
                    i = j + 1                  # translation: the same word
                    continue
                if following == "{":           # ${...}: no word ends and no comment
                    k = self.braces(j + 2, end, depth, ticked)     # begins inside it
                    if k < 0:
                        self.loose(j, end)
                        i = end
                        break
                    if word is None:
                        word = []
                    word.append(text[j:k])
                    i = k
                    continue
                if word is None:
                    word = []
                if following == "'":
                    k = self.ansi(j + 2, end)
                    if k < 0:
                        self.loose(j, end)
                        i = end
                        break
                    if _QUEUE_BLANK.search(text, j + 2, k):
                        sentence = True
                    word.append(text[j + 2:k])
                    i = k + 1
                else:
                    word.append("$")
                    i = j + 1
            elif c == "`":
                k = self.ticks(j, end, depth)
                if word is None:
                    word = []
                    output(j, k)
                word.append(text[j + 1:k])
                i = k
            elif c == "#":
                if word is None:               # a comment, to the end of the line
                    k = text.find("\n", j, end)
                    i = k if k >= 0 else end
                else:
                    word.append("#")
                    i = j + 1
            elif c == ";":
                end_command(j + 1, j)
                end_pipe()
                i = j + 1
            elif c == "&":
                following = text[j + 1] if j + 1 < end else ""
                if following == ">":           # "&>" sends output to a file
                    redirected()
                    i = j + 2
                    while i < end and text[i] == ">":
                        i += 1
                else:
                    i = j + 2 if following == "&" else j + 1
                    end_command(i, j)
                    end_pipe()
            elif c == "|":
                following = text[j + 1] if j + 1 < end else ""
                if following == "|":
                    end_command(j + 2, j)
                    end_pipe()
                    i = j + 2
                else:
                    i = j + 2 if following == "&" else j + 1
                    end_command(i, j)
                    if not count and was_closed:
                        fed = True
                    piping = True
            elif c == "(":
                parens += 1
                end_command(j + 1, j)
                end_pipe()
                i = j + 1
            elif c == ")":
                if closer == ")" and not parens and not cases:
                    finish(j)
                    return j + 1
                if parens:
                    parens -= 1
                end_command(j + 1, j)
                end_pipe()
                closed = True
                i = j + 1
            elif c == "<":
                if text.startswith("<<<", j):  # a here-string: the next word is handed over
                    redirected()
                    command.here = True
                    i = j + 3
                elif text.startswith("<<", j):
                    redirected()
                    skip = False
                    i = j + 2
                    strip = i < end and text[i] == "-"
                    if strip:
                        i += 1
                    while i < end and text[i] in " \t":
                        i += 1
                    stop = _QUEUE_DELIMITER_END.search(text, i, end)
                    k = stop.start() if stop else end
                    raw = text[i:k]
                    delimiter = raw.replace("'", "").replace('"', "").replace("\\", "")
                    if delimiter:
                        if command.docs is None:
                            command.docs = []
                        pending.append((command, delimiter, strip, delimiter != raw))
                    i = k
                elif text.startswith("<(", j):
                    k = self.inner(j + 2, end, depth, ticked)
                    if word is None:
                        word = []
                    word.append(text[j + 2:k])
                    i = k
                else:
                    redirected()
                    i = j + 1
                    while i < end and text[i] in "&>":
                        i += 1
            else:                              # ">"
                if text.startswith(">(", j):
                    k = self.inner(j + 2, end, depth, ticked)
                    if self.reads(j + 2, k):   # output sent into something that runs it:
                        self.loose(at, k)      # as with a pipe, all before it is read
                    if word is None:
                        word = []
                    word.append(text[j + 2:k])
                    i = k
                else:
                    redirected()
                    i = j + 1
                    while i < end and text[i] in ">&|":
                        i += 1
        finish(i)
        return i


def _runs_queue_ready(command: str) -> bool:
    """True when ``command`` holds the ready command's words where something
    would run them: as the words of one simple command, inside ``$(...)`` or
    back quotes, or in text handed to something that runs it. The words inside
    a quoted sentence that nothing runs are a mention."""
    low = command.casefold()
    # Quote marks and backslashes are taken out for this first test, so that a
    # word written with a pair of empty quotes inside it is still seen.
    bare = low.replace("\\\n", "").replace("\\", "").replace("'", "").replace('"', "")
    if "murmurent" not in bare or "queue" not in bare or "ready" not in bare:
        return False
    try:
        _QueueReader(command).level(0, len(command), "", 0)
    except _QueueFound:
        return True
    except Exception:   # noqa: BLE001
        # Commands inside one another too deeply to follow, or a fault in the
        # reading. The hook must answer either way, and a call it does not
        # answer is refused, so the whole text is judged as text that runs.
        return _queue_loose(command)
    return False


def _holds_queue_marker(text: object) -> bool:
    """True when ``text`` holds the marker word followed by a colon, with
    nothing but blanks between them."""
    if not isinstance(text, str):
        return False
    low = text.casefold()
    size = len(low)
    at = low.find(_QUEUE_WORD)
    while at >= 0:
        after = at + len(_QUEUE_WORD)
        while after < size and low[after] in " \t":
            after += 1
        if after < size and low[after] == ":":
            return True
        at = low.find(_QUEUE_WORD, after)
    return False


class _QueueSearch:
    """A test with the ``search`` method of a pattern, so that the two names
    below read as they did when they were patterns."""

    def __init__(self, test: Any) -> None:
        self._test = test

    def search(self, text: object) -> bool | None:
        return True if isinstance(text, str) and self._test(text) else None


#: The ready command's words where something would run them.
_QUEUE_READY = _QueueSearch(_runs_queue_ready)
#: The start of a queue marker line.
_QUEUE_MARKER = _QueueSearch(_holds_queue_marker)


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
