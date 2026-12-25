"""
Purpose: Claude Code ``PreToolUse`` hook that refuses any tool call that would
         delete or overwrite an existing file under murmurent's append-only
         roots — ``<data-root>/append_only/`` and the legacy
         ``<data-root>/refined/`` (dual-name transition) — plus every
         registered Obsidian notebook. Creating NEW files and mkdir of missing
         folders is allowed — the lab's versioning convention says "make a new
         file_2.csv, never overwrite file.csv."
Author:  Mike Hallett (with Claude Code)
Date:    2026-05-13
Input:   Tool-call JSON on stdin in the CC hook contract.
Output:  Decision JSON on stdout (``{"decision": "allow"|"deny", ...}``).

The data root is resolved from ``$MURMURENT_DATA_ROOT`` (new canonical name),
falling back to the legacy ``$MURMURENT_LAB_VM_ROOT``. Both the new
``append_only/`` and the legacy ``refined/`` sub-dirs are protected so
un-migrated deployments stay covered.

Sister hook to :mod:`raw_guard` — that one blocks **all** writes under the
immutable tree (``immutable/`` / legacy ``raw/``; strictly read-only). This
hook is more nuanced: under ``append_only/`` and the notebook vault, NEW files
are allowed but overwrites and deletions are not.

What gets blocked:
  - ``Write`` whose ``file_path`` already exists under a protected root
  - ``Edit`` / ``NotebookEdit`` on any path under a protected root
    (both tools modify existing files by definition)
  - ``Bash`` commands that delete, move-out, truncate, chmod/chown,
    or shell-redirect into an existing protected file
  - Append-redirect (``>>``) into a protected path (still modifies)
  - ``mv`` / ``cp`` / ``rsync`` / ``install`` whose destination is an
    existing protected file
  - a delete or a change that ``xargs`` or ``parallel`` runs on paths a
    pipe hands it from a protected root (``find <root> ... | xargs rm``)
  - a recursive delete, a move, a recursive ``chmod``/``chown`` or a
    deleting ``find`` aimed at a folder that holds a protected root (the
    data root, the vault, anything above them), or at a wildcard the shell
    expands to one (``<data-root>/*``); only where that root exists

What stays allowed:
  - ``Write`` of a new path under a protected root
  - ``mkdir`` / ``mkdir -p`` under a protected root (lab convention is
    folder structure mirrors experiment numbering)
  - Pure reads (``Read``, ``Glob``, ``Grep``) — never touched here
  - Any operation outside the protected roots

Caveats: this is a guardrail, not a security perimeter. A python script
that shells out to ``os.unlink`` will bypass the hook (because the hook
sees only the ``Bash`` invocation, not its child processes). Combine
with filesystem-level read-only mounts in production.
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
APPEND_ONLY_SUBDIR = "append_only"
LEGACY_APPEND_ONLY_SUBDIR = "refined"
WRITE_TOOLS: frozenset[str] = frozenset({"Write", "Edit", "NotebookEdit"})
DESTRUCTIVE_COMMANDS: frozenset[str] = frozenset(
    {"rm", "rmdir", "unlink", "truncate", "shred", "dd", "chmod", "chown", "chgrp"}
)
COPY_LIKE_COMMANDS: frozenset[str] = frozenset({"cp", "rsync", "scp", "install"})


# ---------------------------------------------------------------------------
# Protected-root discovery
# ---------------------------------------------------------------------------


def _refined_prefixes() -> list[str]:
    """Return append-only prefixes covered by this hook.

    Covers both the new ``append_only/`` sub-dir and the legacy ``refined/``
    sub-dir of the configured data root, so a dual-name (partly-migrated)
    deployment stays protected either way. The data root is resolved from
    ``$MURMURENT_DATA_ROOT`` (new), falling back to the legacy
    ``$MURMURENT_LAB_VM_ROOT`` (or the dev default ``~/lab_vm/data``).
    """
    env = os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT")
    base = Path(env).expanduser() if env else DEFAULT_DATA_ROOT
    prefixes: list[str] = [
        str(base / APPEND_ONLY_SUBDIR),
        str(base / LEGACY_APPEND_ONLY_SUBDIR),
    ]
    return _dedup_prefixes(prefixes)


def _notebook_prefixes() -> list[str]:
    """Return notebook prefixes covered by this hook.

    The write-once scope is the **daily lab-notebook subfolder**
    (``<vault>/<notebook_subfolder>``), NOT the whole Obsidian vault.
    The rest of the vault (recipes, to-dos, project notes, …) is
    freely editable — only the lab-notebook entries are append-only,
    matching the oracle MCP server's notebook tier
    (``oracle_server._safe_notebook_dir``).

    Resolution order:
      1. ``$MURMURENT_NOTEBOOK_ROOT`` — explicit override (one path)
      2. ``<vault>/<notebook_subfolder>`` from per-machine settings
    Both, if both are set. Returns an empty list when neither resolves
    — the hook silently skips notebook protection in that case rather
    than guessing (and never falls back to protecting the vault root).
    """
    out: list[str] = []
    explicit = os.environ.get("MURMURENT_NOTEBOOK_ROOT")
    if explicit:
        out.append(str(Path(explicit).expanduser()))
    try:
        # Lazy import — keeps the hook startup cheap when the murmurent
        # source tree isn't on the importer's path (it always is when
        # invoked via ``python -m murmurent.hooks.protected_paths``, but
        # the test harness may import this module standalone).
        from ..dashboard import machine_settings as _ms
        s = _ms.load()
        vault = (s.obsidian_vault_path or "").strip()
        sub = (s.notebook_subfolder or "").strip()
        # Only protect the notebook *subfolder*. If the subfolder is
        # unset we deliberately protect nothing rather than freezing
        # the entire vault.
        if vault and sub:
            out.append(str(Path(vault).expanduser() / sub))
    except Exception:
        pass  # settings discovery is best-effort — never block on it
    return _dedup_prefixes(out)


def _protected_prefixes() -> list[str]:
    """Union of refined + notebook prefixes."""
    return _dedup_prefixes(_refined_prefixes() + _notebook_prefixes())


#: The protected folders of each machine, while one call is judged.
_LOOKED_UP: dict[str, list[str]] | None = None


def _prefixes() -> list[str]:
    """:func:`_protected_prefixes`, looked up once for a call: a call is
    judged as typed and with its paths in full."""
    if _LOOKED_UP is None:
        return _protected_prefixes()
    from . import remote_paths
    host = remote_paths.active_host()
    if host not in _LOOKED_UP:
        _LOOKED_UP[host] = _protected_prefixes()
    return _LOOKED_UP[host]


def _dedup_prefixes(paths: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for p in paths:
        norm = p.rstrip("/")
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def _is_protected_path(candidate: str, prefixes: list[str] | None = None) -> bool:
    """Lexical 'under any protected prefix' check (no symlink chasing).

    ``prefixes`` are the protected prefixes when the caller already has
    them; finding the notebook folder reads the machine's settings, so a
    caller with several paths to judge looks them up once.
    """
    if not candidate:
        return False
    # os.path.expanduser leaves a "~name" it cannot resolve as it is;
    # Path.expanduser raises on one, and a file pattern such as '~*' is one.
    expanded = str(Path(os.path.expanduser(candidate)))
    for prefix in (_prefixes() if prefixes is None else prefixes):
        if expanded == prefix or expanded.startswith(prefix + "/"):
            return True
    return False


def _exists(candidate: str) -> bool:
    """Does this path currently exist as a file or symlink? (Not a dir.)

    Folders are exempt from the "no overwrite" rule by design: the lab
    convention is to mkdir freely (experiments live in `exp/1_name/`,
    `exp/2_name/` etc.) so directories must be re-creatable idempotently.
    """
    from . import remote_paths
    return remote_paths.exists(candidate)


# ---------------------------------------------------------------------------
# Bash command analysis
# ---------------------------------------------------------------------------


def _bash_violation(command: str) -> str:
    """The rejection reason for ``command`` or for a command text it hands
    to a shell to run (``bash -c '...'``, ``eval``), or ``""`` if allowed."""
    reason = _command_violation(command)
    if reason or not command:
        return reason
    inner_texts, complete = _shell.inner_commands_read(command)
    for inner in inner_texts:
        reason = _command_violation(inner)
        if reason:
            return f"{reason} (in a command handed to a shell to run)"
    if not complete:
        for prefix in _prefixes():
            if prefix in command:
                return f"{_shell.NOT_FOLLOWED}, and it names the protected path {prefix}"
    return ""


def _command_violation(command: str) -> str:
    """Return the rejection reason for ``command``, or ``""`` if allowed.

    Conservative: where the parser can't make sense of a line (a quote
    that never closes), the hook errs on the side of allowing. We'd rather
    miss a violation than block legitimate work. The lines it can read are
    judged as usual.
    """
    if not command or not command.strip():
        return ""

    redirect_re = re.compile(
        r"(?P<op>>>?|\|\s*tee\b)\s+['\"]?(?P<path>\S+)",
        re.IGNORECASE,
    )
    for match in redirect_re.finditer(command):
        path = match.group("path").strip("'\"")
        op = match.group("op")
        if not _is_protected_path(path):
            continue
        # `>` to existing file = overwrite; `>` to new file = create (ok)
        # `>>` to existing file = append/modify; `>>` to new file = create (ok)
        if _exists(path):
            return f"shell redirect ({op}) would overwrite protected file: {path}"
    # The same, read with the parser: a redirect with no space after the
    # ``>``, with something written against the file name, or a ``tee``
    # that is not the first word after a pipe, which the pattern above does
    # not see. A new file is still allowed.
    for op, path in _shell.written_files(command):
        if _is_protected_path(path) and _exists(path):
            return f"shell redirect ({op}) would overwrite protected file: {path}"

    pipelines, complete = _shell.read(command)
    if not complete:
        # Bad quoting: a coarse substring check, and the lines the parser
        # could read are judged below as well.
        for prefix in _prefixes():
            if prefix in command and _exists(prefix):
                return f"command references protected prefix: {prefix}"
    # Each simple command is judged on its own arguments. A command that
    # xargs runs is also judged on the paths the pipe hands it.
    for pipeline in pipelines:
        for tokens in pipeline:
            reason = _segment_violation(tokens)
            if reason:
                return reason
    return ""


def _reaches_protected(candidate: str, deep: bool, prefixes: list[str] | None = None) -> str:
    """The protected folder that a delete or change aimed at ``candidate``
    reaches where :func:`_is_protected_path` sees nothing, else ``""``.

    Two cases. ``candidate`` carries a wildcard (or a ``..``) that brings it
    into the folder: ``<root>/*``, ``<root>/app*/x``. Or the command is
    ``deep``, acting on its target and everything beneath it, and
    ``candidate`` is a folder that holds the protected one: the data root,
    the vault, or anything above them. Both are refused only where the
    protected folder is there to be harmed; a host that does not answer
    counts as holding it.
    """
    expanded = os.path.expanduser(candidate or "")
    if not os.path.isabs(expanded):
        return ""               # an option, a mode, a relative path: nothing to look up
    from . import remote_paths
    for prefix in (_prefixes() if prefixes is None else prefixes):
        how = _shell.reach(expanded, prefix)
        if (how == "inside" or (how == "holds" and deep)) and remote_paths.present(prefix):
            return prefix
    return ""


def _segment_violation(tokens: list[str]) -> str:
    """The rejection reason for one simple command, or ``""``.

    A command that xargs or parallel runs is judged on the words the pipe
    hands it as well (see :func:`_shell.fed`).
    """
    looked_up: list[list[str]] = []

    def prefixes() -> list[str]:
        # Once for the whole command, and only when it has a path to judge.
        if not looked_up:
            looked_up.append(_prefixes())
        return looked_up[0]

    def under(arg: str) -> bool:
        return _is_protected_path(arg, prefixes())

    def reached(arg: str, deep: bool, what: str) -> str:
        held = _reaches_protected(arg, deep, prefixes())
        return f"{what} {arg}, which reaches the protected folder {held}" if held else ""

    for arg in _shell.in_place_targets(tokens):
        if under(arg):
            return f"in-place edit of protected file: {arg}"
        reason = reached(arg, False, "in-place edit of")
        if reason:
            return reason
    for arg in _shell.find_mutation_targets(tokens):
        if under(arg):
            return f"find that deletes or changes files under protected path: {arg}"
        reason = reached(arg, True, "find that deletes or changes files under")
        if reason:
            if _shell.find_prune_is_void(tokens):
                reason += ("; -prune does not protect a folder once -delete is used, because"
                           " -delete handles a folder's contents before the folder itself")
            return reason + "; start the find inside the folder you mean"
    for i, tok in enumerate(tokens):
        cmd_name = Path(tok).name
        args = tokens[i + 1 :]
        positionals = [a for a in args if not a.startswith("-")]
        if cmd_name in DESTRUCTIVE_COMMANDS:
            # rm/rmdir/truncate/shred/dd/chmod/chown of a protected path
            # is a violation regardless of existence — these always
            # delete or in-place modify.
            deep = _shell.deep_targets(cmd_name, args)
            for arg in positionals:
                if under(arg):
                    return f"{cmd_name} on protected path: {arg}"
                reason = reached(arg, arg in deep, f"{cmd_name} on")
                if reason:
                    return reason
        elif cmd_name == "mv":
            # mv SRC... DEST. Two violations: deleting from protected
            # (any positional except the last under protected) OR
            # overwriting at protected destination (last positional
            # under protected AND that path exists).
            # (Run by a find -exec, its arguments end at the ";".)
            moved = [a for a in _shell.until_semicolon(args) if not a.startswith("-")]
            if len(moved) >= 2:
                *sources, dest = moved
                for src in sources:
                    if under(src):
                        return f"mv would remove protected file: {src}"
                if under(dest) and _exists(dest):
                    return f"mv would overwrite protected file: {dest}"
            # Moving away a folder that holds the protected one moves it too.
            for src in _shell.mv_sources(args):
                reason = reached(src, True, "mv would remove")
                if reason:
                    return reason
        elif cmd_name in COPY_LIKE_COMMANDS:
            # cp/rsync/install write to their last positional. Allow if
            # the destination is new; deny if it would overwrite.
            for dest in _shell.copy_destinations(args):
                if under(dest) and _exists(dest):
                    return f"{cmd_name} would overwrite protected file: {dest}"
    fed = _shell.fed(tokens, DESTRUCTIVE_COMMANDS | {"mv", "tee"})
    if fed:
        what = f"{fed.label} (run on paths handed over a pipe) on"
        for word, deep in fed.targets:
            if under(word):
                return f"{what} protected path: {word}"
            reason = reached(word, deep, what)
            if reason:
                return reason
    # A copy whose destination is each path a find found or a pipe handed
    # over: those files exist, so each is overwritten.
    what = "copy (onto paths that a find or a pipe supplies) on"
    for word, deep in _shell.copied_onto(tokens, COPY_LIKE_COMMANDS):
        if under(word):
            return f"{what} protected path: {word}"
        reason = reached(word, deep, what)
        if reason:
            return reason
    return ""


# ---------------------------------------------------------------------------
# Tool-call evaluation
# ---------------------------------------------------------------------------


def evaluate(call: dict[str, Any]) -> dict[str, Any]:
    """The decision for a call, as typed and with its paths in full
    (:mod:`_follow`), whichever is stricter."""
    global _LOOKED_UP
    _LOOKED_UP = {}
    try:
        return _follow.strictest(_judge, call, _prefixes)
    finally:
        _LOOKED_UP = None


def _judge(call: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a tool-call payload as written and return the CC hook decision dict."""
    tool = call.get("tool_name") or call.get("tool") or ""
    args = call.get("tool_input") or call.get("args") or {}

    if tool == "Write":
        target = args.get("file_path") or ""
        if _is_protected_path(target) and _exists(target):
            return {
                "decision": "deny",
                "reason": (
                    f"protected path is write-once by lab policy; refusing Write "
                    f"that would overwrite {target}. Use an integer-versioned name "
                    f"(e.g. file_2.csv) instead."
                ),
            }
    elif tool == "Edit":
        target = args.get("file_path") or ""
        if _is_protected_path(target):
            return {
                "decision": "deny",
                "reason": (
                    f"protected path is write-once by lab policy; refusing Edit on "
                    f"{target}. Write a new version-suffixed file instead."
                ),
            }
    elif tool == "NotebookEdit":
        target = args.get("notebook_path") or args.get("file_path") or ""
        if _is_protected_path(target):
            return {
                "decision": "deny",
                "reason": (
                    f"notebook is write-once by lab policy; refusing NotebookEdit on "
                    f"{target}. Append a new dated entry instead of editing existing ones."
                ),
            }
    elif tool == "Bash":
        command = args.get("command", "")
        reason = _bash_violation(command)
        if reason:
            return {
                "decision": "deny",
                "reason": f"protected path is write-once by lab policy; {reason}",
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
                reason = _bash_violation(view)
            if reason:
                return {
                    "decision": "deny",
                    "reason": f"protected path is write-once by lab policy; on {host}: {reason}",
                }
        if not _shell.inner_commands_read(command)[1]:
            # More was handed to a shell than is followed, so a command for
            # a server may be among what was not read.
            for host, root in roots.items():
                with remote_paths.on_host(host, root):
                    named = next((p for p in _refined_prefixes() if p in command), "")
                if named:
                    return {
                        "decision": "deny",
                        "reason": ("protected path is write-once by lab policy; "
                                   f"on {host}: {_shell.NOT_FOLLOWED}, and it names the protected path {named}"),
                    }
    return {"decision": "allow"}


def main(stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    """Read tool-call JSON from stdin, write decision JSON to stdout.

    CC modern protocol: empty stdout = allow; deny uses
    hookSpecificOutput. See raw_guard.main for the rationale.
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
