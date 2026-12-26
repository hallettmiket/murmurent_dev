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
  quoted key, the one-line form in braces). A stamp line is filled by any
  value but nothing and an empty text; the value is judged by its kind and
  never turned into text or walked.
- ``Edit`` of a record that would leave it with such a value. The edit is
  tried on a copy of the record's text and the result is read the same way.
  An ``Edit`` that makes a new record is judged as a ``Write`` of it.
- A ``Write`` or ``Edit`` whose result names a stamp line and has a top part
  that cannot be read, nests too deep or is too large, or whose text would
  pass 1 MB at any step of the edit, or a call with more than 200 edits:
  the hook cannot tell what it would do. A top part that uses a YAML anchor
  or alias is refused with its own sentence. All of these are decided
  before the top part is loaded, so no text can make the hook slow.
- A ``Bash`` command that names a stamp line (or the end of one, ``_by:``)
  and writes a record: a redirect into it, ``sed -i``, ``tee``, ``cp``, an
  inline script and the like. More widely, a simple command in such a
  command line that names a record, or a pattern or folder that covers
  records, is refused unless its program is one of a short list that only
  read (``grep``, ``cat``, ``head``, ``diff``, a ``sed`` or ``awk`` that
  does not edit in place, ``git diff|log|show|grep|add|commit`` and the
  like) and its output does not go into a record. A pattern that can match
  no record is not one (``nb/*.ipynb``, ``../../tests/test_*.py``), and the
  script of a ``sed`` is not a file. The folder a command is in is followed
  from the session's own through ``cd`` and ``pushd``; after a ``cd`` that
  cannot be followed, a write is refused. Reading a record is not refused,
  and its output may go to any file that is not a record. A file named as a
  record with more after the name (``loop.md.new``) counts as the record.
- A ``Bash`` command that holds a word a sign-off could use (``approve``,
  ``accept``, ``_by`` and a few more) and is longer than 128,000 characters,
  or opens ``${`` inside ``${`` more than 16 deep. Such a command would have
  to be read to its end, and the time that takes grows with its length. It
  is refused unread, with its own sentence, which says to run the parts as
  separate commands. A command with none of those words is never read and
  never refused, whatever its length.
- A record is the same record through a symbolic link and in other letter
  case (``Loops/x/Loop.md``).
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
variable, the words given to a script apart from the code that runs them, a
program that is not on the hook's lists handed the command as a string, a
signed text written to another file and copied onto a record by a second
command, or a command written so that its words are not there to read, gets
past it. What stands against that is ``murmurent loop check``, the history
of each record, and a person reading them. Who signed is whoever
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
# words: each word is asked about a bounded number of times, and a folder is
# kept as a list of its parts and never joined to a word as text. Each regular
# expression left here is one class of characters, repeated or not, which
# cannot backtrack. So the time taken grows with the length of the command
# and no faster, and two limits keep that time short: a command past
# ``_LOOP_COMMAND_LIMIT`` characters is refused unread, and so is one that
# nests ``${`` deeper than ``_LOOP_BRACE_LIMIT``. A record that is written or
# edited is read with the reader murmurent itself uses for records, and
# judged by what that reader finds in it.

import datetime as _datetime  # noqa: E402
import os as _os  # noqa: E402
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
LOOP_ALIAS_WHY = ("the top part of this record under loops/ (between the two `---` lines) "
                  "uses a YAML anchor or alias (`&name`, `*name`). A loop's record does not "
                  "use them: a value written that way can stand for a sign-off line without "
                  "showing it. Write each value out in full. For the rest: " + LOOP_WHY)
LOOP_LONG_WHY = ("this command is longer than {limit:,} characters and holds a word that a "
                 "sign-off in a lab-in-the-loop project could use, so the hook would have to "
                 "read it to its end, and it is too long for the hook to read in time. Run "
                 "its parts as separate commands, and put a long text into a file with the "
                 "Write tool")
LOOP_DEEP_WHY = ("this command opens `${{` inside `${{` more than {limit} deep and holds a word "
                 "that a sign-off in a lab-in-the-loop project could use. The hook does not "
                 "read a command nested that deep. Write it without the nesting, or run its "
                 "parts as separate commands")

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
#: How deep the top part of a record may nest (lists in lists, by brackets or
#: by indentation) before it is handed to the YAML reader, which goes one
#: step deeper into itself for each level. A record nests two or three deep.
_LOOP_DEPTH_LIMIT = 20
#: ... and the same two things counted from the text alone, before anything
#: reads it: brackets left open, and blanks at the start of a line.
_LOOP_BRACKET_LIMIT = 100
_LOOP_INDENT_LIMIT = 200
#: A command longer than this that holds one of the hint words is refused
#: unread: the time the reader takes grows with the length, and the hook has
#: a few seconds. A command with no hint word is never read, whatever its
#: length.
_LOOP_COMMAND_LIMIT = 128_000
#: How deep ``${`` may open inside ``${`` in a command. Each level is copied
#: into the one around it, so the depth is bounded to keep the reading in
#: step with the length.
_LOOP_BRACE_LIMIT = 16
#: The most edits one MultiEdit call may make to a record.
_LOOP_EDIT_LIMIT = 200
#: How many words of one command may be looked up on the disk (to follow a
#: link, or to tell a folder from a file).
_LOOP_DISK_LIMIT = 64
#: How many folders a command is followed into through ``cd``.
_LOOP_FOLDER_LIMIT = 12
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
_PLAIN_COMMAND = re.compile(r"""[^'"\\$`<>()\n#}]+""")
_PLAIN_ANSI = re.compile(r"""[^'\\]+""")
_HERE_PLAIN = re.compile(r"""[^\s;&|()<>'"\\]+""")
_PLAIN_QUOTED = re.compile(r"""[^"\\$`]+""")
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
_SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish", "tcsh", "csh", "ash", "mksh")
#: Names a shell reads its own input under.
_OWN_INPUT = ("-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0")
#: Programs that run a string they are handed as a command.
_HANDS_OVER = ("eval", "ssh", "tmux", "screen", "expect", "script", "xargs", "su", "parallel",
               "watch", "sbatch", "srun", "salloc", "at", "batch", "sg", "flock", "runuser",
               "nix-shell", "nix", "trap")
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
#: Words that come before the program of a simple command and are not it.
_BEFORE_PROGRAM = frozenset((
    "if", "then", "elif", "else", "do", "while", "until", "!", "{", "time", "command", "exec",
    "builtin", "nohup", "sudo", "doas", "env", "nice", "stdbuf", "timeout", "setsid", "uv"))
#: Programs that only read what they are given. A simple command that names a
#: loop's record, in a command line that names a stamp key, must be one of
#: these (or a ``sed``, ``awk``, ``find``, ``git`` or copy that only reads).
_READERS = frozenset((
    "grep", "egrep", "fgrep", "rg", "ag", "ack", "cat", "bat", "head", "tail", "less", "more",
    "wc", "diff", "cmp", "colordiff", "ls", "stat", "file", "tree", "du", "md5sum", "sha256sum",
    "sort", "uniq", "cut", "nl", "column", "jq", "echo", "printf", "test", "[", "[[", "true",
    "false", ":", "cd", "pushd", "popd", "for", "case", "select", "basename", "dirname",
    "realpath", "readlink", "xxd", "od", "strings", "rm", "mkdir", "murmurent"))
#: What ``git`` does to a file it is given that does not write new text into
#: it from this command line.
_GIT_READS = frozenset((
    "diff", "log", "show", "grep", "status", "blame", "ls-files", "cat-file", "add", "commit",
    "mv", "rm", "restore", "checkout", "reset", "push", "fetch"))
_FIND_ACTS = frozenset(("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf",
                        "-fls", "-fprint0"))
_WRITE_MODES = tuple(q + mode + q for q in "'\"" for mode in (
    "w", "a", "x", "wb", "ab", "xb", "wt", "at", "w+", "a+", "r+", "rb+", "r+b", "wb+", "w+b"))


class _TooDeep(Exception):
    """A command nests ``${`` deeper than the reader follows."""


class _Frame:
    """One level of a command being read: the command itself, a ``$( )`` or
    backtick substitution, or a double-quoted string."""

    __slots__ = ("kind", "chunks", "depth", "sums", "test")

    def __init__(self, kind: str, sums: bool = False) -> None:
        self.kind = kind
        self.chunks: list[str] = []
        self.depth = 0
        self.sums = sums   # a ``$(( ))``: a ``<<`` inside it shifts a number
        self.test = False  # inside ``[[ ... ]]``, on this line


def _here_word(command: str, j: int) -> tuple[str, int]:
    """The word that ends a here-document, read from ``j``, and the place
    after it. A quoted word may hold a space (``<<'E OF'``)."""
    pieces: list[str] = []
    n = len(command)
    while j < n:
        plain = _HERE_PLAIN.match(command, j)
        if plain:
            pieces.append(plain.group())
            j = plain.end()
            continue
        c = command[j]
        if c in "'\"":
            close = command.find(c, j + 1)
            stop = command.find("\n", j + 1)
            if close == -1 or (stop != -1 and stop < close):
                break
            pieces.append(command[j + 1:close])
            j = close + 1
        elif c == "\\" and command[j + 1:j + 2] not in ("", "\n"):
            pieces.append(command[j + 1])
            j += 2
        else:
            break
    return "".join(pieces), j


def _test_opens(frame: _Frame, text: str) -> None:
    """Note whether a ``[[`` that begins a command is open at the end of
    ``text``. Inside one, ``|`` and ``(`` do not end a word, so a ``#`` after
    them is not a comment."""
    opens, closes = text.rfind("[[ "), text.rfind("]]")
    if opens == -1 and closes == -1:
        return
    if opens > closes:
        before = text[:opens].rstrip(" \t")
        if not before and frame.chunks:
            before = frame.chunks[-1][-24:].rstrip(" \t")
        last = before[-24:].split()[-1:] if before else []
        if not before or before[-1] in ";&|(\n" or (last and last[0] in _BEFORE_PROGRAM):
            frame.test = True
    else:
        frame.test = False


def _here_start(command: str, i: int, pending: list[tuple[str, bool, bool]]) -> int:
    """Read the ``<<`` at ``i`` and the word that ends its text; the place
    after them."""
    j = i + 2
    strip = command[j:j + 1] == "-"
    if strip:
        j += 1
    while command[j:j + 1] in (" ", "\t"):
        j += 1
    end, after = _here_word(command, j)
    if after == j:
        return j
    before = _COMMAND_BREAK.split(command[max(0, i - 300):i])[-1].split()
    while before and "=" in before[0] and not before[0].startswith("-"):
        before = before[1:]
    first = before[0].rsplit("/", 1)[-1].lower() if before else ""
    pending.append((end, strip, first in _HERE_DATA))
    return after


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
    character is looked at once. The one thing copied more than once is the
    inside of a ``${ }``, into the level around it, so ``${`` inside ``${`` is
    followed ``_LOOP_BRACE_LIMIT`` deep and no deeper (``_TooDeep`` is raised
    past that). With that bound the time and the memory taken grow with the
    length and no faster.
    """
    run: list[str] = []
    braces = 0   # how many ``${`` are open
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
            text = plain.group()
            if "[[" in text or "]]" in text:
                _test_opens(frame, text)
            frame.chunks.append(text)
            i = plain.end()
            continue
        c = command[i]
        if c == "}":
            if frame.kind == "brace":
                # The end of a ``${ }``: one word, whatever stands in it.
                # It is also read as a command: a newer shell runs ``${ cmd; }``.
                stack.pop()
                braces -= 1
                inner = "".join(frame.chunks)
                run.append(inner)
                stack[-1].chunks.append(("${" + inner + "}").translate(_INERT_TABLE))
            else:
                frame.chunks.append("}")
            i += 1
        elif c == "'":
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
            if frame.kind == "brace" or (frame.test and i and command[i - 1] in "|(&<>;"):
                frame.chunks.append("#")   # inside ``${ }`` or a ``[[ ]]`` pattern
                i += 1
            elif i != escaped_to and (i == 0 or command[i - 1] in _WORD_STARTS):
                stop = command.find("\n", i)   # a comment: to the end of the line
                i = n if stop == -1 else stop
            else:
                frame.chunks.append("#")
                i += 1
        elif c == "$":
            following = command[i + 1:i + 2]
            if following == "(":
                stack.append(_Frame("sub", command[i + 2:i + 3] == "("))
                i += 2
            elif following == "{":
                braces += 1
                if braces > _LOOP_BRACE_LIMIT:
                    raise _TooDeep
                stack.append(_Frame("brace"))
                i += 2
            elif following == '"':
                i += 1   # ``$"..."`` is a double-quoted string
            elif following == "'":
                # ``$'...'``: a backslash keeps the next character, an
                # apostrophe included.
                pieces: list[str] = []
                j = i + 2
                while j < n and command[j] != "'":
                    run_of = _PLAIN_ANSI.match(command, j)
                    if run_of:
                        pieces.append(run_of.group())
                        j = run_of.end()
                    else:   # a backslash
                        pieces.append(command[j + 1:j + 2])
                        j += 2
                text = "".join(pieces)
                if j >= n or _HAS_SPACE.search(text):
                    said.append(text)
                    frame.chunks.append(_SENTENCE)
                else:
                    frame.chunks.append(text.translate(_INERT_TABLE))
                i = min(n, j + 1)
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
            frame.test = False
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


def _is_program(word: str) -> bool:
    """True when a word of a command is murmurent itself: its name, a path
    that ends in it, or ``-m`` joined to the module. An option or a
    ``NAME=value`` that ends in the name (``--cov=src/murmurent``) is not."""
    if word.startswith("-"):
        return word.lower() in ("-mmurmurent", "-mmurmurent.cli")
    return _base(word) in ("murmurent", "murmurent.cli") and not _is_assignment(word)


def _signs(words: list[str]) -> bool:
    """True when the words of one simple command run a command that signs:
    the program, then ``loop``, then the verb, in that order, with nothing
    between them but options and ``NAME=value``. The words are walked once,
    remembering how far along that order they have come."""
    seen = 0   # 0 nothing yet, 1 the program, 2 then ``loop``, 3 then ``memo``
    for word in words:
        if _is_program(word):
            seen = 1
        elif not seen or word.startswith("-") or _is_assignment(word):
            continue
        else:
            low = word.lower()
            if seen == 1:
                seen = 2 if low == "loop" else 0
            elif seen == 2:
                if low in ("approve", "decide"):
                    return True
                seen = 3 if low == "memo" else 0
            else:
                if low == "accept":
                    return True
                seen = 0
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
    for start in ("ipython", "python", "pypy"):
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
        if base in ("source", ".") and words[i + 1:i + 2] == ["<"]:
            return True   # ``source <(...)``: what the other command prints is run
        if base not in _TAKE_A_STRING:
            continue
        rest = words[i + 1:i + 40]
        if base in _SHELLS:
            if any(_flag_has(w, "c") or _flag_has(w, "s") for w in rest):
                return True
            named = [w for w in rest if not w.startswith("-") or w == "-"]
            if not named or named[0] in ("<", "<<", "<<<", _SENTENCE) or named[0] in _OWN_INPUT:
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
    """True when the parts of a path are a loop's record. Folder and file
    names are compared without regard to letter case: on a disk that ignores
    case ``Loops/x/Loop.md`` is the record itself."""
    return _record_low([part.lower() for part in parts])


def _record_low(low: list[str]) -> bool:
    """``_record_parts`` for parts that are already in lower case."""
    if len(low) < 3 or "loops" not in low[:-2]:
        return False
    return low[-1] in _LOOP_RECORD_NAMES or (
        low[-1].endswith(".md") and low[-2] in _LOOP_RECORD_FOLDERS)


def _joined(base: list[str], more: list[str]) -> list[str]:
    """The parts of a path that starts in ``base`` and goes on with ``more``.
    Lists of parts, never one long text: a folder's name may be long, and a
    command may hold many words to try against it."""
    out = list(base)
    for part in more:
        if part == "..":
            if out:
                out.pop()
        elif part not in ("", "."):
            out.append(part)
    return out


def _resolved(path: str, cwd: str = "") -> str:
    """Where ``path`` leads once every link in it is followed, or "" when
    that cannot be told. Only asks the disk about the path's own folders."""
    try:
        if not path or len(path) > 4096 or "\x00" in path:
            return ""
        return _os.path.realpath(_os.path.join(cwd or ".", path))
    except (OSError, ValueError, RuntimeError):
        return ""


def _is_loop_record(path: str, cwd: str = "") -> bool:
    """True for a loop's record: ``loop.md``, ``design.md``, ``decision.md``
    or ``analysis.md``, or a ``.md`` in ``memos/`` or ``returns/``, below a
    ``loops/<name>/`` folder. The path is judged as it is written and as it
    leads once links are followed, so a link to a record is the record."""
    if _record_parts(_path_parts(path, cwd)):
        return True
    led = _resolved(str(path or ""), cwd)
    return bool(led) and _record_parts(_path_parts(led))


class _Where:
    """The folders a command line may be in as it runs: the one the session
    is in, and one more for each ``cd`` or ``pushd`` it makes. A file named
    without a folder is judged against each of them. ``lost`` is set when a
    ``cd`` cannot be followed (a variable, a substitution, too many).

    ``budget`` is how many more times the disk may be asked, in a list of one
    number so that two of these made for one command share it."""

    __slots__ = ("folders", "low", "lost", "budget", "inside", "rooted")

    def __init__(self, cwd: str, budget: list[int] | None = None) -> None:
        self.folders: list[list[str]] = []
        self.low: list[list[str]] = []      # the same folders, in lower case
        self.lost = False
        self.budget = budget if budget is not None else [_LOOP_DISK_LIMIT]
        self.inside = False
        self.rooted = cwd.startswith("/")   # else a file's place on the disk is not known
        self._add(_path_parts(cwd))
        led = _resolved(cwd) if cwd else ""
        if led:
            self._add(_path_parts(led))

    def _add(self, parts: list[str]) -> None:
        if parts in self.folders:
            return
        if len(self.folders) >= _LOOP_FOLDER_LIMIT or len(parts) > 64:
            self.lost = True
            return
        self.folders.append(parts)
        self.low.append([part.lower() for part in parts])
        if "loops" in self.low[-1]:
            self.inside = True

    def move(self, words: list[str]) -> None:
        """Follow a ``cd`` or ``pushd``, given the words after it."""
        named = [w for w in words if not w.startswith("-") or w == "-"]
        target = named[0] if named else "~"
        if target == "-" or len(target) > 4096 or any(c in target for c in ("$", "`", _SENTENCE)):
            self.lost = True
            return
        # From the latest folder, and from the first: a ``cd`` inside
        # brackets, or a ``popd``, leaves the command where it started.
        more = _path_parts(target)
        for base in (self.folders[-1], self.folders[0]):
            self._add(more if target.startswith(("/", "~")) else _joined(
                base, target.replace("\\", "/").split("/")))

    def _on_disk(self, parts: list[str]) -> list[str] | None:
        """Where the path with these parts leads on the disk, when it is
        there and leads somewhere else; a bounded number of times a command."""
        if self.budget[0] <= 0:
            return None
        self.budget[0] -= 1
        try:
            path = "/" + "/".join(parts)
            if len(path) > 4096 or "\x00" in path or not _os.path.lexists(path):
                return None
            led = _os.path.realpath(path)
        except (OSError, ValueError, RuntimeError):
            return None
        return _path_parts(led) if led != path else None

    def covers(self, word: str, strict: bool = False) -> bool:
        """True when ``word``, in a command, names a loop's record, a pattern
        that could match one, or a folder that holds them. ``strict``: the
        word is handed to a program that runs code, so a pattern below a
        ``loops`` folder counts whatever it ends in."""
        if "=" in word and self._covers(word.partition("=")[2], strict):   # --file=PATH, of=PATH
            return True
        return not word.startswith("-") and self._covers(word, strict)

    def _pattern(self, low: str, strict: bool) -> bool:
        """A word with ``*``, ``?``, ``[`` or ``{`` in it. It cannot match a
        record when what stands after its last such character is the end of
        another kind of file's name (``nb/*.ipynb``, ``test_*.py``), or when
        it leads out of every ``loops`` folder (``../../tests/*``)."""
        more = low.replace("\\", "/").split("/")
        if not strict and not low.endswith("/"):
            last = more[-1]
            ending = last[max(last.rfind(char) for char in "*?[]{}") + 1:]
            if "." in ending and not ending.endswith(".md"):
                return False
        if low.startswith(("/", "~")):
            return "loops" in _joined([], more)
        return any("loops" in _joined(base, more) for base in self.low)

    def _covers(self, word: str, strict: bool = False) -> bool:
        if not word or len(word) > 4096 or any(
                c in word for c in ("$", "`", _SENTENCE, _REDIRECT)):
            return False
        low = word.lower()
        if any(char in low for char in _GLOB):
            return self._pattern(low, strict)
        last = low.rstrip("/").rsplit("/", 1)[-1]
        bare = "/" not in word and last not in (".", "..")
        folder_like = low.endswith("/") or last in (".", "..") or "." not in last
        absolute = word.startswith(("/", "~"))
        on_disk = not word.startswith("~") and (self.rooted or word.startswith("/"))
        more = low.replace("\\", "/").split("/")
        # In its text: a record or a folder of them. Only a word that could
        # be one, in a command that is in or names a ``loops`` folder, is
        # tried against the folders.
        in_text = (last.endswith(".md") or (folder_like and not bare)) and (
            self.inside or "loops" in more)
        if not in_text and not (on_disk and self.budget[0] > 0):
            return False
        for n, base in enumerate([[]] if absolute else self.low):
            parts = _joined(base, more)
            under = "loops" in parts
            if in_text:
                if _record_low(parts):
                    return True
                if under and folder_like and not bare:
                    return True
            if not on_disk or self.budget[0] <= 0:
                continue
            # The disk is asked about the path as it is written, not lowered.
            real = _path_parts(word) if absolute else _joined(
                self.folders[n], word.replace("\\", "/").split("/"))
            led = self._on_disk(real)
            if led:   # a link: judged by where it leads
                if _record_parts(led) or (
                        "loops" in (part.lower() for part in led) and "." not in led[-1]):
                    return True
            elif under and folder_like:
                try:   # a bare word under loops/: a folder only if the disk says so
                    if _os.path.isdir("/" + "/".join(real)):
                        return True
                except (OSError, ValueError):
                    pass
        return False


def _program(words: list[str]) -> tuple[str, int]:
    """The program of a simple command and where it stands: the first word
    that is not a shell keyword, a wrapper such as ``sudo`` or ``timeout 5``,
    an option or a ``NAME=value``."""
    after_wrapper, previous = False, ""
    for i, word in enumerate(words[:16]):
        low = word.lower()
        if low in _BEFORE_PROGRAM or (low == "run" and previous == "uv"):
            after_wrapper = True
        elif _is_assignment(word) or (after_wrapper and (
                word.startswith("-") or word.replace(".", "").isdigit())):
            continue
        else:
            return _base(word), i
        previous = low
    return "", len(words)


def _only_reads(base: str, rest: list[str], where: _Where) -> bool:
    """True when the program of a simple command, with these words after it,
    only reads the files it is given."""
    if base in _READERS:
        return True
    if base == "sed":
        return not any(w.startswith("--in-place") or _flag_has(w, "i") for w in rest)
    if base in ("awk", "gawk", "mawk"):
        return not any(w in ("-i", "inplace") for w in rest)
    if base == "find":
        return _FIND_ACTS.isdisjoint(rest)
    if base == "git":
        return _git_verb(rest) in _GIT_READS
    if base in _COPIERS or base == "scp":
        named = [w for w in rest if not w.startswith("-") and w != _REDIRECT]
        return not (named and where.covers(named[-1]))
    if _is_python(base) or base == "rscript":
        # A script saved to a file and run: what it does is not in the
        # command's text, whatever it is handed, and the hook does not read
        # it (a stated limit). Code given inline is read, and is not this.
        named = [w for w in rest[:12] if not w.startswith("-")]
        inline = any(_flag_has(w, "c") or w in ("-e", "-m") or w.startswith("-m")
                     for w in rest[:12])
        return not inline and bool(named) and named[0].lower().endswith((".py", ".r"))
    return False


def _git_verb(rest: list[str]) -> str:
    """What ``git`` is asked to do: the first word after its own options
    (``-C <folder>``, ``-c <setting>`` and the like)."""
    skip = False
    for word in rest[:12]:
        if skip:
            skip = False
        elif word in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            skip = True
        elif not word.startswith("-"):
            return word.lower()
    return ""


def _runs_code(base: str) -> bool:
    """True for a program that runs code it is handed: a shell, Python,
    another interpreter, ``xargs``, ``ssh`` and the like."""
    return base in _TAKE_A_STRING or base in _HANDS_OVER or _is_python(base)


def _sed_files(rest: list[str]) -> list[str]:
    """The words after ``sed`` that are files, and not its script: the script
    is what follows ``-e`` or ``-f`` (the next word, or the rest of the same
    word), or else the first word that is not an option. A script such as
    ``s/a/b/`` ends in a slash and is not a folder."""
    out: list[str] = []
    skip, script = False, False
    for word in rest:
        if skip:
            skip = False
        elif word in ("--expression", "--file"):
            skip = script = True
        elif word.startswith(("--expression=", "--file=")):
            script = True
        elif word.startswith("-") and not word.startswith("--") and len(word) > 1:
            # One-letter options run together. ``i`` takes the rest as a
            # suffix; ``e`` and ``f`` take the rest, or the next word.
            for k, char in enumerate(word[1:], 1):
                if char == "i":
                    out.append(word)
                    break
                if char in "ef":
                    script = True
                    skip = k == len(word) - 1
                    break
            else:
                out.append(word)
        elif word.startswith("-") or word == _REDIRECT:
            out.append(word)
        elif not script:
            script = True
        else:
            out.append(word)
    return out


def _names_and_writes(commands: list[list[str]], said: list[str], handed: list[str],
                      cwd: str, named: bool) -> bool:
    """In a command line that names a stamp key: True when it looks like it
    writes a loop's record. Two rules, and either is enough.

    The first, for a command line that names a record (``named``): a redirect,
    ``tee``, a copy, ``dd`` or an editor whose target may be a record. The
    target is judged against every folder the command line goes into,
    wherever in the line the ``cd`` stands. The second, for any command line:
    a simple command that names a record, or a pattern or folder that covers
    records, and whose program is not one that only reads, or whose output
    goes into a record. There the folder each command runs in is followed in
    order through ``cd`` and ``pushd`` from the session's own; after a ``cd``
    that cannot be followed, anything that looks like a write is refused.

    Output sent to a file that is not a record is not a write of one, unless
    the file is named as a record with more after its name (``loop.md.new``)."""
    budget = [_LOOP_DISK_LIMIT]
    where = _Where(cwd, budget)
    said_writes = any(">" in text or "system" in text for text in said)
    may_be = None
    if named:
        # Every folder the line goes into, and the folders it only names as
        # the old rule read them, for a line that cannot be followed.
        everywhere = _Where(cwd, budget)
        literal = everywhere.inside
        for words in commands:
            base, at = _program(words)
            if base in ("cd", "pushd"):
                everywhere.move(words[at + 1:])
            if len(words) > 1 and words[0] in ("cd", "pushd") \
                    and "loops" in words[1].lower().split("/"):
                literal = True
        if everywhere.lost:
            def may_be(word: str) -> bool:
                return _under_loops(word, literal)
        else:
            def may_be(word: str) -> bool:
                if not word or _SENTENCE in word or "$" in word or everywhere.covers(word):
                    return True
                # A record's name with more after it (``loop.md.new``) stands
                # beside the record, one ``mv`` from it: judged as the record.
                cut = word.lower().rfind(".md")
                return cut != -1 and "/" not in word[cut:] and len(word) > cut + 3 \
                    and everywhere.covers(word[:cut + 3])
    for words in commands:
        base, at = _program(words)
        rest = words[at + 1:]
        if may_be is not None and _writes_record(words, said_writes, may_be):
            return True
        if base in ("cd", "pushd"):
            where.move(rest)
            continue
        if where.lost and _writes_record(words, said_writes, _may_be_inside):
            return True
        targets = [rest[i + 1] for i, w in enumerate(rest[:-1]) if w == _REDIRECT]
        if any(not w.startswith(_DUPLICATE) and where.covers(w) for w in targets):
            return True
        if not _only_reads(base, rest, where):
            strict = _runs_code(base)
            given = _sed_files(rest) if base == "sed" else rest
            if any(where.covers(w, strict) for w in given):
                return True
    return (named or where.lost) and any(_text_writes(text) for text in handed)


def _names_record(text: str, cwd: str) -> bool:
    """True when a command names a loop's record: a ``loops`` folder, in the
    command or as the folder the session is in, and the name of a record (or
    a pattern that could match one)."""
    here = [part.lower() for part in _path_parts(cwd)]
    in_loops = "loops" in here
    in_folder = any(part in _LOOP_RECORD_FOLDERS for part in here)
    named = False
    for token in _TOKEN_SPLIT.split(text):
        if "/" not in token and "." not in token and token.lower() != "loops":
            continue   # neither a path nor a file's name
        parts = token.lower().split("/")
        if "loops" in parts:
            in_loops = True
        last = parts[-1]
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
    if "loops" in word.lower().split("/"):
        return True
    return inside and not word.startswith(("/", "~"))


def _may_be_inside(word: str) -> bool:
    """``_under_loops`` for a command that went into a folder nobody can
    name: any place not given from the top of the disk may be a record."""
    return _under_loops(word, True)


def _writes_record(words: list[str], said_writes: bool, may_be: Any) -> bool:
    """True when one simple command, in a command that names a record and a
    stamp key, looks like it writes a record. ``may_be(word)`` says whether a
    place it writes to may be a record; ``said_writes``, whether a quoted
    sentence of the command line holds ``>`` or ``system`` (an ``awk``
    program that writes). A redirect to a file that is no record,
    ``2>/dev/null``, ``2>&1``, ``grep``, a plain ``awk`` and a copy out of the
    folder are reads. Each word is looked at once, with a bounded number of
    the words after it."""
    # A word within 39 of a ``tee`` or a ``dd`` before it is one it may write
    # to. Kept as "up to which word", so that each word is asked about once
    # however many ``tee`` stand before it.
    tee_to = dd_to = -1
    for i, word in enumerate(words):
        if i <= tee_to and not word.startswith("-") and may_be(word):
            return True
        if i <= dd_to and word.startswith("of=") and may_be(word[3:]):
            return True
        base = _base(word)
        if word != _REDIRECT and base not in _MAY_WRITE:
            continue
        rest = words[i + 1:i + 40]
        if word == _REDIRECT:
            where = rest[0] if rest else ""
            if not where.startswith(_DUPLICATE) and where != "/dev/null" and may_be(where):
                return True
        elif base == "tee":
            tee_to = i + 39
        elif base in _COPIERS:
            named = []
            for w in rest:
                if w == _REDIRECT:
                    break
                if not w.startswith("-"):
                    named.append(w)
            if named and may_be(named[-1]):
                return True
        elif base == "dd":
            dd_to = i + 39
        elif base in _EDITORS:
            return True
        elif base in ("sed", "perl"):
            if any(w.startswith("--in-place") or _flag_has(w, "i") for w in rest):
                return True
        elif base in ("awk", "gawk", "mawk"):
            if said_writes or any(w in ("-i", "inplace") for w in rest):
                return True
        elif base == "git":
            # ``git stash pop`` puts back what the work tree held before; like
            # ``git checkout`` and ``git restore`` it writes no text that is
            # in this command line.
            if _git_verb(rest) in ("apply", "am"):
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


def _loop_command_state(command: str, cwd: str = "") -> str:
    """What a shell command would do to a loop's signatures: ``signs`` when
    it runs a signing command, hands one to something that runs it, calls the
    code behind one from an inline script, or writes a stamp line into a
    record; ``long`` or ``deep`` when it holds a hint word and is too long or
    nests too deep to be read in time; else ""."""
    joined = command.replace("\\\n", "")
    lowered = joined.lower()
    bare = lowered.replace('"', "").replace("'", "")
    if not any(hint in bare for hint in _LOOP_HINTS):
        return ""
    if len(command) > _LOOP_COMMAND_LIMIT:
        return "long"
    try:
        run, said, fed = _read_shell(command)
    except _TooDeep:
        return "deep"
    commands = [words for text in run for part in _COMMAND_SPLIT.split(text)
                if (words := part.split())]
    if any(_signs(words) for words in commands):
        return "signs"
    handed = fed + said if any(_hands_over(words) for words in commands) else fed
    if any(_names_signing(text) for text in handed):
        return "signs"
    if any(_runs_python(words) for words in commands):
        if _LOOP_SIGN_CODE.search(bare) or \
                ("loop_return" in bare and _LOOP_ACCEPT_CODE.search(bare)) or \
                ("loop_ops" in bare and _LOOP_STAMP_CODE.search(bare)):
            return "signs"
    if not _names_stamp_key(lowered):
        return ""
    named = _names_record(joined, cwd)
    return "signs" if _names_and_writes(commands, said, handed, cwd, named) else ""


def _loop_command_signs(command: str, cwd: str = "") -> bool:
    """True when a shell command would be refused by this block."""
    return bool(_loop_command_state(command, cwd))


class _Unlike:
    """A stamp value that is not text, a number or a date. It is never
    looked into, and it is equal to nothing, itself included."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return False

    def __ne__(self, other: object) -> bool:
        return True

    __hash__ = None  # type: ignore[assignment]


def _stamp_mark(value: Any) -> Any:
    """None for a stamp line that is empty (nothing, or an empty text), else
    something to compare it by. Decided by the value's kind and length only:
    the value is never turned into text and never walked, because a small
    text can stand for an enormous value."""
    if value is None:
        return None
    if isinstance(value, str):
        return value if value.strip() else None
    if isinstance(value, (bool, int, float, _datetime.date)):
        return (type(value).__name__, value)
    return _Unlike()


def _front_shape(front: str) -> str:
    """Whether the top part of a record may be handed to the YAML reader:
    ``ok``, ``aliases`` (it uses an anchor or an alias) or ``unreadable``
    (it is too large, nests too deep, or cannot be cut into YAML's own
    words). Nothing is built from the text here; it is only cut into words,
    so the time taken grows with its length and no faster."""
    if len(front) > _LOOP_FRONT_LIMIT:
        return "unreadable"
    opened = 0
    for char in front:
        if char in "[{":
            opened += 1
            if opened > _LOOP_BRACKET_LIMIT:
                return "unreadable"
        elif char in "]}" and opened:
            opened -= 1
    for line in front.split("\n"):
        if len(line) - len(line.lstrip(" \t")) > _LOOP_INDENT_LIMIT:
            return "unreadable"
    import yaml
    from yaml import tokens as kinds
    deeper = (kinds.BlockMappingStartToken, kinds.BlockSequenceStartToken,
              kinds.FlowMappingStartToken, kinds.FlowSequenceStartToken)
    shallower = (kinds.BlockEndToken, kinds.FlowMappingEndToken, kinds.FlowSequenceEndToken)
    depth = 0
    for token in yaml.scan(front, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
        if isinstance(token, (kinds.AnchorToken, kinds.AliasToken)):
            return "aliases"
        if isinstance(token, deeper):
            depth += 1
            if depth > _LOOP_DEPTH_LIMIT:
                return "unreadable"
        elif isinstance(token, shallower):
            depth -= 1
    return "ok"


def _loop_stamps(text: str) -> tuple[dict[str, Any], str]:
    """The filled-in stamp lines of a record's text, as murmurent's own
    reader of records finds them, and how the reading went: ``read``,
    ``none`` (the text has no top part between ``---`` lines, so murmurent
    reads no stamp from it), ``aliases`` (the top part uses a YAML anchor or
    alias, which a record does not) or ``unreadable``.

    The top part is loaded only after ``_front_shape`` has bounded it: by
    size, by depth and by the absence of aliases. That bounds the load
    whatever the text says."""
    try:
        from ..core.frontmatter import parse_text, split_frontmatter
        if text.startswith("\ufeff"):
            text = text[1:]
        front, _ = split_frontmatter(text)
        if front is None:
            return {}, "none"
        shape = _front_shape(front)
        if shape != "ok":
            return {}, shape
        meta = parse_text(text).meta
        found: dict[str, Any] = {}
        if isinstance(meta, dict):
            for key in _LOOP_STAMP_KEYS:
                mark = _stamp_mark(meta.get(key))
                if mark is not None:
                    found[key] = mark
        return found, "read"
    except (Exception, RecursionError, MemoryError):  # noqa: BLE001 - whatever cannot be read
        return {}, "unreadable"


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


def _loop_text_signs(after: str, had: dict[str, Any]) -> str:
    """``signs`` when a record's text holds a stamp value that ``had`` does
    not, ``unreadable`` when that cannot be told and the text names a stamp
    key, ``aliases`` when its top part uses a YAML anchor or alias, else ""."""
    stamps, state = ({}, "unreadable") if len(after) > _LOOP_TEXT_LIMIT else _loop_stamps(after)
    if state == "aliases":
        return state
    if state == "unreadable":
        return "unreadable" if "approved" in after.lower() else ""
    for key, value in stamps.items():
        if key not in had or value != had[key]:
            return "signs"
    return ""


def _loop_write_signs(args: dict[str, Any], path: str, cwd: str) -> str:
    content = str(args.get("content") or "")
    before, _ = _loop_record_text(path, cwd)
    return _loop_text_signs(content, _loop_stamps(before)[0] if before is not None else {})


def _loop_edit_signs(tool: str, args: dict[str, Any], path: str, cwd: str) -> str:
    """Whether an edit would sign a record. Where the record can be read the
    edit is made on a copy of its text, and the stamps murmurent would read
    before and after are compared: any spelling YAML accepts is seen, and so
    is a new text that is only the end of a line (``_by: '@lead'``). Where it
    cannot be read, each new text is judged alone, line by line. Where there
    is no record and the edit makes one, its text is judged as a Write."""
    listed = args.get("edits")
    edits = [args] if tool == "Edit" else \
        [e for e in listed if isinstance(e, dict)] if isinstance(listed, list) else []
    changes = [(str(e.get("old_string") or ""), str(e.get("new_string") or ""),
                bool(e.get("replace_all"))) for e in edits]
    new = [text for _, text, _ in changes] + [str(args.get("new_source") or "")]
    if len(edits) > _LOOP_EDIT_LIMIT:
        return "unreadable"
    before, large = (None, False) if tool == "NotebookEdit" or not changes \
        else _loop_record_text(path, cwd)
    if large or any(len(text) > _LOOP_TEXT_LIMIT for text in new):
        return "unreadable" if any("approved" in text.lower() for text in new) else ""
    had: dict[str, Any] = {}
    state = "read"
    if before is None and tool != "NotebookEdit" and changes and not changes[0][0]:
        # No record there and nothing to replace: the edit makes the file.
        # Its new text is the whole record, judged as a Write of it, after
        # any further edits of the same call.
        before, changes = changes[0][1], changes[1:]
    elif before is not None:
        had, state = _loop_stamps(before)
    if before is not None:
        after = before
        for old, text, every in changes:
            if not old or old not in after:
                break
            # The size the text would have, worked out before it is made.
            times = after.count(old) if every else 1
            if len(after) + times * (len(text) - len(old)) > _LOOP_TEXT_LIMIT:
                return "unreadable"
            after = after.replace(old, text) if every else after.replace(old, text, 1)
        else:
            if state in ("read", "none"):
                return _loop_text_signs(after, had)
    return "signs" if any(_piece_fills(text, True) for text in new) else ""


def _evaluate_loop(tool: str, args: dict[str, Any], cwd: str = "") -> dict[str, Any] | None:
    """A refusal for a tool call that would sign a loop's record, else None."""
    signs = ""
    try:
        if tool == "Write":
            path = str(args.get("file_path") or "")
            if _is_loop_record(path, cwd):
                signs = _loop_write_signs(args, path, cwd)
        elif tool in ("Edit", "MultiEdit", "NotebookEdit"):
            path = str(args.get("file_path") or args.get("notebook_path") or "")
            if _is_loop_record(path, cwd):
                signs = _loop_edit_signs(tool, args, path, cwd)
        elif tool == "Bash":
            signs = _loop_command_state(str(args.get("command") or ""), cwd)
    except (MemoryError, RecursionError):
        # A call that cannot be judged within the memory there is: refused.
        signs = "unreadable"
    if not signs:
        return None
    return {"decision": DENY, "reason": {
        "unreadable": LOOP_UNREADABLE_WHY, "aliases": LOOP_ALIAS_WHY,
        "long": LOOP_LONG_WHY.format(limit=_LOOP_COMMAND_LIMIT),
        "deep": LOOP_DEEP_WHY.format(limit=_LOOP_BRACE_LIMIT)}.get(signs, LOOP_WHY)}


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
    except RecursionError:
        # Input nested too deep to read: refused, never an error out of the hook.
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": _event.event_name({}),
                "permissionDecision": DENY,
                "permissionDecisionReason": "the tool call given to the approval guard nests "
                                            "too deep to be read, so it is refused",
            },
        }))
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
