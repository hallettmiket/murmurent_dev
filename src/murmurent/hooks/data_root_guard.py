"""
Purpose: Claude Code ``PreToolUse`` hook for the parts of the data root that
         the two tier guards do not cover. ``raw_guard`` refuses every write
         under ``immutable/`` and ``protected_paths`` refuses overwrites and
         deletes under ``append_only/``. This hook rules on the rest of
         ``$MURMURENT_DATA_ROOT``:

           - ``modifiable/``: anything goes; code may overwrite and delete
             its own working data.
           - ``mothballed/``: a NEW file may be placed there; nothing already
             there is changed or deleted. People move files there on their
             way to long-term storage and no agent alters them (lab folder
             protocol, rule 1).
           - everything else under the root (``release/``, ``cottage/``,
             ``tools/``, ``db/``, a folder the protocol does not name, a
             loose file at the top): a NEW file is written without asking,
             an overwrite of an existing file is refused, and a delete or a
             move out asks the member first.

Author:  Mike Hallett (with Claude Code)
Date:    2026-11-25
Input:   Tool-call JSON on stdin in the CC hook contract.
Output:  Nothing for allow; ``hookSpecificOutput`` with ``permissionDecision``
         ``deny`` or ``ask`` and a reason otherwise.

The data root is ``$MURMURENT_DATA_ROOT``, else the legacy
``$MURMURENT_LAB_VM_ROOT``, else nothing: with no root set the hook allows
everything rather than guessing a tree to guard. Paths under ``immutable/``,
``raw/``, ``append_only/`` and ``refined/`` are left to their own hooks so a
member sees one reason, not two.

Like its sisters this is a guardrail for an agent's mistake, not a security
perimeter: it sees tool calls made inside a Claude Code session and nothing
else, and it reads the text of a Bash command, so a command that merely
mentions a governed path beside a redirect is refused too.

A Bash command is read twice. The first reading takes the whole line and
finds the commands that name the file they delete, change, move or copy
onto. The second, with the parser the sister hooks share, finds the ones
that do not: an in-place edit (``sed -i``), a ``find`` that deletes or
changes what it finds, and a command that ``xargs`` or ``parallel`` runs on
paths a pipe hands it (``find <folder> ... | xargs rm``).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import IO, Any

from . import _event, _follow, _shell

ALLOW, DENY, ASK = "allow", "deny", "ask"

#: Folders ruled on by their own hooks; this one steps aside for them.
OWN_HOOK_FOLDERS: frozenset[str] = frozenset({"immutable", "raw", "append_only", "refined"})
MODIFIABLE_FOLDERS: frozenset[str] = frozenset({"modifiable"})
UNTOUCHABLE_FOLDERS: frozenset[str] = frozenset({"mothballed"})

#: Operation kinds a tool call can amount to, in the hook's eyes.
CREATE, OVERWRITE, DELETE = "create", "overwrite", "delete"
#: A command that names the data root and could not be read to the end.
UNREAD = "unread"

#: What each tier answers for each operation kind.
POLICY: dict[str, dict[str, str]] = {
    "own_hook": {CREATE: ALLOW, OVERWRITE: ALLOW, DELETE: ALLOW, UNREAD: DENY},   # theirs to refuse
    "modifiable": {CREATE: ALLOW, OVERWRITE: ALLOW, DELETE: ALLOW, UNREAD: DENY},
    "mothballed": {CREATE: ALLOW, OVERWRITE: DENY, DELETE: DENY, UNREAD: DENY},
    "other": {CREATE: ALLOW, OVERWRITE: DENY, DELETE: ASK, UNREAD: DENY},
}

REMOVE_COMMANDS: frozenset[str] = frozenset({"rm", "rmdir", "shred", "unlink"})
MODIFY_COMMANDS: frozenset[str] = frozenset({"truncate", "dd", "chmod", "chown", "chgrp"})
COPY_LIKE_COMMANDS: frozenset[str] = frozenset({"cp", "rsync", "scp", "install"})

_REDIRECT = re.compile(r"(?P<op>>>?|\|\s*tee\b(?:\s+-a)?)\s+['\"]?(?P<path>[^\s'\"]+)")


# ---------------------------------------------------------------------------
# Where a path sits
# ---------------------------------------------------------------------------


def data_root() -> Path | None:
    env = os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT")
    return Path(env).expanduser() if env else None


def _left_alone() -> tuple[str, ...]:
    """The folders of the data root in which this guard refuses nothing."""
    root = data_root()
    return tuple(str(root / f) for f in sorted(OWN_HOOK_FOLDERS | MODIFIABLE_FOLDERS)) if root else ()


def tier_of(candidate: str) -> str:
    """``""`` when the path is outside the data root; else one of the POLICY
    keys. Lexical only: no symlink chasing, no filesystem access."""
    root = data_root()
    if not candidate or root is None:
        return ""
    # os.path.expanduser leaves a "~name" it cannot resolve as it is;
    # Path.expanduser raises on one, and a file pattern such as '~*' is one.
    path = Path(os.path.expanduser(candidate))
    if not path.is_absolute():
        return ""
    try:
        rel = path.relative_to(root)
    except ValueError:
        return ""
    parts = rel.parts
    if not parts:
        return "other"          # the root itself
    top = parts[0].lower()
    if top in OWN_HOOK_FOLDERS:
        return "own_hook"
    if top in MODIFIABLE_FOLDERS:
        return "modifiable"
    if top in UNTOUCHABLE_FOLDERS:
        return "mothballed"
    return "other"


def _is_file(candidate: str) -> bool:
    from . import remote_paths
    return remote_paths.exists(candidate)


# ---------------------------------------------------------------------------
# What a call amounts to: a list of (operation, path)
# ---------------------------------------------------------------------------


def _bash_operations(command: str) -> list[tuple[str, str]]:
    """Every (operation, path) a Bash command performs on a governed path,
    itself or through a command text it hands to a shell to run (``bash -c
    '...'``, ``eval``)."""
    return _command_operations(command) + _inner_operations(command)


#: Added to a reason found only in a text the command hands to a shell.
_INNER = " (in a command handed to a shell to run)"


def _inner_operations(command: str) -> list[tuple[str, str]]:
    """The operations of the command texts ``command`` hands to a shell to
    run; and, when there were more of those than are followed, one that
    refuses a command naming the data root."""
    ops: list[tuple[str, str]] = []
    if command and command.strip():
        inner_texts, complete = _shell.inner_commands_read(command)
        for inner in inner_texts:
            ops += _command_operations(inner)
        root = data_root()
        if not complete and root is not None and str(root) in command:
            ops.append((UNREAD, str(root)))
    return ops


def _command_operations(command: str) -> list[tuple[str, str]]:
    """:func:`_bash_operations` for one command text, as written.
    Conservative in both directions: a line the parser cannot read (a quote
    that never closes) is let through, as the sister hooks do, and the lines
    it can read are still judged."""
    ops: list[tuple[str, str]] = []
    if not command or not command.strip():
        return ops
    for m in _REDIRECT.finditer(command):
        path = m.group("path")
        if tier_of(path):
            ops.append((OVERWRITE if _is_file(path) else CREATE, path))
    # The same, read with the parser: a redirect with no space after the
    # ``>``, with something written against the file name, or a ``tee``
    # that is not the first word after a pipe.
    for _how, path in _shell.written_files(command):
        if tier_of(path):
            ops.append((OVERWRITE if _is_file(path) else CREATE, path))
    try:
        runs = [shlex.split(command, comments=True, posix=True)]
    except ValueError:
        # A quote that never closes somewhere: each command on the lines
        # that can be read is judged on its own.
        runs = [list(seg) for pipeline in _shell.read(command)[0] for seg in pipeline]
    for tokens in runs:
        for i, tok in enumerate(tokens):
            name = Path(tok).name
            positionals = [a for a in tokens[i + 1:] if not a.startswith("-")]
            if name in REMOVE_COMMANDS:
                ops += [(DELETE, a) for a in positionals if tier_of(a)]
            elif name in MODIFY_COMMANDS:
                ops += [(OVERWRITE, a) for a in positionals if tier_of(a)]
            elif name == "mv" and len(positionals) >= 2:
                *sources, dest = positionals
                ops += [(DELETE, s) for s in sources if tier_of(s)]
                if tier_of(dest):
                    ops.append((OVERWRITE if _is_file(dest) else CREATE, dest))
            elif name in COPY_LIKE_COMMANDS and positionals:
                dest = positionals[-1]
                if tier_of(dest):
                    ops.append((OVERWRITE if _is_file(dest) else CREATE, dest))
    return ops + _indirect_operations(command)


def _indirect_operations(command: str) -> list[tuple[str, str]]:
    """The operations of a Bash command that name no file to a deleting or
    changing command directly: an in-place edit (``sed -i``), a ``find`` that
    deletes or changes what it finds, and a command that ``xargs`` or
    ``parallel`` runs on paths a pipe hands it. The same shapes the two tier
    guards catch, read with the parser they share."""
    ops: list[tuple[str, str]] = []
    for tokens in (seg for pipeline in _shell.read(command)[0] for seg in pipeline):
        ops += [(OVERWRITE, a) for a in _shell.in_place_targets(tokens) if tier_of(a)]
        action = _shell.find_action(tokens)
        if action:
            kind = DELETE if action == "delete" else OVERWRITE
            ops += [(kind, a) for a in _shell.find_mutation_targets(tokens) if tier_of(a)]
        for _name, args in _shell.find_runs(tokens, COPY_LIKE_COMMANDS | {"mv"}):
            # A copy or a move that a find runs, to a place the command names.
            positionals = [a for a in args if not a.startswith("-")]
            if len(positionals) >= 2 and tier_of(positionals[-1]):
                dest = positionals[-1]
                ops.append((OVERWRITE if _is_file(dest) else CREATE, dest))
        # A copy, read as the one command it is: in the reading above, a
        # bracket or a separator after it is taken for its destination.
        for i, tok in enumerate(tokens):
            if Path(tok).name in COPY_LIKE_COMMANDS:
                for dest in _shell.copy_destinations(list(tokens[i + 1:])):
                    if tier_of(dest):
                        ops.append((OVERWRITE if _is_file(dest) else CREATE, dest))
        # A copy onto each path a find found or a pipe handed over.
        ops += [(OVERWRITE, word) for word, _deep in _shell.copied_onto(tokens, COPY_LIKE_COMMANDS)
                if tier_of(word)]
        fed = _shell.fed(tokens, REMOVE_COMMANDS | {"mv"}, MODIFY_COMMANDS | {"tee"})
        if fed:
            kind = DELETE if fed.kind == "delete" else OVERWRITE
            ops += [(kind, word) for word, _deep in fed.targets if tier_of(word)]
    return ops


def operations(call: dict[str, Any]) -> list[tuple[str, str]]:
    tool = call.get("tool_name") or call.get("tool") or ""
    args = call.get("tool_input") or call.get("args") or {}
    if tool == "Write":
        target = args.get("file_path") or ""
        return [(OVERWRITE if _is_file(target) else CREATE, target)] if tier_of(target) else []
    if tool in ("Edit", "NotebookEdit"):
        target = args.get("file_path") or args.get("notebook_path") or ""
        return [(OVERWRITE, target)] if tier_of(target) else []
    if tool == "Bash":
        return _bash_operations(args.get("command", ""))
    return []


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------

_WHY = {
    ("mothballed", OVERWRITE): "nothing already under mothballed/ is changed: it is on its way to long-term storage",
    ("mothballed", DELETE): "nothing under mothballed/ is deleted: it is on its way to long-term storage",
    ("other", OVERWRITE): "a file under the data root is not overwritten; write a new versioned name (file_2.csv) instead",
    ("other", DELETE): "deleting under the data root needs the member's permission",
}


def evaluate(call: dict[str, Any]) -> dict[str, Any]:
    """The decision for a call, as typed and with its paths in full
    (:mod:`_follow`), whichever is stricter."""
    root = data_root()
    return _judge(call) if root is None else _follow.strictest(_judge, call, lambda: [str(root)], free=_left_alone(), new_files=True)


def _judge(call: dict[str, Any]) -> dict[str, Any]:
    """``{"decision": allow|deny|ask, "reason": ...}``. The strictest
    operation in the call decides: a deny beats an ask beats an allow."""
    worst, reason = ALLOW, ""
    rank = {ALLOW: 0, ASK: 1, DENY: 2}

    def judge(ops: list[tuple[str, str]], where: str, how: str = "") -> None:
        nonlocal worst, reason
        for op, path in ops:
            tier = tier_of(path)
            verdict = POLICY[tier][op]
            if rank[verdict] > rank[worst]:
                worst = verdict
                reason = f"{_WHY.get((tier, op), 'lab data policy')}: {op} of {where}{path}{how}"
                if op == UNREAD:
                    reason = f"{_shell.NOT_FOLLOWED}, and it names the data root {where}{path}"

    tool = call.get("tool_name") or call.get("tool") or ""
    if tool != "Bash":
        judge(operations(call), "")
    else:
        from . import remote_paths
        args = call.get("tool_input") or call.get("args") or {}
        command = args.get("command", "")
        judge(_command_operations(command), "")
        judge(_inner_operations(command), "", _INNER)
        if call.get(_follow.SPELLED_OUT):
            return {"decision": worst, "reason": reason} if worst != ALLOW else {"decision": ALLOW}
        # The same rules for a stretch of the command that runs on another
        # machine whose data root is declared (ssh, scp, rsync); such a
        # command may itself be handed to a shell here (``bash -c "ssh
        # server '...'"``), so each such text is looked through too.
        inner = _shell.inner_commands(command)
        roots = remote_paths.remote_roots() if inner else {}    # read once, and only when it is needed
        for host, root, view in (*(found for text in (command, *(t for t in inner if _shell.may_name(t, roots)))
                                   for found in remote_paths.views(text)), *_follow.far_views(command, roots)):
            with remote_paths.on_host(host, root):
                judge(_command_operations(view), f"{host}:")
                judge(_inner_operations(view), f"{host}:", _INNER)
        if not _shell.inner_commands_read(command)[1]:
            # More was handed to a shell than is followed, so a command for
            # a server may be among what was not read.
            for host, root in roots.items():
                if str(root) in command:
                    with remote_paths.on_host(host, root):
                        judge([(UNREAD, str(root))], f"{host}:")
    return {"decision": worst, "reason": reason} if worst != ALLOW else {"decision": ALLOW}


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
    if decision["decision"] == ASK and _event.cannot_ask(call):
        # A command a skill runs as it loads. Claude Code cannot put the
        # question to the member there and would refuse with the bare reason;
        # refuse here, with a reason that says what to do instead.
        decision = {"decision": DENY, "reason": _event.refusal_for_ask(decision.get("reason", ""))}
    if decision["decision"] in (DENY, ASK):
        reason = decision.get("reason", "")
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": _event.event_name(call),
                "permissionDecision": decision["decision"],
                # A question goes to the member as it is; a refusal ends with
                # what the agent is to do next.
                "permissionDecisionReason": _event.final(reason) if decision["decision"] == DENY else reason,
            },
        }))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
