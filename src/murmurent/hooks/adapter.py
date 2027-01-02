"""
Purpose: One entry point for every harness's hooks other than Claude Code's
         (phase 2 of ``docs/harnesses_plan.md``). The harness's own payload
         is turned into murmurent's :class:`ToolEvent` by its profile, the
         guards that protect the data root run on that event exactly as they
         run for Claude Code, and the decision goes back in the harness's own
         shape. The audit record, the session record in the vault, the
         project context at session start and the agents-log line all go
         through here too, so a session in any harness leaves the same
         traces.
Author:  Mike Hallett (with Claude Code)
Date:    2026-11-16
Input:   ``--harness <name> --event <PreToolUse|PostToolUse|SessionStart|PreInvocation>``
         and the harness's payload on stdin.
Output:  The harness's answer on stdout: a deny, or nothing to say, or, in
         a harness that can ask the person, a request to ask them about a
         step that keeps its prompt (``keeps_its_prompt``).

Failure policy: the guards are the only thing that may refuse, and a guard
that breaks refuses the write it could not judge, as on Claude Code
(``rules/data-storage.md``, point 4). Everything
else (the audit, the session record, the context) never blocks and never
raises; a hook that throws would stop the harness, which is worse than a
missing log line. ``MURMURENT_HOOK_DEBUG=1`` prints the reason on stderr.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import IO, Any

from ..core import harness_policy as _hp

EVENTS = ("PreToolUse", "PostToolUse", "SessionStart", "PreInvocation")
DEBUG_ENV = "MURMURENT_HOOK_DEBUG"


def _debug(msg: str) -> None:
    if os.environ.get(DEBUG_ENV):
        print(f"murmurent adapter: {msg}", file=sys.stderr)


# ---------------------------------------------------------------------------
# PreToolUse: the guards
# ---------------------------------------------------------------------------


def guards() -> list[tuple[str, Any]]:
    """The guards in the order they run, each ``(name, evaluate)`` taking a
    call in Claude Code's shape and returning ``{"decision": ...}``."""
    from . import data_root_guard, phi_check, protected_paths, raw_guard

    return [
        ("raw_guard", raw_guard.evaluate),
        ("protected_paths", protected_paths.evaluate),
        ("data_root_guard", data_root_guard.evaluate),
        ("phi_check", phi_check.evaluate_pre),
    ]


#: The kinds of call a guard protects the data from; reading goes on without it.
MAY_CHANGE_FILES = ("shell", "write", "edit", "notebook")
BROKEN = {"decision": "deny", "reason": "a murmurent data guard failed on this step, so the step is refused; "
                                        "a person can check the guards with: murmurent doctor"}


#: A tool murmurent does not know, whose name says it goes to the web: one a
#: harness has renamed, or a browser tool. Judged by the patient-data check
#: as a page fetch, so that what it is given is read (the safe direction).
SENDS_OUT_HINTS: tuple[str, ...] = ("web", "url", "browser", "http", "fetch")


def _says_it_goes_to_the_web(event: _hp.ToolEvent) -> bool:
    # Also a tool whose name has a second word (``read_browser_page``,
    # ``execute_browser_javascript``, ``create_web_request``), which its
    # profile classes as one that reads or writes a file or runs a command.
    # Antigravity only: what another harness calls its tools is known, and
    # its answers stay what they were.
    name = event.tool_name
    return (event.harness == "antigravity" and event.tool != "agent" and name not in ("WebSearch", "WebFetch")
            and not name.startswith("mcp__") and any(hint in name.lower() for hint in SENDS_OUT_HINTS))


def _sends_text_out(event: _hp.ToolEvent) -> bool:
    """A call whose words leave the computer: a web search, a web page, a
    connector's tool, or a tool whose name says it goes to the web."""
    return (event.tool_name in ("WebSearch", "WebFetch") or event.tool_name.startswith("mcp__")
            or _says_it_goes_to_the_web(event))


NO_TOOL = {"decision": "deny", "reason": "murmurent could not read which tool this step uses, so its data guards "
                                         "cannot judge the step and it is refused. If this follows an update of "
                                         "the program, murmurent may need an update too."}

# ---------------------------------------------------------------------------
# Steps that keep their prompt
# ---------------------------------------------------------------------------
#
# On Claude Code three more checks stand between an agent and a mistake: the
# rules that refuse a read of murmurent's secrets, the package check
# (``install_guard``) and the check that keeps the approval of a watch
# profile a person's act (``watch_approval_guard``). None of them runs in
# another harness yet. A harness that can ask the person (Antigravity) is
# therefore told to ask for a step that one of them concerns, whatever its
# answer for other steps: the person sees the step before it runs, as they
# did when every step was asked about. Nothing is refused here.


def _secret_patterns() -> list[str]:
    """The path of each place murmurent keeps a secret on this machine, a
    ``*`` standing for part of a name."""
    from ..core.harness_claude_code import _secret_places

    return [str(folder / pattern) for folder, pattern in _secret_places()]


#: macOS's second name for the disk the home folders are on. It is not a
#: link, so following links does not turn one name into the other.
_MAC_DATA = re.compile(r"/+system/+volumes/+data(?=/|$)")


def _spelled(path: str) -> str:
    """``path`` in the one spelling this check compares by. A Mac takes
    ``.MURMURENT`` and ``.murmurent`` for one folder, an accented letter
    written in either of two ways for one letter, and
    ``/System/Volumes/Data/Users`` for ``/Users``. Used on every system: where
    letter case does tell two files apart, the person is asked about a file
    that only looks like a secret, which is the safe direction. For comparing
    only: a file is opened, or a link followed, by the path as it was given."""
    if path.isascii():
        path = path.lower()
    else:
        # Accents apart from their letters, so that a wildcard may stand for
        # an accent alone (``Jose*`` for a name stored that way); once more
        # after the case is folded, which can join or reorder them.
        path = unicodedata.normalize("NFD", unicodedata.normalize("NFD", path).casefold())
    found = _MAC_DATA.match(path)
    return (path[found.end():] or "/") if found else path


#: What in a word of a shell line the shell may still fill in.
_OPEN = "*?[{$"
#: What ends a word of a shell line, for this check.
_WORD_ENDS = re.compile(r"[\s;|&<>()=,:]+")
_OPEN_RE = re.compile(r"[*?\[{$]")
#: How many paths of one step have their links followed.
LINKS_FOLLOWED = 1000
#: How many paths of one step are compared with the secret places part by
#: part (most are set aside before that), and how many command texts of one
#: step are read for an install. A step with more is asked about: each
#: comparison takes a few hundredths of a millisecond, and a hook is given
#: twenty seconds.
COMPARED_MOST = 10_000
COMMANDS_MOST = 1_000


class _TooMany(Exception):
    """The step carries more than can be judged in the time a hook is given."""
_QUOTES = {ord(c): None for c in "'\"\\`"}


def _could_be(word: str, part: str) -> bool:
    """Could one part of a path as it is written (``word``, which the shell
    may still fill in: ``id_ed2551?``, ``slack-tok*``, ``$D``) name what one
    part of a secret's place (``part``, a ``*`` for part of a name) matches?
    Where the word is open, its fixed start and end are compared and the
    rest is taken to fit, so the answer errs towards yes."""
    cut = min((word.find(c) for c in _OPEN if c in word), default=-1)
    if cut < 0:
        return word == part if "*" not in part else fnmatch.fnmatchcase(word, part)
    head = word[:cut]
    end = max(word.rfind(c) for c in "*?]}")
    # A name the shell fills in from a variable or a list has no fixed end.
    tail = "" if end < cut or "$" in word or "{" in word else word[end + 1:]
    if "*" not in part:
        return part.startswith(head) and part.endswith(tail)
    lead, last = part[:part.index("*")], part[part.rindex("*") + 1:]
    return (head.startswith(lead) or lead.startswith(head)) and (tail.endswith(last) or last.endswith(tail))


def _parts(path: str) -> list[str]:
    return [p for p in path.split("/") if p not in ("", ".")]


def _written(parts: list[str]) -> tuple[frozenset[str], tuple[str, ...]]:
    """The parts as two groups: those written out, and those with a ``*``."""
    return frozenset(p for p in parts if "*" not in p), tuple({p for p in parts if "*" in p})


class _Shapes(list):
    """The secret places, each as the parts of its path with how many parts
    of a folder above it are too few to count (see :func:`_secret_shapes`).

    It also holds what the places have written at each depth, from the top
    and from the end, so that a path with a part no place has there is set
    aside at once: a step may carry hundreds of thousands of paths."""

    def __init__(self, shapes: list[tuple[list[str], int]]) -> None:
        super().__init__(shapes)
        depth = max((len(parts) for parts, _ in shapes), default=0)
        self.at = [_written([parts[i] for parts, _ in shapes if i < len(parts)]) for i in range(depth)]
        # A place that leaves its folder open is compared by three parts
        # from the end (``groups/*/slack-token``), the others by two.
        self.three = [(parts, floor) for parts, floor in shapes if len(parts) >= 3 and parts[-2] == "*"]
        self.two = [(parts, floor) for parts, floor in shapes if (parts, floor) not in self.three and len(parts) >= 2]
        self.ends = [(last, group, [_written([parts[-k] for parts, _ in group]) for k in range(1, last + 1)])
                     for last, group in ((2, self.two), (3, self.three))]
        #: How many paths have been compared part by part so far.
        self.compared = 0


def _secret_shapes() -> _Shapes:
    """Each secret place as the parts of its path, with how many parts of a
    folder above it are too few to count: the home folder and what is above
    it, or, for a place outside the home folder, all but the two folders
    nearest the file.

    Where a secret's folder is reached through a link, the place it leads to
    is listed as well, since a step may name either. When the home folder is
    the link, the folders below it count as they do by its own name. When
    another folder is (``~/.config`` kept in ``~/repos/dotfiles``, say), only
    the secret's own folder and what is in it count at that second place, so
    that a step on ``~/repos`` is not asked about."""
    from ..core.harness_claude_code import _secret_places

    home = str(Path.home())
    homes = [_parts(_spelled(h)) for h in dict.fromkeys((home, os.path.realpath(home)))]
    shapes = []
    for pattern in _secret_patterns():
        parts = _parts(_spelled(pattern))
        floor = next((len(h) for h in homes if parts[:len(h)] == h), max(len(parts) - 3, 1))
        shapes.append((parts, floor))
    for folder, pattern in _secret_places():
        real = os.path.realpath(folder)
        parts, above = _parts(_spelled(os.path.join(real, pattern))), _parts(_spelled(real))
        if any(parts == known for known, _ in shapes):
            continue
        by_home = homes[-1] + _parts(_spelled(os.path.relpath(folder, home)))
        shapes.append((parts, len(homes[-1]) if above == by_home else max(len(above) - 1, 1)))
    return _Shapes(shapes)


def _open(word: str) -> bool:
    return _OPEN_RE.search(word) is not None


def _starts_fixed(word: str) -> bool:
    """Is the start of the word written out (``slack-tok*``, ``keys``)? A
    word that begins open (``*``, ``*.py``, ``$FILE``) could be anything."""
    return bool(word) and word[0] not in _OPEN


def _fits(word: str, written: tuple[frozenset[str], tuple[str, ...]]) -> bool:
    """Could ``word`` be one of the parts the places have at some depth?"""
    fixed, opens = written
    if not _open(word):
        return word in fixed or any(fnmatch.fnmatchcase(word, p) for p in opens)
    return not _starts_fixed(word) or any(_could_be(word, p) for p in (*fixed, *opens))


def _is_a_secret(path: str, shapes: list[tuple[list[str], int]], whole: bool) -> bool:
    """Does ``path`` name a secret, or a folder that holds one? ``whole``
    says the path is known from the top; one that is not is compared by its
    folder and name (``keys/id_ed25519``, after a ``cd``), and by the folder
    above as well where the place leaves its folder open
    (``groups/*/slack-token``).

    A path with nothing written out where it matters is not taken for a
    secret: ``$DIR/$FILE`` and ``*/*.py`` could name one, and could name
    any other file. Nor is a name written where a place leaves its folder
    open (``~/*/*/README.md`` beside ``cores/*/``): it fits any folder."""
    if not isinstance(shapes, _Shapes):
        shapes = _Shapes(shapes)
    given = _parts(_spelled(path))
    if whole:
        if len(given) > len(shapes.at) or not all(map(_fits, given, shapes.at)):
            return False
        shapes.compared += 1
        return any(floor < len(given) <= len(parts) and all(map(_could_be, given, parts))
                   and any(_starts_fixed(g) and p != "*" for g, p in zip(given[floor:], parts[floor:]))
                   for parts, floor in shapes)
    for last, group, ends in shapes.ends:
        # The folder first: it is mostly written out, and so quick to set aside.
        if len(given) < last or not all(_fits(given[-k], ends[k - 1]) for k in range(last, 0, -1)):
            continue
        shapes.compared += 1
        for parts, _ in group:
            if all(map(_could_be, given[-last:], parts[-last:])) and (
                    _starts_fixed(given[-1])
                    or any(not _open(g) and "*" not in p for g, p in zip(given[-last:-1], parts[-last:-1]))):
                return True
    return False


def _says_command(key: str) -> bool:
    return "command" in key.lower() or "cmd" in key.lower()


def _command_lines(event: _hp.ToolEvent) -> list[str]:
    """The step's shell line, or for a tool that is not known as a shell,
    each text it is given under a name that says it is a command."""
    if event.tool == "shell":
        return [event.command]
    found: list[str] = []

    def walk(value: Any, key: str = "", depth: int = 0) -> None:
        if isinstance(value, str):
            if _says_command(key):
                found.append(value)
        elif depth < 8 and isinstance(value, dict):
            for k, v in value.items():
                walk(v, str(k), depth + 1)
        elif depth < 8 and isinstance(value, (list, tuple)):
            for v in value:
                walk(v, key, depth + 1)

    walk(event.raw.get("tool_input") or {})
    return found


def _words(event: _hp.ToolEvent) -> tuple[set[str], set[str]]:
    """Every word of the step that may be a path, in two sets: each text the
    tool is given, at any depth, taken whole; and the words of a shell line
    (the step's own, or a text under a name that says it is a command),
    quotes and backslashes left out. The folder a command runs in is where
    the step is, not what it names, and is left out."""
    whole, lines = set(), [event.command] if event.tool == "shell" else []

    def walk(value: Any, key: str = "", depth: int = 0) -> None:
        if isinstance(value, str):
            if _says_command(key):
                lines.append(value)
            elif value and len(value) < 4096 and "\n" not in value:
                whole.add(value.strip().removeprefix("file://"))
        elif depth < 8 and isinstance(value, dict):
            for k, v in value.items():
                if k != "Cwd":
                    walk(v, str(k), depth + 1)
        elif depth < 8 and isinstance(value, (list, tuple)):
            for v in value:
                walk(v, key, depth + 1)

    walk(event.path)
    walk(event.raw.get("tool_input") or {})
    typed: set[str] = set()
    for line in lines:
        typed.update(_WORD_ENDS.split(line.translate(_QUOTES)))
    return whole, typed - whole


def _names_a_secret(event: _hp.ToolEvent) -> bool:
    """Does the step name one of murmurent's secrets, or a folder that holds
    one below the home folder? As a file a tool is given (links followed,
    ``file://`` and a list of paths included), or in a shell line: written
    in full, from the home folder (``~``, ``$HOME``), from the folder the
    command runs in or one the line names (``cd ~``, ``-C ~``), by its
    folder and name (``keys/id_ed25519``, after a ``cd``), or left for the
    shell to fill in (``slack-tok*``, ``keys/*``). A shell line that goes
    into the folder first and names the file alone is not seen, nor a name a
    program prints.

    This runs for every step, and a step may carry hundreds of thousands of
    words, so a word with nothing open in it is first put to three quick
    questions (does it start where a secret is kept, does its first part
    lead to one, is its last part the name of one), and only a word that
    passes one is compared part by part. All comparing is done on one
    spelling of each path (``_spelled``)."""
    shapes = _secret_shapes()
    home = str(Path.home())
    # Where the secrets are kept, down to the folder that is too far above
    # them to count: the home folder, mostly.
    tops = tuple({"/" + "/".join(parts[:floor]) for parts, floor in shapes})
    names = {parts[-1] for parts, _ in shapes if "*" not in parts[-1]}
    open_names = [parts[-1] for parts, _ in shapes if "*" in parts[-1]]

    def leads(base: str) -> tuple[set[str], bool]:
        """The first part of a short name that leads from ``base`` to a
        secret, and whether any such part is left open in a place."""
        above = _parts(_spelled(base))
        nexts = [parts[len(above)] for parts, _ in shapes
                 if len(above) < len(parts) and all(map(_could_be, above, parts))]
        return {n for n in nexts if "*" not in n}, any("*" in n for n in nexts)

    top_leads = {top: leads(top) for top in tops}
    given, typed = _words(event)
    here = event.cwd if event.cwd and os.path.isabs(event.cwd) else ""
    bases = {here: leads(here)} if here else {}
    # A folder the line itself names (``cd ~``, ``tar -C ~``) is one a short
    # name may be read from. Only the tops can matter: a folder below one
    # that holds a secret is asked about as it is.
    for word in typed:
        if word in ("~", "$HOME", "${HOME}"):
            word = home
        if len(word) <= 4096 and word not in bases and _spelled(word) in tops:
            bases[word] = leads(word)
    bases = {base: found for base, found in bases.items() if found[0] or found[1]}

    # The file a tool is given comes first, then the other paths written in
    # full, then the rest: links are followed for the first of them only,
    # and the order is the same on every run.
    def rank(text: str) -> tuple[bool, bool, bool, str]:
        return (text != event.path.strip(), not (os.path.isabs(text) or text.startswith(("~", "$HOME", "${HOME}"))),
                "/" not in text, text)

    followed = 0
    for written in (*sorted(given, key=rank), *sorted(typed, key=rank)):
        if not written or len(written) > 4096:
            continue
        if shapes.compared > COMPARED_MOST:
            raise _TooMany
        word = written
        for short in ("~", "$HOME", "${HOME}"):
            if word == short or word.startswith(short + "/"):
                word = home + word[len(short):]
        fixed = not _open(word)
        low = _spelled(word)
        if os.path.isabs(word):
            if not fixed or ".." in word:
                paths = [os.path.normpath(word)]
            else:
                # Below one of the tops, and its next part leads to a secret.
                paths = []
                for top in tops:
                    if low.startswith(top + "/"):
                        firsts, any_open = top_leads[top]
                        if any_open or low[len(top):].lstrip("/").split("/", 1)[0] in firsts:
                            paths = [os.path.normpath(word)]
                            break
        else:
            first = low.split("/", 1)[0]
            paths = [os.path.normpath(os.path.join(base, word)) for base, (firsts, any_open) in bases.items()
                     if not fixed or any_open or first in firsts or first in (".", "..")]
            if not paths and here and ".." in word:
                paths = [os.path.normpath(os.path.join(here, word))]
        if any(_is_a_secret(path, shapes, whole=True) for path in paths):
            return True
        # Links are followed for the first thousand paths of a step, those
        # a tool is given before those of a shell line: a step of a hundred
        # thousand paths would otherwise take longer than a hook is given.
        if fixed and followed < LINKS_FOLLOWED:
            target = paths[0] if paths else word if os.path.isabs(word) else os.path.join(here, word) if here else ""
            if target:
                followed += 1
                if _is_a_secret(os.path.realpath(target), shapes, whole=True):
                    return True
        # In a shell line the secrets may sit somewhere other than where
        # they are on this machine (after a ``cd``, or on another one).
        if "/" in word and (written in typed or not os.path.isabs(word)):
            name = low.rstrip("/").rsplit("/", 1)[-1]
            if (not fixed or name in names or any(fnmatch.fnmatchcase(name, p) for p in open_names)) and _is_a_secret(
                    os.path.normpath(word), shapes, whole=False):
                return True
    return False


#: The answers of :func:`keeps_its_prompt` while one step is judged in each
#: of its folders (None outside that: nothing is kept between steps).
_KEPT: dict[str, str] | None = None


def keeps_its_prompt(event: _hp.ToolEvent) -> str:
    """Why the person should see this step before it runs, or '' when
    murmurent has no such reason. A check that fails counts as a reason.
    The answer does not depend on the folder the hook is in, so it is
    worked out once for a step, however many folders the step names."""
    if _KEPT is None:
        return _why_kept(event)
    try:
        seen = json.dumps([event.tool, event.tool_name, event.cwd, event.command, event.path,
                           event.raw.get("tool_input")], sort_keys=True, default=str)
    except (TypeError, ValueError):
        return _why_kept(event)
    if seen not in _KEPT:
        _KEPT[seen] = _why_kept(event)
    return _KEPT[seen]


def _why_kept(event: _hp.ToolEvent) -> str:
    call = event.as_claude_call()
    try:
        if _names_a_secret(event):
            return "it names a file murmurent keeps a secret in"
    except _TooMany:
        return "it names more paths than murmurent can compare with its secrets in the time a check is given"
    except Exception as exc:  # noqa: BLE001
        _debug(f"secret places raised {exc!r}")
        return "murmurent could not tell whether it names one of its secrets"
    try:
        from . import install_guard

        lines = _command_lines(event)
        if len(lines) > COMMANDS_MOST:
            return "it carries more command texts than murmurent can read for an install in the time a check is given"
        for line in lines:
            found, all_read = install_guard.installs(line)
            if found or not all_read:
                return "it installs a Python package, which murmurent checks only in Claude Code"
    except Exception as exc:  # noqa: BLE001
        _debug(f"install_guard raised {exc!r}")
        return "murmurent could not tell whether it installs a package"
    try:
        from . import watch_approval_guard

        if (event.tool in ("write", "edit") and watch_approval_guard._is_profile(event.path)) or (
                watch_approval_guard.evaluate(call).get("decision") != "allow"):
            return "it touches what only a person may approve or sign"
    except Exception as exc:  # noqa: BLE001
        _debug(f"watch_approval_guard raised {exc!r}")
        return "murmurent could not tell whether it touches an approval"
    return ""


#: The data guards' answers while one step is judged.
_ANSWERED: dict[tuple[str, str] | None, dict[str, Any]] = {}


def decide(event: _hp.ToolEvent) -> tuple[dict[str, Any], str]:
    """Run every guard on the event; the first deny wins. Returns the
    decision and the name of the guard that made it ('' for allow)."""
    call = event.as_claude_call()
    for name, evaluate in guards():
        # A step is judged in each folder it names, for the patient-data
        # check; the data guards go by the call alone and answer once.
        seen = (name, json.dumps(call, sort_keys=True, default=str)) if name != "phi_check" else None
        # The patient-data check knows a page fetch by Claude Code's name for it.
        asked = [call]
        if name == "phi_check" and _says_it_goes_to_the_web(event):
            fetch = {**call, "tool_name": "WebFetch",
                     "tool_input": dict(event.raw.get("tool_input") or event.raw.get("args") or call.get("tool_input") or {})}
            # A tool that is also known as a shell or a file tool is judged as both.
            asked = [fetch] if event.tool in ("other", "read") else [call, fetch]
        try:
            if seen in _ANSWERED:
                decision = _ANSWERED[seen]
            else:
                decision = next((d for d in map(evaluate, asked) if d.get("decision") != "allow"), {"decision": "allow"})
            if seen:
                _ANSWERED[seen] = decision
        except Exception as exc:  # noqa: BLE001
            _debug(f"{name} raised {exc!r}")
            # The patient-data check is the only guard on a call that sends
            # words out, so when it fails on one, the step is refused too.
            if event.tool in MAY_CHANGE_FILES or (name == "phi_check" and _sends_text_out(event)):
                return dict(BROKEN), name
            continue
        if decision.get("decision") == "deny":
            return decision, name
        if decision.get("decision") == "ask":
            # A call Claude Code would put to the member as a prompt. Other
            # harnesses have no prompt the guard can raise, so it is refused,
            # with the reason, for the member to do by hand.
            reason = decision.get("reason", "")
            return {"decision": "deny", "reason": f"needs a person's approval, which this harness cannot ask for: "
                                                  f"do it by hand or in Claude Code. {reason}".strip()}, name
    return {"decision": "allow"}, ""


# ---------------------------------------------------------------------------
# The other events
# ---------------------------------------------------------------------------


def _model(payload: dict[str, Any]) -> str:
    return str(payload.get("modelName") or payload.get("model") or "")


def audit(profile: _hp.Profile, event: _hp.ToolEvent, payload: dict[str, Any],
          decision: str = "", hook: str = "") -> None:
    try:
        from . import audit as _audit

        call = event.as_claude_call()
        call["outcome"] = "error" if payload.get("error") else "ok"
        _audit.write_entry(call, harness=profile.facts.name, model=_model(payload),
                           place=profile.facts.place, decision=decision, hook=hook, session=event.session)
    except Exception as exc:  # noqa: BLE001
        _debug(f"audit skipped: {exc!r}")


def agents_log_line(profile: _hp.Profile, payload: dict[str, Any]) -> None:
    """One plain line in ``~/.murmurent/agents.log`` when a session starts in
    another harness, so the dashboard's pane shows it beside Claude Code's."""
    try:
        log = Path(os.environ.get("MURMURENT_AGENT_LOG") or Path.home() / ".murmurent" / "agents.log")
        log.parent.mkdir(parents=True, exist_ok=True)
        ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        model = _model(payload) or "model unknown"
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {profile.facts.name}: session started ({model}, {profile.facts.place})\n")
    except Exception as exc:  # noqa: BLE001
        _debug(f"agents log skipped: {exc!r}")


def session_start(profile: _hp.Profile, payload: dict[str, Any]) -> dict[str, Any]:
    """The project summary and readiness notice Claude Code gets on its first
    prompt, injected once at session start; and the agents-log line."""
    agents_log_line(profile, payload)
    try:
        from . import context_inject

        blocks = [b for b in (context_inject._project_summary(payload.get("cwd")),
                              context_inject._readiness_notice(payload.get("cwd"))) if b]
    except Exception as exc:  # noqa: BLE001
        _debug(f"context skipped: {exc!r}")
        blocks = []
    if not blocks:
        return {}
    return {"injectSteps": [{"systemMessage": {"systemMessage": "\n".join(blocks)}}]}


def _state_dir() -> Path:
    return Path(os.environ.get("MURMURENT_HARNESS_STATE") or Path.home() / ".murmurent" / "harness_state")


def pre_invocation(profile: _hp.Profile, payload: dict[str, Any]) -> dict[str, Any]:
    """Record the prompt in the vault's session record, once per prompt.
    Antigravity fires this before every model call, so the same prompt
    comes round several times in one turn; a small state file per
    conversation remembers the last one recorded."""
    prompt = str(payload.get("lastUserInput") or "")
    session = str(payload.get("conversationId") or "")
    if not prompt.strip():
        return {}
    try:
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
        marker = _state_dir() / profile.facts.name / f"{session or 'unknown'}.last"
        if marker.is_file() and marker.read_text(encoding="utf-8").strip() == digest:
            return {}
        from . import session_log

        note = session_log.evaluate({"session_id": session, "cwd": payload.get("cwd") or "", "prompt": prompt})
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(digest, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _debug(f"session record skipped: {exc!r}")
        return {}
    if note:
        return {"injectSteps": [{"systemMessage": {"systemMessage": note}}]}
    return {}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def handle(harness: str, event_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The answer for one hook call. Pure apart from the records it writes."""
    profile = _hp.profiles()[harness]
    if event_name == "PreToolUse":
        events = profile.to_events(payload) if hasattr(profile, "to_events") else [profile.to_event(payload)]
        if not all(event.tool_name.strip() for event in events):
            # A call with no tool named is one the guards cannot judge: the
            # harness has changed how it writes a call, or sent something
            # else. It is refused, as any call the adapter cannot read is.
            return profile.from_decision(dict(NO_TOOL))
        decision, hook, event = {"decision": "allow"}, "", events[0]
        for event in events:   # a call that touches several files: the first refusal wins
            decision, hook = decide(event)
            if decision.get("decision") == "deny":
                audit(profile, event, payload, decision="deny", hook=hook)
                break
        else:
            why = next((why for why in map(keeps_its_prompt, events) if why), "")
            if why:
                # A harness that can ask the person does; the others go on.
                decision = {"decision": "prompt", "reason": why}
        return profile.from_decision(decision)
    if event_name == "PostToolUse":
        audit(profile, profile.to_event(payload), payload)
        return {}
    if event_name == "SessionStart":
        return session_start(profile, payload)
    if event_name == "PreInvocation":
        return pre_invocation(profile, payload)
    return {}


def _folders(payload: dict[str, Any]) -> list[str]:
    """The folder this hook was started in and every folder the call names.
    Antigravity starts its hooks in its own settings folder and names the
    project's in the call."""
    listed = payload.get("workspacePaths")
    named = [payload.get("cwd"), *(listed if isinstance(listed, list) else [listed])]
    named = [f.get("path") if isinstance(f, dict) else f for f in named]
    named = [f.removeprefix("file://") for f in named if isinstance(f, str)]
    return list(dict.fromkeys([os.getcwd(), *(f for f in named if os.path.isabs(f) and os.path.isdir(f))]))


def judge(harness: str, event_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """:func:`handle`, for a step in each of its folders, since the
    patient-data check asks which project it is in: a refusal in one refuses."""
    if event_name != "PreToolUse":
        return handle(harness, event_name, payload)
    global _KEPT
    here = os.getcwd()
    _ANSWERED.clear()
    _KEPT = {}
    try:
        for folder in _folders(payload):
            os.chdir(folder)
            answer = handle(harness, event_name, payload)
            if answer.get("decision") == "deny":
                break
        return answer
    finally:
        _ANSWERED.clear()
        _KEPT = None
        os.chdir(here)


def cannot_decide(harness: str, event_name: str) -> dict[str, Any]:
    """The answer when the adapter itself fails: a refusal before a step,
    which may be a write to the data, and nothing to say otherwise."""
    return _hp.profiles()[harness].from_decision(dict(BROKEN)) if event_name == "PreToolUse" else {}


def main(argv: list[str] | None = None, stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="murmurent.hooks.adapter")
    parser.add_argument("--harness", required=True)
    parser.add_argument("--event", required=True, choices=EVENTS)
    args = parser.parse_args(argv)
    src = stdin or sys.stdin
    dst = stdout or sys.stdout
    raw = src.read()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        payload = None
    unreadable = not isinstance(payload, dict)
    if args.harness not in _hp.profiles():
        _debug(f"unknown harness {args.harness!r}; nothing done")
        dst.write("{}")
        return 0
    try:
        if unreadable and args.event == "PreToolUse":
            raise ValueError("the harness sent something that is not a call")
        answer = judge(args.harness, args.event, {} if unreadable else payload)
    except Exception as exc:  # noqa: BLE001 - never stop the harness
        _debug(f"{args.event} failed: {exc!r}")
        answer = cannot_decide(args.harness, args.event)
    dst.write(json.dumps(answer))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
