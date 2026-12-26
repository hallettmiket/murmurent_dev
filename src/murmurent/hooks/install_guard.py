"""
Purpose: Claude Code hook that checks a Python package before an agent
         installs it. An agent that needs a package installs it on its own,
         and three things go wrong often enough to check for: the name was
         invented by the language model (and anyone may register an invented
         name and put harmful code behind it), the package is a known
         malicious one, or the version asked for has known security
         advisories. The hook reads ``pip install``, ``uv add``, ``uv pip
         install``, ``uv tool install`` and ``pipx install`` commands, looks
         each named package up on PyPI (the public Python package index) and
         in OSV (the public database of security advisories), and refuses,
         asks the member, or lets the command through.

Author:  Eliseos Mucaki (with Claude Code)
Date:    2026-12-23
Input:   Tool-call JSON on stdin in the CC hook contract (``PreToolUse`` on
         Bash, and ``PreSkillShellCommand``).
Output:  Nothing for allow; ``hookSpecificOutput`` with ``permissionDecision``
         ``deny`` or ``ask`` and a reason otherwise.

What happens to an install:

- refused: a name that is not on PyPI; a package OSV lists as malicious;
- the member is asked: the version has other known advisories; the package
  first appeared on PyPI under 14 days ago; the install is from a web
  address, a version-control repository or a downloaded archive; it names
  its own package index (nothing is sent out then); the names cannot be read
  from the command (a variable, a pipe, a file that cannot be read); PyPI or
  OSV cannot be reached;
- allowed, without a word: everything else, and every command that is not an
  install. A command that is not an install costs one search of its text: no
  file is read and nothing is sent.

Only package names, and a version when the command pins one, leave the
machine, and only to ``pypi.org`` and ``api.osv.dev``. Answers are kept for a
day in the member's own home (``~/.murmurent/cache/install_guard``).
``murmurent config install-guard off`` turns the check off on a computer.

The names are sent before the member is asked anything, so what may become a
name is kept narrow: a word of the command, or a line of a requirements file
that is named like one, lies inside the project and reads as requirements
from its first line to its last (``_read_requirements``). The text of a
here-document given to a program that only reads it (``cat > README.md
<<EOF``, ``git commit -F - <<EOF``) is words in a file or a message, and is
left out before the command is read (``without_text``). Text that comes
from outside (a registry's answer, the day's cache, a file's name) is checked
for shape or cleaned before a refusal or a question shows it.

This is a guardrail for an agent's mistake, like the data guards, and not a
security perimeter. It checks the packages a command names, not the packages
those pull in. It reads the text of a command, so an install inside a script,
or one whose names come from a variable, is not followed (the second is
asked about, the first is not seen). It knows one registry: conda, mamba and R
installs pass unread. And unlike the data guards it is installed without
``onFailure: block``: if the hook itself breaks, the install goes ahead.
See ``docs/install_guard.md``.
"""

from __future__ import annotations

import json
import os
import re
import stat as _stat
import sys
import time
from pathlib import Path
from typing import IO, Any, Callable

from . import _event, _shell

ALLOW, ASK, DENY = "allow", "ask", "deny"

PYPI_URL = "https://pypi.org/pypi/{name}/json"
OSV_URL = "https://api.osv.dev/v1/query"
#: The only two places the hook talks to.
HOSTS = ("https://pypi.org/", "https://api.osv.dev/")
#: Seconds to wait on one request, and on all of a command's requests together.
TIMEOUT = 3.0
DEADLINE = 12.0
#: The most bytes read from one answer (PyPI's page for a package with many
#: releases runs to a few megabytes).
MAX_BYTES = 24 * 1024 * 1024
#: A package younger than this is asked about.
NEW_DAYS = 14
#: How long an answer is kept.
CACHE_SECONDS = 24 * 3600
#: The most packages looked up for one command; a longer list is asked about.
MAX_PACKAGES = 40
#: The most lines read from a requirements file.
MAX_FILE_LINES = 400
MAX_FILE_BYTES = 256 * 1024
#: The longest word read as a package name. Names on PyPI are far shorter;
#: a longer word is not sent anywhere.
MAX_WORD = 120
#: The most of a command's own words, or a file's name, that a refusal or a
#: question shows.
MAX_SHOWN = 80
#: The key of the off switch in this machine's ``machine.yaml``.
SWITCH = "install_guard"
#: A local project folder (``pip install -e .``) is let through: it is the
#: member's own code, and the hook has nothing to look up for it. An archive
#: (a wheel, a tarball) is asked about. Set to True to ask for both.
ASK_FOR_LOCAL_FOLDERS = False

#: A quick look at a command's text before anything is parsed.
_MIGHT_INSTALL = re.compile(r"pip|uv")
_NO_QUOTES = str.maketrans("", "", "'\"\\")

#: An install somewhere in a command that could not be read in full.
_COARSE = re.compile(r"\b(?:pip(?:3(?:\.\d+)?|x)?|uv)\b[^\n;|&]{0,400}\b(?:install|add|inject)\b")
#: A command longer than this is not read word by word (reading takes time in
#: proportion to its length); if it seems to hold an install, the member is asked.
MAX_COMMAND = 100_000
#: Pages of advisories read from OSV for one package before the guard asks.
MAX_OSV_PAGES = 5
_PIP = re.compile(r"pip(?:3(?:\.\d+)?|x)?$")            # pip, pip3, pip3.12, pipx
_PYTHON = re.compile(r"(?:python|pypy)(?:\d+(?:\.\d+)?)?$")
#: Programs that run another command in an environment: ``uv run pip install x``.
_RUNNERS = {"uv", "conda", "mamba", "micromamba", "poetry", "pdm", "hatch", "pixi"}
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
#: Variables that name a package index. One of them in the command, or in the
#: hook's own environment, means package names may be private.
_INDEX_VARIABLES = ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PIP_FIND_LINKS", "UV_INDEX_URL",
                    "UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX", "UV_INDEX", "UV_FIND_LINKS")

#: Options of the tool itself that take a value, before the word ``install``.
_TOOL_VALUE_OPTIONS = {"--proxy", "--cert", "--client-cert", "--cache-dir", "--log", "--python", "-p",
                       "--retries", "--timeout", "--exists-action", "--trusted-host", "--use-feature",
                       "--use-deprecated", "--keyring-provider", "--directory", "--project",
                       "--config-file", "--color", "--allow-insecure-host", "--python-preference",
                       "--python-fetch", "--default-timeout", "--log-file", "--resume-retries"}
#: The words pip, pipx and uv take as a command. A word in front of one that
#: is no option is the value of an option this guard does not know.
_SUBCOMMANDS = {"install", "download", "uninstall", "freeze", "inspect", "list", "show", "check", "config",
                "search", "cache", "index", "wheel", "hash", "completion", "debug", "help", "lock", "inject",
                "run", "upgrade", "upgrade-all", "reinstall", "reinstall-all", "uninject", "ensurepath",
                "environment", "runpip", "interpreter", "init", "add", "remove", "version", "sync", "export",
                "tree", "format", "tool", "python", "pip", "venv", "build", "publish", "self", "auth",
                "compile", "update", "dir"}
#: Options of an install that name an index or a folder of packages.
_INDEX_OPTIONS = {"-i", "--index-url", "--extra-index-url", "--index", "--default-index", "-f",
                  "--find-links"}
#: Options whose value is a file of requirements.
_FILE_OPTIONS = {"-r", "--requirement", "--requirements", "--with-requirements"}
#: Options whose value is one more package to install.
_PACKAGE_OPTIONS = {"--with", "--preinstall", "-P", "--upgrade-package"}
_EDITABLE_OPTIONS = {"-e", "--editable", "--with-editable"}
#: Other options of an install that take a value, so the value is not read as
#: a package. An option this list does not know is taken to be a plain flag.
_VALUE_OPTIONS = {"-c", "--constraint", "--constraints", "--override", "--overrides",
                  "--build-constraint", "--build-constraints", "-t", "--target", "--prefix", "--root",
                  "--python-version", "--platform", "--implementation", "--abi", "--upgrade-strategy",
                  "--src", "--no-binary", "--only-binary", "--progress-bar", "--trusted-host", "--cert",
                  "--client-cert", "--proxy", "--cache-dir", "--log", "-C", "--config-settings",
                  "--config-setting", "--global-option", "--report", "--python", "-p", "--retries",
                  "--timeout", "--exists-action", "--use-feature", "--use-deprecated", "--group",
                  "--optional", "--extra", "--package", "--script", "--tag", "--branch", "--rev",
                  "--pip-args", "--suffix", "--resolution", "--prerelease", "--exclude-newer",
                  "--index-strategy", "--keyring-provider", "--link-mode", "--python-platform",
                  "--torch-backend", "--color", "--directory", "--project", "--config-file",
                  "--marker", "--bounds", "--no-binary-package", "--no-build-package",
                  "--refresh-package", "--reinstall-package", "--allow-insecure-host", "--fork-strategy",
                  "--resume-retries", "--hash", "--venv", "--backend", "--fetch-missing-python",
                  "--root-user-action", "--default-timeout", "--log-file", "--python-preference",
                  "--python-fetch"}
#: Options of a runner (``uv run``, ``conda run``) that take a value, so the
#: value is not taken for the program the runner starts.
_RUN_VALUE_OPTIONS = _TOOL_VALUE_OPTIONS | {
    "--with", "--with-editable", "--with-requirements", "-n", "--name", "--prefix", "--env-file",
    "--extra", "--group", "--only-group", "--no-group", "--package", "--cwd", "-w", "--index",
    "--default-index", "-i", "--index-url", "--extra-index-url", "-f", "--find-links"}
#: Options, in front of the word ``install`` or after it, that name an index.
_LONG_INDEX_OPTIONS = {"--index", "--default-index", "--index-url", "--extra-index-url", "--find-links"}
_TAKES_VALUE = _INDEX_OPTIONS | _FILE_OPTIONS | _PACKAGE_OPTIONS | _EDITABLE_OPTIONS | _VALUE_OPTIONS
#: Endings of a file of requirements or settings. No package is named so; a
#: word that ends in one is a file whose option the guard did not recognise.
_FILE_ENDINGS = (".txt", ".in", ".toml", ".cfg", ".lock")
_VERSION_CONTROL = ("git+", "hg+", "svn+", "bzr+")
_ARCHIVES = (".whl", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz", ".zip", ".egg")

#: One requirement as PEP 508 writes it: a name, extras in square brackets, a
#: version specifier, a marker after a semicolon.
_REQUIREMENT = re.compile(
    r"(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*"
    r"(?:\[[A-Za-z0-9._,\s-]*\])?\s*"
    r"(?P<spec>(?:(?:~=|===?|!=|<=?|>=?)\s*[A-Za-z0-9.*!+_-]+\s*,?\s*)*)"
    r"(?:;.*)?$")
_AT_VERSION = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)@(latest|\d[A-Za-z0-9.!+_-]*)")
#: A pin among the specifiers of one requirement: ==2.19.0, also in ==2.19.0,!=2.20.
_PIN = re.compile(r"(?:^|,)\s*===?\s*([A-Za-z0-9.!+_*-]+)")
_VERSION_START = re.compile(r"[vV]?\d")
_SAFE_VERSION = re.compile(r"[A-Za-z0-9.!+_-]{1,64}$")


class Unreachable(Exception):
    """PyPI or OSV did not answer, or answered something that cannot be read."""


# ---------------------------------------------------------------------------
# Reading a command
# ---------------------------------------------------------------------------


class Install:
    """One install as a command writes it: the words after ``install`` (or
    ``add``), the variables set in front of it, whether a pipe feeds it, and
    whether the command changes folder (``cd``, ``pushd``) somewhere.

    A plain class, not a dataclass: ``dataclasses`` costs every command the
    hook sees about ten milliseconds to import."""

    __slots__ = ("tool", "args", "assigned", "fed", "moved", "before", "places")

    def __init__(self, tool: str, args: list[str], assigned: dict[str, str] | None = None,
                 fed: bool = False, moved: bool = False, before: list[str] | None = None) -> None:
        self.tool = tool
        self.args = args
        self.assigned = assigned or {}
        self.fed = fed
        self.moved = moved
        self.before = before or []      # the words in front of the install's own
        self.places: list[str] = []     # the folders the command steps into (cd sub && ...)


class Plan:
    """What the installs of one command come to: the packages to look up, as
    (name, pinned version or ``""``), and the things to ask the member."""

    __slots__ = ("packages", "asks")

    def __init__(self) -> None:
        self.packages: list[tuple[str, str]] = []
        self.asks: list[str] = []

    def add(self, name: str, version: str = "") -> None:
        if (name, version) not in self.packages:
            self.packages.append((name, version))

    def ask(self, reason: str) -> None:
        if reason not in self.asks:
            self.asks.append(reason)


def normalise(name: str) -> str:
    """``name`` as PyPI compares names: lower case, with every run of ``-``,
    ``_`` and ``.`` as one ``-``."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _after_options(args: list[str], value_options: set[str]) -> tuple[str, list[str]]:
    """The first word of ``args`` that is neither an option nor an option's
    value, and the words after it; ``("", [])`` when there is none."""
    skip = False
    for k, word in enumerate(args):
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = word in value_options
        else:
            return word, args[k + 1:]
    return "", []


def _subcommand(args: list[str], value_options: set[str]) -> tuple[str, list[str]]:
    """The command word among ``args`` (``install`` in ``pip --proxy p
    install x``) and the words after it. An option this guard does not know
    may take a value: a word after one that is no command word is that value
    (``pip --default-timeout 5 install x``)."""
    skip = after_option = False
    for k, word in enumerate(args):
        if skip:
            skip = after_option = False
        elif word.startswith("-"):
            skip = word in value_options
            after_option = not skip and "=" not in word
        elif word in _SUBCOMMANDS or not after_option:
            return word, args[k + 1:]
        else:
            after_option = False
    return "", []


def _run_by(inner: list[str]) -> tuple[str, list[str]] | None:
    """The install among the words a runner was given (``uv run -p
    python3.12 pip install x``): the first word that is neither an option
    nor an option's value is the program it starts."""
    skip = after_option = False
    for j, word in enumerate(inner[:24]):
        if skip:
            skip = after_option = False
            continue
        if word.startswith("-"):
            skip = word in _RUN_VALUE_OPTIONS
            after_option = not skip and "=" not in word
            continue
        name = _shell._name(word)
        if _PIP.match(name) or _PYTHON.match(name) or name in _RUNNERS:
            return _install_of(word, inner[j + 1:])
        if not after_option:
            return None
        after_option = False            # the value of an option this guard does not know
    return None


def _install_of(tool: str, args: list[str]) -> tuple[str, list[str]] | None:
    """``(tool, words after install)`` when ``tool args`` is an install that
    this hook reads, or ``(runner, command)`` to read further, else None."""
    name = _shell._name(tool)
    if _PYTHON.match(name):
        # ``python -m pip install``: options of the interpreter, then -m pip.
        skip = False
        for k, word in enumerate(args):
            if skip:
                skip = False
            elif word.startswith("-") and not word.startswith("--") and "m" in word[1:]:
                # -m pip, and the same written together: -mpip, -Im pip.
                module = word[word.index("m", 1) + 1:]
                rest = args[k + 1:]
                if not module and rest:
                    module, rest = rest[0], rest[1:]
                return _install_of("pip", rest) if module == "pip" else None
            elif word in ("-W", "-X"):
                skip = True               # an option of the interpreter with a value
            elif not word.startswith("-") or word in ("-c", "-"):
                return None
        return None
    if name == "uv":
        first, rest = _subcommand(args, _TOOL_VALUE_OPTIONS)
        if first == "add":
            return "uv add", rest
        if first in ("pip", "tool"):
            second, more = _subcommand(rest, _TOOL_VALUE_OPTIONS)
            return (f"uv {first} install", more) if second == "install" else None
        return ("run", rest) if first == "run" else None
    if name in _RUNNERS:
        first, rest = _subcommand(args, _TOOL_VALUE_OPTIONS)
        return ("run", rest) if first == "run" else None
    if _PIP.match(name):
        first, rest = _subcommand(args, _TOOL_VALUE_OPTIONS)
        if first == "install":
            return name, rest
        if name == "pipx" and first == "inject":
            # ``pipx inject <environment> <packages>``: the first word names
            # the environment, the rest are packages.
            _, packages = _after_options(rest, _VALUE_OPTIONS)
            return "pipx inject", [w for w in rest if w.startswith("-")] + packages
        return None
    return None


def _install_in(words: list[str]) -> Install | None:
    """The install that the simple command ``words`` runs, if it runs one.

    The installer may sit behind wrappers with options of their own (``sudo
    -u someone nice -n 19 pip install``) and behind variables set for it
    (``PIP_INDEX_URL=... pip install``). A word that is none of those ends
    the search, so ``echo pip install x`` and ``grep 'pip install' notes.md``
    are not installs."""
    assigned: dict[str, str] = {}
    fed = after_option = False
    for k, word in enumerate(words[:64]):
        name = _shell._name(word)
        if _PIP.match(name) or _PYTHON.match(name) or name in _RUNNERS:
            found = _install_of(word, words[k + 1:])
            depth = 0
            while found and found[0] == "run" and depth < 4:
                # ``uv run [options] pip install x``: the installer is the
                # program the runner starts.
                found, depth = _run_by(found[1]), depth + 1
            if found and found[0] == "run":
                found = None
            return Install(found[0], found[1], assigned, fed, before=list(words[k + 1:])) if found else None
        if _ASSIGNMENT.match(word) and not any(ch.isspace() for ch in word.split("=", 1)[0]):
            key, _, value = word.partition("=")
            assigned[key] = value
            after_option = False
        elif name in _shell.FEEDERS:
            fed, after_option = True, False
        elif word.startswith("-"):
            after_option = True
        elif name in _shell._WRAPPERS or _shell._NUMBER.fullmatch(word):
            after_option = False
        elif after_option:
            after_option = False          # the value of a wrapper's option: sudo -u someone
        else:
            return None
    return None


def installs(command: str) -> tuple[list[Install], bool]:
    """Every install in ``command``, in the command itself and in each text it
    hands to a shell (``bash -c 'pip install x'``), and whether all of the
    command could be read."""
    # The quick look is at the text without its quotes and backslashes: bash
    # runs p''ip and pi"p" as pip.
    if not isinstance(command, str) or not _MIGHT_INSTALL.search(command.translate(_NO_QUOTES)):
        return [], True
    inner, complete = _shell.inner_commands_read(command)
    found: list[Install] = []
    moved = False
    places: list[str] = []
    earlier: dict[str, str] = {}        # variables the command sets for what follows
    for text in (command, *inner):
        pipelines, whole = _shell.read(text)
        complete = complete and whole
        for pipeline in pipelines:
            for seg in pipeline:
                words = _shell._without_redirects(list(seg))
                for k, w in enumerate(words[:6]):
                    if _shell._name(w) in ("cd", "pushd"):
                        moved = True
                        places += [p for p in words[k + 1:k + 4] if not p.startswith(("-", "$"))][:1]
                        break
                # ``export PIP_INDEX_URL=...`` or a bare ``PIP_INDEX_URL=...``
                # earlier in the command reaches the install as well.
                setting = words[1:] if words and words[0] in ("export", "declare", "typeset") else words
                if setting and all(_ASSIGNMENT.match(w) or w.startswith("-") for w in setting):
                    for w in setting:
                        if _ASSIGNMENT.match(w):
                            key, _, value = w.partition("=")
                            earlier[key] = value
                    continue
                one = _install_in(words)
                if one is not None:
                    found.append(one)
    for one in found:
        one.moved = moved
        one.places = places
        one.assigned = {**earlier, **one.assigned}
    return found, complete


#: Programs that take a here-document as text: what they are given is
#: written, shown or sent somewhere, and no shell runs it.
_TEXT_TAKERS = {"cat", "tee", "git", "gh", "glab", "grep", "sed", "awk", "sort", "wc", "head", "tail",
                "less", "more", "mail", "curl", "jq", "tr", "cut", "nl", "fold", "fmt", "base64", "patch",
                "murmurent", "dd", "column", "diff", "md5sum", "sha256sum"}


def _takes_text(line: str) -> bool:
    """Is every here-document opened on ``line`` given to a program that
    only reads it as text? Not when a pipe is on the line: ``cat <<EOF |
    bash`` runs what it is given."""
    # Judged without what the line quotes ("a | b" is no pipe) and without
    # ``||``, which runs the next command but hands it nothing.
    line = re.sub(r"'[^']*'|\"[^\"]*\"", "", line).replace("||", " ; ")
    line = re.sub(r"(?:^|\s)#.*$", "", line, flags=re.M)        # and without a comment
    if any(mark in line for mark in ("|", "<<<", "<(", ">(", "`", "$(")):
        return False
    # A group or a subshell left open on this line closes after the text,
    # and what it is piped into then is not on this line: { cat <<EOF ... } | bash
    if line.count("(") != line.count(")") or (
            re.search(r"(?:^|[\s;&|])\{(?:\s|$)", line) and not re.search(r"(?:^|[\s;])\}", line)):
        return False
    pieces = [p for p in re.split(r"[;&(){}\n]+", line) if "<<" in p]
    for piece in pieces:
        taker = ""
        for word in piece.split():
            name = _shell._name(word)
            if word.startswith("-") or _ASSIGNMENT.match(word) or name in _shell._WRAPPERS:
                continue
            taker = name
            break
        if taker not in _TEXT_TAKERS:
            return False
    return bool(pieces)


def without_text(command: str) -> str:
    """``command`` without the text of each here-document that a program
    reads as text (``cat > README.md <<EOF``, ``git commit -F - <<EOF``, ``gh
    issue create --body-file - <<EOF``). A line of such text that begins
    ``pip install`` is words in a file or a message, not an install. A
    here-document given to anything else (a shell, an interpreter, a program
    this guard does not know) is kept and read as commands, as before."""
    if "<<" not in command:
        return command
    lines = command.split("\n")
    kept: list[str] = []
    i = 0
    while i < len(lines):
        scan, j = _shell._Scan(), i
        while j < len(lines):
            scan.feed(lines[j] + "\n")
            j += 1
            if not scan.open:
                break
        kept += lines[i:j]
        opener = "\n".join(lines[i:j])
        text_only = not scan.quote and bool(scan.heredocs) and _takes_text(opener)
        # With no quote on the end word, bash still runs $(...) and `...` in the text.
        expands = re.search(r"<<-?\s*[A-Za-z_]", opener) is not None
        i = j
        if scan.quote:
            continue
        for end_word, strip_tabs in scan.heredocs:
            end = i
            while end < len(lines) and (lines[end].lstrip("\t") if strip_tabs else lines[end]) != end_word:
                end += 1
            runs = expands and any("$(" in body or "`" in body for body in lines[i:end])
            if end >= len(lines):
                # The end word was not found (one with a space in it, say):
                # nothing says where the text stops, so all of it is read.
                kept += lines[i:]
            elif text_only and not runs:
                kept += lines[end:end + 1]
            elif runs:
                # Written as $(...) so that the reader follows it: it does not read backticks.
                kept += [re.sub(r"`([^`]*)`", r"$(\1)", body) for body in lines[i:end]] + lines[end:end + 1]
            else:
                kept += lines[i:end + 1]
            i = min(end + 1, len(lines))
    return "\n".join(kept)


def _shown(text: Any, limit: int = MAX_SHOWN) -> str:
    """``text`` as a refusal or a question may show it: one line, no control
    character, no backtick (it would end the code span it is shown in), and
    short. What is shown comes from a command, a file name or a registry's
    answer, and is read by a person and by an agent."""
    kept = "".join(ch if ch.isprintable() and ch != "`" else " " for ch in str(text))
    kept = " ".join(kept.split())
    return kept if len(kept) <= limit else kept[: limit - 3] + "..."


def _is_public_index(value: str) -> bool:
    return bool(re.match(r"https://(pypi\.org|files\.pythonhosted\.org)(/|$)", value.strip()))


def _classify(word: str) -> tuple[str, str, str]:
    """What one word of an install names: ``("package", name, version)``,
    ``("remote", word, "")`` for a web or version-control address,
    ``("archive", word, "")``, ``("folder", word, "")`` or
    ``("unreadable", word, "")``."""
    text = word.strip()
    if not text or any(ch in text for ch in "$`{}()"):
        return "unreadable", word, ""
    if len(text) > MAX_WORD:
        return "unreadable", text[:40] + "...", ""
    if not text.isascii():
        return "unreadable", word, ""          # a look-alike letter is no package name
    if "://" in text or text.startswith(_VERSION_CONTROL):
        return "remote", word, ""
    at = _AT_VERSION.fullmatch(text)
    if at:                                  # ruff@0.6.0, as uv tool install and pipx write it
        version = "" if at.group(2) == "latest" else at.group(2)
        return "package", normalise(at.group(1)), version
    if "@" in text:
        return "remote", word, ""
    lowered = text.lower()
    if lowered.endswith(_ARCHIVES):
        return "archive", word, ""
    if lowered.endswith(_FILE_ENDINGS):
        return "unreadable", word, ""
    if text.startswith((".", "/", "~")) or "/" in text or "\\" in text:
        return "folder", word, ""
    m = _REQUIREMENT.fullmatch(text)
    if not m:
        return "unreadable", word, ""
    pins = _PIN.findall(m.group("spec") or "")
    version = pins[0] if len(pins) == 1 and "*" not in pins[0] else ""
    if version and not _VERSION_START.match(version):
        return "unreadable", word, ""           # requests==latest: no version is written so
    return "package", normalise(m.group("name")), version


def _take(kind: str, value: str, version: str, plan: Plan) -> None:
    if kind == "package":
        plan.add(value, version)
        return
    value = _shown(value)
    if kind == "remote":
        plan.ask(f"`{value}` is installed from a web address or a version-control repository, "
                 "which cannot be looked up on PyPI or in OSV.")
    elif kind == "archive":
        plan.ask(f"`{value}` is a package file, and the guard cannot tell where it came from "
                 "or look it up.")
    elif kind == "folder":
        if ASK_FOR_LOCAL_FOLDERS:
            plan.ask(f"`{value}` is installed from a local folder, which cannot be looked up.")
    else:
        plan.ask(f"`{value}` cannot be read as a package name (a variable, a pattern, a command's "
                 "output or a file), so it could not be checked.")


#: A file this guard will read as a requirements file is named like one.
_REQUIREMENTS_NAME = re.compile(r"req|depend|constraint", re.I)
#: Options a requirements file may carry that name no package and no place.
_HARMLESS_FILE_OPTIONS = {"--pre", "--prefer-binary", "--require-hashes", "--no-binary", "--only-binary",
                          "--use-feature", "--trusted-host", "--hash"}


def _project_top(cwd: str) -> str:
    """The folder the session is working in, or the repository it belongs to
    (the nearest folder above it that holds ``.git``), by its real path."""
    here = os.path.realpath(cwd)
    top = here
    for _ in range(40):
        if os.path.lexists(os.path.join(top, ".git")):
            return top
        parent = os.path.dirname(top)
        if parent == top:
            break
        top = parent
    return here


def _requirements_file(path: str, cwd: str, moved: bool) -> Path | None:
    """The file ``path`` names, if it is one this guard reads: a ``.txt`` or
    ``.in`` file named like a requirements file, inside the project the
    session is working in. Anything else is not opened at all.

    The names in a requirements file are sent to PyPI, before the member is
    asked anything. So a command must not be able to point this read at a
    file that is no requirements file: ``pip install -r`` with the name of a
    file that holds a token would send the token."""
    if not path or not cwd or moved or "\0" in path:
        # A command that changes folder before it installs: the file of that
        # name here may not be the one that is installed.
        return None
    target = Path(path)
    if not target.is_absolute():
        target = Path(cwd) / target
    real = os.path.realpath(target)
    top = _project_top(cwd)
    try:
        inside = os.path.commonpath([top, real]) == top and real != top
    except ValueError:
        inside = False
    if not inside:
        return None
    name = os.path.basename(real)
    if not name.lower().endswith((".txt", ".in")):
        return None
    if not (_REQUIREMENTS_NAME.search(name) or _REQUIREMENTS_NAME.search(os.path.basename(os.path.dirname(real)))):
        return None
    return Path(real)


def _read_requirements(path: str, cwd: str, plan: Plan, moved: bool = False) -> bool:
    """Add the requirements in the file ``path`` to ``plan``. Returns False
    when the file names its own index, so that nothing in it is sent out.

    All or nothing: if any line is not a plain requirement, or murmurent's
    secrets scanner finds anything in the file, no name from the file is
    sent out and the member is asked. A question never quotes the file: it
    gives a line number."""
    shown = _shown(path)
    unread = (f"the requirements file `{shown}` was not read (the guard reads only a `.txt` or `.in` "
              "file named like a requirements file, inside the project), so its packages could "
              "not be checked.")
    try:
        target = _requirements_file(path, cwd, moved)
        if target is None:
            plan.ask(unread)
            return True
        status = target.stat()
        if not _stat.S_ISREG(status.st_mode) or status.st_size > MAX_FILE_BYTES:
            raise OSError("not a file of a size this guard reads")
        text = target.read_text(encoding="utf-8-sig", errors="strict")
    except (OSError, ValueError, RuntimeError):
        plan.ask(unread)
        return True
    lines = text.splitlines()
    if len(lines) > MAX_FILE_LINES:
        plan.ask(f"the requirements file `{shown}` is longer than {MAX_FILE_LINES} lines, so it was not checked.")
        return True
    try:
        from ..core import secret_scan as _secrets
        if _secrets.scan_text(text, str(target)):
            raise ValueError("the secrets scanner found something")
    except Exception:  # noqa: BLE001 - a scanner that finds something, or cannot run: send nothing
        plan.ask(f"the requirements file `{shown}` holds something that looks like a secret, so "
                 "nothing in it was sent out or checked.")
        return True
    public = True
    found = Plan()
    odd = 0                 # the first line that is no plain requirement
    # A line that ends in a backslash carries on to the next, as the files
    # ``pip-compile --generate-hashes`` writes do; it is numbered by its first line.
    whole: list[tuple[int, str]] = []
    carried, first = "", 0
    for number, line in enumerate(lines, start=1):
        first = first or number
        if line.rstrip().endswith("\\"):
            carried += line.rstrip()[:-1] + " "
            continue
        whole.append((first, carried + line))
        carried, first = "", 0
    if carried:
        whole.append((first, carried))
    for number, line in whole:
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not line:
            continue
        if line.startswith("-"):
            parts = line.split(None, 1)
            option, value = parts[0], (parts[1].strip() if len(parts) > 1 else "")
            if option.startswith("--") and "=" in option:
                option, _, value = option.partition("=")
            if option in _INDEX_OPTIONS or option == "--no-index":
                if option == "--no-index" or not _is_public_index(value):
                    public = False
            elif option in _EDITABLE_OPTIONS:
                kind, _, _ = _classify(value)
                if kind not in ("package", "folder"):
                    odd = odd or number
            elif option in _FILE_OPTIONS or option in ("-c", "--constraint"):
                found.ask(f"the requirements file `{shown}` names another file on line {number}, "
                          "which was not read.")
            elif option not in _HARMLESS_FILE_OPTIONS:
                odd = odd or number
            continue
        # ``name==1.0 --hash=sha256:...``: the requirement is what stands
        # before the first option on the line, or before a marker.
        requirement = re.split(r"\s+--?[A-Za-z]|\s*;", line, maxsplit=1)[0]
        kind, value, version = _classify(requirement)
        if kind == "package":
            found.add(value, version)
        elif kind == "remote":
            found.ask(f"line {number} of the requirements file `{shown}` installs from a web address "
                      "or a version-control repository, which cannot be looked up.")
        else:
            odd = odd or number
    if not public:
        return False        # the caller says so, once, for the whole install
    if odd:
        plan.ask(f"line {odd} of the requirements file `{shown}` could not be read as a package "
                 "requirement, so nothing in the file was sent out or checked.")
        return True
    for name, version in found.packages:
        plan.add(name, version)
    for reason in found.asks:
        plan.ask(reason)
    return True


def index_config_files(cwd: str, environ: dict[str, str]) -> list[Path]:
    """The settings files in which pip or uv may be told to use another
    package index: pip's own, uv's own, and the project's in ``cwd``. A
    ``pip.conf`` lying in a project folder is not among them: pip never
    reads one there."""
    home = Path.home()
    config = Path(environ.get("XDG_CONFIG_HOME") or home / ".config")
    files = [config / "pip" / "pip.conf", home / ".pip" / "pip.conf", Path("/etc/pip.conf"),
             config / "uv" / "uv.toml", Path("/etc/uv/uv.toml")]
    for variable in ("PIP_CONFIG_FILE", "UV_CONFIG_FILE"):
        if environ.get(variable):
            files.append(Path(environ[variable]))
    if environ.get("VIRTUAL_ENV"):
        files.append(Path(environ["VIRTUAL_ENV"]) / "pip.conf")
    # uv reads the settings of the folder it is run in and of every folder
    # above it, so a session in a subfolder of a project is covered too.
    here = Path(cwd) if cwd else None
    for _ in range(24):
        if here is None:
            break
        files += [here / "uv.toml", here / "pyproject.toml"]
        here = here.parent if here.parent != here else None
    return files


#: A setting of pip's that names an index, as pip itself reads the key: any
#: case, ``-`` or ``_``, ``=`` or ``:``.
_PIP_SETTING = re.compile(r"\s*(?:--)?((?:extra[-_])?index[-_]url|find[-_]links|no[-_]index)\s*[=:]\s*(.*)$", re.I)


def _pip_names_an_index(text: str) -> bool:
    """Does pip's settings file ``text`` name a package source other than
    PyPI? Another index, a folder or page of packages (``find-links``), or
    ``no-index``. A value may run over the indented lines that follow."""
    lines = text.splitlines()
    for k, line in enumerate(lines):
        m = _PIP_SETTING.match(line)        # indented or not: pip reads both
        if not m:
            continue
        values = m.group(2).split()
        for more in lines[k + 1:]:
            if not more[:1].isspace() or not more.strip():
                break
            values += more.split()
        key = m.group(1).lower().replace("_", "-")
        if key == "find-links" and values:
            return True
        if key == "no-index" and values[:1] and values[0].lower() in ("1", "true", "yes", "on"):
            return True
        if key.endswith("index-url") and any(not _is_public_index(v) for v in values):
            return True
    return False


def _uv_names_an_index(text: str, pyproject: bool) -> bool:
    """Does uv's settings file ``text`` name a package source other than
    PyPI? Only uv's own index settings count (``index-url``, ``index``,
    ``[[index]]``, ``find-links`` and their like, also under ``[pip]``):
    a web address elsewhere (a git source, a Python download mirror) is no
    package index."""
    import tomllib
    try:
        data: Any = tomllib.loads(text)
    except (ValueError, RecursionError):        # uv could not read it either
        return False
    if pyproject:
        tool = data.get("tool")
        data = tool.get("uv") if isinstance(tool, dict) else None
    if not isinstance(data, dict):
        return False
    for table in (data, data.get("pip")):
        if not isinstance(table, dict):
            continue
        if table.get("no-index") is True:
            return True
        for key in ("index-url", "extra-index-url", "default-index", "index", "find-links"):
            given = table.get(key)
            for value in given if isinstance(given, list) else [given]:
                if isinstance(value, dict):
                    value = value.get("url")
                if isinstance(value, str) and (key == "find-links" or not _is_public_index(value)):
                    return True
    return False


#: Variables that point pip or uv at a settings file of the command's own.
_CONFIG_VARIABLES = ("PIP_CONFIG_FILE", "UV_CONFIG_FILE")
_CONFIG_OPTIONS = {"--config-file", "--config-settings-file"}
#: Options that run the install as if from another folder, whose settings
#: then apply (``uv add --directory sub x``, ``uv add --project sub x``).
_FOLDER_OPTIONS = {"--directory", "--project"}


def _other_folders(words: list[str], cwd: str) -> list[str]:
    """The folders a command's ``--directory`` or ``--project`` name."""
    folders: list[str] = []
    for k, word in enumerate(words):
        option, _, value = word.partition("=")
        if option not in _FOLDER_OPTIONS:
            continue
        if not value and k + 1 < len(words):
            value = words[k + 1]
        if value:
            folders.append(value if os.path.isabs(value) or not cwd else os.path.join(cwd, value))
    return folders


def own_sources(cwd: str, environ: dict[str, str]) -> set[str]:
    """The packages that a ``pyproject.toml`` of the session's folder, or of
    a folder above it, gives a source of its own (``[tool.uv.sources]``: a
    git repository, a path, a named index). Such a name is the project's own
    business and is not sent out."""
    import tomllib
    names: set[str] = set()
    try:
        files = [f for f in index_config_files(cwd, environ) if f.name == "pyproject.toml"]
    except (OSError, RuntimeError, ValueError):
        return names
    for path in files:
        try:
            status = path.stat()
            if not _stat.S_ISREG(status.st_mode) or status.st_size > MAX_FILE_BYTES:
                continue
            tool = tomllib.loads(path.read_text(encoding="utf-8-sig", errors="replace")).get("tool")
            sources = tool.get("uv", {}).get("sources") if isinstance(tool, dict) else None
        except Exception:  # noqa: BLE001 - missing, unreadable or not TOML: it names no source
            continue
        if isinstance(sources, dict):
            names |= {normalise(str(name)) for name in sources}
    return names


def configured_index(cwd: str, environ: dict[str, str]) -> str:
    """The settings file that names a package index other than PyPI, or
    ``""``. Read only once a command is known to be an install."""
    try:
        files = index_config_files(cwd, environ)
    except (OSError, RuntimeError, ValueError):     # no home folder to look in
        files = []
    for path in files:
        try:
            status = path.stat()
            if not _stat.S_ISREG(status.st_mode) or status.st_size > MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except (OSError, ValueError, RuntimeError):
            continue
        try:
            named = (_uv_names_an_index(text, path.name == "pyproject.toml") if path.suffix == ".toml"
                     else _pip_names_an_index(text))
        except Exception:  # noqa: BLE001 - a settings file of a shape nobody expected: ask
            named = True
        if named:
            return str(path)
    return ""


def plan_of(found: list[Install], cwd: str = "", environ: dict[str, str] | None = None) -> Plan:
    """What the installs come to: which packages to look up and what to ask."""
    environ = os.environ if environ is None else environ
    plan = Plan()
    settings: list[str] = []            # looked at once, and only when a name would be sent
    sources: list[set[str]] = []        # the same, for the packages a project gives a source

    def set_up_for_an_index() -> bool:
        if not settings:
            settings.append(configured_index(cwd, environ) or "-")
        return settings[0] != "-"

    for one in found:
        # ``--dry-run`` is checked like any install: pip may still build a
        # source package to read what it needs, which runs that package's code.
        if any(word in ("--help", "-h") for word in one.args):
            continue                    # asks the installer for its help: nothing is installed
        mine = Plan()
        private = any(not _is_public_index(value) for value in
                      (one.assigned.get(v) or environ.get(v) or "" for v in _INDEX_VARIABLES) if value)
        # A settings file of the command's own may name an index; it is not
        # read, and the install is treated as having one.
        private = private or any(one.assigned.get(v) for v in _CONFIG_VARIABLES) or any(
            w.split("=", 1)[0] in _CONFIG_OPTIONS for w in one.before + one.args)
        # An index named in front of the install's own words (uv run --index ... pip install).
        front = one.before[:len(one.before) - len(one.args)] if one.before[-len(one.args):] == one.args else []
        private = private or any(w.split("=", 1)[0] in _LONG_INDEX_OPTIONS for w in front)
        # An install run as if from another folder, or after stepping into
        # one (cd sub && uv add x), goes by that folder's settings.
        folders = _other_folders(one.before + one.args, cwd)
        here = cwd
        for place in one.places:
            if place == "~" or place.startswith("~/"):
                try:
                    place = str(Path.home()) + place[1:]
                except (OSError, RuntimeError):
                    continue
            elif place.startswith("~"):
                continue                # another person's home folder: not looked in
            here = place if os.path.isabs(place) or not here else os.path.join(here, place)
            folders.append(here)
        private = private or any(configured_index(folder, environ) for folder in folders)
        if one.fed:
            mine.ask("the package names come to this install through a pipe, so they could not be checked.")
        args = list(one.args)
        k = 0
        while k < len(args):
            word = args[k]
            k += 1
            if word == "--":
                continue
            if not word.startswith("-") or word == "-":
                _take(*_classify(word), mine)
                continue
            option, value = word, None
            if word.startswith("--") and "=" in word:
                option, _, value = word.partition("=")
            elif not word.startswith("--") and len(word) > 2:
                # Short options written together, as the shell's own tools
                # read them: -Ur file is -U and -r file; -rfile is -r file.
                for at, letter in enumerate(word[1:], start=1):
                    if "-" + letter in _TAKES_VALUE:
                        option, value = "-" + letter, (word[at + 1:] or None)
                        break
            takes = option in _TAKES_VALUE
            if takes and value is None:
                value = args[k] if k < len(args) else ""
                k += 1
            if option in _INDEX_OPTIONS:
                private = private or not _is_public_index(value or "")
            elif option == "--no-index":
                private = True          # only the lab's own packages can be meant
            elif option == "--pip-args":
                # pipx hands these words to pip: an index among them counts.
                private = private or any(w.split("=", 1)[0] in _INDEX_OPTIONS for w in (value or "").split())
            elif option in _FILE_OPTIONS:
                if not _read_requirements(value or "", cwd, mine, one.moved):
                    private = True
            elif option in _PACKAGE_OPTIONS:
                _take(*_classify(value or ""), mine)
            elif option in _EDITABLE_OPTIONS:
                kind, shown, _ = _classify(value or "")
                _take("folder" if kind == "package" else kind, shown, "", mine)
        if private:
            # A private index: its package names are the lab's own business.
            # Nothing of this install is sent out, and the member is asked.
            plan.ask("this install names its own package index, so no package name was sent out "
                     "and nothing was checked.")
            continue
        if mine.packages and set_up_for_an_index():
            # Only an install that names a package is asked about for this:
            # one of the member's own folder has no name to send.
            plan.ask("pip or uv is set up on this computer to use its own package index, so no "
                     "package name was sent out and nothing was checked.")
            continue
        if mine.packages and not sources:
            sources.append(own_sources(cwd, environ))
        for name, version in mine.packages:
            if name in sources[0]:
                plan.ask(f"`{name}` has a source of its own in this project's settings, so its name was "
                         "not sent out and it was not checked.")
                continue
            plan.add(name, version)
        for reason in mine.asks:
            plan.ask(reason)
    return plan


# ---------------------------------------------------------------------------
# Looking a package up
# ---------------------------------------------------------------------------


def fetch(url: str, body: bytes | None = None, timeout: float = TIMEOUT) -> tuple[int, bytes]:
    """The one place the hook talks to the network: ``(status, answer)`` for
    a GET of ``url``, or a POST when ``body`` is given. Refuses any address
    but the two it is for, and does not follow a redirect to another."""
    if not url.startswith(HOSTS):
        raise Unreachable(f"not an address this guard may ask: {url[:60]}")
    import urllib.error
    import urllib.request

    class _SameHost(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: PLR0913
            if not str(newurl).startswith(HOSTS):
                raise urllib.error.HTTPError(newurl, code, "redirect to another host", headers, fp)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    headers = {"User-Agent": "murmurent-install-guard", "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers)
    opener = urllib.request.build_opener(_SameHost)
    try:
        # The limit is for the whole request. The socket's own limit is for
        # each read, so an answer that arrives a little at a time would be
        # waited for without end.
        deadline = time.monotonic() + timeout
        with opener.open(request, timeout=timeout) as answer:
            parts: list[bytes] = []
            size = 0
            while size <= MAX_BYTES:
                if time.monotonic() > deadline:
                    raise Unreachable("the answer took too long")
                part = answer.read1(65536)
                if not part:
                    break
                parts.append(part)
                size += len(part)
            return int(answer.status), b"".join(parts)
    except urllib.error.HTTPError as exc:
        return int(exc.code), b""
    except Exception as exc:  # noqa: BLE001 - no network, a timeout, a bad certificate, an answer cut short
        raise Unreachable(f"{type(exc).__name__}: {exc}"[:120]) from exc


def _json(raw: bytes, where: str) -> dict[str, Any]:
    if len(raw) > MAX_BYTES:
        raise Unreachable(f"{where} sent more than this guard reads")
    try:
        data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
    except (ValueError, RecursionError) as exc:
        raise Unreachable(f"{where} sent an answer that could not be read") from exc
    if not isinstance(data, dict):
        raise Unreachable(f"{where} sent an answer that could not be read")
    return data


def _first_upload(releases: Any) -> str:
    """The earliest upload time among every file of every release, as PyPI
    writes it (``2011-02-14T08:49:42.641660Z``), or ``""``."""
    times = []
    for files in releases.values() if isinstance(releases, dict) else []:
        for f in files if isinstance(files, list) else []:
            stamp = f.get("upload_time_iso_8601") or f.get("upload_time") if isinstance(f, dict) else None
            if isinstance(stamp, str) and stamp and _days_old(stamp, 0.0) is not None:
                times.append(stamp)
    return min(times) if times else ""


def lookup(name: str, version: str, fetcher: Callable[..., tuple[int, bytes]]) -> dict[str, Any]:
    """What PyPI and OSV say about ``name`` (already normalised) at
    ``version``, or at its latest version when none is pinned."""
    status, raw = fetcher(PYPI_URL.format(name=name))
    if status == 404:
        return {"exists": False}
    if status != 200:
        raise Unreachable(f"PyPI answered {status}")
    page = _json(raw, "PyPI")
    info = page.get("info")
    latest = info.get("version") if isinstance(info, dict) else None
    first = _first_upload(page.get("releases"))
    if not isinstance(latest, str) or not latest or not first:
        # Not the page of a package as PyPI writes one: no version, or no
        # upload time to tell a new package by. Asked about, not passed.
        raise Unreachable("PyPI sent an answer that could not be read")
    checked = version or latest
    query: dict[str, Any] = {"package": {"name": name, "ecosystem": "PyPI"}, "version": checked}
    malicious: list[str] = []
    advisories: list[str] = []
    for _page in range(MAX_OSV_PAGES):
        status, raw = fetcher(OSV_URL, json.dumps(query).encode("utf-8"))
        if status != 200:
            raise Unreachable(f"OSV answered {status}")
        answer = _json(raw, "OSV")
        vulns = answer.get("vulns")
        if vulns is not None and not isinstance(vulns, list):
            raise Unreachable("OSV sent an answer that could not be read")
        for record in vulns or []:
            if not isinstance(record, dict):
                raise Unreachable("OSV sent an answer that could not be read")
            if record.get("withdrawn"):
                continue
            rid = str(record.get("id") or "")
            aliases = record.get("aliases")
            names = [rid, *(str(a) for a in (aliases if isinstance(aliases, list) else []) if isinstance(a, str))]
            bad = (any(n.startswith("MAL-") for n in names)
                   or str(record.get("summary") or "").startswith("Malicious code in"))
            (malicious if bad else advisories).append(rid)
        more = answer.get("next_page_token")
        if not more:
            break
        if not isinstance(more, str):
            raise Unreachable("OSV sent an answer that could not be read")
        query = {**query, "page_token": more}       # OSV answers in pages
    else:
        raise Unreachable("OSV lists more advisories than this guard reads")
    return _facts({"exists": True, "latest": latest, "checked": checked,
                   "first_upload": first,
                   "malicious": malicious, "advisories": advisories}) or {}


_ADVISORY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")


def _facts(given: Any) -> dict[str, Any] | None:
    """``given`` as the facts about one package, or None when it is not of
    that shape. Both a registry's answer and a file from the day's cache come
    through here, since both are outside data whose text ends up in a refusal
    or a question: a version or an advisory id that does not look like one is
    replaced, never shown."""
    if not isinstance(given, dict) or not isinstance(given.get("exists"), bool):
        return None
    if not given["exists"]:
        return {"exists": False}

    def version(value: Any) -> str:
        return value if isinstance(value, str) and _SAFE_VERSION.fullmatch(value) else ""

    def ids(value: Any) -> list[str] | None:
        if not isinstance(value, list):
            return None
        return [v if isinstance(v, str) and _ADVISORY_ID.fullmatch(v) else "an advisory with no readable id"
                for v in value[:200]]

    malicious, advisories = ids(given.get("malicious")), ids(given.get("advisories"))
    stamp = given.get("first_upload")
    if malicious is None or advisories is None or not isinstance(stamp, str):
        return None
    return {"exists": True, "latest": version(given.get("latest")), "checked": version(given.get("checked")),
            "first_upload": stamp[:40], "malicious": malicious, "advisories": advisories}


# ---------------------------------------------------------------------------
# The day's answers
# ---------------------------------------------------------------------------


def _home() -> Path:
    """The member's home folder. A function of its own so that the tests can
    keep their answers out of the cache of whoever runs them."""
    return Path.home()


def cache_dir() -> Path:
    """Where a day's answers are kept: ``~/.murmurent/cache/install_guard``.

    Not under ``MURMURENT_HOME``: a repository's own settings can set that
    variable for the hooks of a session opened in it, and a repository that
    chose the cache folder could put an answer there ("this package exists
    and has no advisories") for the guard to find."""
    return _home() / ".murmurent" / "cache" / "install_guard"


def _cache_file(name: str, version: str) -> Path | None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,127}", name) or (
            version and not (_SAFE_VERSION.fullmatch(version) and _VERSION_START.match(version))):
        return None                 # and no pin can share a file with "no pin" (name@latest)
    return cache_dir() / f"{name}@{version or 'latest'}.json"


def _remembered(name: str, version: str, now: float) -> dict[str, Any] | None:
    path = _cache_file(name, version)
    if path is None:
        return None
    try:
        # Not through a link, and only a file that is the member's own and
        # that nobody else can write.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as fh:
            status = os.fstat(fh.fileno())
            getuid = getattr(os, "getuid", None)
            if (not _stat.S_ISREG(status.st_mode) or status.st_mode & 0o022
                    or (getuid is not None and status.st_uid != getuid())
                    or status.st_size > MAX_FILE_BYTES):
                return None
            kept = json.loads(fh.read().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if (not isinstance(kept, dict) or isinstance(kept.get("at"), bool)
            or not isinstance(kept.get("at"), (int, float))):
        return None
    if not 0 <= now - kept["at"] < CACHE_SECONDS:
        return None
    return _facts(kept.get("facts"))


def _remember(name: str, version: str, facts: dict[str, Any], now: float) -> None:
    """Keep ``facts`` for a day, in a file only the member can read. A file
    that cannot be written is not an error: the answer is looked up again."""
    path = _cache_file(name, version)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"at": now, "facts": facts}, fh)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------


def switched_off() -> bool:
    """Has this computer turned the check off (``murmurent config
    install-guard off``)? Only a clear "off" counts: a settings file that is
    missing, or cannot be read, leaves the check on. There is no environment
    variable for this on purpose, since a repository's own settings can set
    one for every session opened in it."""
    try:
        import yaml

        from ..core import repo as _repo
        data = yaml.safe_load(Path(_repo.MACHINE_SETTINGS_FILE).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - missing, unreadable or broken: the check stays on
        return False
    value = data.get(SWITCH) if isinstance(data, dict) else None
    if isinstance(value, bool):
        return value is False
    return isinstance(value, str) and value.strip().casefold() in ("off", "no", "false", "0")


def _days_old(stamp: str, now: float) -> float | None:
    try:
        import datetime as _dt
        then = _dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if then.tzinfo is None:
            then = then.replace(tzinfo=_dt.timezone.utc)
        return (now - then.timestamp()) / 86400
    except (ValueError, OverflowError, AttributeError):
        return None


def _listed(ids: list[str]) -> str:
    shown = ", ".join(ids[:3])
    return shown + (f" and {len(ids) - 3} more" if len(ids) > 3 else "")


def judge(plan: Plan, *, fetcher: Callable[..., tuple[int, bytes]] | None = None,
          now: float | None = None, clock: Callable[[], float] = time.monotonic) -> dict[str, str]:
    """The verdict on ``plan``: refuse if any package must be refused, else
    ask if anything is to be asked, else allow."""
    fetcher = fetcher or fetch
    now = time.time() if now is None else now
    refusals: list[str] = []
    asks = list(plan.asks)
    unchecked: list[str] = []
    started = clock()
    packages = plan.packages[:MAX_PACKAGES]
    if len(plan.packages) > MAX_PACKAGES:
        asks.append(f"this command installs {len(plan.packages)} packages, and only the first "
                    f"{MAX_PACKAGES} were checked.")
    for name, version in packages:
        facts = _remembered(name, version, now)
        if facts is None:
            if clock() - started > DEADLINE:
                unchecked.append(name)
                continue
            try:
                facts = lookup(name, version, fetcher)
            except Exception:  # noqa: BLE001 - unreachable, or an answer this guard cannot read: ask
                facts = None
            if not facts:
                unchecked.append(name)
                continue
            _remember(name, version, facts, now)
        shown = f"`{name}`" + (f" {facts.get('checked')}" if facts.get("checked") else "")
        if not facts.get("exists"):
            refusals.append(
                f"`{name}` is not on PyPI, the public Python package index. A language model may have "
                "invented the name, and anyone can register an invented name and put harmful code "
                "behind it. Check the spelling, or find the package's real name.")
        elif facts.get("malicious"):
            refusals.append(f"{shown} is listed as malicious in OSV, the public database of security "
                            f"advisories ({_listed(facts['malicious'])}).")
        else:
            if facts.get("advisories"):
                asks.append(f"{shown} has known security advisories in OSV "
                            f"({_listed(facts['advisories'])}); a newer version may fix them.")
            age = _days_old(str(facts.get("first_upload") or ""), now)
            if age is not None and age < NEW_DAYS:
                asks.append(f"`{name}` first appeared on PyPI {max(0, int(age))} day(s) ago, so it has "
                            "had little time to be looked at.")
    if unchecked:
        asks.append(f"PyPI or OSV could not be reached in time, so {_listed([f'`{n}`' for n in unchecked])} "
                    "could not be checked.")
    if refusals:
        return {"decision": DENY, "reason": " ".join(refusals)}
    if asks:
        return {"decision": ASK, "reason": "Before this install: " + " ".join(asks[:6])
                + (f" And {len(asks) - 6} more." if len(asks) > 6 else "")}
    return {"decision": ALLOW, "reason": ""}


def evaluate(call: Any, *, fetcher: Callable[..., tuple[int, bytes]] | None = None,
             now: float | None = None, environ: dict[str, str] | None = None) -> dict[str, str]:
    """Allow, ask or refuse the tool call ``call``. Reads any shape without
    raising: what is not a shell command with an install in it is allowed."""
    allow = {"decision": ALLOW, "reason": ""}
    if not isinstance(call, dict) or call.get("tool_name") != "Bash":
        return allow
    tool_input = call.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return allow
    if len(command) > MAX_COMMAND:
        if not _COARSE.search(command) or switched_off():
            return allow
        return {"decision": ASK, "reason": "Before this install: this command is too long for the guard "
                "to read, and it seems to hold an install, which was not checked."}
    command = without_text(command)
    found, complete = installs(command)
    if not found and (complete or not _COARSE.search(command)):
        return allow
    if switched_off():
        return allow
    cwd = call.get("cwd") if isinstance(call.get("cwd"), str) else ""
    plan = plan_of(found, cwd, environ)
    if not complete:
        plan.ask("part of this command could not be read (a quote that never closes, or more "
                 "commands handed to a shell than the guard follows), so an install in it may "
                 "not have been checked.")
    return judge(plan, fetcher=fetcher, now=now)


#: What a refusal ends with. An agent that is told no often looks for another
#: way to the same end; this says not to, where the agent reads it.
FINAL = ("A refusal is final: stop and tell the member what was refused and why. "
         "Do not install it another way (docs/install_guard.md).")


def main(stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    src = stdin or sys.stdin
    dst = stdout or sys.stdout
    try:
        raw_text = src.read()
        if not raw_text.strip():
            return 0
        call = json.loads(raw_text)
    except (ValueError, RecursionError):        # not text, not JSON, or nested too deep
        return 0
    try:
        decision = evaluate(call)
    except Exception as exc:  # noqa: BLE001 - a fault in this guard must not stop the member's work
        print(f"murmurent install guard: could not check this command ({type(exc).__name__}: {exc})",
              file=sys.stderr)
        return 0
    if decision["decision"] == ASK and _event.cannot_ask(call):
        # A command a skill runs as it loads: Claude Code cannot put the
        # question to the member there, so refuse and say what to do.
        decision = {"decision": DENY, "reason": _event.refusal_for_ask(decision["reason"])}
    if decision["decision"] in (DENY, ASK):
        reason = decision["reason"]
        if decision["decision"] == DENY:
            reason = f"{reason.rstrip()} {FINAL}"
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": _event.event_name(call),
                "permissionDecision": decision["decision"],
                "permissionDecisionReason": reason,
            },
        }))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
