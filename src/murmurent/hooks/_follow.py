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

import functools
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
MAX_LOOP_NAMES = 64
MAX_LOOP_NAMES_FAR = 4
#: How many ways of writing a command in full are judged, and how much text
#: they may come to, so that a long command is still judged in a second or two.
MAX_WAYS = 6
MAX_TEXT = 60_000
#: The longest value a variable is filled in with.
MAX_VALUE = 20_000
#: How deep a command text inside a command text is followed.
MAX_DEPTH = 8

_ASSIGN = re.compile(r"([A-Za-z_]\w*)=(.*)", re.DOTALL)
_VARIABLE = re.compile(r"\$(?:\{([A-Za-z_]\w*)(?::?-([^{}]*)|(%%?/))?\}|([A-Za-z_]\w*))")
_SECRET = re.compile(r"TOKEN|SECRET|PASS|KEY|CREDENTIAL|AUTH", re.IGNORECASE)
_PWD = re.compile(r"\$\(\s*pwd(?:\s+-[LP])?\s*\)|`\s*pwd(?:\s+-[LP])?\s*`")
_HOST_PATH = re.compile(r"[\w.@-]+:")
#: Shell words that may stand in front of a command.
_LEADERS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "{", "!", "time",
                      "command", "builtin"})
_DECLARE = frozenset({"export", "local", "declare", "readonly", "typeset"})
#: These act on a link itself, not on what it leads to.
_ON_THE_LINK = frozenset({"rm", "unlink", "rmdir"})
#: These take nothing but names of files, so a number or a name with an ``=``
#: among their arguments is a file (``rm -rf 2024``, ``rm -r year=2024``).
_ONLY_FILES = _ON_THE_LINK | {"mv", "cp", "shred", "tee", "truncate", "chmod", "chown", "chgrp"}
#: Commands that change files, looked for in a command by name.
_CHANGERS = _ONLY_FILES | {"dd", "sed", "gsed", "perl", "rsync", "scp", "install"}
#: The first argument of these is a mode or an owner.
_MODE_FIRST = frozenset({"chmod", "chown", "chgrp"})
_SIZE_OPTIONS = frozenset({"-s", "--size", "-n"})
#: The words of these name no file that they change.
_ONLY_WORDS = frozenset({"echo", "printf", "grep", "egrep", "fgrep", "rg", "man", "which", "type",
                         "pip", "pip3", "uv", "conda", "mamba", "npm", "apt", "apt-get", "brew"})


@functools.lru_cache(maxsize=32)
def _words(line: str) -> tuple[tuple[tuple[bool, str], ...], bool]:
    """:func:`_shell.words`, kept: each way through a command reads it again."""
    tokens, complete = _shell.words(line)
    return tuple(tokens), complete


def _is_redirect(word: str) -> bool:
    return bool(_REDIRECT.fullmatch(word)) and not isinstance(word, _shell.Quoted)


#: Stands for the bracket that ends a ``$(...)`` until the text is put together.
_CLOSES = "\x00"


class _Walk:
    """One way through a command: where it is, and what its variables hold."""

    def __init__(self, cwd: str, env: dict[str, str | None], roots: list[str], *, links: bool, files: bool,
                 name: int = 0, stay: bool = False, seen: _Walk | None = None) -> None:
        self.cur: str | None = cwd or None      # None: a folder that is not known
        self.old: str | None = None
        self.stack: list[str | None] = []
        self.vars: dict[str, str | None] = dict(env)
        self.loops: dict[str, list[str]] = {}   # the names each loop variable takes
        self.roots = roots
        self.links = links          # judge what a link leads to, or the path as written
        self.files = files          # may the disk be looked at? (not for another machine)
        self.name = name            # which name of each ``for`` this way takes
        self.stay = stay            # does a ``cd`` that may fail, fail?
        self.names = 1              # the most names a ``for`` held that a folder or a variable depends on
        self.unsure = False         # was there a ``cd`` that may fail?
        # What an earlier way found out: where paths lie, and the names of a loop.
        self._real: dict[str, str] = seen._real if seen else {}
        self._loops: dict[tuple[Any, ...], list[str]] = seen._loops if seen else {}

    # --- words ---------------------------------------------------------------

    def expand(self, word: str) -> str | None:
        """``word`` with its variables filled in; None when one is not known.
        A shell leaves out a variable that was never set. That is done here
        only where a governed path is then left (``$NO_SUCH/<root>/f``): the
        variable may be set by a file the command reads first."""
        if "$" not in word and "`" not in word:
            return word

        never_set: list[str] = []

        def value(m: re.Match[str]) -> str:
            name = m.group(1) or m.group(4)
            held = self.cur if name == "PWD" else self.old if name == "OLDPWD" else self.vars.get(name)
            if held is None:
                if name in self.vars or name in ("PWD", "OLDPWD"):
                    raise KeyError(name)
                if m.group(2) is None:
                    never_set.append(name)
                held = m.group(2) or ""
            if m.group(3) and held.endswith("/"):
                held = held[:-1]
            return held

        try:
            filled = _VARIABLE.sub(value, word)
        except KeyError:
            return None
        rest = _VARIABLE.sub("", word)
        if "$" in rest or "`" in rest or len(filled) > MAX_VALUE:
            return None
        if never_set and not any(filled == r or filled.startswith(r.rstrip("/") + "/") for r in self.roots):
            return None
        return filled

    def real(self, path: str) -> str:
        if path not in self._real:
            try:
                self._real[path] = os.path.realpath(path)
            except (OSError, ValueError):       # no name that a disk could hold
                self._real[path] = path
        return self._real[path]

    def full(self, word: str, *, through: bool = True) -> str:
        """``word`` as a full path. With ``links``, where it really lies when
        that is in a governed folder; ``through`` also follows the last name."""
        path = os.path.expanduser(word) if word.startswith("~") else word
        if not os.path.isabs(path):
            if self.cur is None:
                return word
            path = os.path.join(self.cur, path)
        written = posixpath.normpath(path)
        if written.startswith("//"):
            written = "/" + written.lstrip("/")
        if not (self.links and self.files):
            return written
        last = posixpath.basename(path)
        if through or last in ("", ".", ".."):
            found = self.real(path)
        else:
            found = os.path.join(self.real(posixpath.dirname(path)), last)
        for root in self.roots:
            base = self.real(root)
            if found == base or found.startswith(base.rstrip("/") + "/"):
                return root.rstrip("/") + found[len(base.rstrip("/")):]
        return written

    def is_folder(self, path: str) -> bool:
        try:
            return self.files and os.path.isdir(path)
        except ValueError:
            return False

    def loops_in(self, words: list[str]) -> list[str]:
        """The loop variables of more than one name that ``words`` use."""
        used = {m.group(1) or m.group(4) for w in words if "$" in w for m in _VARIABLE.finditer(w)}
        return [v for v, held in self.loops.items() if v in used and len(held) > 1]

    def depends(self, words: list[str]) -> None:
        """Note that where we are, or a variable, depends on a loop's name."""
        self.names = max([self.names, *(len(self.loops[v]) for v in self.loops_in(words))])

    def governed(self, word: str) -> bool:
        path = self.full(word)
        return any(path == r or path.startswith(r.rstrip("/") + "/") for r in self.roots)

    # --- commands that change where we are or what is known ------------------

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
                held.sort(key=lambda v: not self.governed(v))
                self._loops[key] = held[:MAX_LOOP_NAMES if self.files else MAX_LOOP_NAMES_FAR]
            held = self._loops[key]
            self.loops[words[1]] = held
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
                path = os.path.expanduser(value)
                if os.path.isabs(path) or here:
                    target = posixpath.normpath(os.path.join(here or "/", path))
            if target and self.files and after != "&&" and not self.is_folder(target):
                # It fails unless something makes the folder first, and what
                # follows then runs where we are now.
                self.unsure = True
                if self.stay:
                    return True
        if words[0] == "pushd":
            self.stack.append(here)
        self.old, self.cur = here, target
        return True

    # --- one simple command ---------------------------------------------------

    def rewrite(self, seg: list[str], to_shell: bool, depth: int) -> list[str]:
        """The words of ``seg`` with every path in full."""
        names = [os.path.basename(w) for w in seg]
        run = _shell._unwrapped(seg)
        while run and _ASSIGN.fullmatch(run[0]):        # A=b command
            run = _shell._unwrapped(run[1:])
        start = len(seg) - len(run)     # where the command stands, behind sudo and the like
        head = os.path.basename(run[0]) if run else ""
        if "ssh" in names and head not in _CHANGERS:
            return list(seg)            # its words are for another machine
        texts = _shell._handed_to_a_shell(_shell.Command(seg))
        words_only = head in _ONLY_WORDS or (names[start + 1:start + 2] == ["-m"] and names[start + 2:start + 3] in (["pip"], ["conda"]))
        copies_far = bool({"scp", "rsync"} & set(names))
        folders = _shell.find_folders(seg)
        roots = range(folders[0], folders[0] + len(folders[1])) if folders is not None else range(0)
        follows = folders is not None and any(re.fullmatch(r"-[HP]*L", w) for w in seg)
        mark = _shell.replacement_text(seg)
        last = max((i for i, w in enumerate(seg) if not w.startswith("-")), default=0)
        out: list[str] = []
        acting = ""                     # the last word that names a command which changes files
        mode_due = runs = False
        for i, tok in enumerate(seg):
            before = seg[i - 1] if i else ""
            to_stream = _is_redirect(before) and before.endswith("&") and bool(re.fullmatch(r"\d+-?|-", tok))
            to_file = _is_redirect(before) and not to_stream
            if texts and any(tok in (t, "$" + t) for t in texts) or (to_shell and re.search(r"\s", tok)):
                # ``A=b bash -c TEXT``: the text is given A, the words beside it are not.
                kept = dict(self.vars)
                self.assign([w for w in seg[:start] if _ASSIGN.fullmatch(w)] or ["A"])
                out.append(self.text(tok, depth + 1))
                self.vars = kept
                continue
            ends = runs and (tok == ";" or (tok == "+" and before == "{}"))
            runs = (runs or tok in _shell.FIND_EXEC) and not ends
            value = self.expand(tok)
            if i <= start or to_stream or value is None or ends or _is_redirect(tok) or tok in _shell.FIND_EXEC:
                out.append(tok)
            elif to_file:
                out.append(self.full(value))
            elif i in roots:
                if mark is not None and mark.match(tok):
                    out.append(tok)
                else:
                    out.append(self.full(value, through=follows or value.endswith(("/", "/."))))
            elif mode_due and not value.startswith("-"):
                out.append(value)
                mode_due = False
            elif self._no_path(value, seg, i, acting, words_only, copies_far, folders is not None, mark):
                out.append(value)
            else:
                through = not (acting in _ON_THE_LINK and not value.endswith(("/", "/.")))
                if acting == "mv":
                    through = value.endswith(("/", "/.")) or (
                        i == last and self.is_folder(self.full(value)))
                # A variable that holds several names stands for each of them.
                parts = value.split() if value != tok and len(value.split()) > 1 else []
                out += [self.full(p, through=through) for p in [value, *parts]]
            name = os.path.basename(tok)
            # After ``rm`` such a name is a file to delete, unless something
            # else runs it (``find ... -exec``, ``xargs``).
            if name in _CHANGERS and (i <= start or not acting or folders is not None):
                acting, mode_due = name, name in _MODE_FIRST
                if i > start:
                    out[-1] = tok       # the name of a command, not of a file
        if folders is not None and not folders[1] and self.cur:
            out.insert(folders[0], self.full(self.cur))
        return out

    @staticmethod
    def _no_path(word: str, seg: list[str], i: int, acting: str, words_only: bool, copies_far: bool,
                 in_find: bool, mark: re.Pattern[str] | None) -> bool:
        """Is this word something other than the name of a file?"""
        if (not word or word.startswith("-") or words_only or "://" in word
                or (mark is not None and mark.match(word)) or (in_find and (word in _FIND_TESTS or word.startswith("{}")))
                or (copies_far and _HOST_PATH.match(word))):
            return True
        if acting in _ONLY_FILES and not in_find:
            following = seg[i + 1] if i + 1 < len(seg) else ""
            if acting == "truncate" and seg[i - 1] in _SIZE_OPTIONS:
                return True
            return word.isdigit() and _is_redirect(following)
        return "=" in word or bool(_AMOUNT.fullmatch(word))

    @staticmethod
    def join(words: list[str]) -> str:
        return " ".join(w if _is_redirect(w) else shlex.quote(w[:-1]) + "$" if len(w) > 1 and w.endswith("$")
                        else w if w == "$" else shlex.quote(w) for w in words)

    # --- a whole command text -------------------------------------------------

    def text(self, line: str, depth: int = 0) -> str:
        """``line`` with every path in full. A text handed to a shell starts
        where we are, and its own ``cd`` ends with it."""
        if depth > MAX_DEPTH:
            return line
        line = _PWD.sub("${PWD}", line)
        tokens, complete = _words(line)
        shape: list[str | list[str]] = []
        for is_operator, tok in tokens:
            if is_operator:
                shape.append(tok)
            elif shape and isinstance(shape[-1], list):
                shape[-1].append(tok)
            else:
                shape.append([tok])
        kept = (self.cur, self.old, list(self.stack), dict(self.vars)) if depth else None
        brackets: list[tuple[Any, ...]] = []
        holders: list[list[str]] = []   # the command each open bracket stands in, for ``rm $(...) f``
        each: list[str] = []            # a command of a loop, once for each name
        goes_on: list[str] = []         # the command that goes on after a bracket that just closed
        out: list[str] = []
        stages: list[list[str]] = []
        for n, seg in enumerate(shape):
            if isinstance(seg, str):
                inside = seg == "(" and n > 0 and isinstance(shape[n - 1], list) and shape[n - 1][-1].endswith("$")
                goes_on = holders.pop() if seg == ")" and holders else []
                if seg == "(":
                    brackets.append((self.cur, self.old, list(self.stack), dict(self.vars)))
                    holders.append(list(shape[n - 1]) if inside else [])
                elif seg == ")" and brackets:
                    self.cur, self.old, self.stack, self.vars = brackets.pop()
                if inside and out:
                    out[-1] += "("      # ``$(`` stays one sign
                elif seg == ")" and goes_on:
                    out.append(_CLOSES)
                elif seg in ("|", "|&", "(", ")"):
                    out.append(seg)
                elif out and out[-1] not in (";", "|", "|&") and not out[-1].endswith("("):
                    out.append(";")
                if each and seg not in ("|", "|&", "(", ")"):
                    out += [*(x for one in each for x in (one, ";"))]
                    each = []
                if seg not in ("|", "|&"):
                    stages = [[seg]] if seg == ")" else []
                continue
            after = shape[n + 1] if n + 1 < len(shape) else ""
            piped = after in ("|", "|&") or (n > 0 and shape[n - 1] in ("|", "|&"))
            lead = 0
            while lead < len(seg) - 1 and seg[lead] in _LEADERS:
                lead += 1
            words = seg[lead:]
            if goes_on:
                # Written as a command of its own, for a guard to see its words
                # beside the name of the command.
                whole = [*goes_on, *seg]
                stages.append(self.rewrite(whole, False, depth))
                out += [";", self.join(stages[-1])]
                shape[n], goes_on = whole, []
                continue
            here = (self.cur, self.old, list(self.stack))
            if self.move(words, after if isinstance(after, str) else ""):
                if piped:               # a command of a pipe runs in a shell of its own
                    self.cur, self.old, self.stack = here
                out.append(shlex.join([*seg[:lead], "cd", self.cur or "."]))
                stages.append(["cd"])
                continue
            if self.loop(words):
                # Only the name that is tried: the list may be a long one.
                held = self.vars.get(words[1]) if words[0] != "read" and len(words) > 1 else None
                out.append(shlex.join(["for", words[1], "in", held]) if held else "true")
                stages.append(["set"])
                continue
            if self.assign(words):
                filled = [self.expand(w) for w in words]
                out.append(shlex.join([*seg[:lead], *(w if f is None else f for w, f in zip(words, filled))]))
                stages.append(["set"])
                continue
            following = shape[n + 2] if after in ("|", "|&") and n + 2 < len(shape) else []
            next_run = _shell._unwrapped(following) if isinstance(following, list) else []
            to_shell = bool(next_run) and os.path.basename(next_run[0]) in _shell._SHELLS
            for name in self.loops_in(seg):
                held = self.vars.get(name)
                for value in self.loops[name]:
                    self.vars[name] = value
                    each.append(self.join(self.rewrite(seg[lead:], to_shell, depth)))
                self.vars[name] = held
            words = self.rewrite(seg, to_shell, depth)
            if (any(os.path.basename(w) in _shell.FEEDERS for w in seg) and self.cur
                    and not (out and out[-1] in ("|", "|&") and _names_in_full(stages))):
                # A bare name from a pipe, or from a file of names, is looked
                # for in the folder this runs in.
                out += ["echo " + shlex.quote(self.full(self.cur)), "|"]
            stages.append(words)
            out.append(self.join(words))
        if kept is not None:
            self.cur, self.old, self.stack, self.vars = kept
        for one in each:
            out += [";", one]
        while out and out[-1] == ";":
            out.pop()
        rewritten = " ".join(out).replace("$( ", "$(").replace(" " + _CLOSES, ")").replace(_CLOSES, ")")
        return rewritten if complete else f"{rewritten}\n{line}"


def spelled_out(command: str, cwd: str, roots: list[str], env: dict[str, str | None] | None = None,
                files: bool = True) -> list[str]:
    """Every way of writing ``command`` with its paths in full, without the
    one that is as typed. Usually one; more when a path runs through a link,
    a ``for`` holds several names, or a ``cd`` may fail."""
    if not command or not command.strip():
        return []
    if env is None:
        # Only settings that name a folder: the reason for a refusal shows the
        # path, and a password or a token has no place there.
        env = {k: v if v.startswith("/") and not _SECRET.search(k) else None for k, v in os.environ.items()}
    walks = [_Walk(cwd, env, roots, links=links, files=files) for links in ((True, False) if files else (False,))]
    found = {walk.text(command): None for walk in walks}
    first = walks[0]
    others = [(name, stay) for name in range(first.names) for stay in ((False, True) if first.unsure else (False,))]
    for name, stay in others[1:]:
        if len(found) >= MAX_WAYS or sum(map(len, found)) > MAX_TEXT:
            break
        found[_Walk(cwd, env, roots, links=files, files=files, name=name, stay=stay, seen=first).text(command)] = None
    found.pop(command, None)
    return list(found)


_FAR = re.compile(r"(?<![\w-])(?:ssh|scp|rsync)(?![\w-])")


def for_another_machine(command: str) -> list[str]:
    """``command`` with the variables it sets itself filled in, for a command
    sent elsewhere: ``D=<folder>; ssh server "rm $D/f"`` is filled in here
    before it is sent. Nothing when it sends none, or sets none."""
    if not isinstance(command, str) or not _FAR.search(command) or "$" not in command:
        return []
    walk = _Walk("", {}, [], links=False, files=False)
    for _, word in _words(command)[0]:
        if _ASSIGN.fullmatch(word):
            walk.assign([word])

    def value(m: re.Match[str]) -> str:
        held = walk.vars.get(m.group(1) or m.group(4))
        return m.group(0) if held is None else held

    filled = _VARIABLE.sub(value, command)
    return [filled] if filled != command and len(filled) <= len(command) + MAX_TEXT else []


#: Set on a call that is a spelled-out copy: what it does on another machine
#: was judged with the call as typed.
SPELLED_OUT = "_spelled_out"
#: Added to the reason for a refusal that only the full path brought out.
HOW = " (the path in full, worked out from the folder the command runs in, its variables and links)"
_RANK = {"allow": 0, "ask": 1, "deny": 2}


def strictest(judge: Callable[[dict[str, Any]], dict[str, Any]], call: dict[str, Any],
              roots: Callable[[], list[str]]) -> dict[str, Any]:
    """``judge``'s answer for the call as typed and for each way of spelling
    it out, whichever is strictest. When a command cannot be spelled out, the
    member is asked, unless it was refused as typed."""
    remote_paths.forget()
    worst = judge(call)
    if worst.get("decision") == "deny":
        return worst
    tool = call.get("tool_name") or call.get("tool") or ""
    key = "tool_input" if call.get("tool_input") else "args"
    args = call.get(key) or {}
    cwd = call.get("cwd") if isinstance(call.get("cwd"), str) else ""

    def spell() -> list[dict[str, Any]]:
        copies: list[dict[str, Any]] = []
        if tool == "Bash" and isinstance(args.get("command"), str):
            copies = [{**args, "command": line} for line in spelled_out(args["command"], cwd, roots())]
        elif tool in ("Write", "Edit", "NotebookEdit"):
            field = next((f for f in ("file_path", "notebook_path") if isinstance(args.get(f), str) and args[f]), "")
            if field:
                for links in (True, False):
                    path = _Walk(cwd, {}, roots(), links=links, files=True).full(args[field])
                    if path != args[field]:
                        copies.append({**args, field: path})
        return copies

    try:
        copies = spell()
    except Exception:  # noqa: BLE001 - whatever stops it, the call is not let through unseen
        return worst if worst.get("decision") == "ask" else {
            "decision": "ask", "reason": "the guard could not work out which files this command means"}
    for copy in copies:
        answer = judge({**call, key: copy, SPELLED_OUT: True})
        if _RANK[answer.get("decision", "allow")] > _RANK[worst.get("decision", "allow")]:
            worst = {**answer, "reason": answer.get("reason", "") + HOW}
        if worst.get("decision") == "deny":
            break
    return worst


def on_another_machine(view: str, root: str) -> list[str]:
    """``view``, a command as another machine runs it, and the ways of
    spelling it out. Only its data root is known there, and its disk is not
    looked at."""
    env = {"MURMURENT_DATA_ROOT": root, "MURMURENT_LAB_VM_ROOT": root}
    return [view, *spelled_out(view, "", [root], env, files=False)]
