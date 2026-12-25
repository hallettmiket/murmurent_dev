"""
Purpose: Claude Code ``PreToolUse`` hook that refuses any tool call that would
         mutate files under the immutable data tree — ``<data-root>/immutable/``
         and the legacy ``<data-root>/raw/`` (dual-name transition). Read / Glob
         / Grep are explicitly allowed; the lab's data-storage rule is
         "immutable data is read-only, ever."
Author: Mike Hallett (with Claude Code)
Date: 2026-05-07
Input: Tool-call JSON on stdin in the CC hook contract.
Output: Decision JSON on stdout (``{"decision": "allow"|"deny", ...}``).

Standalone script: invoked as ``python -m murmurent.hooks.raw_guard`` from
``~/.claude/settings.json``.

The data root is resolved from ``$MURMURENT_DATA_ROOT`` (new canonical name),
falling back to the legacy ``$MURMURENT_LAB_VM_ROOT``. Both the new
``immutable/`` and the legacy ``raw/`` sub-dirs are blocked so un-migrated
deployments stay protected.

The hook is permissive by design: it only refuses obvious mutations (Write /
Edit / NotebookEdit targeting immutable data, plus Bash commands containing
redirects or destructive operations on those paths). Subtle attacks (a Python
script that shells out to ``os.unlink``) are out of scope; this is a guardrail,
not a security perimeter.

A Bash command reaches immutable data in three ways, and all three are
refused: it names a path under the immutable tree; ``xargs`` or ``parallel``
runs a deleting or changing command on paths that a pipe hands it from there
(``find <immutable> ... | xargs rm``); or it acts in depth (``rm -r``, ``mv``,
``chmod -R``, a deleting ``find``) on a folder that holds the immutable tree,
the data root or anything above it, or on a wildcard that expands to it
(``<root>/*``). The last is refused only where the immutable folder exists.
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

DEFAULT_DATA_ROOT = Path("~/lab_vm/data").expanduser()
IMMUTABLE_SUBDIR = "immutable"
LEGACY_IMMUTABLE_SUBDIR = "raw"
DESTRUCTIVE_COMMANDS: frozenset[str] = frozenset(
    {"rm", "mv", "tee", "dd", "chmod", "chown", "chgrp", "truncate", "shred", "unlink", "rmdir"}
)
COPY_COMMANDS: frozenset[str] = frozenset({"cp", "rsync", "scp", "install"})
WRITE_TOOLS: frozenset[str] = frozenset({"Write", "Edit", "NotebookEdit"})


def _data_root() -> Path:
    """Resolve the data root from the env, honouring both spellings.

    Prefers ``$MURMURENT_DATA_ROOT``; falls back to the legacy
    ``$MURMURENT_LAB_VM_ROOT``; then the dev default ``~/lab_vm/data``.
    """
    env = os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT")
    return Path(env).expanduser() if env else DEFAULT_DATA_ROOT


def _raw_prefixes() -> tuple[str, ...]:
    """Return the set of path prefixes that count as 'immutable'.

    Covers both the new ``immutable/`` sub-dir and the legacy ``raw/`` sub-dir
    of the configured data root, so a dual-name (partly-migrated) deployment
    stays protected either way.
    """
    base = _data_root()
    prefixes: list[str] = [
        str(base / IMMUTABLE_SUBDIR),
        str(base / LEGACY_IMMUTABLE_SUBDIR),
    ]
    seen: set[str] = set()
    out: list[str] = []
    for p in prefixes:
        norm = p.rstrip("/")
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return tuple(out)


def _is_raw_path(candidate: str) -> bool:
    """Return True if ``candidate`` (lexically) lives under any raw prefix."""
    if not candidate:
        return False
    # os.path.expanduser leaves a "~name" it cannot resolve as it is;
    # Path.expanduser raises on one, and a file pattern such as '~*' is one.
    expanded = str(Path(os.path.expanduser(candidate)))
    for prefix in _raw_prefixes():
        if expanded == prefix or expanded.startswith(prefix + "/"):
            return True
    return False


def _bash_targets_raw(command: str) -> tuple[bool, str]:
    """Inspect a bash command line for raw-mutating operations, and every
    command text it hands to a shell to run (``bash -c '...'``, ``eval``).

    Returns ``(is_violation, reason)``.
    """
    violated, reason = _command_targets_raw(command)
    if violated or not command:
        return violated, reason
    inner_texts, complete = _shell.inner_commands_read(command)
    for inner in inner_texts:
        violated, reason = _command_targets_raw(inner)
        if violated:
            return True, f"{reason} (in a command handed to a shell to run)"
    if not complete:
        for prefix in _raw_prefixes():
            if prefix in command:
                return True, f"{_shell.NOT_FOLLOWED}, and it names the raw path {prefix}"
    return False, ""


def _command_targets_raw(command: str) -> tuple[bool, str]:
    """:func:`_bash_targets_raw` for one command text, as written."""
    if not command:
        return False, ""

    raw_prefixes = _raw_prefixes()
    redirect_re = re.compile(
        r"(?:>>?|\|\s*tee\b)\s+['\"]?(\S+)",
        re.IGNORECASE,
    )
    for match in redirect_re.finditer(command):
        target = match.group(1).strip("'\"")
        if _is_raw_path(target):
            return True, f"shell redirect into raw path: {target}"
    # The same, read with the parser: a redirect with no space after the
    # ``>``, with something written against the file name, or a ``tee``
    # behind ``sudo``, which the pattern above does not see.
    for how, target in _shell.written_files(command):
        if _is_raw_path(target) or _reaches_raw(target, False):
            return True, f"shell redirect ({how}) into raw path: {target}"

    pipelines, complete = _shell.read(command)
    if not complete:
        # A quote that never closes: the whole text gets a coarse substring
        # check, and the lines the parser could read are judged below.
        for prefix in raw_prefixes:
            if prefix in command:
                return True, f"command references raw prefix: {prefix}"

    # Each simple command is judged on its own arguments, so `mv a b; ls <raw>`
    # is not read as a move of the raw file. A command that xargs runs is also
    # judged on the paths the pipe hands it.
    for pipeline in pipelines:
        for tokens in pipeline:
            reason = _segment_targets_raw(tokens)
            if reason:
                return True, reason
    return False, ""


def _reaches_raw(candidate: str, deep: bool) -> str:
    """The immutable folder that a change aimed at ``candidate`` reaches where
    :func:`_is_raw_path` sees nothing, else ``""``.

    Two cases. ``candidate`` carries a wildcard (or a ``..``) that brings it
    into the folder: ``<root>/*``, ``<root>/imm*/x``. Or the command is
    ``deep``, acting on its target and everything beneath it, and
    ``candidate`` is a folder that holds the immutable one: the data root or
    anything above it. Both are refused only where the immutable folder is
    there to be harmed; a host that does not answer counts as holding it.
    """
    if not candidate:
        return ""
    from . import remote_paths
    expanded = os.path.expanduser(candidate)
    for prefix in _raw_prefixes():
        how = _shell.reach(expanded, prefix)
        if (how == "inside" or (how == "holds" and deep)) and remote_paths.present(prefix):
            return prefix
    return ""


def _segment_targets_raw(tokens: list[str]) -> str:
    """Why one simple command would change immutable data, or ``""``.

    A command that xargs or parallel runs is judged on the words the pipe
    hands it as well (see :func:`_shell.fed`).
    """
    judged: dict[tuple[str, bool], tuple[bool, str]] = {}

    def why(arg: str, deep: bool, what: str) -> str:
        # Each word is judged once: a command with thousands of words, many
        # of them the names of commands, would otherwise take minutes.
        if (arg, deep) not in judged:
            raw = _is_raw_path(arg)
            judged[arg, deep] = (raw, "" if raw else _reaches_raw(arg, deep))
        raw, held = judged[arg, deep]
        if raw:
            return f"{what} raw path: {arg}"
        if held:
            return f"{what} {arg}, which reaches immutable data at {held}"
        return ""

    for arg in _shell.in_place_targets(tokens):
        reason = why(arg, False, "in-place edit of")
        if reason:
            return reason
    for arg in _shell.find_mutation_targets(tokens):
        reason = why(arg, True, "find that deletes or changes files under")
        if reason:
            if _is_raw_path(arg):
                return reason
            if _shell.find_prune_is_void(tokens):
                reason += ("; -prune does not protect a folder once -delete is used, because"
                           " -delete handles a folder's contents before the folder itself")
            return reason + "; start the find inside the folder you mean"
    for i, tok in enumerate(tokens):
        cmd_name = Path(tok).name
        if cmd_name in DESTRUCTIVE_COMMANDS:
            args = tokens[i + 1 :]
            deep = _shell.deep_targets(cmd_name, args)
            for arg in args:
                reason = why(arg, arg in deep, f"{cmd_name} on")
                if reason:
                    return reason
        elif cmd_name in COPY_COMMANDS:
            # cp / rsync write to their last positional argument; skip flags.
            for dest in _shell.copy_destinations(tokens[i + 1 :]):
                if _is_raw_path(dest):
                    return f"{cmd_name} writes into raw path: {dest}"
    fed = _shell.fed(tokens, DESTRUCTIVE_COMMANDS)
    if fed:
        for word, deep in fed.targets:
            reason = why(word, deep, f"{fed.label} (run on paths handed over a pipe) on")
            if reason:
                return reason
    # A copy whose destination is each path a find found or a pipe handed
    # over, or a new file next to it.
    for word, deep in _shell.copied_onto(tokens, COPY_COMMANDS, beside=True):
        reason = why(word, deep, "copy (onto paths that a find or a pipe supplies) on")
        if reason:
            return reason
    return ""


def evaluate(call: dict[str, Any]) -> dict[str, Any]:
    """The decision for a call, as typed and with its paths in full
    (:mod:`_follow`), whichever is stricter."""
    return _follow.strictest(_judge, call, lambda: list(_raw_prefixes()))


def _judge(call: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a tool-call payload as written and return the decision dict.

    Decision shape mirrors the CC hook contract:
        {"decision": "deny", "reason": "..."}
        {"decision": "allow"}
    """
    tool = call.get("tool_name") or call.get("tool") or ""
    args = call.get("tool_input") or call.get("args") or {}

    if tool in WRITE_TOOLS:
        target = args.get("file_path") or args.get("notebook_path") or ""
        if _is_raw_path(target):
            return {
                "decision": "deny",
                "reason": (
                    f"immutable data is read-only by lab policy; refusing {tool} on {target}"
                ),
            }
    elif tool == "Bash":
        command = args.get("command", "")
        violated, reason = _bash_targets_raw(command)
        if violated:
            return {
                "decision": "deny",
                "reason": f"immutable data is read-only by lab policy; {reason}",
            }
        if call.get(_follow.SPELLED_OUT):
            return {"decision": "allow"}
        # The same rule for a stretch of the command that runs on another
        # machine whose data root is declared (ssh, scp, rsync).
        from . import remote_paths
        # A command for the server may itself be handed to a shell here
        # (``bash -c "ssh server '...'"``): each such text is looked through too.
        inner = _shell.inner_commands(command)
        roots = remote_paths.remote_roots() if inner else {}    # read once, and only when it is needed
        for host, root, view in ((host, root, way) for text in (command, *_follow.for_another_machine(command),
                                                                    *(t for t in inner if _shell.may_name(t, roots)))
                                 for host, root, view in remote_paths.views(text)
                                 for way in _follow.on_another_machine(view, root)):
            with remote_paths.on_host(host, root):
                violated, reason = _bash_targets_raw(view)
            if violated:
                return {
                    "decision": "deny",
                    "reason": f"immutable data is read-only by lab policy; on {host}: {reason}",
                }
        if not _shell.inner_commands_read(command)[1]:
            # More was handed to a shell than is followed, so a command for
            # a server may be among what was not read.
            for host, root in roots.items():
                with remote_paths.on_host(host, root):
                    named = next((p for p in _raw_prefixes() if p in command), "")
                if named:
                    return {
                        "decision": "deny",
                        "reason": ("immutable data is read-only by lab policy; "
                                   f"on {host}: {_shell.NOT_FOLLOWED}, and it names the raw path {named}"),
                    }
    return {"decision": "allow"}


def main(stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    """Read tool-call JSON from stdin, write the decision to stdout.

    CC's modern hook protocol: empty stdout = "no opinion, proceed".
    Block decisions use the hookSpecificOutput shape. (The legacy
    ``{"decision": "allow"}`` form is no longer accepted and trips
    CC's schema validator; that was the source of every "Hook JSON
    output validation failed" line in fresh CC sessions.)
    """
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
    if decision.get("decision") == "deny":
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": _event.event_name(call),
                "permissionDecision": "deny",
                "permissionDecisionReason": _event.final(decision.get("reason", "")),
            },
        }))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
