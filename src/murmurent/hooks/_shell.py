"""
Purpose: Shared shell-command parsing for the data hooks (raw_guard,
         protected_paths, data_root_guard): split a command line into
         pipelines and simple commands; recognize commands that change files
         in place (sed -i, perl -i) or delete what they find (find -delete,
         find -exec rm); read the paths a pipe hands to a command through
         xargs or parallel; and say how a target relates to a folder (in it,
         or holding it).
Author: Mike Hallett (with Claude Code); quoting, pipelines, piped paths and
        folder relations by Eliseos Mucaki (with Claude Code), 2026-12-22
Date: 2026-12-09
Input: a Bash command string.
Output: lists of tokens, and the paths a command would change.

Splitting on ``;``, ``&&``, ``||``, ``|``, ``&`` and newlines keeps one
command's arguments from being read as another's, so ``mv a b; ls <governed>``
is not taken as a move of the governed file.

Everything here reads the text of a command and nothing else: no file system
access, no symlink chasing, no variable or command substitution. A relative
path is not resolved against a working directory. ``_follow`` does all three,
and hands the guards the command with its paths in full.

A command is read a line at a time. The text of a here-document is read the
same way, as far as the word that ends it and no further, so that an
apostrophe in it cannot swallow the commands that follow; and when a line
holds a quote that never closes, that line is left out and the rest is still
read (``read`` then says the command was not read in full, and the hooks add
their coarse check of the whole text).
"""

from __future__ import annotations

import fnmatch
import functools
import os
import re
import shlex
from pathlib import Path
from typing import NamedTuple

OPERATORS = {";", "&&", "||", "|", "&", "|&", ";;", "\n", "(", ")"}
PIPES = {"|", "|&"}
IN_PLACE_EDITORS = {"sed", "gsed", "perl", "ruby"}
FIND_MUTATING_ACTIONS = {"-delete"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
FIND_EXEC_DELETING = {"rm", "unlink", "mv", "shred"}
FIND_EXEC_MUTATING = FIND_EXEC_DELETING | {"truncate", "chmod", "chown", "chgrp",
                                           "sed", "gsed", "perl", "tee", "dd"}
#: Commands that run another command on the paths they read from a pipe.
FEEDERS = {"xargs", "gxargs", "parallel"}
#: Options of xargs and parallel that take a value as their next word.
_FEEDER_VALUE_OPTIONS = {"-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s", "-j", "-N", "-S",
                         "--arg-file", "--delimiter", "--max-args",
                         "--max-procs", "--max-chars", "--jobs", "--colsep"}
#: Commands that only read the files they are given. A pipe that ends in one
#: of these through xargs changes nothing.
READERS = {"cat", "zcat", "bzcat", "xzcat", "head", "tail", "wc", "grep", "egrep", "fgrep",
           "zgrep", "rg", "ag", "ack", "ls", "echo", "printf", "file", "stat", "du", "md5sum",
           "sha1sum", "sha256sum", "sha512sum", "cksum", "basename", "dirname", "realpath",
           "readlink", "diff", "cmp", "od", "xxd", "strings", "test"}
#: Commands that only start another command, and the shell words that may
#: stand in front of one (``do find ...``, ``{ find ...``).
_WRAPPERS = {"sudo", "doas", "nice", "ionice", "env", "time", "command", "builtin", "exec", "nohup",
             "stdbuf", "unbuffer", "timeout", "taskset", "chrt", "setsid", "numactl", "busybox",
             "do", "then", "else", "elif", "if", "while", "until", "{", "!"}
#: Shells that take a command as one quoted string (``sh -c 'rm "$1"'``).
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
#: Commands that print every path beneath the folders they are given.
_LISTERS = {"du", "fd", "fdfind", "tree", "rg", "ag", "ack"}
#: The same, when given -r or -R.
_GREPS = {"grep", "egrep", "fgrep", "zgrep"}
#: A count, a duration or a range: the value of a wrapper's option.
_NUMBER = re.compile(r"\d[\w.,:\-]*")
#: Options whose value is a separator character, not a path.
_DELIMITER_OPTIONS = {"-d", "-F", "-t", "--delimiter", "--field-separator", "--output-delimiter"}
#: Words that open a group of commands, and the word that closes each.
_GROUP_OPENERS = {"{": "}", "for": "done", "while": "done", "until": "done", "select": "done",
                  "if": "fi", "case": "esac"}
_GROUP_CLOSERS = frozenset(_GROUP_OPENERS.values())
#: Shell words after which a group may open inside a command already begun
#: (``do for ...``, ``then if ...``, ``{ { ...``).
_GROUP_LEADERS = frozenset({"do", "then", "else", "elif", "!", "time", "{", "if", "while", "until"})
#: Per in-place editor, the option letters that take the rest of their word
#: as a value. An ``i`` after one of them belongs to that value. Letters
#: that take one character at most (perl -d, ruby -W and -K) are not here:
#: option reading goes on after them.
_VALUE_LETTERS = {"perl": "eEIFmMxCD", "ruby": "eEIFrxC", "sed": "efl", "gsed": "efl"}
#: What GNU parallel replaces with a piped word: {}, {.}, {/}, {//}, {1}.
_BRACES = r"\{[^{}\s]*\}"
#: How deep a here-document inside a here-document is still read as one.
_MAX_HEREDOC_DEPTH = 8
#: ``chmod -R`` and the like. A small ``-r`` is a mode there, not "recursive".
_CAPITAL_R = re.compile(r"^-[A-Za-z]*R[A-Za-z]*$")
#: ``rm -r``, ``-R``, ``-rf``, ``-fr``.
_ANY_R = re.compile(r"^-[A-Za-z]*[rR][A-Za-z]*$")
_WILDCARDS = frozenset("*?[")

_PUNCTUATION = "();<>|&"
#: Private-use characters that stand for punctuation the shell reads as plain
#: text (quoted or escaped), so that the tokenizer does not split on it.
_MASK = {c: chr(0xE000 + i) for i, c in enumerate(_PUNCTUATION)}
_UNMASK = str.maketrans({v: k for k, v in _MASK.items()})


class Command(list):
    """One simple command as a list of tokens, with the words a pipe hands
    it: ``piped``, and ``roots``, the ones among them that stand for
    everything beneath them (the folders an upstream ``find`` searched)."""

    piped: list[str]
    roots: list[str]
    continues: bool

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.piped, self.roots, self.continues = [], [], False


# ---------------------------------------------------------------------------
# Splitting a command line
# ---------------------------------------------------------------------------


class _Scan:
    """Reads the text of a command as bash would and rewrites it so that the
    tokenizer splits it the same way.

    Four things the tokenizer gets wrong on its own. A ``#`` starts a comment
    only at the start of a word, and the comment ends with its line. A
    backslash at the end of a line continues the command on the next one. A
    newline otherwise ends a command, like ``;``. And punctuation that is
    quoted or escaped (``\\(``, ``\\;``, ``'|'``) is plain text, as in
    ``find . \\( -name a -o -name b \\) -delete``; it is masked here and
    restored once the command is split."""

    def __init__(self) -> None:
        self.out: list[str] = []
        self.quote = ""             # the quote character we are inside, if any
        self.word_start = True      # would a # here start a comment?
        self.continued = False      # did the text end in a backslash and a newline?
        self.heredocs: list[tuple[str, bool]] = []     # (end word, are leading tabs dropped)
        self.fed = 0                # how many pieces of text were fed (the caller feeds lines)
        self.quote_line = 0         # which of them the quote we are inside opened on

    @property
    def open(self) -> bool:
        """Does the command go on with the next line?"""
        return bool(self.quote) or self.continued

    def text(self) -> str:
        return "".join(self.out)

    def feed(self, text: str) -> None:
        out, n, i = self.out, len(text), 0
        line, self.fed = self.fed, self.fed + 1
        while i < n:
            c = text[i]
            self.continued = False
            if self.quote == "'":
                if c == "'":
                    self.quote = ""
                out.append(_MASK.get(c, c))
                i += 1
                continue
            if c == "\\":
                nxt = text[i + 1:i + 2]
                i += 2
                if nxt == "\n":            # a backslash and a newline: the line goes on
                    self.continued = True
                elif nxt:
                    out.append(c + _MASK.get(nxt, nxt))
                    self.word_start = False
                continue
            if self.quote == '"':
                if c == '"':
                    self.quote = ""
                out.append(_MASK.get(c, c))
                i += 1
                continue
            if c in "'\"":
                self.quote, self.quote_line = c, line
                out.append(c)
                self.word_start = False
            elif c == "#" and self.word_start:
                while i < n and text[i] != "\n":
                    i += 1
                continue
            elif c == "\n":
                out.append(" ; ")
                self.word_start = True
            else:
                if (c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i)
                        and text[i - 1:i] != "<"
                        and not (("((" in text or "let" in text) and _is_shift(text[:i]))):
                    self._heredoc(text, i + 2)
                out.append(c)
                self.word_start = c in " \t" or c in _PUNCTUATION
            i += 1

    def _heredoc(self, text: str, k: int) -> None:
        """Note the word that ends the here-document opened just before
        ``text[k]`` (``<<EOF``, ``<<-EOF``, ``<< 'EOF'``)."""
        strip_tabs = text.startswith("-", k)
        k += strip_tabs
        while text[k:k + 1] in (" ", "\t"):
            k += 1
        end = k
        while end < len(text) and text[end] not in " \t\n;&|()<>":
            end += 1
        word = re.sub(r"['\"\\]", "", text[k:end])
        if word:
            self.heredocs.append((word, strip_tabs))


def _is_shift(before: str) -> bool:
    """Is a ``<<`` that follows ``before`` on its line arithmetic, not the
    start of a here-document? ``x=$((1<<2))``, ``(( n = 1 << 3 ))``,
    ``let n=1<<3``."""
    return (before.count("((") > before.count("))")
            or re.search(r"(?:^|[\s;&|(])let\s[^;&|]*$", before) is not None)


def _readable(command: str) -> tuple[str, bool]:
    """``command`` rewritten for the tokenizer, and whether all of it could
    be read.

    The command is read a line at a time; a line that leaves a quote open, or
    ends in a backslash, takes the next line with it. A line with a quote
    that never closes is left out, with the lines it continued, so that the
    lines after it are still read.

    The text of a here-document is read the same way, as far as the word
    that ends it and no further. It may be commands (``bash <<EOF``), where a
    quote runs over several lines as anywhere else; it may be plain text
    (``cat <<EOF``), where an apostrophe is no quote at all, and stopping at
    the end word keeps that apostrophe from swallowing the commands that
    follow the here-document.

    Finding that a quote never closes means reading on to the end of the
    text, and reading then goes on after the line the quote opened on. A
    quote that never closes has no quote of its kind anywhere after it, so
    this happens at most twice in one text, once for each kind of quote, and
    the time taken stays in proportion to the length of the command."""
    lines = command.split("\n")
    pieces: list[str] = []
    complete = _read_lines(lines, 0, len(lines), pieces, 0)
    return "".join(pieces), complete


def _read_lines(lines: list[str], start: int, limit: int, pieces: list[str], depth: int) -> bool:
    """Read ``lines[start:limit]`` into ``pieces``; were all of them read?"""
    complete, i = True, start
    while i < limit:
        scan, j = _Scan(), i
        while j < limit:
            scan.feed(lines[j] + "\n")
            j += 1
            if not scan.open:
                break
        if scan.quote:
            complete = False
            i += scan.quote_line + 1
            continue
        pieces.append(scan.text())
        i = j
        if depth >= _MAX_HEREDOC_DEPTH:
            continue            # too deep to follow: what comes next is read as plain lines
        for end_word, strip_tabs in scan.heredocs:
            end = i
            while end < limit and (lines[end].lstrip("\t") if strip_tabs else lines[end]) != end_word:
                end += 1
            complete = _read_lines(lines, i, end, pieces, depth + 1) and complete
            i = min(end + 1, limit)
    return complete


def _split_operators(run: str) -> list[str]:
    """A run of operator characters as the operators the shell reads:
    ``)|`` is ``)`` then ``|``."""
    out: list[str] = []
    i = 0
    while i < len(run):
        two = run[i:i + 2]
        if run[i] not in "()" and two in ("&&", "||", "|&", ";;"):
            out.append(two)
            i += 2
        else:
            out.append(run[i])
            i += 1
    return out


class Quoted(str):
    """A word with an operator character in quotes (``'>'``): a plain word,
    for a caller that writes the command out again."""


def _lex(text: str) -> list[tuple[bool, str]] | None:
    """Text from :func:`_readable` as ``(is_operator, word)`` pairs. None when
    the tokenizer cannot read it after all."""
    lex = shlex.shlex(text, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        raw = list(lex)
    except ValueError:
        return None
    out: list[tuple[bool, str]] = []
    for tok in raw:
        if tok and set(tok) <= set(";&|()"):
            out += [(True, op) for op in _split_operators(tok)]
        else:
            word = tok.translate(_UNMASK)
            out.append((False, word if word == tok else Quoted(word)))
    return out


class _Group:
    """What is known while the commands of one group are read. The whole
    command line is the outermost group."""

    def __init__(self, closer: str, inherit: list[tuple[str, bool]]) -> None:
        self.closer = closer            # the token that ends the group
        self.inherit = inherit          # what a pipe hands the group as a whole
        self.upstream: list[tuple[str, bool]] = []    # words before the last | of the pipeline being read
        self.element: list[tuple[str, bool]] = []     # words since that |
        self.everything: list[tuple[str, bool]] = []  # every word in the group


def words(command: str) -> tuple[list[tuple[bool, str]], bool]:
    """``command`` as ``(is_operator, text)`` pairs in the order written, and
    whether all of it could be read. An operator is one of ``;``, ``&&``,
    ``||``, ``|``, ``|&``, ``&``, ``;;``, ``(`` and ``)``; a newline comes
    back as ``;``. For a caller that rewrites the words of a command and
    must keep its shape (see :func:`read` for the lines that are left out)."""
    text, complete = _readable(command)
    tokens = _lex(text)
    if tokens is None:
        return [], False
    return tokens, complete


def read(command: str) -> tuple[list[list[Command]], bool]:
    """The pipelines of ``command``, and whether all of it could be read.

    Each pipeline is the simple commands that a ``|`` joins, in order, and
    each simple command a list of tokens (a :class:`Command`, which also
    knows the words a pipe hands it). A bracket ends a pipeline here, as
    every other operator but ``|`` does, so ``( a ) | b`` comes back as two;
    ``b`` still knows that ``a`` feeds it.

    When a line holds a quote that never closes, that line is left out, the
    rest comes back, and the second value is False."""
    tokens, complete = words(command)
    return _pipelines(tokens), complete


def pipelines(command: str) -> list[list[Command]] | None:
    """The pipelines of ``command`` (see :func:`read`), or None when not all
    of it could be read (unbalanced quotes)."""
    found, complete = read(command)
    return found if complete else None


def _pipelines(tokens: list[tuple[bool, str]]) -> list[list[Command]]:
    out: list[list[Command]] = [[]]
    groups = [_Group("", [])]
    cur: Command | None = None
    after_pipe = False          # was the last operator a pipe?
    continuation = False        # does the next command go on from a group that just closed?

    def close_group() -> None:
        inner = groups.pop()
        groups[-1].element += inner.everything
        groups[-1].everything += inner.everything

    def end_command() -> None:
        nonlocal cur
        if cur is not None:
            words = _feeding_words(cur)
            groups[-1].element += words
            groups[-1].everything += words
            cur = None

    for is_operator, text in tokens:
        if not is_operator:
            if cur is None:
                if continuation:
                    pass
                elif text in _GROUP_OPENERS:
                    groups.append(_Group(_GROUP_OPENERS[text], groups[-1].inherit + groups[-1].upstream))
                elif text in _GROUP_CLOSERS and len(groups) > 1 and groups[-1].closer == text:
                    close_group()
                    continuation = True
                cur = Command()
                cur.continues = continuation
                feeding = groups[-1].inherit + groups[-1].upstream
                cur.piped = [word for word, _ in feeding]
                cur.roots = [word for word, deep in feeding if deep]
                out[-1].append(cur)
                continuation = False
            elif text in _GROUP_OPENERS and all(word in _GROUP_LEADERS for word in cur):
                # A group that opens inside one: "do for ...", "then if ...".
                # Without its own entry, its closing word would end the outer
                # group early and the words inside would be lost at the next ;
                groups.append(_Group(_GROUP_OPENERS[text], groups[-1].inherit + groups[-1].upstream))
            cur.append(text)
            after_pipe = False
            continue
        end_command()
        if text in PIPES:
            groups[-1].upstream += groups[-1].element
            groups[-1].element = []
            after_pipe, continuation = True, False
            continue
        if text == ";" and after_pipe:
            continue            # a line that ends in | goes on with the next line
        if text == "(":
            groups.append(_Group(")", groups[-1].inherit + groups[-1].upstream))
            continuation = False
        elif text == ")":
            if len(groups) > 1 and groups[-1].closer == ")":
                close_group()
                continuation = True
        else:                   # ; && || & ;; : the pipeline is over
            groups[-1].upstream, groups[-1].element = [], []
            continuation = False
        after_pipe = False
        if out[-1]:
            out.append([])
    end_command()
    return [pipeline for pipeline in out if pipeline]


def segments(command: str) -> list[Command] | None:
    """The simple commands of ``command``, each as a list of tokens.

    Returns None when the line cannot be parsed (unbalanced quotes)."""
    found = pipelines(command)
    if found is None:
        return None
    return [seg for pipeline in found for seg in pipeline]


def _name(tok: str) -> str:
    return tok.rsplit("/", 1)[-1]


def _first_known(run: list[str], known: set[str] | frozenset[str]) -> tuple[str, list[str]]:
    """``(name, arguments)`` of the command that ``run`` starts, when it is
    one of ``known``; ``("", [])`` otherwise, and when it only reads
    (``cat``, ``grep``, ``wc``).

    ``run`` is what something else was told to run: the words after the
    options of ``xargs``, or after ``-exec`` in a ``find``. The command may
    sit behind wrappers with options of their own (``sudo -u someone nice -n
    19 rm``), so it is looked for among the first words, passing over
    wrappers, options, numbers and assignments. A command handed over as one
    quoted string (``parallel 'echo {}; rm {}'``, ``sh -c 'rm "$1"'``) is
    read as the command line it is.

    A command that only reads ends the search, so its arguments are not
    taken for a command (``xargs grep -n rm``). Directly after an option it
    may be that option's value instead (``sudo -u test rm``), and the search
    goes on."""
    counted, shell_seen = 0, False
    for k, word in enumerate(run):
        name = _name(word)
        if (word.startswith("-") or name in _WRAPPERS or _NUMBER.fullmatch(word)
                or ("=" in word and not any(ch.isspace() for ch in word))):
            continue
        if name in known:
            return name, run[k + 1:]
        if any(ch.isspace() for ch in word) and (not counted or shell_seen):
            for inner in segments(word) or []:
                if list(inner) == [word]:
                    continue    # a no-break space or the like: the shell does not split there
                found = _first_known(list(inner), known)
                if found[0]:
                    return found
        elif name in READERS and not (k and run[k - 1].startswith("-")):
            return "", []
        shell_seen = shell_seen or name in _SHELLS
        counted += 1
        if counted == 3:
            break
    return "", []


def until_semicolon(args: list[str]) -> list[str]:
    """``args`` up to a ``;`` that stands as a word of its own. Such a word
    is the end of the command that a ``find -exec`` runs, so what follows it
    belongs to the ``find``."""
    return args[:args.index(";")] if ";" in args else args


def copy_destinations(args: list[str]) -> list[str]:
    """Where a ``cp``, ``rsync`` or ``install`` with these arguments writes:
    its last argument that is not an option. When the command is one that a
    ``find -exec`` runs, that is the last one before the ``;``; both are
    given then."""
    found: list[str] = []
    for candidates in (args, until_semicolon(args)):
        positionals = [a for a in candidates if not a.startswith("-")]
        if positionals and positionals[-1] not in found:
            found.append(positionals[-1])
    return found


def _unwrapped(seg: list[str]) -> list[str]:
    """``seg`` without the commands that only start another one in front of
    it: ``sudo``, ``nice -n 19``, ``env A=b``."""
    i = 0
    while i < len(seg) and _name(seg[i]) in _WRAPPERS:
        i += 1
        while i < len(seg) and (seg[i].startswith("-") or "=" in seg[i]
                                or re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", seg[i])):
            i += 1
    return seg[i:]


# ---------------------------------------------------------------------------
# Commands that change the files they are given
# ---------------------------------------------------------------------------


def _asks_in_place(editor: str, option: str) -> bool:
    """Does this option of ``editor`` ask for an in-place edit? ``-i``,
    ``-i.bak`` and ``--in-place`` do, and so does an ``i`` among single
    letters (``-pi``, ``-0pi``, ``-ni``). An ``i`` in the value of another
    option does not: ``perl -Mbigint``, ``perl -Ilib``, ``sed -finit.sed``."""
    if option.startswith("--"):
        return option == "--in-place" or option.startswith("--in-place=")
    letters = option[1:]
    if editor == "perl":        # -0 takes digits, written in hexadecimal after an x
        letters = re.sub(r"0[xX][0-9A-Fa-f]*", "", letters)
    elif editor == "ruby":      # -K takes one letter, and the options go on after it
        letters = re.sub(r"K.", "", letters)
    for letter in letters:
        if letter == "i":
            return True
        if letter in _VALUE_LETTERS.get(editor, "") or not (letter.isascii() and letter.isalnum()):
            return False
    return False


def _in_place_args(seg: list[str]) -> list[str] | None:
    """The non-option arguments of an in-place edit, or None when ``seg`` is
    not one."""
    for i, tok in enumerate(seg):
        editor = _name(tok)
        if editor in IN_PLACE_EDITORS:
            args = seg[i + 1:]
            if any(_asks_in_place(editor, a) for a in args if a.startswith("-")):
                return [a for a in args if not a.startswith("-")]
    return None


def edits_in_place(seg: list[str]) -> bool:
    """Is ``seg`` an in-place edit (``sed -i``, ``perl -pi``)?"""
    return _in_place_args(seg) is not None


def in_place_targets(seg: list[str]) -> list[str]:
    """Arguments of an in-place edit (``sed -i``, ``perl -pi``), else []."""
    return _in_place_args(seg) or []


def _find_roots_start(args: list[str]) -> int:
    """How many of a ``find``'s arguments come before its folders."""
    i = 0
    while i < len(args):
        if args[i] in ("-H", "-L", "-P", "--") or re.fullmatch(r"-O\d*", args[i]):
            i += 1
        elif args[i] == "-D":
            i += 2
        else:
            break
    return i


def _find_roots(args: list[str]) -> list[str]:
    """The folders a ``find`` with these arguments starts from."""
    roots: list[str] = []
    for a in args[_find_roots_start(args):]:
        if a.startswith("-") or a in ("(", "!"):
            break
        roots.append(a)
    return roots


def find_folders(seg: list[str]) -> tuple[int, list[str]] | None:
    """For the first ``find`` in ``seg``: where in ``seg`` its folders are
    written (or would be), and the folders. None when ``seg`` has no
    ``find``. A ``find`` with no folder searches the folder it runs in; a
    caller that knows that folder can write it in at the place given."""
    for i, tok in enumerate(seg):
        if _name(tok) == "find":
            args = seg[i + 1:]
            return i + 1 + _find_roots_start(args), _find_roots(args)
    return None


def _mutating_finds(seg: list[str], outer: tuple[str, ...] = (),
                    depth: int = 0) -> list[tuple[str, list[str], list[str]]]:
    """Every ``find`` in ``seg`` that deletes or changes what it finds, as
    ``(action, its own arguments, the folders it searches)``.

    A ``find`` may run another (``find A -exec find B -delete \\;``). The
    words between ``-exec`` and its ``;`` belong to the command run there, so
    a ``-delete`` among them is the inner find's. An inner find that names
    ``{}``, a relative folder or no folder at all acts on what the outer one
    searches (``outer``), so the outer find's folders count as its own."""
    for i, tok in enumerate(seg):
        if _name(tok) != "find":
            continue
        args = seg[i + 1:]
        roots: list[str] = []
        named = _find_roots(args)
        for root in named:
            # In a find that a find runs, {} is what the outer one found, and
            # a relative folder is where the outer one stands (-execdir) or
            # somewhere this module cannot place: both count as the outer
            # find's folders.
            if outer and (root.startswith("{}") or not os.path.isabs(os.path.expanduser(root))):
                roots += [folder for folder in outer if folder not in roots]
            if not root.startswith("{}") or not outer:
                roots.append(root)
        if outer and not named:     # no folder: the one the outer find runs it in
            roots += list(outer)
        own: list[str] = []
        inner: list[tuple[str, list[str], list[str]]] = []
        action, j = "", 0
        while j < len(args):
            a = args[j]
            if a in FIND_EXEC:
                end = next((k for k in range(j + 1, len(args)) if args[k] in (";", "+")), len(args))
                run = args[j + 1:end]
                name, rest = _first_known(run, FIND_EXEC_MUTATING | {"find"})
                if name == "find":
                    if depth < 4:
                        inner += _mutating_finds([name, *rest], tuple(roots), depth + 1)
                elif name in FIND_EXEC_DELETING:
                    action = "delete"
                elif name:
                    action = action or "change"
                if end == len(args):    # no ; or +: what follows may be the find's own
                    own += run
                    if any(word in FIND_MUTATING_ACTIONS for word in run):
                        action = "delete"
                j = end + 1
                continue
            own.append(a)
            if a in FIND_MUTATING_ACTIONS:
                action = "delete"
            j += 1
        return ([(action, own, roots)] if action else []) + inner
    return []


def find_runs(seg: list[str], known: set[str] | frozenset[str],
              depth: int = 0) -> list[tuple[str, list[str]]]:
    """The commands among ``known`` that a ``find`` in ``seg`` runs on what it
    finds (``-exec``, ``-execdir``, ``-ok``), each as its name and arguments
    without the ``;`` or ``+`` that ends it. A find that the find runs is
    read too."""
    for i, tok in enumerate(seg):
        if _name(tok) != "find":
            continue
        args, found, j = seg[i + 1:], [], 0
        while j < len(args):
            if args[j] not in FIND_EXEC:
                j += 1
                continue
            end = next((k for k in range(j + 1, len(args)) if args[k] in (";", "+")), len(args))
            name, rest = _first_known(args[j + 1:end], set(known) | {"find"})
            if name == "find":
                if depth < 4:
                    found += find_runs([name, *rest], known, depth + 1)
            elif name:
                found.append((name, rest))
            j = end + 1
        return found
    return []


def find_action(seg: list[str]) -> str:
    """What a ``find`` does to the files it finds: ``"delete"`` (``-delete``,
    or ``-exec`` of rm, unlink, shred or mv), ``"change"`` (``-exec`` of a
    command that rewrites them), or ``""`` when it only reads. A find that
    another find runs counts as well."""
    actions = [action for action, _own, _roots in _mutating_finds(seg)]
    return "delete" if "delete" in actions else (actions[0] if actions else "")


def find_mutation_targets(seg: list[str]) -> list[str]:
    """The search roots of a ``find`` that deletes or changes what it finds,
    and of any such ``find`` that it runs."""
    targets: list[str] = []
    for _action, _own, roots in _mutating_finds(seg):
        targets += [root for root in roots if root not in targets]
    return targets


def find_prune_is_void(seg: list[str]) -> bool:
    """Does a deleting ``find`` use ``-prune`` where it has no effect?

    ``-delete`` turns on depth-first order (as do ``-depth`` and ``-d``), in
    which ``find`` handles a folder's contents before the folder itself, so a
    ``-prune`` meant to skip a folder skips nothing."""
    return any("-prune" in own and any(a in ("-delete", "-depth", "-d") for a in own)
               for _action, own, _roots in _mutating_finds(seg))


def mv_sources(args: list[str]) -> list[str]:
    """The paths ``mv`` moves away: every argument but the destination (the
    last one, or the value of ``-t`` / ``--target-directory``)."""
    args = until_semicolon(args)
    sources: list[str] = []
    named_target = False
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-t", "--target-directory"):
            named_target = True
            i += 2
            continue
        if a.startswith("--target-directory=") or (a.startswith("-t") and len(a) > 2):
            named_target = True         # -t<folder> written as one word
        elif not a.startswith("-"):
            sources.append(a)
        i += 1
    return sources if named_target else sources[:-1]


def _is_recursive(flag: str, capital_only: bool) -> bool:
    """Is ``flag`` the recursive option, in any spelling the command takes?
    GNU commands accept a long option cut short, so ``--recurs`` counts."""
    if flag.startswith("--"):
        return len(flag) > 2 and "--recursive".startswith(flag)
    return bool((_CAPITAL_R if capital_only else _ANY_R).match(flag))


def deep_targets(name: str, args: list[str]) -> list[str]:
    """The arguments ``name`` acts on together with everything beneath them:
    those of ``rm -r`` and of ``chmod``/``chown``/``chgrp -R``, and the
    sources of ``mv``. [] for a command that touches only what it names.

    The mode of a recursive ``chmod`` comes back with its paths; it is not an
    absolute path, so it relates to no folder."""
    flags = [a for a in args if a.startswith("-")]
    positionals = [a for a in args if not a.startswith("-")]
    if name == "rm":
        return positionals if any(_is_recursive(f, False) for f in flags) else []
    if name in ("chmod", "chown", "chgrp"):
        return positionals if any(_is_recursive(f, True) for f in flags) else []
    if name == "mv":
        return mv_sources(args)
    return []


def acts_in_depth(name: str, args: list[str]) -> bool:
    """Does ``name``, with these options, act on what is beneath the paths it
    is given as well as on the paths themselves? For a command whose paths
    come from a pipe, so they are not among ``args``."""
    return name == "mv" or bool(deep_targets(name, [*args, "x"]))


# ---------------------------------------------------------------------------
# Paths handed to a command over a pipe
# ---------------------------------------------------------------------------


def _feeding_words(seg: Command) -> list[tuple[str, bool]]:
    """The words of one command that may name what it prints, for a command
    it feeds through a pipe: ``(word, deep)``, ``deep`` when the word stands
    for everything beneath it.

    A ``find`` prints what is under the folders it searched and nothing else,
    so only those count, and they are deep. Any other command counts with
    every argument that is not an option."""
    if seg.continues:           # the rest of a command a group interrupted: all arguments
        return [(tok, False) for tok in seg if not tok.startswith("-")]
    run = _unwrapped(seg)
    if not run:
        return []
    name, args = _name(run[0]), run[1:]
    if name == "find":
        return [(root, True) for root in _find_roots(args)]
    if name == "tr":            # takes characters, never a file
        return []
    deep = (name in _LISTERS
            or (name == "ls" and any(_is_recursive(a, True) for a in args))
            or (name in _GREPS and any(_is_recursive(a, False) or a == "--dereference-recursive"
                                       for a in args)))
    words: list[tuple[str, bool]] = []
    for i, a in enumerate(args):
        if a.startswith("-") or (a == "/" and i and args[i - 1] in _DELIMITER_OPTIONS):
            continue
        words.append((a, deep))
        if any(ch.isspace() for ch in a):
            # echo "a b" | xargs rm: xargs splits what it reads at spaces
            words += [(part, deep) for part in a.split()]
    # A find behind something this module does not know as a wrapper
    # (sudo -u someone find ...): every word still counts, and the folders
    # the find searches stand for everything beneath them.
    for i, a in enumerate(args):
        if _name(a) == "find":
            roots = set(_find_roots(args[i + 1:]))
            words = [(word, is_deep or word in roots) for word, is_deep in words]
            break
    return words


def _fed_words(seg: list[str]) -> list[str]:
    """What ``xargs`` or ``parallel`` in ``seg`` is told to run: the words
    after its own options. [] when ``seg`` has neither."""
    for i, tok in enumerate(seg):
        if _name(tok) not in FEEDERS:
            continue
        rest = seg[i + 1:]
        j = 0
        while j < len(rest) and rest[j].startswith("-"):
            j += 2 if rest[j] in _FEEDER_VALUE_OPTIONS else 1
        return rest[j:]
    return []


def fed_command(seg: list[str], known: set[str] | frozenset[str]) -> tuple[str, list[str]]:
    """``(name, arguments)`` of the command that ``xargs`` or ``parallel``
    runs in ``seg``, when it is one of ``known``; ``("", [])`` otherwise, and
    when what they run only reads (see :func:`_first_known`)."""
    return _first_known(_fed_words(seg), known)


def _cancels_replacement(option: str, value: str) -> bool:
    """Does this option of ``xargs``, written after ``-I``, switch the
    replacement off? ``-L`` and ``-l`` do, and ``-n`` with any count but 1;
    the words a pipe hands over are then added to the end of the command."""
    if option in ("-n", "--max-args"):
        return value != "1"
    if option.startswith("--max-args="):
        return option.split("=", 1)[1] != "1"
    if re.fullmatch(r"-n\d+", option):
        return option != "-n1"
    return option in ("-L", "-l", "--max-lines") or re.fullmatch(r"-[Ll]\d+|--max-lines=.*", option) is not None


def replacement_text(seg: list[str]) -> re.Pattern[str] | None:
    """What the ``xargs`` or ``parallel`` in ``seg`` replaces with each word
    a pipe hands it, as a pattern: the value of ``-I`` (``{}``, ``%``), and
    for ``parallel`` its braces as well (``{}``, ``{.}``, ``{/}``). None when
    there is no such text and the words are added to the end of the
    command."""
    for i, tok in enumerate(seg):
        name = _name(tok)
        if name not in FEEDERS:
            continue
        marks = [_BRACES] if name == "parallel" else []
        rest = seg[i + 1:]
        j = 0
        while j < len(rest) and rest[j].startswith("-"):
            option = rest[j]
            value = rest[j + 1] if j + 1 < len(rest) else ""
            if option == "-I" and value:
                marks.append(re.escape(value))
            elif option in ("-i", "--replace"):
                marks.append(re.escape("{}"))
            elif option.startswith("--replace="):
                marks.append(re.escape(option.split("=", 1)[1]))
            elif option[:2] in ("-I", "-i") and len(option) > 2:
                marks.append(re.escape(option[2:]))
            elif name != "parallel" and _cancels_replacement(option, value):
                marks = []      # xargs: the last of -I, -L and -n wins, and the words go to the end
            j += 2 if option in _FEEDER_VALUE_OPTIONS else 1
        marks = [mark for mark in marks if mark]
        return re.compile("|".join(marks)) if marks else None
    return None


def _placed(seg: list[str]) -> tuple[bool, list[str]] | None:
    """Where the ``xargs`` or ``parallel`` in ``seg`` puts each word a pipe
    hands it, when its command says so with a replacement text (``xargs
    -I{}``, the braces of ``parallel``). None when the words are simply added
    to the end of the command.

    ``(as_itself, built)``. ``as_itself`` when the word stands somewhere as a
    path of its own: ``rm {}``, ``dd of={}``, ``sh -c 'rm "{}"'``. ``built``
    are the paths the command builds around the word, with ``*`` written for
    the word: ``rm -rf /tmp/work/{}`` gives ``/tmp/work/*``, to be judged as
    that wildcard would be. So names read from a governed folder and used to
    delete under ``/tmp`` are not taken for the governed files, and names
    put behind the data root (``rm -rf <root>/{}``) are judged as
    ``<root>/*``."""
    mark = replacement_text(seg)
    if mark is None:
        return None
    as_itself, built, used = False, [], False
    for word in _fed_words(seg):
        for part in re.split(r"[\s'\";&|()<>]+", word):
            if part.startswith("if="):
                continue            # what dd reads
            part = re.sub(r"^-{0,2}[\w-]+=", "", part)      # of={}, --output={}
            found = mark.search(part)
            if not found:
                continue
            used = True
            before = part[:found.start()]
            if "/" not in before or not before.strip("/."):
                as_itself = True
            else:
                built.append(mark.sub("*", part))
    if not used:
        # parallel adds the words to the end when its command has no
        # braces; xargs -I with no replacement text in sight uses none.
        feeder = next(_name(tok) for tok in seg if _name(tok) in FEEDERS)
        return None if feeder == "parallel" else (False, [])
    return as_itself, built


class Fed(NamedTuple):
    """What a command run by ``xargs`` or ``parallel`` does to the paths a
    pipe hands it."""

    label: str                          # the command, for a refusal: "rm", "in-place edit"
    kind: str                           # "delete" or "change"
    targets: list[tuple[str, bool]]     # (word, deep): deep when it stands for all beneath it


def fed(seg: list[str], deleting: set[str] | frozenset[str],
        changing: set[str] | frozenset[str] = frozenset()) -> Fed | None:
    """What ``seg`` does to the paths a pipe hands it, when ``xargs`` or
    ``parallel`` in it runs a command that deletes (one of ``deleting``),
    changes (one of ``changing``), edits in place, or is a deleting ``find``.
    None when it takes nothing from a pipe or only reads.

    ``find <folder> -name '*.tmp' | xargs rm`` never names the files it
    deletes; the folder that ``find`` searched stands for them. A word is
    ``deep`` when it is such a folder, or when the command acts on what is
    beneath its targets (``rm -r``, ``mv``, ``chmod -R``). Where the command
    says where each word goes (``xargs -I{}``), the targets are what it makes
    of the word there (see :func:`_placed`)."""
    piped = piped_words(seg)
    if not piped:
        return None
    name, args = fed_command(seg, set(deleting) | set(changing) | IN_PLACE_EDITORS | {"find"})
    if not name:
        return None
    run = [name, *args]
    if name in deleting:
        label, kind, in_depth = name, "delete", acts_in_depth(name, args)
    elif name in changing:
        label, kind, in_depth = name, "change", acts_in_depth(name, args)
    elif name == "find":
        label, kind, in_depth = "find that deletes or changes files", find_action(run), True
    elif edits_in_place(run):
        label, kind, in_depth = "in-place edit", "change", False
    else:
        return None
    if not kind:
        return None
    roots = set(piped_roots(seg))
    targets = [(word, in_depth or word in roots) for word in piped]
    placed = _placed(seg)
    if placed is not None:
        as_itself, built = placed
        targets = (targets if as_itself else []) + [(path, in_depth) for path in built]
    return Fed(label, kind, targets) if targets else None



def _is_redirect_word(word: str) -> bool:
    """A redirect as the parser hands it over: a word of its own (``>``,
    ``>>``, ``>&``, ``&>``, ``<``)."""
    return set(word) <= set("<>&|") and ("<" in word or ">" in word)


def _without_redirects(args: list[str]) -> list[str]:
    """``args`` without the redirects written among them (``2>/dev/null``,
    ``> log``, ``2>&1``). They say where output goes and are no arguments of
    the command; the parser hands each over as a word of its own, with the
    stream's number before it and the file after it."""
    kept: list[str] = []
    skip = False
    for a in args:
        if skip:
            skip = False
        elif _is_redirect_word(a):
            if kept and kept[-1].isdigit():
                kept.pop()
            skip = True
        else:
            kept.append(a)
    return kept


def copied_onto(seg: list[str], copying: set[str] | frozenset[str],
                beside: bool = False) -> list[tuple[str, bool]]:
    """The paths a copy writes over without naming them, as ``(path, deep)``.

    A ``cp``, ``rsync`` or ``install`` (one of ``copying``) that a ``find``
    runs with ``{}`` as its destination writes over what the find found: the
    folders the find searches, each deep. One that ``xargs`` or ``parallel``
    runs with, as its destination, the text that stands for each word of the
    pipe (``xargs -I{} cp new.txt {}``) writes over those words. With
    ``beside``, a destination that only begins with that text counts as well
    (``cp {} {}.bak`` writes a new file next to each). [] when the copy
    names its destination, also with ``-t``."""
    def onto(name: str, args: list[str], mark: re.Pattern[str]) -> bool:
        if name != "rsync" and any(re.fullmatch(r"-[A-Za-z]*t|--target-directory(=.*)?", a) for a in args):
            return False
        positionals = [a for a in _without_redirects(args) if not a.startswith("-")]
        if len(positionals) < 2:
            return False
        dest = positionals[-1]
        return bool(mark.fullmatch(dest) or (beside and mark.match(dest)))

    if any(_name(tok) in FEEDERS for tok in seg):
        mark = replacement_text(seg)
        name, args = fed_command(seg, copying)
        if not name or mark is None or not onto(name, args, mark):
            return []
        roots = set(piped_roots(seg))
        return [(word, word in roots) for word in piped_words(seg)]
    braces = re.compile(re.escape("{}"))
    if any(onto(name, args, braces) for name, args in find_runs(seg, copying)):
        return [(folder, True) for folder in (find_folders(seg) or (0, []))[1]]
    return []


def piped_words(seg: list[str]) -> list[str]:
    """The words a pipe hands to ``seg`` when ``xargs`` or ``parallel`` runs
    it: the arguments of the commands that feed it, their options left out
    (of a ``find``, only the folders it searches). [] when the command does
    not take its arguments from a pipe."""
    if not any(_name(tok) in FEEDERS for tok in seg):
        return []
    return list(getattr(seg, "piped", []))


def piped_roots(seg: list[str]) -> list[str]:
    """The words among :func:`piped_words` that stand for everything beneath
    them: the folders an upstream ``find`` (or ``du``, ``ls -R``) searched."""
    if not any(_name(tok) in FEEDERS for tok in seg):
        return []
    return list(getattr(seg, "roots", []))


# ---------------------------------------------------------------------------
# How a target relates to a folder
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Files a command writes without a command that names them
# ---------------------------------------------------------------------------

_PUNCTUATION_SET = frozenset(_PUNCTUATION)
# The end of a run of punctuation that opens a file for writing: > >> >| &>
# &>> >& and <>. What stands before it in the run (the ; of ``a;>f``) is an
# operator that happened to be written against it.
_OPENS_FOR_WRITING = re.compile(r"(&>>?|>>?\|?|>&|<>)$")
_MAX_INNER_DEPTH = 8
_MAX_INNER_TEXTS = 64
_SHELL_VALUE_OPTIONS = {"--rcfile", "--init-file"}
_RUNS_STRING = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
# A run of one-letter options that ends in o or O takes the next word as that
# option's value: the ``pipefail`` of ``bash -euo pipefail -c '...'``.
_TAKES_A_VALUE = re.compile(r"[-+][A-Za-z]*[oO]")
#: Every shell whose ``-c TEXT`` is read here.
_TEXT_SHELLS = _SHELLS | {"ash", "mksh", "fish", "csh", "tcsh"}
#: Programs that are no shell but run the text after ``-c`` in one:
#: ``su lab -c 'rm f'``, ``flock f.lock -c 'rm f'``, ``script -c 'rm f'``.
_RUN_TEXT_AFTER_C = {"su", "runuser", "flock", "script"}
#: Said by a guard that refuses because of the two limits above.
NOT_FOLLOWED = ("this command hands more commands to a shell, or nests them deeper, than the guard "
                "follows, so what it does there is not known")


def redirect_targets(command: str) -> list[tuple[str, str]]:
    """``(operator, file)`` for every redirect in ``command`` that opens a
    file for writing: ``> f``, ``>f``, ``>> f``, ``2>f``, ``&> f``, ``>| f``,
    ``<> f``, with or without a space, and whatever is written after the
    file name (``> f; next``, ``(a > f)``).

    A ``>`` that is quoted or escaped is text, not a redirect (``grep '>'
    seqs.fasta``), and a stream copied to another stream (``2>&1``, ``>&-``)
    opens no file. Lines the reader cannot read (a quote that never closes)
    are left out, as in :func:`read`."""
    if not isinstance(command, str) or not command.strip():
        return []
    text, _complete = _readable(command)
    lex = shlex.shlex(text, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        raw = list(lex)
    except ValueError:
        return []
    found: list[tuple[str, str]] = []
    for tok, nxt in zip(raw, raw[1:]):
        if not tok or not nxt or not set(tok) <= _PUNCTUATION_SET or set(nxt) <= _PUNCTUATION_SET:
            continue        # not a run of real punctuation, or no file after it: ``>(cmd)``
        opens = _OPENS_FOR_WRITING.search(tok)
        if not opens:
            continue
        target = nxt.translate(_UNMASK)
        if opens.group(1) == ">&" and (target.isdigit() or target == "-"):
            continue
        found.append((opens.group(1), target))
    return found


def tee_targets(seg: list[str]) -> list[tuple[str, str]]:
    """``("tee", file)`` or ``("tee -a", file)`` for each file a ``tee`` in
    this simple command writes: also behind ``sudo`` and the like, behind
    ``xargs`` or ``coproc``, and inside a process substitution (``>
    >(tee file)``)."""
    found: list[tuple[str, str]] = []
    starts = True       # so far, only what may stand before the command a wrapper starts
    for i, tok in enumerate(seg):
        if tok.endswith("(") and set(tok) <= _PUNCTUATION_SET:
            starts = True       # a bracket opens: a new command starts inside it
            continue
        if _name(tok) == "tee" and starts:
            found += _files_of_tee(list(seg[i + 1:]))
        # What may stand there: the wrapper, its options and their values
        # (``sudo -u lab``, ``nice -n 19``, ``env A=b``, ``timeout 5``,
        # ``xargs -n 1``). After anything else a tee is an argument of
        # another command (``grep tee notes.txt``).
        starts = starts and bool(
            _name(tok) in _WRAPPERS or _name(tok) in ("xargs", "coproc") or tok.startswith("-") or "=" in tok
            or re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", tok) or (i > 0 and seg[i - 1].startswith("-")))
    return found


def _files_of_tee(rest: list[str]) -> list[tuple[str, str]]:
    """The files named after one ``tee``. ``tee >(grep x f)`` hands its input
    to a second command and writes no file: what follows an opening ``>(``
    belongs to that command."""
    files: list[str] = []
    append = False
    opens = next((i for i, a in enumerate(rest) if a.endswith("(") and set(a) <= _PUNCTUATION_SET), len(rest))
    args = _without_redirects(rest[:opens])
    for i, a in enumerate(args):
        if a == "--":
            files += args[i + 1:]
            break
        if a.startswith("--"):
            append = append or a == "--append"
        elif a.startswith("-") and len(a) > 1:
            append = append or "a" in a[1:]
        else:
            files.append(a)
    return [("tee -a" if append else "tee", f) for f in files]


def written_files(command: str) -> list[tuple[str, str]]:
    """``(how, file)`` for every file ``command`` writes through a redirect or
    a ``tee``: the writes that no deleting or copying command names. The
    three data guards judge these files; whether a write is allowed (a new
    file in an append-only folder, say) is each guard's own rule."""
    if not isinstance(command, str) or not command.strip():
        return []
    found = redirect_targets(command)
    for pipeline in read(command)[0]:
        for seg in pipeline:
            found += tee_targets(seg)
    return found


def _handed_to_a_shell(seg: Command) -> list[str]:
    """The command texts this simple command hands to a shell to run.

    ``sh -c TEXT`` wherever it stands in the command, so also behind
    ``sudo``, ``nice``, ``timeout 5``, ``xargs`` and ``find -exec``; ``eval
    WORDS``; a here-string (``bash <<< TEXT``); and what a pipe hands a shell
    that was given no script (``echo TEXT | bash``)."""
    texts: list[str] = []
    words_ = list(seg)
    run = _unwrapped(words_)
    if run and _name(run[0]) == "eval":
        rest = _without_redirects(run[1:])
        if rest:
            texts.append(" ".join(rest))
    for i, tok in enumerate(words_):
        if _name(tok) not in _TEXT_SHELLS:
            continue
        args = words_[i + 1:]
        texts += [args[j + 1] for j, a in enumerate(args[:-1]) if a == "<<<"]
        runs_string, script, j = False, "", 0
        args = _without_redirects(args)     # also drops a here-string and a stream's number
        while j < len(args):
            a = args[j]
            if a in _SHELL_VALUE_OPTIONS:
                j += 2
                continue
            if a.startswith(("-", "+")) and len(a) > 1 and not script:
                runs_string = runs_string or bool(_RUNS_STRING.fullmatch(a))
                if _TAKES_A_VALUE.fullmatch(a):
                    j += 1              # the option's value, not the script
            elif not script and a not in ("-", "--", "/dev/stdin"):
                script = a      # ``bash -`` and ``bash /dev/stdin`` read the pipe, as ``bash`` does
            j += 1
        if runs_string and script:
            texts.append(script)
        elif not script and i == len(words_) - len(run):
            # A shell with nothing to run reads its commands from the pipe.
            texts += [w for w in seg.piped if " " in w or "\n" in w]
    for i, tok in enumerate(words_):
        if _name(tok) in _RUN_TEXT_AFTER_C:
            rest = words_[i + 1:]
            for j, a in enumerate(rest):
                if a.startswith("--command="):
                    texts.append(a.split("=", 1)[1])
                elif (a == "--command" or _RUNS_STRING.fullmatch(a)) and j + 1 < len(rest):
                    texts.append(rest[j + 1])
    # ``$'...'`` is a quoted text too; the reader hands it over with the $
    # in front, which is taken off again. (What its backslash escapes spell
    # is not worked out.) A text that opens with a variable (``"$TOOL f"``)
    # loses its $ the same way, and nothing by it: its first word names no
    # command either way, and a redirect in it is read either way.
    return [t[1:] if re.match(r"\$[A-Za-z_][^\n]*[ \n]", t) else t for t in texts]


def may_name(text: str, names) -> bool:
    """Does ``text`` hold any of ``names`` (a declared server's aliases)? A
    guard asks before it looks through a command text for a command meant
    for a server, so that a command of many texts does not pay for that
    search once a text. Quotes and backslashes are taken out first, as a
    shell takes them out of a word: ``ssh s''rv`` and ``ssh s\\rv`` reach
    ``srv``."""
    lowered = re.sub(r"\\\n|[\\'\"]", "", text).lower()
    return any(name and name.lower() in lowered for name in names)


def inner_commands_read(command: str) -> tuple[list[str], bool]:
    """:func:`_inner_commands_read`, kept for the last few commands: the
    three places a guard asks from get one reading of a command."""
    if not isinstance(command, str) or not command.strip():
        return [], True         # nothing a shell could be handed
    texts, complete = _inner_commands_cached(command)
    return list(texts), complete


@functools.lru_cache(maxsize=8)
def _inner_commands_cached(command: str) -> tuple[tuple[str, ...], bool]:
    texts, complete = _inner_commands_read(command)
    return tuple(texts), complete


def _inner_commands_read(command: str) -> tuple[list[str], bool]:
    """Every command text that ``command`` hands to a shell to run (see
    :func:`_handed_to_a_shell`), and those that such a text hands on in
    turn; and whether that is all of them. A guard judges each as a command
    of its own: ``bash -c 'rm f'`` deletes ``f`` as surely as ``rm f``.

    The texts are followed to a fixed depth and a fixed number, so that a
    long command costs a bounded time. ``False`` says a limit was reached
    with more still to read; a guard then refuses a command that names the
    place it guards, since padding a command past a limit would otherwise be
    a way through.

    The text is taken as written. What a variable or a ``$(...)`` puts into
    it when it runs is not known here."""
    found: list[str] = []
    seen: set[str] = {command}
    complete = True

    def handed(text: str) -> list[str]:
        return [inner for pipeline in read(text)[0] for seg in pipeline
                for inner in _handed_to_a_shell(seg) if inner.strip()]

    def walk(text: str, depth: int) -> None:
        nonlocal complete
        for inner in handed(text):
            if inner in seen:
                continue
            if depth >= _MAX_INNER_DEPTH or len(found) >= _MAX_INNER_TEXTS:
                complete = False
                return
            seen.add(inner)
            found.append(inner)
            walk(inner, depth + 1)

    walk(command, 0)
    return found, complete


def inner_commands(command: str) -> list[str]:
    """The texts of :func:`inner_commands_read`, for a caller that has no
    use for whether a limit was reached."""
    return inner_commands_read(command)[0]


def _parts(path: str) -> tuple[str, ...]:
    # normpath keeps exactly two leading slashes (POSIX allows them a meaning
    # of their own); a shell command means the ordinary root by them.
    if os.sep == "/" and path.startswith("//"):
        path = "/" + path.lstrip("/")
    return Path(os.path.normpath(path)).parts


def _matches(pattern: str, name: str) -> bool:
    """Would the shell expand the path component ``pattern`` to ``name``?"""
    if pattern == name:
        return True
    if not _WILDCARDS & set(pattern):
        return False
    if "[[:" in pattern:
        return True             # a character class such as [[:alpha:]]: taken to match
    return fnmatch.fnmatchcase(name, pattern.replace("[^", "[!"))


def reach(target: str, folder: str) -> str:
    """How ``target`` relates to ``folder``, by name only: ``"inside"`` when
    it is the folder or something in it, ``"holds"`` when it is a folder
    above it, ``""`` otherwise.

    ``target`` is an absolute path as typed in a command, so it may carry
    wildcards: ``<root>/*`` and ``<root>/imm*`` are "inside"
    ``<root>/immutable``, because the shell expands them to it. A relative
    path is ``""``: it is not resolved against a working directory."""
    if not target or not folder or not os.path.isabs(target):
        return ""
    t, f = _parts(target), _parts(folder)
    for mine, theirs in zip(t, f):
        if mine == "**":
            return "inside"     # with globstar on, ** stands for folders to any depth
        if not _matches(mine, theirs):
            return ""
    return "inside" if len(t) >= len(f) else "holds"
