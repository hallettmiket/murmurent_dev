"""
Purpose: Spell out the short paths of a command for the data guards. The
         guards (raw_guard, protected_paths, data_root_guard) know a governed
         file by its full path, so ``cd <folder> && rm old.csv`` went past
         them. This module works out which folder each part of a command runs
         in and writes every path in full, for judging only: the command
         itself runs unchanged.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-25
Input:   A tool call in Claude Code's hook shape (``tool_name``,
         ``tool_input``, ``cwd``) and the folders a guard protects.
Output:  ``strictest(judge, call, roots)``: the guard's answer for the call as
         typed and for each way of spelling it out; the strictest wins, so
         nothing that is refused as typed is ever let through.

What is followed: the session's folder; ``cd``, ``pushd`` and ``popd``, inside
brackets too; variables set in the command, in the guard's own environment, or
by a ``for`` over names written out; ``$(pwd)``; a command text handed to a
shell (``bash -c '...'``); and links, so a link in a project that leads to a
governed folder is judged as that folder.

What is not: a folder or a name that is only known when the command runs
(``cd "$(...)"``, ``while read f``), and anything done inside a program or a
script. Those are let through as before (``rules/data-storage.md``).

``absolute_command`` is the simpler form that murmurent's OpenCode profile
uses, which knows nothing but the text and the folder it starts in.
"""

from __future__ import annotations

import fnmatch
import functools
import glob
import itertools
import os
import posixpath
import re
import shlex
from typing import Any, Callable

from . import _shell, remote_paths

#: Words of a ``find`` that are syntax, not files: a ``(`` or ``!`` among its
#: tests. The ``;`` or ``+`` that ends an ``-exec`` is recognised where it stands.
_FIND_TESTS = frozenset({"!", "(", ")"})
#: A redirect as the shared reading hands it over, a word of its own (``>``,
#: ``>>``, ``>&``, ``&>``, ``<``).
_REDIRECT = re.compile(r"[<>&|]*[<>][<>&|]*")
#: A number, with or without a unit: a count, a mode, a size, a time, or the
#: number of a stream beside a redirect (``5``, ``600``, ``0.5``, ``30s``,
#: ``10M``). Never taken for a file. A name that only starts with a digit
#: (``3_qc``, ``2024_data.csv``) is a file like any other.
_AMOUNT = re.compile(r"\d+(\.\d+)?[A-Za-z%]{0,2}")


#: Commands in a pipe that hand on the lines they are given, unchanged.
_PASS_ON = frozenset({"sort", "uniq", "head", "tail", "tac", "shuf"})


def _names_in_full(stages: list[list[str]]) -> bool:
    """Do the commands feeding a pipe hand over only paths written in full?
    Yes when the first prints its own arguments (``echo``, ``printf``) or
    what lies under them (``find``), every one of those is written in full,
    and the commands after it only pass lines on. Anything else (``ls``,
    ``cat``, a group in brackets) may hand over bare names."""
    if not stages:
        return False
    first, *rest = stages
    name = os.path.basename(first[0])
    if name == "find":
        folders = (_shell.find_folders(first) or (0, []))[1]
        full = (bool(folders) and all(folder.startswith("/") for folder in folders)
                and not any(w in _shell.FIND_EXEC or w.startswith(("-printf", "-fprint")) for w in first))
    else:
        plain = [w for w in first[1:] if not w.startswith("-")]
        full = (name in ("echo", "printf") and bool(plain)
                and all(w.startswith("/") and not any(ch.isspace() for ch in w) for w in plain))
    for stage in rest:
        words = [w for w in stage[1:] if not w.startswith("-") and not w.lstrip("+").isdigit()]
        full = full and os.path.basename(stage[0]) in _PASS_ON and not words
    return full


def _resolve(path: str, cwd: str) -> str:
    """An absolute, normalised path, so a relative path or ``..`` cannot slip
    past a guard that compares against the data root."""
    if not path:
        return ""
    if path.startswith("~"):
        path = os.path.expanduser(path)
    if not os.path.isabs(path) and cwd:
        path = os.path.join(cwd, path)
    return posixpath.normpath(path)


def absolute_command(line: str, cwd: str) -> str:
    """The shell line with every relative word made absolute against the
    folder it runs in, following ``cd``, so that ``rm out.csv`` run inside a
    governed folder is judged as the full path it touches. Used only for
    judging; the command itself runs unchanged.

    The shape of the line is kept: a pipe stays a pipe and a bracket a
    bracket, so the guards still see which command feeds which
    (``find . -name '*.tmp' | xargs rm``); every other separator is written
    ``;``. A word that is syntax and no file is kept as it is: the ``;`` that
    ends a ``find -exec``, the ``{}`` that stands for a path.

    Two things the folder decides are written in, because nothing in the
    line names them. A ``find`` with no folder searches the folder it runs
    in, so that folder is added. And a name that reaches ``xargs`` or
    ``parallel``, from a pipe or from a file of names, may be a bare one
    (``ls | xargs rm``), which the command then looks for in the folder it
    runs in; so ``echo <that folder> |`` is put in front of such a command,
    unless a pipe feeds it directly and hands over only paths written in
    full (see :func:`_names_in_full`).

    When part of the line cannot be read
    (a quote that never closes), the part that can is rewritten and the line
    as typed follows it, for the guards to judge on its text."""
    tokens, complete = _shell.words(line)
    # The line as operators (text) and simple commands (lists of words).
    shape: list[str | list[str]] = []
    for is_operator, text in tokens:
        if not is_operator:
            if shape and isinstance(shape[-1], list):
                shape[-1].append(text)
            else:
                shape.append([text])
        elif text in ("|", "|&", "(", ")"):
            shape.append(text)
        elif shape and shape[-1] not in (";", "|", "|&", "("):
            shape.append(";")       # one is enough, and none after a pipe: the line goes on
    while shape and shape[-1] == ";":
        shape.pop()
    cur = cwd
    out: list[str] = []
    stages: list[list[str]] = []    # the commands of the pipe being read, as rewritten
    for seg in shape:
        if isinstance(seg, str):
            out.append(seg)
            if seg not in ("|", "|&"):
                stages = [[seg]] if seg == ")" else []      # a group feeds a pipe like a command
            continue
        if seg[0] == "cd":
            target = seg[1] if len(seg) > 1 else os.path.expanduser("~")
            cur = _resolve(target, cur)
            out.append(shlex.join(["cd", cur]))
            stages.append(["cd"])
            continue
        # Words that are not names of files stay as typed: the ; + ! ( )
        # of a find, and the text that find, xargs or parallel replaces with
        # each path ({} unless -I names another).
        in_find = any(os.path.basename(word) == "find" for word in seg)
        feeds = any(os.path.basename(word) in _shell.FEEDERS for word in seg)
        mark = _shell.replacement_text(seg)
        folders = _shell.find_folders(seg)
        # Where the folders of a find stand. Whatever is written there is a
        # folder, whether it looks like a number, a + or an operator in quotes.
        roots = range(folders[0], folders[0] + len(folders[1])) if folders is not None else range(0)
        words = [seg[0]]
        runs = False        # inside an -exec of this find, before the word that ends it
        for i, tok in enumerate(seg[1:], 1):
            marked = mark is not None and bool(mark.match(tok))
            # A ; ends an -exec, and so does a + that follows {}.
            ends = runs and (tok == ";" or (tok == "+" and seg[i - 1] == "{}"))
            if i in roots:
                keep = marked or tok.startswith(("/", "$"))
            else:
                keep = (ends or marked or not tok or tok.startswith(("-", "/", "$")) or "=" in tok
                        or "://" in tok or bool(_REDIRECT.fullmatch(tok)) or bool(_AMOUNT.fullmatch(tok))
                        or (in_find and tok.startswith("{}"))
                        or (in_find and tok in _FIND_TESTS))
            words.append(tok if keep else _resolve(tok, cur))
            runs = (runs or tok in _shell.FIND_EXEC) and not ends
        if folders is not None and not folders[1] and cur:
            # A find with no folder searches the folder it runs in.
            words.insert(folders[0], cur)
        if feeds and cur and not (out and out[-1] in ("|", "|&") and _names_in_full(stages)):
            # A bare name, from a pipe or from a file of names, is looked for
            # in the folder this runs in.
            out += ["echo " + shlex.quote(cur), "|"]
        stages.append(words)
        # A redirect (>, >>, 2>&1) goes back as it was; every other word is
        # quoted, so that a quoted & or | is not read as the end of the command.
        out.append(" ".join(w if w and set(w) <= set("<>&|0123456789") and set(w) & set("<>")
                            else shlex.quote(w) for w in words))
    rewritten = " ".join(out)
    return rewritten if complete else f"{rewritten}\n{line}"


# ---------------------------------------------------------------------------
# Following a command through folders, variables and links
# ---------------------------------------------------------------------------

#: How many names of a ``for`` are each tried, a governed one first; and how
#: many when each has to be asked of another machine.
MAX_LOOP_NAMES = 200
MAX_LOOP_NAMES_FAR = 12
#: How many simple commands may be read, over all the ways through a command
#: whose folder or variables depend on a loop's name.
MAX_READ = 30_000
#: How many commands that touch a governed folder are judged for one call.
MAX_COMMANDS = 1_000
#: How deep a command text inside a command text is followed.
MAX_DEPTH = 8
#: The longest value a variable is filled in with.
MAX_VALUE = 20_000
#: How many folders a wildcard in the middle of a path is followed to.
MAX_MATCHES = 50

_ASSIGN = re.compile(r"([A-Za-z_]\w*)=(.*)", re.DOTALL)
#: ``$NAME`` and ``${NAME...}``: the name, then what stands after it.
_VARIABLE = re.compile(r"\$(?:\{([A-Za-z_]\w*)([^{}]*)\}|([A-Za-z_]\w*))")
_PWD = re.compile(r"\$\(\s*pwd(?:\s+-[LP])?\s*\)|`\s*pwd(?:\s+-[LP])?\s*`")
_SECRET = re.compile(r"TOKEN|SECRET|PASS|KEY|CREDENTIAL|AUTH|COOKIE|SESSION|URL|URI|DSN|HOOK|_PAT$", re.IGNORECASE)
#: What the value of a setting looks like when it is a name or a path.
_PLAIN_VALUE = re.compile(r"/?[\w.@+-]+(?:/[\w.@+-]+)*/?|/")
_HOST_PATH = re.compile(r"[\w.@-]+:")
_FAR = re.compile(r"(?<![\w-])(?:ssh|scp|rsync)(?![\w-])")
_WILD = re.compile(r"[*?\[]")
#: Shell words that may stand in front of a command.
_LEADERS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "{", "!", "time",
                      "command", "builtin"})
_DECLARE = frozenset({"export", "local", "declare", "readonly", "typeset"})
#: These act on a link itself, not on what it leads to.
_ON_THE_LINK = frozenset({"rm", "unlink", "rmdir", "shred"})
#: The first argument of these is a mode or an owner.
_MODE_FIRST = frozenset({"chmod", "chown", "chgrp"})
_EDITORS = frozenset({"sed", "gsed", "perl", "ruby"})
#: These write to the last file they are given.
_COPIERS = frozenset({"cp", "install", "rsync", "scp"})
#: The commands whose files are looked at.
_CHANGERS = _ON_THE_LINK | _MODE_FIRST | _EDITORS | _COPIERS | {"mv", "tee", "truncate"}
#: These run another command after the word ``run``.
_RUNNERS = frozenset({"conda", "mamba", "micromamba", "pixi", "uv", "poetry"})
#: These run another command after options and words of their own.
_LAUNCHERS = _shell._WRAPPERS | {"srun", "flock", "apptainer", "singularity", "strace", "ltrace", "parallel"} | _shell.FEEDERS
#: What these are told to do happens in another place, not on this disk.
_ELSEWHERE = frozenset({"ssh", "sshpass", "mosh", "docker", "podman", "kubectl"})
#: Options of a copy that take the next word.
_COPY_VALUES = {
    "cp": re.compile(r"-S|--suffix"),
    "install": re.compile(r"-[mogS]|--(?:mode|owner|group|suffix)"),
    "scp": re.compile(r"-[A-Za-z0-9]*[cFiJloPSDX]"),
    "rsync": re.compile(r"-[A-Za-z]*[efTBM]|--(?:exclude|include|filter|files-from|exclude-from|include-from|rsh|suffix|"
                        r"bwlimit|max-size|min-size|max-delete|timeout|contimeout|port|log-file|log-file-format|temp-dir|"
                        r"partial-dir|backup-dir|compare-dest|copy-dest|link-dest|chmod|chown|info|debug|out-format|"
                        r"block-size|rsync-path|password-file|modify-window|compress-level|compress-choice|skip-compress|"
                        r"iconv|checksum-seed|checksum-choice|address|usermap|groupmap|stop-after|stop-at|sockopts)"),
}
#: A command that may make the folder a later ``cd`` goes to.
_MAKES_FOLDERS = frozenset({"mkdir", "git", "ln", "cp", "mv", "tar", "unzip", "rsync", "python", "python3"})
_PRINTERS = frozenset({"ls", "echo", "printf"})
_SEARCHERS = frozenset({"grep", "egrep", "fgrep", "rg", "ag"})
#: These pass on some of the lines they read, unchanged.
_FILTERS = frozenset({"sort", "uniq", "head", "tail", "grep", "egrep", "fgrep", "rg", "shuf", "cat", "tac"})
#: A word that a ``<(...)`` or ``>(...)`` stands for.
_STREAMS = ("<(", ">(")


class TooLong(Exception):
    """A command that holds more than is followed."""


def _name(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def _is_redirect(word: str) -> bool:
    return set(word) <= set("<>&|") and ("<" in word or ">" in word) and not isinstance(word, _shell.Quoted)


@functools.lru_cache(maxsize=32)
def _read(line: str) -> tuple[list[str | list[str]], list[str]]:
    """``line`` as its operators and simple commands in the order written,
    and the text of each here-document. That text is no part of the commands:
    it is what a command reads."""
    lines, i = line.split("\n"), 0
    kept: list[str] = []
    bodies: list[str] = []
    while i < len(lines):
        scan, first = _shell._Scan(), i
        while i < len(lines):
            scan.feed(lines[i] + "\n")
            i += 1
            if not scan.open:
                break
        if scan.quote:              # never closes: go on after the line it opened on
            i = first + scan.quote_line + 1
            continue
        kept += lines[first:i]
        for end_word, strip_tabs in scan.heredocs:
            end = i
            while end < len(lines) and (lines[end].lstrip("\t") if strip_tabs else lines[end]) != end_word:
                end += 1
            bodies.append("\n".join(lines[i:end]))
            i = min(end + 1, len(lines))
    shape: list[str | list[str]] = []
    in_test = False
    for is_operator, tok in _shell.words("\n".join(kept))[0]:
        if in_test:                 # [[ a > b && c > d ]]: nothing in it is a redirect or a command
            in_test = tok != "]]"
            continue
        in_test = tok == "[[" and not is_operator and (
            not shape or isinstance(shape[-1], str) or all(w in _LEADERS for w in shape[-1]))
        if is_operator:
            shape.append(tok)
        elif tok in _STREAMS and not isinstance(tok, _shell.Quoted):
            if not (shape and isinstance(shape[-1], list)):
                shape.append([])
            shape[-1].append(tok)
            shape.append("(")
        elif shape and isinstance(shape[-1], list):
            shape[-1].append(tok)
        else:
            shape.append([tok])
    return shape, bodies


class _Walk:
    """One way through a command: where it is, and what its variables hold.
    What it finds is ``commands``, each simple command or pipeline that would
    change a governed place, with that place written in full, and ``far``,
    the words of each command that reaches another machine."""

    def __init__(self, cwd: str, env: dict[str, str | None], roots: list[str], *, files: bool,
                 free: tuple[str, ...] = (), new_files: bool = False, name: int = 0, stay: bool = False, seen: _Walk | None = None) -> None:
        self.cur: str | None = cwd or None      # None: a folder that is not known
        self.old: str | None = None
        self.stack: list[str | None] = []
        self.vars: dict[str, str | None] = dict(env)
        self.own: set[str] = set()              # the variables that the command sets
        self.loops: dict[str, list[str]] = {}   # the names each loop variable takes
        self.roots = roots
        self.free = free            # folders under the roots that the guard leaves alone
        self.new_files = new_files  # does the guard let a new file be written?
        self.moved = False          # did the last ``cd`` go somewhere that is there?
        self.files = files          # may the disk be looked at? (not for another machine)
        self.name = name            # which name of each ``for`` this way takes
        self.stay = stay            # does a ``cd`` that may fail, fail?
        self.led_by: set[str] = set()           # the loop variables that a folder or a variable depends on
        self.names = 1              # the most names a ``for`` held that a folder or a variable depends on
        self.unsure = False         # was there a ``cd`` that may fail?
        self.makes = False          # was there a command that may make a folder?
        self.read = 0               # how many simple commands were read
        # Shared by every way through the same command.
        self.commands: dict[str, None] = seen.commands if seen else {}
        self.far: dict[tuple[str, ...], None] = seen.far if seen else {}
        self.shown: dict[str, str] = seen.shown if seen else {}      # values not to be shown, and their names
        self._real: dict[str, str] = seen._real if seen else {}
        self._loops: dict[tuple[Any, ...], list[str]] = seen._loops if seen else {}
        self._bases = seen._bases if seen else [(r, self.real(r) if files else r) for r in roots]

    # --- words ---------------------------------------------------------------

    def value(self, name: str) -> str | None:
        return self.cur if name == "PWD" else self.old if name == "OLDPWD" else self.vars.get(name)

    def expand(self, word: str, own: bool = False) -> str | None:
        """``word`` with its variables filled in. A part that is not known
        stays as typed (``run_$(date)``), unless the word starts with it: such
        a word may lie anywhere, and None is the answer. With ``own``, only
        the variables that the command itself sets are filled in."""
        if "$" not in word and "`" not in word:
            return word
        out, at, unset = "", 0, False
        for m in _VARIABLE.finditer(word):
            between = word[at:m.start()]
            if not out and between.startswith(("$", "`")) and not own:
                return None
            out, at = out + between, m.end()
            name, after = m.group(1) or m.group(3), m.group(2) or ""
            if own and name not in self.own:
                out += m.group(0)
                continue
            held = self.value(name)
            if held is None and name not in self.vars and name not in ("PWD", "OLDPWD"):
                default = re.fullmatch(r":?-(.*)", after, re.DOTALL)
                held, unset = (default.group(1), unset) if default else ("", True)
            elif held is not None:
                if name not in self.own and name not in ("PWD", "OLDPWD") and not held.startswith("/"):
                    self.shown[held] = name
                    held = held if not after or re.match(r":?-", after) else None
                held = _trimmed(held, after) if held is not None else None
            if held is None or len(out) + len(held) > MAX_VALUE:
                if own or out or not self.is_plain(name):
                    if not (own or out):
                        return None
                    out += m.group(0)
                    continue
                held = m.group(0)
            out += held
        rest = word[at:]
        if not out and rest.startswith(("$", "`")) and not own:
            return None
        out += rest
        # A shell leaves out a variable that was never set. Here it may have
        # been set by a file the command reads first, so the word counts only
        # when a governed path is left (``$NO_SUCH/<root>/f``).
        if (unset and not own and _VARIABLE.match(word)
                and not any(_shell.reach(out, root) == "inside" for root in self.roots)):
            return None
        return out

    def is_plain(self, name: str) -> bool:
        """Is ``name`` a setting whose value is kept back, and no path?"""
        return name in self.vars and self.vars[name] is None and name in self.shown.values()

    def reaches(self, path: str) -> bool:
        if any(path == f or path.startswith(f + "/") for f in self.free):
            return False
        return any(_shell.reach(path, root) for root in self.roots)

    def real(self, path: str) -> str:
        if path not in self._real:
            try:
                self._real[path] = os.path.realpath(path)
            except (OSError, ValueError):       # no name that a disk could hold
                self._real[path] = path
        return self._real[path]

    def is_folder(self, path: str) -> bool:
        try:
            return self.files and os.path.isdir(path)
        except ValueError:
            return False

    def governed(self, word: str, through: bool = True) -> list[str]:
        """The governed places that ``word`` names, in full: as written, and
        where it really lies. ``through`` also follows a link that is the last
        part of the path."""
        path = os.path.expanduser(word) if word.startswith("~") and "\x00" not in word else word
        if not os.path.isabs(path):
            if self.cur is None:
                return []
            path = os.path.join(self.cur, path)
        written = "/" + posixpath.normpath(path).lstrip("/")
        found = [written] if self.reaches(written) else []
        if not self.files:
            return found
        folder, last = posixpath.split(path)
        folders = [folder]
        if _WILD.search(folder):
            try:
                folders = list(itertools.islice(glob.iglob(folder), MAX_MATCHES))
            except (OSError, ValueError, re.error):
                folders = []
        for f in folders:
            whole = os.path.join(f, last)
            lies = self.real(whole) if through or last in ("", ".", "..") else os.path.join(self.real(f), last)
            for root, base in self._bases:
                if lies == base or lies.startswith(base.rstrip("/") + "/"):
                    lies = root.rstrip("/") + lies[len(base.rstrip("/")):]
            if lies not in found and self.reaches(lies):
                found.append(lies)
        return found

    # --- commands that change where we are or what is known ------------------

    def loops_in(self, words: list[str]) -> list[str]:
        """The loop variables of more than one name that ``words`` use."""
        used = {m.group(1) or m.group(3) for w in words if "$" in w for m in _VARIABLE.finditer(w)}
        return [v for v, held in self.loops.items() if v in used and len(held) > 1]

    def depends(self, words: list[str]) -> None:
        """Note that where we are, or a variable, depends on a loop's name."""
        used = self.loops_in(words)
        self.led_by.update(used)
        self.names = max([self.names, *(len(self.loops[v]) for v in used)])

    def assign(self, words: list[str]) -> bool:
        """Take in a command that only sets variables; was it one?"""
        body = words[1:] if words[0] in _DECLARE else words
        body = [w for w in body if not w.startswith("-")]
        pairs = [_ASSIGN.fullmatch(w) for w in body]
        if not pairs or (words[0] not in _DECLARE and not all(pairs)):
            return False
        self.depends(body)
        for m in pairs:
            if m:
                held = self.expand(m.group(2))
                self.loops.pop(m.group(1), None)
                self.own.add(m.group(1))
                self.vars[m.group(1)] = os.path.expanduser(held) if held and held[0] == "~" and "\x00" not in held else held
        return True

    def loop(self, words: list[str]) -> bool:
        """Take in ``for NAME in ...`` or ``read NAME``; was it one?"""
        if words[0] in ("for", "select") and len(words) > 2 and words[2] == "in":
            key = (self.cur, *words)
            if key not in self._loops:
                held: list[str] = []
                for w in words[3:]:
                    value = self.expand(w)
                    if value is not None:
                        held += [value] if w == value else value.split()
                if len(held) <= 5_000:
                    held.sort(key=lambda v: not self.governed(v))
                self._loops[key] = held[:MAX_LOOP_NAMES if self.files else MAX_LOOP_NAMES_FAR]
            held = self._loops[key]
            self.loops[words[1]] = held
            self.own.add(words[1])
            self.vars[words[1]] = held[min(self.name, len(held) - 1)] if held else None
            return True
        rest = [w for w in words[:3] if not _ASSIGN.fullmatch(w)]
        if rest and rest[0] == "read":
            for w in words[words.index("read") + 1:]:
                self.vars[w] = None
            return True
        return False

    def move(self, words: list[str], after: str) -> bool:
        """Take in a ``cd``, ``pushd`` or ``popd``; was it one? ``after`` is
        the operator that follows it."""
        if words[0] not in ("cd", "chdir", "pushd", "popd"):
            return False
        args = [w for w in _shell._without_redirects(words[1:]) if w == "-" or not w.startswith("-")]
        self.depends(args)
        here = self.cur
        if words[0] == "popd":
            target = self.stack.pop() if self.stack else None
        elif not args:
            target = self.vars.get("HOME") if words[0] != "pushd" else None
        elif args[0] == "-":
            target = self.old
        else:
            value = self.expand(args[0])
            target = None
            if value == "":
                target = here
            elif value is not None:
                path = os.path.expanduser(value) if "\x00" not in value else value
                if os.path.isabs(path) or here:
                    target = posixpath.normpath(os.path.join(here or "/", path))
            if (target and self.files and after != "&&" and not self.makes
                    and "$" not in target and not self.is_folder(target)):
                # It fails, and what follows then runs where we are now.
                self.unsure = True
                if self.stay:
                    return True
        if words[0] == "pushd":
            self.stack.append(here)
        self.moved = bool(target) and self.is_folder(target)
        self.old, self.cur = here, target
        return True

    # --- one simple command ---------------------------------------------------

    def targets(self, seg: list[str], at: int, skip: set[int]) -> dict[int, bool]:
        """Which words of ``seg`` name what the command at ``at`` changes, and
        whether a link there is followed."""
        name = _name(seg[at])
        end = next((i for i in range(at + 1, len(seg)) if seg[i] == ";" or (seg[i] == "+" and seg[i - 1] == "{}")), len(seg))
        args = [i for i in range(at + 1, end) if i not in skip]
        if "--" in (seg[i] for i in args):
            cut = next(i for i in args if seg[i] == "--")
            options, plain = [i for i in args if i < cut], [i for i in args if i > cut]
            plain = [i for i in options if not seg[i].startswith("-")] + plain
        else:
            options = [i for i in args if seg[i].startswith("-") and len(seg[i]) > 1]
            plain = [i for i in args if i not in options]
        if name in _ON_THE_LINK:
            return {i: seg[i].endswith(("/", "/.")) for i in plain}
        if name == "tee":
            return dict.fromkeys(plain, True)
        if name in _MODE_FIRST:
            says_mode = any(seg[i].startswith("--reference") or re.fullmatch(r"-[rwxXst]+", seg[i])
                            and not re.fullmatch(r"-[RfvchHLP]+", seg[i]) for i in options)
            return dict.fromkeys(plain if says_mode else plain[1:], True)
        if name == "truncate":
            return {i: True for i in plain if not re.fullmatch(r"-[a-z]*[sr]|--size|--reference", seg[i - 1])}
        if name in _EDITORS:
            text = "[ef]" if name.endswith("sed") else "[eE]"      # -e TEXT, -eTEXT, -pe TEXT
            flags = "[0-9A-Za-dg-z]" if name.endswith("sed") else "[0-9A-DF-Za-df-z]"
            if not any(re.match(rf"-{flags}*?i|--in-place", seg[i]) for i in options):
                return {}
            texts = {i + 1 for i in options if re.fullmatch(rf"-{flags}*{text}|--expression|--file", seg[i])}
            given = texts or any(re.match(rf"-{flags}*{text}.|--expression=|--file=", seg[i]) for i in options)
            rest = [i for i in plain if i not in texts and seg[i]]
            return dict.fromkeys(rest if given else rest[1:], True)
        folder = {i + 1: True for i in options if name != "rsync"
                  and re.fullmatch(r"-[A-Za-z]*t|--target-directory", seg[i])}
        folder.update({i: True for i in options if seg[i].startswith("--target-directory=")})
        takes = _COPY_VALUES.get(name)
        values = {i + 1 for i in options if takes and takes.fullmatch(seg[i])}
        files = [i for i in plain if i not in values and i not in folder]
        if name in ("scp", "rsync") and not folder and files and _HOST_PATH.match(seg[files[-1]]):
            files = files[:-1] if any(seg[i].startswith("--remove-source") for i in options) else []
        if name == "mv":
            last = files.pop() if files and not folder else None
            found = {i: seg[i].endswith(("/", "/.")) for i in files}
            if last is not None:
                places = self.governed(self.expand(seg[last]) or "")
                found[last] = seg[last].endswith("/") or any(self.is_folder(p) for p in places)
            return {**found, **folder}
        if name == "rsync" and any(seg[i].startswith("--remove-source") for i in options):
            return dict.fromkeys(files, True)
        return folder or ({files[-1]: True} if len(files) > 1 or files and any("`" in w for w in seg) else {})

    def runs(self, seg: list[str], start: int, skip: set[int]) -> list[int]:
        """Where in ``seg`` the commands stand that change files: the command
        itself, and one that ``xargs``, ``find -exec`` or ``conda run`` runs."""
        if start >= len(seg):
            start = 0
        head, first = _name(seg[start]), _name(seg[0])
        if head in _CHANGERS:
            return [start]
        if {head, first} & _ELSEWHERE:
            return []
        if head == "git":
            at = start + 1
            while at < len(seg) and seg[at].startswith("-") or at > start + 1 and seg[at - 1] == "-C":
                if at >= len(seg) or seg[at - 1] == "-C" and self.cur and self.expand(seg[at]) not in (".", self.cur):
                    return []
                at += 1
            return [at] if at < len(seg) and seg[at] in ("rm", "mv") and "--cached" not in seg else []
        after = -1
        if head in _RUNNERS and "run" in seg[start:start + 4]:
            after = seg.index("run", start)
        elif head in _LAUNCHERS or first in _LAUNCHERS:
            after = start if head in _LAUNCHERS else 0
        if after >= 0:
            known = _shell._first_known(seg[after + 1:], _CHANGERS - {"install"})[0]
            at = next((i for i in range(after + 1, len(seg)) if known and i not in skip and _name(seg[i]) == known), 0)
            return [at] if at and not {_name(w) for w in seg[after:at]} & _ELSEWHERE else []
        found = []
        for i in range(start, len(seg)):
            if seg[i] in _shell.FIND_EXEC and head == "find":
                known = _shell._first_known(seg[i + 1:], _CHANGERS)[0]
                found += [j for j in range(i + 1, len(seg)) if known and _name(seg[j]) == known][:1]
        return found

    def feeds_a_change(self, seg: list[str]) -> bool:
        """Does ``seg`` run, on the names it is fed, a command that changes files?"""
        return any(_name(w) in _shell.FEEDERS for w in seg) and (bool(self.runs(seg, 0, set())) or any(
            _name(part) in _CHANGERS for w in seg if re.search(r"\s", w) for part in w.split()))

    def stage(self, seg: list[str], pick: int, feeds: bool) -> tuple[list[str], bool]:
        """``seg`` with each governed place that it would change in full, and
        whether there is one. A path may name two such places, as written and
        through a link; ``pick`` says which is taken."""
        run = _shell._unwrapped(seg)
        while run and _ASSIGN.fullmatch(run[0]):        # A=b command
            run = _shell._unwrapped(run[1:])
        start = len(seg) - len(run)
        out: dict[int, list[str]] = {}
        skip = {i for i, tok in enumerate(seg) if tok in _STREAMS}
        for i, tok in enumerate(seg[:-1]):
            if _is_redirect(tok):
                skip |= {i, i + 1}
                if ">" in tok and not (tok.endswith("&") and re.fullmatch(r"\d+-?|-", seg[i + 1])):
                    self.put(out, seg, i + 1, True, pick, new=True)
                if i and re.fullmatch(r"\d", seg[i - 1]):
                    skip.add(i - 1)
        ticks = False                   # words between backticks are a command's
        for i, tok in enumerate(seg):
            opens = tok.count("`") % 2 == 1
            if ticks or opens:
                skip.add(i)
            ticks ^= opens
        mark = _shell.replacement_text(seg)
        at_once = 0                     # where the command stands that is judged on its own
        copy: list[str] = []
        for at in self.runs(seg, start, skip):
            name = _name(seg[at])
            feeds_it = any(_name(w) in _shell.FEEDERS or _name(w) == "find" for w in seg[:at])
            if at and not feeds_it and not any(i < at for i in out):
                at_once = at
            for i, through in self.targets(seg, at, skip).items():
                if i < len(seg) and not (mark is not None and mark.match(seg[i])) and not seg[i].startswith("{}"):
                    self.put(out, seg, i, through, pick, new=name == "tee" or name in _COPIERS and not feeds_it)
            if name in _COPIERS and not feeds_it and any(i in out for i in self.targets(seg, at, skip)):
                copy = self.plain_copy(seg, at, skip, out)
        folders = _shell.find_folders(seg)
        if folders is not None:
            first, named = folders
            follows = any(re.fullmatch(r"-[HP]*L", w) for w in seg)
            for i in range(first, first + len(named)):
                self.put(out, seg, i, follows or seg[i].endswith(("/", "/.")), pick)
            if not named and self.cur and (here := self.governed(self.cur)):
                out[first - 1] = [seg[first - 1], here[min(pick, len(here) - 1)]]
        elif feeds and run and _name(run[0]) in _PRINTERS | _SEARCHERS:
            names = [i for i in range(start + 1, len(seg)) if i not in skip and not seg[i].startswith("-")]
            searches = _name(run[0]) in _SEARCHERS
            for i in names[1:] if searches else names:      # the first word of a search is what it looks for
                self.put(out, seg, i, searches, pick)
        if copy:
            return copy, True
        if at_once:
            return [w for i, tok in enumerate(seg) if i >= at_once for w in out.get(i, [tok])], bool(out)
        return [w for i, tok in enumerate(seg) for w in out.get(i, [tok])], bool(out)

    def plain_copy(self, seg: list[str], at: int, skip: set[int], out: dict[int, list[str]]) -> list[str]:
        """A copy as its flags, its files and then where it goes, for a guard
        that takes the last word for that place."""
        name = _name(seg[at])
        takes = _COPY_VALUES[name]
        flags, files, goes = [], [], []
        redirects: list[str] = []
        i, ticks = at + 1, False
        while i < len(seg):
            if ticks or "`" in seg[i]:
                ticks ^= seg[i].count("`") % 2 == 1
            elif i in skip:
                redirects += out.get(i, [seg[i]]) if seg[i] not in _STREAMS else []
            elif name != "rsync" and re.fullmatch(r"-[A-Za-z]*t|--target-directory", seg[i]) and i + 1 < len(seg):
                i += 1
                goes = out.get(i, [seg[i]])
            elif seg[i].startswith("--target-directory="):
                goes = [w.split("=", 1)[1] for w in out.get(i, [seg[i]])]
            elif takes.fullmatch(seg[i]):
                i += 1
            elif seg[i].startswith("-") and len(seg[i]) > 1:
                flags.append(seg[i])
            else:
                files += out.get(i, [seg[i]])
            i += 1
        if any("`" in w for w in seg):      # what the backticks print is copied too
            files.insert(0, "printed_name")
        return [name, *flags, *files, *goes, *redirects]

    def put(self, out: dict[int, list[str]], seg: list[str], i: int, through: bool, pick: int, new: bool = False) -> None:
        """Write word ``i`` in full in ``out`` when it is a governed place. A
        variable may hold several names, and each is looked at. ``new``: the
        command writes this file, and nothing is lost when there is none."""
        if seg[i] in _STREAMS:
            return
        option, _, word = seg[i].partition("=") if seg[i].startswith("--target-directory=") else ("", "", seg[i])
        value = self.expand(word)
        if not value:
            return
        parts = value.split() if value != word and len(value.split()) > 1 else []
        found = [places[min(pick, len(places) - 1)] for p in [value, *parts] if (places := self.governed(p, through))]
        if new and self.new_files and self.files and not parts:
            found = [f for f in found if _WILD.search(f) or os.path.lexists(f)]
        if found:
            out[i] = [f"{option}={found[0]}"] if option else found

    # --- a pipeline -----------------------------------------------------------

    def pipeline(self, segs: list[list[str]], fed: bool, bodies: list[list[str]], depth: int) -> None:
        """Look at the commands that a ``|`` joins. ``fed``: a group stands
        before the first and feeds it."""
        self.read += len(segs)
        for k, seg in enumerate(segs):
            run = _shell._unwrapped(seg)
            while run and _ASSIGN.fullmatch(run[0]):
                run = _shell._unwrapped(run[1:])
            names = {_name(w) for w in seg}
            self.makes = self.makes or bool(names & _MAKES_FOLDERS)
            if names & {"ssh", "scp", "rsync"}:
                words = [self.expand(w, own=True) or w for w in _shell._without_redirects(seg)]
                self.far[tuple(words)] = None
            # A command text handed to a shell, with A=b in front of it.
            head = _name(run[0]) if run else ""
            texts = [] if head in _ELSEWHERE else list(_shell._handed_to_a_shell(_shell.Command(seg)))
            if _reads_commands(run):
                texts += bodies[k]
            if k + 1 < len(segs) and _reads_commands(_shell._unwrapped(segs[k + 1])):
                texts += bodies[k]
                if head in ("echo", "printf"):
                    texts += [w for w in run[1:] if re.search(r"\s", w)]
            if texts:
                before = dict(self.vars), set(self.own)
                self.assign([w for w in seg[:len(seg) - len(run)] if _ASSIGN.fullmatch(w)] or ["A"])
                for t in texts:
                    self.text(t, depth + 1)
                self.vars, self.own = before
        for pick in (0, 1) if self.files else (0,):
            words: list[str] = []
            stages: list[list[str]] = []
            hit = False
            for k, seg in enumerate(segs):
                feeder = any(_name(w) in _shell.FEEDERS for w in seg)
                # Its names matter when a later stage changes the files named.
                feeds = k == 0 and any(self.feeds_a_change(later) for later in segs[1:])
                stage, found = self.stage(seg, pick, feeds)
                if feeder and self.cur and self.feeds_a_change(seg) and not (k and _full_names(stages)):
                    # A bare name from a pipe, or from a file of names, is
                    # looked for in the folder this runs in.
                    if here := self.governed(self.cur):
                        words += ["echo", shlex.quote(here[min(pick, len(here) - 1)]), "|"]
                        hit = True
                hit = hit or found
                stages.append(stage)
                words += [*(w if _is_redirect(w) else shlex.quote(w) for w in stage), "|"]
            if hit:
                self.commands[" ".join(words[:-1])] = None
                if len(self.commands) > MAX_COMMANDS:
                    raise TooLong

    # --- a whole command text -------------------------------------------------

    def text(self, line: str, depth: int = 0) -> None:
        """Go through ``line``. A text handed to a shell starts where we are,
        and its own ``cd`` ends with it."""
        if depth > MAX_DEPTH:
            return
        shape, bodies = _read(_PWD.sub("${PWD}", line))
        given = iter(bodies)
        sums = "((" in line             # may two brackets in a row be arithmetic?
        state = (self.cur, self.old, list(self.stack), dict(self.vars), set(self.own), dict(self.loops))
        brackets: list[Any] = []        # what was known when each opened; "case" for a case; the command for $(
        goes_on: list[str] = []         # the command that goes on after a $(...)
        whole: dict[int, list[str]] = {}        # a command put together again after a $(...)
        n = 0
        while n < len(shape):
            seg = shape[n]
            if isinstance(seg, str):
                before = whole.get(n - 1, shape[n - 1]) if n else ""
                goes_on = []
                if seg == "(" and sums and shape[n + 1:n + 2] == ["("]:
                    # Arithmetic: on to the brackets that close it.
                    opened = 0
                    while n < len(shape):
                        opened += (shape[n] == "(") - (shape[n] == ")")
                        n += 1
                        if not opened:
                            break
                    goes_on = before if isinstance(before, list) and before and before[-1].endswith("$") else []
                    continue
                if seg == "(":
                    inside = before if isinstance(before, list) and before and before[-1].endswith(("$", *_STREAMS)) else []
                    brackets.append((inside, self.cur, self.old, list(self.stack), dict(self.vars), dict(self.loops)))
                elif seg == ")" and brackets and brackets[-1] != "case":
                    inside, self.cur, self.old, self.stack, self.vars, self.loops = brackets.pop()
                    goes_on = inside
                n += 1
                continue
            # The commands that a pipe joins to this one.
            segs, first = [seg], n
            while (n + 2 < len(shape) and shape[n + 1] in ("|", "|&") and isinstance(shape[n + 2], list)):
                n += 2
                segs.append(shape[n])
            after = shape[n + 1] if n + 1 < len(shape) else ""
            n += 1
            own = [[next(given, "") for w in s if w == "<<" and _is_redirect(w)] for s in segs]
            if goes_on:
                more = segs[0]
                if re.match(r"[_/-]|\.\w", more[0]) and goes_on[-1].endswith("$"):
                    # ``run_$(date).csv``: the rest of the same word
                    goes_on, more = [*goes_on[:-1], goes_on[-1] + more[0]], more[1:]
                segs[0], goes_on = [*goes_on, *more], []
                if len(segs) == 1:
                    whole[first] = segs[0]
            segs = [self.bare(s) for s in segs]
            if segs[0] and segs[0][0] == "case":
                brackets.append("case")
                continue
            if segs[0] and segs[0][0] == "esac":
                while brackets and brackets.pop() != "case":
                    pass
            segs = [s for s in segs if s]
            if not segs:
                continue
            if len(segs) == 1:
                if first and shape[first - 1] == "||" and self.moved and segs[0][0] == "cd":
                    continue            # cd a || cd b: the first one worked
                if (self.move(segs[0], after if isinstance(after, str) else "") or self.loop(segs[0])
                        or self.assign(segs[0])):
                    self.read += 1
                    continue
            elif self.loop(segs[-1]):
                segs.pop()
            fed = first > 0 and shape[first - 1] in ("|", "|&")
            self.each(segs, fed, own, depth)
        if depth:
            self.cur, self.old, self.stack, self.vars, self.own, self.loops = state

    @staticmethod
    def bare(seg: list[str]) -> list[str]:
        """``seg`` without the shell words in front of its command."""
        lead = 0
        while lead < len(seg) - 1 and (seg[lead] in _LEADERS or lead and seg[lead - 1:lead + 1] == ["time", "-p"]):
            lead += 1
        return seg[lead:]

    def each(self, segs: list[list[str]], fed: bool, bodies: list[list[str]], depth: int) -> None:
        """:meth:`pipeline`, once for each name of a loop that it uses."""
        self.moved = False
        # A name that the folder depends on has a way of its own for each value.
        looped = [v for v in self.loops_in([w for s in segs for w in s]) if v not in self.led_by]
        if not looped:
            self.pipeline(segs, fed, bodies, depth)
        for name in looped:
            held = self.vars.get(name)
            for value in self.loops[name]:
                self.vars[name] = value
                self.pipeline(segs, fed, bodies, depth)
            self.vars[name] = held


def _trimmed(held: str, after: str) -> str | None:
    """``${NAME<after>}`` for a variable that holds ``held``; None when that
    cannot be said."""
    if not after or re.match(r":?-", after):
        return held
    swap = re.fullmatch(r"/(/?)([^/*?\[\\]+)/?([^/]*)", after)
    if swap:
        return held.replace(swap.group(2), swap.group(3), -1 if swap.group(1) else 1)
    m = re.fullmatch(r"(%%?|##?)(.+)", after, re.DOTALL)
    if not m:
        return None
    sign, pattern = m.groups()
    cuts = range(len(held) + 1)
    if sign[0] == "%":
        parts = [(held[:i], held[i:]) for i in (cuts if sign == "%%" else reversed(cuts))]
    else:
        parts = [(held[i:], held[:i]) for i in (cuts if sign == "#" else reversed(cuts))]
    if len(held) > 1_000:
        return None
    return next((left for left, cut in parts if fnmatch.fnmatchcase(cut, pattern)), held)


def _full_names(stages: list[list[str]]) -> bool:
    """Do these stages of a pipe hand on only paths in full? A ``find``, an
    ``ls`` or an ``echo`` of paths in full does, and what sorts or picks among
    its lines leaves them as they are."""
    if _names_in_full(stages):
        return True
    *rest, first = reversed(stages)
    for stage in rest:
        run = _shell._unwrapped(stage)
        words = _shell._without_redirects(run[1:])
        if not run or not (_name(run[0]) in _FILTERS or _name(run[0]) == "sed" and len(words) == 1
                           and re.fullmatch(r"[\d,$!]*[dq]|/[^/]*/d", words[0])):
            return False
    run = _shell._unwrapped(first)
    names = [w for w in _shell._without_redirects(run[1:]) if not w.startswith("-")]
    if run and _name(run[0]) == "ls":       # bare names for a folder, full ones for files
        return bool(names) and all(os.path.isabs(w) and _WILD.search(posixpath.basename(w)) for w in names)
    return _names_in_full([first])


def _reads_commands(run: list[str]) -> bool:
    """Is this a shell that reads its commands from what it is fed
    (``bash``, ``bash -euo pipefail``, ``bash -s x``, ``sbatch``)?"""
    if run and _name(run[0]) == "srun":
        run = _shell._unwrapped(run[1:])
    if not run:
        return False
    args, head = _shell._without_redirects(run[1:]), _name(run[0])
    if head in ("source", "."):
        return args[:1] == ["/dev/stdin"]
    if head not in _shell._SHELLS and head != "sbatch":
        return False
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-", "/dev/stdin", "-s"):
            return True
        if head != "sbatch" and re.fullmatch(r"-[A-Za-z]*c", a) or not a.startswith(("-", "+")):
            return False
        i += 2 if re.fullmatch(r"[-+][A-Za-z]*[oO]|--rcfile|--init-file", a) or head == "sbatch" and re.fullmatch(r"-[A-Za-z]", a) else 1
    return True


def _follow_through(command: str, cwd: str, roots: list[str], env: dict[str, str | None], files: bool,
                    free: tuple[str, ...] = (), new_files: bool = False) -> _Walk:
    """Every way through ``command``."""
    first = _Walk(cwd, env, roots, files=files, free=free, new_files=new_files)
    first.text(command)
    ways = [(name, stay) for name in range(first.names) for stay in ((False, True) if first.unsure else (False,))]
    read = 0
    for name, stay in ways[1:]:
        way = _Walk(cwd, env, roots, files=files, free=free, new_files=new_files, name=name, stay=stay, seen=first)
        way.led_by |= first.led_by
        way.text(command)
        read += way.read
        if read > MAX_READ:
            raise TooLong
    return first


def _settings() -> dict[str, str | None]:
    """The guard's own environment, without the values that are no name or
    path, or that may be a password or a token."""
    return {k: v if not _SECRET.search(k) and (_PLAIN_VALUE.fullmatch(v) or k.startswith("MURMURENT_") and v.startswith("/"))
            else None for k, v in os.environ.items()}


def spelled_out(command: str, cwd: str, roots: list[str], free: tuple[str, ...] = (),
                new_files: bool = False) -> tuple[list[str], dict[str, str]]:
    """The commands in ``command`` that would change a place under ``roots``,
    with that place in full, and the settings whose values stand in them."""
    if not isinstance(command, str) or not command.strip():
        return [], {}
    walk = _follow_through(command, cwd, roots, _settings(), True, free, new_files)
    return list(walk.commands), walk.shown


def far_views(command: str, roots: dict[str, str]) -> list[tuple[str, str, str]]:
    """What ``command`` runs on another machine, as ``(host, data root,
    command)``, each with its paths in full. Only that machine's data root is
    known here, and no disk is looked at."""
    if not isinstance(command, str) or not _FAR.search(command):
        return []
    roots = roots or remote_paths.remote_roots()
    if not roots:
        return []
    walk = _follow_through(command, "", [], {}, False)
    found: dict[tuple[str, str, str], None] = {}
    for words in walk.far:
        there = remote_paths._ssh_views(list(words), roots) + remote_paths._copy_views(list(words), roots)
        for host, root, view in there:
            found[host, root, view] = None
            env: dict[str, str | None] = {"MURMURENT_DATA_ROOT": root, "MURMURENT_LAB_VM_ROOT": root}
            for line in _follow_through(view, "", [root], env, False).commands:
                found[host, root, line] = None
    return list(found)


#: Set on a call that is a spelled-out copy: what it does on another machine
#: was judged with the call as typed.
SPELLED_OUT = "_spelled_out"
#: Added to the reason for a refusal that only the full path brought out.
HOW = " (the path in full, worked out from the folder the command runs in, its variables and links)"
TOO_LONG = "this command does more than the guard can follow; run it in smaller parts"
_RANK = {"allow": 0, "ask": 1, "deny": 2}
#: A value shorter than this is no secret, and taking it out would garble the reason.
_SHOWN_IN_FULL = 6


def strictest(judge: Callable[[dict[str, Any]], dict[str, Any]], call: dict[str, Any],
              roots: Callable[[], list[str]], free: tuple[str, ...] = (), new_files: bool = False) -> dict[str, Any]:
    """``judge``'s answer for the call as typed and for each command or path
    in it written in full, whichever is strictest. A call that cannot be
    followed is refused: a guard that breaks never lets a change through.

    ``free``: folders under the roots that this guard leaves alone.
    ``new_files``: this guard lets a new file be written."""
    remote_paths.forget()
    try:
        worst = judge(call)
    except TooLong:
        return {"decision": "deny", "reason": TOO_LONG}
    except Exception:  # noqa: BLE001
        return {"decision": "deny", "reason": "the guard could not read this command"}
    if worst.get("decision") == "deny":
        return worst
    tool = call.get("tool_name") or call.get("tool") or ""
    key = "tool_input" if call.get("tool_input") else "args"
    args = call.get(key) or {}
    cwd = call.get("cwd") if isinstance(call.get("cwd"), str) else ""
    copies: list[dict[str, Any]] = []
    shown: dict[str, str] = {}
    try:
        if tool == "Bash" and isinstance(args.get("command"), str):
            lines, shown = spelled_out(args["command"], cwd, roots(), free, new_files)
            copies = [{**args, "command": line} for line in lines if line != args["command"]]
        elif tool in ("Write", "Edit", "NotebookEdit"):
            field = next((f for f in ("file_path", "notebook_path") if isinstance(args.get(f), str) and args[f]), "")
            if field:
                places = _Walk(cwd, {}, roots(), files=True).governed(args[field])
                copies = [{**args, field: p} for p in places if p != args[field]]
    except TooLong:
        return {"decision": "deny", "reason": TOO_LONG}
    except Exception:  # noqa: BLE001
        return {"decision": "deny", "reason": "the guard could not work out which files this command changes"}
    for copy in copies:
        answer = judge({**call, key: copy, SPELLED_OUT: True})
        if _RANK[answer.get("decision", "allow")] > _RANK[worst.get("decision", "allow")]:
            reason = answer.get("reason", "")
            for value, name in shown.items():
                if len(value) >= _SHOWN_IN_FULL:
                    reason = reason.replace(value, f"${name}")
            worst = {**answer, "reason": reason + HOW}
        if worst.get("decision") == "deny":
            break
    return worst
