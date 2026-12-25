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
MAX_READ = 6_000
#: How many commands that touch a governed folder are judged for one call.
MAX_COMMANDS = 400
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
_SECRET = re.compile(r"TOKEN|SECRET|PASS|KEY|CREDENTIAL|AUTH", re.IGNORECASE)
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
#: These run another command after the word ``run``, or (srun) at once.
_RUNNERS = frozenset({"conda", "mamba", "micromamba", "pixi", "uv", "poetry"})
#: Options of a copy that take the next word.
_COPY_VALUES = frozenset({"--exclude", "--include", "--filter", "--files-from", "--exclude-from", "--include-from",
                          "--rsh", "--suffix", "-e", "-f", "-S", "-m", "-o", "-g", "-i", "-P", "-l", "-F", "-J"})
#: A command that may make the folder a later ``cd`` goes to.
_MAKES_FOLDERS = frozenset({"mkdir", "git", "ln", "cp", "mv", "tar", "unzip", "rsync", "python", "python3"})
_PRINTERS = frozenset({"ls", "echo", "printf", "find"})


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
    for is_operator, tok in _shell.words("\n".join(kept))[0]:
        if is_operator:
            shape.append(tok)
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
                 name: int = 0, stay: bool = False, seen: _Walk | None = None) -> None:
        self.cur: str | None = cwd or None      # None: a folder that is not known
        self.old: str | None = None
        self.stack: list[str | None] = []
        self.vars: dict[str, str | None] = dict(env)
        self.own: set[str] = set()              # the variables that the command sets
        self.loops: dict[str, list[str]] = {}   # the names each loop variable takes
        self.roots = roots
        self.files = files          # may the disk be looked at? (not for another machine)
        self.name = name            # which name of each ``for`` this way takes
        self.stay = stay            # does a ``cd`` that may fail, fail?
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
                held = _trimmed(held, after)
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
        self.names = max([self.names, *(len(self.loops[v]) for v in self.loops_in(words))])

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
                self.vars[m.group(1)] = os.path.expanduser(held) if held and held[0] == "~" else held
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
        if "read" in words[:3]:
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
            return {i: True for i in plain if seg[i - 1] not in ("-s", "--size", "-r", "--reference")}
        if name in _EDITORS:
            if not any(re.match(r"-[A-Za-z]*i|--in-place", seg[i]) for i in options):
                return {}
            texts = {i + 1 for i in options if re.fullmatch(r"-[A-Za-z0-9]*[ef]|--expression|--file", seg[i])}
            given = texts or any(re.match(r"--expression=|--file=", seg[i]) for i in options)
            rest = [i for i in plain if i not in texts and seg[i]]
            return dict.fromkeys(rest if given else rest[1:], True)
        folder = {i + 1: True for i in options if name != "rsync"
                  and re.fullmatch(r"-[A-Za-z]*t|--target-directory", seg[i])}
        folder.update({i: True for i in options if seg[i].startswith("--target-directory=")})
        values = {i + 1 for i in options if seg[i] in _COPY_VALUES} if name in _COPIERS else set()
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
        return folder or ({files[-1]: True} if len(files) > 1 else {})

    def runs(self, seg: list[str], start: int, skip: set[int]) -> list[int]:
        """Where in ``seg`` the commands stand that change files: the command
        itself, and one that ``xargs``, ``find -exec`` or ``conda run`` runs."""
        if start >= len(seg):
            return []
        head = _name(seg[start])
        if head in _CHANGERS:
            return [start]
        if head in _shell.FEEDERS or head == "srun" or (head in _RUNNERS and "run" in seg[start:start + 4]):
            after = seg.index("run", start) if head in _RUNNERS else start
            known = _shell._first_known(seg[after + 1:], _CHANGERS)[0]
            return [i for i in range(after + 1, len(seg)) if known and i not in skip and _name(seg[i]) == known][:1]
        found = []
        for i in range(start, len(seg)):
            if seg[i] in _shell.FIND_EXEC and head == "find":
                known = _shell._first_known(seg[i + 1:], _CHANGERS)[0]
                found += [j for j in range(i + 1, len(seg)) if known and _name(seg[j]) == known][:1]
        return found

    def stage(self, seg: list[str], pick: int, feeds: bool) -> tuple[list[str], bool]:
        """``seg`` with each governed place that it would change in full, and
        whether there is one. A path may name two such places, as written and
        through a link; ``pick`` says which is taken."""
        run = _shell._unwrapped(seg)
        while run and _ASSIGN.fullmatch(run[0]):        # A=b command
            run = _shell._unwrapped(run[1:])
        start = len(seg) - len(run)
        out: dict[int, list[str]] = {}
        # Redirects: not inside [[ ... ]], where > compares.
        skip: set[int] = set()
        if "[[" not in seg:
            for i, tok in enumerate(seg[:-1]):
                if _is_redirect(tok):
                    skip |= {i, i + 1}
                    if ">" in tok and not (tok.endswith("&") and re.fullmatch(r"\d+-?|-", seg[i + 1])):
                        self.put(out, seg, i + 1, True, pick)
                    if i and re.fullmatch(r"\d", seg[i - 1]):
                        skip.add(i - 1)
        mark = _shell.replacement_text(seg)
        for at in self.runs(seg, start, skip):
            for i, through in self.targets(seg, at, skip).items():
                if i < len(seg) and not (mark is not None and mark.match(seg[i])) and not seg[i].startswith("{}"):
                    self.put(out, seg, i, through, pick)
        folders = _shell.find_folders(seg)
        if folders is not None:
            first, named = folders
            follows = any(re.fullmatch(r"-[HP]*L", w) for w in seg)
            for i in range(first, first + len(named)):
                self.put(out, seg, i, follows or seg[i].endswith(("/", "/.")), pick)
            if not named and self.cur and (here := self.governed(self.cur)):
                out[first - 1] = [seg[first - 1], here[min(pick, len(here) - 1)]]
        elif feeds and run and _name(run[0]) in _PRINTERS:
            for i in range(start + 1, len(seg)):
                if i not in skip and not seg[i].startswith("-"):
                    self.put(out, seg, i, False, pick)
        return [w for i, tok in enumerate(seg) for w in out.get(i, [tok])], bool(out)

    def put(self, out: dict[int, list[str]], seg: list[str], i: int, through: bool, pick: int) -> None:
        """Write word ``i`` in full in ``out`` when it is a governed place. A
        variable may hold several names, and each is looked at."""
        option, _, word = seg[i].partition("=") if seg[i].startswith("--target-directory=") else ("", "", seg[i])
        value = self.expand(word)
        if not value:
            return
        parts = value.split() if value != word and len(value.split()) > 1 else []
        found = [places[min(pick, len(places) - 1)] for p in [value, *parts] if (places := self.governed(p, through))]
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
            texts = [t for t in _shell._handed_to_a_shell(_shell.Command(seg))]
            head = _name(run[0]) if run else ""
            script = [a for a in _shell._without_redirects(run[1:]) if not a.startswith("-")]
            if head in _shell._SHELLS and not script:
                texts += bodies[k]
            following = _shell._unwrapped(segs[k + 1]) if k + 1 < len(segs) else []
            if following and _name(following[0]) in _shell._SHELLS and len(_shell._without_redirects(following)) < 3:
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
                feeds = k + 1 < len(segs)
                stage, found = self.stage(seg, pick, feeds)
                if feeder and self.cur and not (k and _names_in_full(stages) or stages and _prints_full(stages[-1])):
                    # A bare name from a pipe, or from a file of names, is
                    # looked for in the folder this runs in.
                    if here := self.governed(self.cur):
                        words += ["echo", shlex.quote(here[min(pick, len(here) - 1)]), "|"]
                        hit = True
                hit = hit or found
                stages.append(stage)
                words += [*(w if _is_redirect(w) else shlex.quote(w) for w in stage), "|"]
            if hit and len(self.commands) < MAX_COMMANDS:
                self.commands[" ".join(words[:-1])] = None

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
        n = 0
        while n < len(shape):
            seg = shape[n]
            if isinstance(seg, str):
                before = shape[n - 1] if n else ""
                if seg == "(" and sums and shape[n + 1:n + 2] == ["("]:
                    # Arithmetic: on to the brackets that close it.
                    opened = 0
                    while n < len(shape):
                        opened += (shape[n] == "(") - (shape[n] == ")")
                        n += 1
                        if not opened:
                            break
                    continue
                if seg == "(":
                    inside = before if isinstance(before, list) and before[-1].endswith("$") else []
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
                segs[0], goes_on = [*goes_on, *segs[0]], []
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
        while lead < len(seg) - 1 and seg[lead] in _LEADERS:
            lead += 1
        return seg[lead:]

    def each(self, segs: list[list[str]], fed: bool, bodies: list[list[str]], depth: int) -> None:
        """:meth:`pipeline`, once for each name of a loop that it uses."""
        looped = self.loops_in([w for s in segs for w in s])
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


def _prints_full(stage: list[str]) -> bool:
    """Does an ``ls`` print paths in full? It does for files named in full,
    and the bare names in a folder for a folder."""
    run = _shell._unwrapped(stage)
    names = [w for w in _shell._without_redirects(run[1:]) if not w.startswith("-")]
    return bool(run) and _name(run[0]) == "ls" and bool(names) and all(
        os.path.isabs(w) and _WILD.search(posixpath.basename(w)) for w in names)


def _follow_through(command: str, cwd: str, roots: list[str], env: dict[str, str | None], files: bool) -> _Walk:
    """Every way through ``command``."""
    first = _Walk(cwd, env, roots, files=files)
    first.text(command)
    ways = [(name, stay) for name in range(first.names) for stay in ((False, True) if first.unsure else (False,))]
    for name, stay in ways[1:max(4, MAX_READ // max(1, first.read))]:
        _Walk(cwd, env, roots, files=files, name=name, stay=stay, seen=first).text(command)
    return first


def _settings() -> dict[str, str | None]:
    """The guard's own environment, without the values that look like a
    password or a token."""
    return {k: None if _SECRET.search(k) else v for k, v in os.environ.items()}


def spelled_out(command: str, cwd: str, roots: list[str]) -> tuple[list[str], dict[str, str]]:
    """The commands in ``command`` that would change a place under ``roots``,
    with that place in full, and the settings whose values stand in them."""
    if not isinstance(command, str) or not command.strip():
        return [], {}
    walk = _follow_through(command, cwd, roots, _settings(), True)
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
_RANK = {"allow": 0, "ask": 1, "deny": 2}
#: A value shorter than this is no secret, and taking it out would garble the reason.
_SHOWN_IN_FULL = 6


def strictest(judge: Callable[[dict[str, Any]], dict[str, Any]], call: dict[str, Any],
              roots: Callable[[], list[str]]) -> dict[str, Any]:
    """``judge``'s answer for the call as typed and for each command or path
    in it written in full, whichever is strictest. A call that cannot be
    followed is refused: a guard that breaks never lets a change through."""
    remote_paths.forget()
    worst = judge(call)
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
            lines, shown = spelled_out(args["command"], cwd, roots())
            copies = [{**args, "command": line} for line in lines if line != args["command"]]
        elif tool in ("Write", "Edit", "NotebookEdit"):
            field = next((f for f in ("file_path", "notebook_path") if isinstance(args.get(f), str) and args[f]), "")
            if field:
                places = _Walk(cwd, {}, roots(), files=True).governed(args[field])
                copies = [{**args, field: p} for p in places if p != args[field]]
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
